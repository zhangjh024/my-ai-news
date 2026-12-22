"""Offline coverage for the second pass, including real SQLite and reader filters."""
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import community_body as body, community_review as review
from my_ai_news import gather, judge, state, web

DAY = date(2025, 2, 3)
STAMP = "2025-02-03T13:00:00+00:00"


class CommunityReviewTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        with state.database(self.root) as db, db:
            db.executescript(gather._SCHEMA)
            db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                       "VALUES ('test',?,'ok',1,'','')", (STAMP,))
        self.calls = []
        self.reader = self.enterContext(patch.object(review, "_reader", return_value=(self.read, 1)))

    def seed(self, uid="1", label="V", *, feed="v2ex", url=None, source="model", text="", version=None):
        item = dict(uid=uid, title="早期标题" + uid, url=url or "https://www.v2ex.com/t/" + uid,
                    published=STAMP, metrics={})
        if feed == "producthunt":
            item.update(title="Test App", metrics={"listed": DAY.isoformat()})
        with state.database(self.root) as db, db:
            db.execute("INSERT INTO channel_entries VALUES (?,?,?,1,1)", (feed, uid, json.dumps(item)))
            if text:
                db.execute("INSERT INTO channel_bodies VALUES (?,?,?,1)", (feed, uid, text))
        m = next(m for m in self.materials() if m.uid == uid)
        self.verdict(m, label, source, version)
        return m

    def materials(self):
        return review._snapshot(self.root, (DAY.isoformat(), DAY.isoformat()), judge.COMMUNITY_REVIEW)

    def verdict(self, m, label, source, version=None):
        result = dict(label=label, role="讨论", subjects=[], what="初筛结果", facts=[], points_to=[],
                      need_more=label in ("?", "L"), reason="初筛依据")
        with judge.screened(self.root) as db, db:
            judge._store(db, judge._snapshot(m), version or judge.standard(), source, "tester", STAMP, None, result)

    def read(self, task):
        self.calls.append(task)
        rows = []
        for r in task["items"]:
            self.assertNotIn("label", r)
            rows.append(dict(id=r["id"], title_zh="复核后的简短标题", label="L" if "闲聊" in r["body"] else "V",
                             role="讨论", what="复核概括", quote=r["body"][:12], reason="复核依据", need_more=False))
        return dict(items=rows), "mock", {}

    def file(self, *pairs):
        path = self.root / "posts.json"
        path.write_text(json.dumps([dict(id=m.id, base_digest=m.digest, observed=STAMP,
                                         url=m.url, body=text) for m, text in pairs]))
        return path

    def execute(self, **kw):
        return review.execute(self.root, since=DAY, offline=True, **kw)

    def test_current_and_comparison_views_are_independent(self):
        old = self.seed()
        new = self.seed("2", "?")
        self.seed("3")
        self.seed("4", "L")
        self.seed("5", "?", source="rule")
        self.seed("6", source="human")
        out = self.root / "missing.json"
        path = self.file((old, "其实只是闲聊"), (new, "作者实测了模型的两项新能力"))
        text = self.execute(bodies=[path], tasks=out, collect_only=True)
        self.assertIn("有正文待复核 2", text)
        self.assertEqual(len(json.loads(out.read_text())), 1)
        self.reader.assert_not_called()
        query = dict(source="@community", tab="screened")
        before = web.Library(self.root)
        self.assertEqual(before.entries[old.id].info["label"], "V")
        self.assertFalse(before.entries[old.id].info["body_reviewed"])
        self.assertIn("新增 1，移出 1", self.execute())
        self.assertIn("已复核 2，待补正文 1", self.execute(bodies=[path]))
        self.assertEqual(len(self.calls), 1)
        lib = web.Library(self.root)
        self.assertEqual(lib.feed(query)["matched"], 3)  # includes one human judgment
        for category, size in (("added", 1), ("removed", 1), ("changed", 2), ("all", 3),
                               ("done", 2), ("pending", 1)):
            result = lib.feed(dict(query, review=category))
            self.assertEqual((result["total"], result["matched"]), (6, size))
        self.assertEqual(lib.feed(dict(query, review="done", label="V"))["items"][0]["id"], new.id)
        self.assertEqual(lib.feed(dict(query, tab="raw", review="added", label="V"))["matched"], 6)
        self.assertEqual(lib.feed(dict(query, readme="all"))["matched"], 0)
        self.assertEqual(lib.feed(dict(query, q="复核后的简短标题"))["matched"], 1)
        detail = lib.entries[new.id].detail
        self.assertEqual(detail["initial_review"]["label"], "?")
        self.assertEqual(detail["body_kind"], "主帖")
        self.assertNotIn("readme_at", detail)
        self.assertIn("其他需补材料 1", self.execute(include_flagged=True, status=True))
        self.assertEqual(len(self.calls), 1)

    def test_invalid_material_rejected_before_import(self):
        a, b = self.seed(), self.seed("2")
        for field, invalid in [("base_digest", "stale"), ("url", a.url), ("id", "missing"),
                               ("observed", "2099-01-01T00:00:00Z"), ("body", "IMG_1529"),
                               ("body", "[removed]"), ("body", "Source"), ("body", "https://example.com")]:
            with self.subTest(field=field, invalid=invalid):
                path = self.file((a, "有效主帖"), (b, "另一篇主帖"))
                data = json.loads(path.read_text())
                data[1][field] = invalid
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    self.execute(bodies=[path])
        with self.assertRaises(ValueError):
            self.execute(bodies=[self.file((a, "重复"), (a, "重复"))])
        self.assertIn("待补正文 2", self.execute(status=True))
        self.reader.assert_not_called()

    def test_hallucinated_quote_retries_only_missing_row(self):
        a, b = self.seed(), self.seed("2")
        def bad(task):
            out, model, counts = self.read(task)
            out["items"][-1]["quote"] = b.title
            return out, model, counts
        self.reader.return_value = bad, 1
        with self.assertRaisesRegex(ValueError, "已写入 1 条"):
            self.execute(bodies=[self.file((a, "第一篇正文"), (b, "第二篇正文"))])
        self.assertEqual([len(t["items"]) for t in self.calls], [2, 1])
        self.reader.return_value = self.read, 1
        self.assertIn("已复核 2", self.execute())
        self.assertEqual(len(self.calls[-1]["items"]), 1)

    def test_human_override_and_changed_raw_material(self):
        a, b = self.seed(), self.seed("2")
        def race(task):
            self.verdict(a, "O", "human")
            with state.database(self.root) as db, db:
                db.execute("UPDATE channel_entries SET item=json_set(item,'$.title','changed') WHERE uid='2'")
            return self.read(task)
        self.reader.return_value = race, 1
        self.assertIn("已写入 0 条", self.execute(bodies=[self.file((a, "第一篇正文"), (b, "第二篇正文"))]))
        lib = web.Library(self.root)
        self.assertEqual(lib.entries[a.id].info["label"], "O")
        self.assertFalse(lib.entries[b.id].info["label"])
        self.assertNotIn("body_at", lib.entries[b.id].detail)

    def test_persistent_invalid_quote_does_not_block_later_batches(self):
        items = [self.seed(str(i)) for i in range(10)]

        def bad_one(task):
            out, model, counts = self.read(task)
            for row in out["items"]:
                if row["id"] == items[0].id:
                    row["quote"] = "并非原文"
            return out, model, counts

        self.reader.return_value = bad_one, 1
        with self.assertRaisesRegex(ValueError, items[0].id):
            self.execute(bodies=[self.file(*[(m, "真实正文") for m in items])])
        self.assertEqual([len(t["items"]) for t in self.calls], [8, 1, 2])
        self.assertIn("已复核 9，待补正文 0，有正文待复核 1", self.execute(status=True))

    def test_hn_author_text_and_reddit_thread_match(self):
        url = "https://news.ycombinator.com/item?id=123"
        hn = self.seed("123", feed="hn", url=url)
        page = ('<link rel="canonical" href="'+url+'"><table class="fatitem"><tr><td>'
                '<div class="toptext">Author only</div></td></tr></table>'
                '<div class="toptext">Other user</div>').encode()
        self.assertEqual(body.automatic(hn), url)
        self.assertEqual(body.parse(hn, page), ("主帖", "Author only"))
        root = "https://www.reddit.com/r/test/comments/abc/"
        m = self.seed("abc", feed="reddit/Test", url=root)
        self.assertFalse(body.automatic(m))
        self.assertEqual(body.browser_kind(m, root + "post/"), "主帖")
        with self.assertRaises(ValueError):
            body.browser_kind(m, root + "post/comment/")

    def test_jike_uses_whole_post_and_invalidates_tail_edits(self):
        self.seed("1", feed="reddit/test", url="https://www.reddit.com/r/test/comments/1/")
        first = "正文" * 1200
        m = self.seed("2", "?", feed="jike/测试", url="https://m.okjike.com/originalPosts/2",
                      text=first + "最初的结论", version="2")
        self.assertIn("已复核 1", self.execute(limit=1))
        self.assertEqual(self.calls[0]["items"][0]["body"], first + "最初的结论")
        self.assertEqual(web.Library(self.root).entries[m.id].info["initial_label"], "?")
        with state.database(self.root) as db, db:
            db.execute("UPDATE channel_bodies SET body=?", (first + "作者已修订",))
        self.assertEqual(web.Library(self.root).entries[m.id].info["label"], "?")
        self.execute()
        self.assertEqual(self.calls[-1]["items"][0]["body"], first + "作者已修订")
        self.assertEqual(len(self.calls), 2)

    def test_direct_fetch_never_takes_replies_or_arbitrary_links(self):
        m = self.seed()
        self.seed("2", feed="reddit/test", url="https://www.reddit.com/r/test/comments/2/")
        page = ('<html><link rel="canonical" href="'+m.url+'"><h1>'+m.title+'</h1><div id="Main">'
                '<div class="cell"><div class="topic_content">有效正文</div></div>回复</div></html>').encode()
        with patch.object(review.http.Client, "get", return_value=page) as get:
            review.execute(self.root, since=DAY)
            get.assert_called_once_with(m.url, follow=False)
        self.assertEqual(self.calls[0]["items"][0]["body"], "有效正文")
        with self.assertRaises(ValueError):
            body.parse(m, page.replace(m.url.encode(), b"https://www.v2ex.com/t/3"))
        with self.assertRaises(ValueError):
            body.browser_kind(m, "https://www.v2ex.com@localhost/t/1")
        with self.assertRaises(ValueError):
            body.browser_kind(m, "http://www.v2ex.com/t/1")

    def test_community_external_extractors_and_launch_identity(self):
        m = self.seed("1", feed="hn", url="https://www.techdirt.com/story")
        doc = (b'<div class="postbody"><h1 class="posttitle">Title</h1><p>Article</p></div>'
               b'<article class="comment-body">A reply</article>')
        self.assertEqual(body.parse(m, doc), ("原文", "Article"))
        with self.assertRaises(ValueError):
            body.parse(m, b'<article class="comment-body">A reply</article>')
        ph = self.seed("2025-02-03/app", feed="producthunt", url="https://www.producthunt.com/products/app")
        self.assertEqual(body.browser_kind(ph, ph.url), "产品介绍")
        self.assertEqual(body.browser_kind(ph, ph.url + "/launches/test-app-2"), "产品介绍")
        with self.assertRaises(ValueError):
            body.browser_kind(ph, ph.url + "/launches/another-app")

