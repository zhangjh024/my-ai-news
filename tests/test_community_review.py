"""Offline coverage for community posts from first pass to final verdict, with real SQLite and the reader."""
import dataclasses
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch

from my_ai_news import brief_clients, community_body as body, community_review as review
from my_ai_news import fxtwitter, gather, http, judge, state, web

READER = review._reader
DAY = date(2025, 2, 3)
STAMP = "2025-02-03T13:00:00+00:00"
QUERY = dict(source="@community", tab="screened")


class CommunityReviewTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        with state.database(self.root) as db, db:
            db.executescript(gather._SCHEMA)
            db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                       "VALUES ('test',?,'ok',1,'','')", (STAMP,))
        self.calls = []
        self.reader = self.enterContext(patch.object(review, "_reader", return_value=(self.read, 1)))

    def seed(self, uid="1", label="V", *, feed="v2ex", url=None, source="model", text="", version=None, via="",
             published=STAMP):
        """One collected post. A label also gives it a first pass, as if judged from what was collected."""
        item = dict(uid=uid, title="早期标题" + uid, url=url or "https://www.v2ex.com/t/" + uid,
                    published=published, via=via, metrics={})
        if feed == "producthunt":
            item.update(title="Test App", metrics={"listed": DAY.isoformat()})
        with state.database(self.root) as db, db:
            db.execute("INSERT INTO channel_entries VALUES (?,?,?,1,1)", (feed, uid, json.dumps(item)))
            if text:
                db.execute("INSERT INTO channel_bodies VALUES (?,?,?,1)", (feed, uid, text))
        m = next(m for m in self.materials() if m.uid == uid)
        if label:
            self.verdict(m.initial or m, label, source, version)
        return m

    def materials(self):
        return review._snapshot(self.root, (DAY.isoformat(), DAY.isoformat()), judge.COMMUNITY_REVIEW)

    def later(self, uid, text, feed="v2ex"):
        """The post is collected again, and this time its text comes with it."""
        with state.database(self.root) as db, db:
            run = db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                             "VALUES (?,?,'ok',1,'','')", (feed, STAMP)).lastrowid
            db.execute("UPDATE channel_entries SET last_run=? WHERE feed=? AND uid=?", (run, feed, uid))
            db.execute("INSERT INTO channel_bodies VALUES (?,?,?,?)", (feed, uid, text, run))

    def verdict(self, m, label, source, version=None, need_more=None):
        result = dict(label=label, role="讨论", subjects=[], what="初筛结果", facts=[], points_to=[],
                      need_more=label in ("?", "L") if need_more is None else need_more, reason="初筛依据")
        with judge.screened(self.root) as db, db:
            judge._store(db, judge._snapshot(m), version or judge.standard(), source, "tester", STAMP, None, result)

    def read(self, task):
        """Stands in for either reading. Words in the material decide the label."""
        self.calls.append(task)
        rows = []
        for r in task["items"]:
            self.assertNotIn("label", r)
            text = r.get("body", r.get("material", "")) or r["title"]
            label = "L" if "闲聊" in text else "?" if "看不出" in text else "V"
            row = dict(id=r["id"], quote=text[:12], reason="判断依据", label=label, role="讨论",
                       title_zh="读正文后的标题" if "body" in r else "初筛写的标题", what="一句概括",
                       need_more=label == "?" or "要全文" in text)
            if "body" not in r:
                row.update(subjects=[], facts=[], points_to=[])
            rows.append(row)
        return dict(items=rows), "mock", {}

    def file(self, *pairs, **more):
        path = self.root / "posts.json"
        path.write_text(json.dumps([dict(dict(id=m.id, base_digest=m.digest, observed=STAMP,
                                              url=m.url, body=text), **more) for m, text in pairs]))
        return path

    def execute(self, **kw):
        if not kw.get("status") and not kw.get("collect_only"):
            kw.setdefault("client", "codex")
        return review.execute(self.root, since=DAY, offline=True, **kw)

    def stages(self):
        with judge.screened(self.root) as db:
            return {m.uid: s.stage for m, s in review._plan(db, self.materials(), judge.standard(), False,
                                                             review._tries(self.root))}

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
        waiting, = json.loads(out.read_text())
        self.assertEqual(waiting["reason"], "程序可读，尚未读取")
        self.reader.assert_not_called()
        before = web.Library(self.root)
        self.assertEqual(before.entries[old.id].info["label"], "V")
        self.assertFalse(before.entries[old.id].info["body_reviewed"])
        self.assertIn("复核新增 1，移出 1", self.execute())
        self.assertIn("已复核 2，待补正文 1", self.execute(bodies=[path]))
        self.assertEqual(len(self.calls), 1)
        lib = web.Library(self.root)
        self.assertEqual(lib.feed(QUERY)["matched"], 3)  # includes one human judgment
        for category, size in (("added", 1), ("removed", 1), ("changed", 2), ("all", 3),
                               ("done", 2), ("pending", 1), ("failed", 0), ("unverified", 0)):
            result = lib.feed(dict(QUERY, review=category))
            self.assertEqual((result["total"], result["matched"]), (6, size))
        self.assertEqual(lib.feed(dict(QUERY, review="done", label="V"))["items"][0]["id"], new.id)
        self.assertEqual(lib.feed(dict(QUERY, tab="raw", review="added", label="V"))["matched"], 6)
        self.assertEqual(lib.feed(dict(QUERY, readme="all"))["matched"], 0)
        self.assertEqual(lib.feed(dict(QUERY, q="读正文后的标题"))["matched"], 1)
        detail = lib.entries[new.id].detail
        self.assertEqual(detail["initial_review"]["label"], "?")
        self.assertEqual(detail["body_kind"], "主帖")
        self.assertNotIn("readme_at", detail)
        self.assertIn("待补正文 2", self.execute(include_flagged=True, status=True))
        self.assertEqual(len(self.calls), 1)

    def test_invalid_material_rejected_before_import(self):
        a, b = self.seed(), self.seed("2")
        for field, invalid in [("base_digest", "stale"), ("url", a.url), ("id", "missing"),
                               ("observed", "2099-01-01T00:00:00Z"), ("body", "IMG_1529"),
                               ("body", "[removed]"), ("body", "Source"), ("body", "https://example.com"),
                               ("body", "[图片] [图片]"), ("unavailable", "无文字"), ("unavailable", "懒得看"),
                               ("coverage", "开头"), ("coverage", "全文")]:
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
        self.assertEqual(self.calls, [])

    def test_a_text_read_in_a_browser_is_stored_even_when_the_reader_gave_out(self):
        waiting = self.seed("1", "?")
        self.seed("2", None)  # Never screened, so this run has to ask the reader, who is not there.

        def gone(task):
            raise ValueError("Claude Code未完成，退出码 1：You've hit your 5-hour limit")

        self.reader.return_value = (gone, 1)
        with self.assertRaisesRegex(ValueError, "5-hour limit。已写入 0 条，未完成条目下次继续") as caught:
            self.execute(bodies=[self.file((waiting, "浏览器里读到的正文"))])
        self.assertIn("浏览器正文新增 1 条", str(caught.exception))
        self.assertIn("有正文待复核 1", self.execute(status=True))
        # Any other mistake still stops the run where it happened.
        self.reader.return_value = (MagicMock(side_effect=TypeError("写错了")), 1)
        with self.assertRaises(TypeError):
            self.execute()

    def test_a_text_that_is_refused_is_named(self):
        a, b = self.seed("1", "?"), self.seed("2", "?")
        path = self.file((a, "有效主帖"), (b, "长" * (body.MAX_CHARS + 1)))
        with self.assertRaisesRegex(ValueError, f"^{b.id} 正文不是文字或超出长度限制，最多 {body.MAX_CHARS} 字"):
            self.execute(bodies=[path], collect_only=True)
        self.assertIn("待补正文 2", self.execute(status=True))

    def test_a_page_that_shows_only_its_opening_is_read_as_one(self):
        m = self.seed("1", feed="hn", url="https://paper.example/story", via="https://news.ycombinator.com/item?id=1")
        self.assertIn("已复核 1", self.execute(bodies=[self.file((m, "报道的第一段"), coverage="开头")]))
        self.assertEqual(self.calls[0]["items"][0]["kind"], "开头")
        self.assertEqual(self.materials()[0].level, "开头")

    def test_hallucinated_quote_retries_only_missing_row(self):
        a, b = self.seed(), self.seed("2")
        def bad(task):
            out, model, counts = self.read(task)
            out["items"][-1]["quote"] = "别处的一句话"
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
        self.assertIn("已写入 0 条", self.execute(stage="review", bodies=[self.file((a, "第一篇正文"), (b, "第二篇正文"))]))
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
        self.assertIn("已复核 9，待补正文 0，正文未取得 0，有正文待复核 1", self.execute(status=True))

    def test_hn_author_text_and_reddit_thread_match(self):
        url = "https://news.ycombinator.com/item?id=123"
        hn = self.seed("123", feed="hn", url=url)
        page = ('<link rel="canonical" href="'+url+'"><table class="fatitem"><tr><td>'
                '<div class="toptext">Author only<img src="a.png"></div></td></tr></table>'
                '<div class="toptext">Other user</div>').encode()
        self.assertEqual(body.automatic(hn), url)
        self.assertEqual(body.parse(hn, page), ("主帖", "Author only [图片]"))
        with self.assertRaises(body.Unreadable) as bare:
            body.parse(hn, ('<link rel="canonical" href="'+url+'"><table class="fatitem"></table>').encode())
        self.assertEqual(bare.exception.outcome, body.NO_TEXT)
        root = "https://www.reddit.com/r/test/comments/abc/"
        m = self.seed("abc", feed="reddit/Test", url=root)
        self.assertFalse(body.automatic(m))
        self.assertEqual(body.browser_kind(m, root + "post/"), "主帖")
        with self.assertRaises(ValueError):
            body.browser_kind(m, root + "post/comment/")

    def test_a_post_read_whole_is_final_after_one_call(self):
        whole = self.seed("1", None, text="作者实测了新模型，速度是原来的两倍")
        unclear = self.seed("2", None, feed="jike/测试", url="https://m.okjike.com/originalPosts/2", text="看不出 [图片]")
        bare = self.seed("3", None)
        promo = self.seed("4", None)
        with state.database(self.root) as db, db:
            db.execute("UPDATE channel_entries SET item=json_set(item,'$.title','自建中转站限时优惠') WHERE uid='4'")
        text = self.execute()
        self.assertIn("规则预筛 1 条", text)
        sent, = self.calls  # One call. The posts read whole need nothing more.
        self.assertEqual({r["id"]: r["level"] for r in sent["items"]}, {whole.id: "全文", unclear.id: "全文", bare.id: "标题"})
        self.assertIn("社区帖的价值判断", sent["instructions"])
        self.assertEqual(self.stages(), {"1": "读全文定案", "2": "读全文定案", "3": "待补正文", "4": "规则预筛"})
        self.execute()
        self.assertEqual(len(self.calls), 1)
        lib = web.Library(self.root)
        done = lib.entries[whole.id]
        self.assertEqual((done.info["label"], done.info["reading"], done.info["brief"]["title_zh"]),
                         ("V", "读全文定案", "初筛写的标题"))
        self.assertNotIn("body_reviewed", done.info)
        # Read whole and still not told apart: apart from a post that only awaits its body.
        self.assertTrue(lib.entries[unclear.id].info["unverified"])
        self.assertNotIn("unverified", lib.entries[bare.id].info)
        self.assertEqual([i["id"] for i in lib.feed(dict(QUERY, review="unverified"))["items"]], [unclear.id])
        row, = [r for r in self.execute(status=True).splitlines() if r.startswith("合计")]
        self.assertEqual(row.replace(" ", ""), "合计|4|0|2|0|1|1|0|0|0|1|2")
        with judge.screened(self.root) as db:
            self.assertEqual({r["judge"] for r in db.execute("SELECT judge FROM judgments WHERE source='model'")},
                             {"mock · 社区初筛 v1 标准 v2"})

    def test_a_linked_page_is_wanted_only_when_the_post_does_not_say_enough(self):
        link = "https://openai.com/index/thing"
        thread = "https://news.ycombinator.com/item?id="
        enough = self.seed("7", None, feed="hn", url=link, via=thread + "7", text="作者说明了项目做什么")
        short = self.seed("8", None, feed="hn", url=link, via=thread + "8", text="看不出，见链接")
        self.execute()
        self.assertEqual(self.stages(), {"7": "读全文定案", "8": "待补正文"})
        page = b"<html><title>Thing</title><article><h1>Thing</h1><p>" + "官方原文写明了新功能。".encode() * 12 + b"</p></article></html>"
        with patch.object(review.http.Client, "get", return_value=page) as get:
            review.execute(self.root, since=DAY, client="codex")
        get.assert_called_once_with(link, follow=False)
        item = self.calls[-1]["items"][0]
        self.assertEqual((item["id"], item["post"]), (short.id, "看不出，见链接"))
        self.assertIn(item["kind"], ("原文", "开头"))
        self.assertEqual(self.stages()["8"], "已复核")
        self.assertEqual(web.Library(self.root).entries[enough.id].info["reading"], "读全文定案")

    def test_a_linked_x_post_is_read_through_fxtwitter_and_never_from_x(self):
        def seed(uid, url):
            return self.seed(uid, feed="hn", url=url, via="https://news.ycombinator.com/item?id=" + uid)

        def post(text, **more):
            return fxtwitter.Post("5", "maker", "1", datetime(2026, 1, 2, tzinfo=timezone.utc), text, "", **more)

        page = "https://twitter.com/maker/status/"
        ms = [seed("1", page + "11?s=20"), seed("2", "https://x.com/maker/status/12"), seed("3", page + "13"),
              seed("4", page + "14"), seed("5", page + "15")]
        self.assertEqual([body.automatic(m) for m in ms], [m.url for m in ms])
        for other in ("https://x.com/maker", "https://x.com/i/article/1", "https://notx.com/maker/status/1",
                      "http://x.com/maker/status/1", "https://x.com.evil.example/maker/status/1"):
            with self.subTest(url=other):
                m = dataclasses.replace(ms[0], url=other)
                if other.startswith("http:"):
                    self.assertRaises(ValueError, body.automatic, m)
                else:
                    self.assertEqual(body.automatic(m), "")
        web_client = MagicMock()
        with patch("my_ai_news.fxtwitter.connect") as connect:
            status = connect.return_value.status
            status.side_effect = [post("新模型上线", quoted=post("原来的公告"), media=2), post("长文的开头", whole=False),
                                  post("", media=1), http.NotFound("帖子已不可用"), http.CollectionError("HTTP 502")]
            found = [body.read(m, web_client) for m in ms]
        web_client.get.assert_not_called()
        self.assertEqual([c.args[0] for c in status.call_args_list], ["11", "12", "13", "14", "15"])
        self.assertEqual(found[0], (body.OK, "", "原文",
                                    "@maker 在 X 上发帖：\n新模型上线\n[图片或视频]\n引用 @maker 的帖子：\n原来的公告"))
        self.assertEqual([f[0] for f in found[1:]], [body.OK, body.NO_TEXT, body.GONE, body.FAILED])
        self.assertEqual(found[1][2], "开头")

    def test_a_late_note_that_only_points_on_does_not_stand_in_for_the_linked_page(self):
        thread = "https://news.ycombinator.com/item?id="
        one, two, _ = [self.seed(uid, None, feed="hn", url="https://paper.example/" + uid, via=thread + uid).id
                       for uid in "123"]
        self.later("1", "看不出，存档见 https://archive.example/1", feed="hn")
        self.later("2", "作者说清了做法，数字要全文", feed="hn")
        self.later("3", "作者说清了做法", feed="hn")
        out = self.root / "todo.json"
        self.execute(tasks=self.root / "none.json")
        self.assertEqual(self.stages(), {"1": "待补正文", "2": "待补正文", "3": "读全文定案"})
        entry = web.Library(self.root).entries[one].info
        self.assertEqual((entry["label"], entry["reading"]), ("?", "待补正文"))
        self.assertNotIn("unverified", entry)
        self.execute(collect_only=True, tasks=out)
        asked = json.loads(out.read_text())
        self.assertEqual({r["id"] for r in asked}, {one, two})
        self.calls.clear()
        path = self.root / "pages.json"
        path.write_text(json.dumps([dict(id=r["id"], base_digest=r["base_digest"], url=r["url"], observed=STAMP,
                                         body="原文讲了新模型的价格" if r["id"] == one else "原文其实只是闲聊") for r in asked]))
        text = self.execute(bodies=[path])
        sent, = self.calls
        self.assertEqual({r["id"]: r["kind"] for r in sent["items"]}, {one: "原文", two: "原文"})
        self.assertIn("存档见", next(r["post"] for r in sent["items"] if r["id"] == one))
        self.assertIn("复核新增 1，移出 1", text)
        self.assertEqual(self.stages(), {"1": "已复核", "2": "已复核", "3": "读全文定案"})
        self.execute()
        self.assertEqual(len(self.calls), 1)

    def test_a_long_saved_post_gets_one_reading_of_all_of_it(self):
        self.seed("1", feed="reddit/test", url="https://www.reddit.com/r/test/comments/1/")
        first = "正文" * 1200
        m = self.seed("2", None, feed="jike/测试", url="https://m.okjike.com/originalPosts/2", text=first + "最初的结论")
        self.assertEqual(self.stages()["2"], "待读全文")
        self.assertIn("读正文：本次 1 条", self.execute(limit=1))
        task, = self.calls  # No reading of the opening alone came before it.
        self.assertEqual((task["items"][0]["body"], task["items"][0]["kind"]), (first + "最初的结论", "即刻原文"))
        self.assertNotIn("coverage", task["items"][0])
        entry = web.Library(self.root).entries[m.id]
        self.assertEqual((entry.info["label"], entry.info["reading"], entry.info["community_title"]),
                         ("V", "读全文定案", "读正文后的标题"))
        self.assertNotIn("initial_label", entry.info)
        with state.database(self.root) as db, db:
            db.execute("UPDATE channel_bodies SET body=?", (first + "作者已修订",))
        self.assertFalse(web.Library(self.root).entries[m.id].info["label"])
        self.execute()
        self.assertEqual(self.calls[-1]["items"][0]["body"], first + "作者已修订")
        self.assertEqual(len(self.calls), 2)
        with judge.screened(self.root) as db:  # The earlier reading stays as history.
            self.assertEqual(db.execute("SELECT count(*) FROM judgments WHERE judge='mock · 社区正文 v2 标准 v2'").fetchone()[0], 2)
        # The same holds wherever the post was saved from. A reply count or a new like changes nothing.
        topic = self.seed("9", None, text="长帖" * 1500)
        self.assertEqual(self.stages()["9"], "待读全文")
        self.execute()
        self.assertEqual((self.calls[-1]["items"][0]["id"], self.calls[-1]["items"][0]["kind"]), (topic.id, "主帖"))
        with state.database(self.root) as db, db:
            db.execute("UPDATE channel_entries SET item=json_set(item,'$.metrics.comments',99) WHERE uid='9'")
        self.execute()
        self.assertEqual((len(self.calls), self.stages()["9"]), (3, "读全文定案"))

    def test_a_client_lost_during_outlines_does_not_get_more_whole_articles(self):
        long = self.seed("1")
        self.execute(collect_only=True, bodies=[self.file((long, "长文" * 16000 + "要全文"))])
        def read(task):
            if len(self.calls) == 1:
                raise ValueError("Codex 未完成")
            return self.read(task)
        self.reader.return_value = (read, 1)
        with self.assertRaisesRegex(ValueError, "Codex 未完成"):
            self.execute()
        self.assertEqual(self.stages()["1"], "待复核")
        new = self.seed("2")
        gone = MagicMock(side_effect=ValueError("Codex 未完成"))
        self.reader.return_value = (gone, 1)
        with self.assertRaisesRegex(ValueError, "Codex 未完成"):
            self.execute(bodies=[self.file((new, "短文"))])
        self.assertEqual(gone.call_count, 1)
        self.reader.return_value = (self.read, 1)
        self.execute()
        self.assertEqual(self.stages(), {"1": "已复核", "2": "已复核"})

    def test_a_late_body_can_still_be_reviewed_and_placed_after_the_post_aged_out(self):
        from my_ai_news import event_merge

        old = self.seed("1", "?")
        changed = self.seed("2", "?")
        self.seed("3", None, text="第一次采集自带的长帖" * 600)
        at = "2025-02-17T01:00:00+00:00"
        body.save(self.root, [(m, m.url, at, "主帖", "补到的正文") for m in (old, changed)])
        with state.database(self.root) as db, db:
            db.execute("UPDATE channel_entries SET item=json_set(item,'$.title','另一个标题') WHERE uid='2'")
        since = DAY + timedelta(days=10)
        status = review.execute(self.root, since=since, status=True, late_since=at)
        self.assertIn("有正文待复核 1", status)
        self.assertNotIn("条有正文没读", status)
        self.assertIn("2 条没初筛", status)
        self.assertIn("有正文待复核 0", review.execute(self.root, since=since, status=True))
        review.execute(self.root, since=since, late_since=at, offline=True, client="codex")
        self.assertEqual([row["id"] for task in self.calls for row in task["items"]], [old.id])
        self.assertIn("另有 1 条", event_merge.execute(self.root, since=since, late_since=at, offline=True))
        self.assertNotIn("另有", event_merge.execute(self.root, since=since, late_since=at, offline=True))

    def test_a_long_article_is_read_as_an_outline_and_whole_only_on_request(self):
        plain = self.seed("1")
        asks = self.seed("2")
        article = "\n".join(f"第{n}段。" + "细节" * 200 for n in range(60))
        self.execute(collect_only=True, bodies=[self.file((plain, article), (asks, article + "\n要全文"))])
        self.assertIn("全文复读：本次 1 条", self.execute())
        first, again = self.calls
        self.assertEqual([r.get("coverage") for r in first["items"]], ["节选", "节选"])
        self.assertTrue(all(len(r["body"]) < body.WHOLE and "〔此处省略约" in r["body"] for r in first["items"]))
        whole, = again["items"]  # Only the one whose reader asked, alone and uncut.
        self.assertEqual((whole["id"], whole["body"]), (asks.id, article + "\n要全文"))
        self.assertNotIn("coverage", whole)
        self.assertEqual(self.stages(), {"1": "已复核", "2": "已复核"})
        self.execute()
        self.assertEqual(len(self.calls), 2)
        with judge.screened(self.root) as db:
            rows = {(r["uid"], r["judge"], r["level"]) for r in db.execute("SELECT * FROM judgments WHERE judge!='tester'")}
        self.assertEqual(rows, {("1", "mock · 社区正文 v2 标准 v2", "节选"), ("2", "mock · 社区正文 v2 标准 v2", "节选"),
                                ("2", "mock · 社区正文 v2 标准 v2 全文复读", "全文")})
        text, cut = body.outline("一行没有换行的长文" * 3000)
        self.assertTrue(cut and len(text) < body.WHOLE)
        self.assertEqual(body.outline("短文"), ("短文", False))

    def collect(self, answer, **kw):
        """A run that only fetches. Returns how many requests went out and what it reported."""
        with patch.object(review.http.Client, "_fetch", side_effect=answer) as fetch:
            text = review.execute(self.root, since=DAY, collect_only=True, **kw)
        return fetch.call_count, text

    def test_a_failed_fetch_keeps_the_first_pass_its_reason_and_a_limit_on_retries(self):
        m = self.seed()
        refused = http.Restricted("HTTP 403 访问受限，已停止")
        count, text = self.collect([refused])
        self.assertEqual(count, 1)
        self.assertIn("补正文：自动读取 访问受限 1。", text)
        self.assertIn("正文未取得（沿用初筛结果）：访问受限 1。", text)
        self.assertEqual(self.collect(AssertionError)[0], 0)  # Not again within hours.
        self.assertEqual(self.collect([refused], retry=True)[0], 1)
        later = datetime.now(timezone.utc) + timedelta(hours=13)
        with patch.object(review, "datetime") as clock:
            clock.now.return_value = later
            self.assertEqual(self.collect([refused])[0], 1)
            clock.now.return_value = later + timedelta(hours=13)
            out = self.root / "todo.json"
            self.assertEqual(self.collect(AssertionError, tasks=out)[0], 0)  # Three tries, then it is left to a browser.
        self.assertEqual([(r["id"], r["reason"]) for r in json.loads(out.read_text())], [(m.id, "访问受限")])
        lib = web.Library(self.root)
        info = lib.entries[m.id].info
        self.assertEqual((info["label"], info["reading"], info["body_problem"], info["body_reviewed"]),
                         ("V", "正文未取得", "访问受限", False))
        self.assertEqual(lib.entries[m.id].detail["body_problem_detail"], "HTTP 403 访问受限，已停止")
        self.assertEqual([i["id"] for i in lib.feed(dict(QUERY, review="failed"))["items"]], [m.id])
        self.assertEqual(lib.feed(dict(QUERY, review="pending"))["matched"], 1)
        with state.read_database(self.root) as db:
            log = [tuple(r) for r in db.execute("SELECT method,outcome FROM community_body_attempts")]
        self.assertEqual(log, [("自动", "访问受限")] * 3)
        # A browser can still bring the text, and the post then gets its reading.
        self.execute(bodies=[self.file((m, "作者实测了模型的两项新能力"))])
        self.assertEqual(self.stages(), {"1": "已复核"})
        self.assertEqual(len(self.calls), 1)

    def test_a_site_that_refused_is_left_alone_for_the_rest_of_the_run_and_a_while_after(self):
        self.seed()
        self.seed("2")
        count, text = self.collect([http.Restricted("HTTP 429 访问受限，已停止")])
        self.assertEqual(count, 1)
        self.assertIn("同站已受限未请求 1", text)
        self.assertEqual(self.collect(AssertionError)[0], 0)
        self.assertEqual(self.stages(), {"1": "正文未取得", "2": "待补正文"})

    def test_browser_refusal_also_pauses_automatic_reads_on_the_same_host(self):
        post = self.seed()
        self.seed("2")
        observed = datetime.now(timezone.utc) - timedelta(minutes=74)
        report = self.file((post, ""), observed=observed.isoformat(), unavailable="访问受限")
        count, text = self.collect([http.CollectionError("HTTP 404")] * 2, bodies=[report])
        self.assertEqual(count, 0)
        self.assertIn("同站已受限未请求 2", text)
        with patch.object(review, "datetime") as clock:
            clock.now.return_value = observed + timedelta(hours=12, seconds=1)
            self.assertEqual(self.collect([http.CollectionError("HTTP 404")] * 2)[0], 2)

    def test_browser_uncertainty_only_delays_the_same_page_without_spending_a_try(self):
        post = self.seed()
        self.seed("2")
        observed = datetime.now(timezone.utc) - timedelta(minutes=1)
        report = self.file((post, ""), observed=observed.isoformat(), unavailable="无法核实")
        tasks = self.root / "missing.json"
        fail = http.CollectionError("temporary")
        count, _ = self.collect([fail], bodies=[report], tasks=tasks)
        self.assertEqual(count, 1)
        self.assertIn((post.id, "无法核实"), [(row["id"], row["reason"]) for row in json.loads(tasks.read_text())])
        with state.read_database(self.root) as db:
            last = body.attempts(db)["url", post.url]
        self.assertEqual(last[0], 0)
        self.assertFalse(body.due(last, observed + timedelta(hours=11)))
        self.assertTrue(body.due(last, observed + timedelta(hours=12)))

    def test_browser_deleted_or_empty_post_is_not_fetched_automatically(self):
        for uid, reason in (("1", "已删除"), ("2", "无文字")):
            post = self.seed(uid)
            report = self.file((post, ""), unavailable=reason)
            count, _ = self.collect([http.CollectionError("HTTP 404")], bodies=[report])
            self.assertEqual(count, 0)

    def test_a_post_without_text_is_not_asked_for_again(self):
        empty = self.seed("1", "?")
        gone = self.seed("2")
        deleted = self.seed("3", feed="reddit/test", url="https://www.reddit.com/r/test/comments/3/")

        def page(url, *_):
            if url == gone.url:
                raise http.CollectionError("HTTP 404")
            return ('<html><link rel="canonical" href="' + empty.url + '"><h1>' + empty.title + '</h1>'
                    '<div id="Main"><div class="cell"><div class="topic_content"><img src="a.png"></div></div></div>'
                    '</html>').encode()

        count, text = self.collect(page, bodies=[self.file((deleted, ""), unavailable="已删除")])
        self.assertEqual(count, 2)
        self.assertIn("报告没有正文 1 条", text)
        self.assertIn("正文未取得（沿用初筛结果）：已删除 2，无文字 1。", text)
        out = self.root / "todo.json"
        self.assertEqual(self.collect(AssertionError, retry=True, tasks=out)[0], 0)
        self.assertEqual(json.loads(out.read_text()), [])
        lib = web.Library(self.root)
        info = lib.entries[empty.id].info
        self.assertEqual((info["label"], info["body_problem"]), ("?", "无文字"))
        self.assertNotIn("unverified", info)  # It was never read, so it is not a post that reading could not settle.
        self.assertEqual(lib.entries[gone.id].info["label"], "V")
        self.assertEqual(self.execute().count("未调用模型"), 1)
        self.assertEqual(self.calls, [])

    def test_codex_enforces_the_existing_role_and_what_contract_without_changing_the_prompt(self):
        for kind in ("screen", "review"):
            task = dict(instructions=review.prompt(kind), items=[])
            with patch.object(brief_clients, "codex", return_value={"items": []}) as codex, \
                    patch.object(brief_clients, "claude", return_value={"items": []}) as claude:
                for client in ("codex", "claude"):
                    read, _ = READER(client, kind)
                    read(task)
            self.assertEqual(codex.call_args.args[0], claude.call_args.args[0])
            self.assertEqual(codex.call_args.args[0], task["instructions"] + "[]")
            original = claude.call_args.kwargs["output_schema"]["properties"]["items"]["items"]
            row = codex.call_args.kwargs["output_schema"]["properties"]["items"]["items"]
            cases = {label: v for v in row["anyOf"] for label in v["properties"]["label"]["enum"]}
            self.assertEqual(set(cases), set(judge.LABELS))
            for label, case in cases.items():
                self.assertEqual(case["required"], original["required"])
                self.assertFalse(case["additionalProperties"])
                props = case["properties"]
                self.assertRegex("产品 A / B 发布 2.0", props["title_zh"]["pattern"])
                self.assertNotRegex("英文\n两行", props["title_zh"]["pattern"])
                self.assertNotRegex("Version 2.0", props["title_zh"]["pattern"])
                if kind == "review":
                    self.assertEqual(props["quote"]["maxLength"], 300)
                    self.assertEqual(props["title_zh"]["maxLength"], 100)
                    self.assertEqual(props["reason"]["maxLength"], 300)
                    self.assertNotIn("maxLength", original["properties"]["quote"])
                self.assertEqual("" in props["role"]["enum"], label not in ("V", "L"))
                self.assertEqual(props["what"].get("minLength", 0), int(label in ("V", "L")))
            self.assertEqual(original["properties"]["what"], {"type": "string"})
            self.assertIn("", original["properties"]["role"]["enum"])

    def test_circled_alternatives_require_all_five_ordered_chinese_titles(self):
        text = "①作者用智能体开发应用 ②作者演示代码提交流程 ③开发者自动部署 ④个人应用的合并流程 ⑤作者分享开发方法"
        self.assertEqual(review._preferred_title(text), "作者用智能体开发应用")
        for invalid in (text.replace("②", "③"), text[:text.index("⑤")], text + " ⑥其他",
                        text.replace("作者分享开发方法", "V5"), text.replace("④", "④" + "长" * 101)):
            self.assertEqual(review._preferred_title(invalid), invalid)

    def test_only_a_complete_ranked_set_is_reduced_to_its_first_title(self):
        titles = ["产品 A / B 更新到 2.0", "产品推出新版", "产品的更新", "新功能上线", "新版亮相"]
        choices = [f"{n}. {text}" for n, text in enumerate(titles, 1)]
        for separator in (" / ", "\n", "\r\n"):
            self.assertEqual(review._preferred_title(separator.join(choices)), titles[0])
        for malformed in (choices[:4], [*choices, "6. 多余的一条"], choices[::-1], titles,
                          ["1. English", *choices[1:]], ["1. " + "长" * 101, *choices[1:]]):
            text = " / ".join(malformed)
            self.assertEqual(review._preferred_title(text), text)
        with patch.object(brief_clients, "codex", return_value=dict(items=[
                dict(id="one", title_zh=" / ".join(choices), quote="原文"), dict(id="two", title_zh=None)])):
            read, _ = READER("codex", "review")
            got, _, _ = read(dict(instructions="", items=[dict(id="one"), dict(id="two")]))
        self.assertEqual(got["items"][0], dict(id="one", title_zh=titles[0], quote="原文"))
        self.assertIsNone(got["items"][1]["title_zh"])

    def test_only_the_named_client_runs_and_nothing_else_is_tried(self):
        self.reader.side_effect = READER
        self.seed("1", None)
        for wrong in (dict(), dict(client="gemini")):
            with self.assertRaisesRegex(ValueError, "--client"):
                review.execute(self.root, since=DAY, offline=True, **wrong)
        for flags in (dict(status=True, client="codex"), dict(collect_only=True, client="codex"),
                      dict(status=True, stage="screen"), dict(client="codex", limit=0)):
            with self.assertRaises(ValueError):
                review.execute(self.root, since=DAY, offline=True, **flags)
        sent = []

        def answer(prompt, model, effort, **kw):
            sent.append((model, effort))
            self.assertIn("items：", prompt)
            return self.read(dict(items=json.loads(prompt[prompt.rindex("items：\n") + 7:])))[0]

        with patch.object(brief_clients, "codex", side_effect=ValueError("Codex 未完成")) as codex, \
                patch.object(brief_clients, "claude", side_effect=answer) as claude, \
                patch.object(brief_clients, "local_reader", return_value=None):
            with self.assertRaisesRegex(ValueError, "Codex 未完成"):
                review.execute(self.root, since=DAY, offline=True, client="codex")
            self.assertEqual((codex.call_args.args[1:], claude.call_count), (("gpt-6-luna", "high"), 0))
            with self.assertRaisesRegex(ValueError, "没有安装本机 community 客户端"):
                review.execute(self.root, since=DAY, offline=True, client="local")
            self.assertEqual((codex.call_count, claude.call_count), (1, 0))
            review.execute(self.root, since=DAY, offline=True, client="claude")
            self.assertEqual((sent, codex.call_count), ([("claude-sonnet-5-6", "high")], 1))
        tool = self.root / "community"
        with patch.object(brief_clients, "local_reader", return_value=tool), \
                patch.object(brief_clients, "local", return_value=(dict(items=[]), "gpt-6-luna low", {})) as local:
            self.seed("2", None)
            with self.assertRaisesRegex(ValueError, "约定的是 gpt-6-luna high"):
                review.execute(self.root, since=DAY, offline=True, client="local")
            task = local.call_args.args[1]
            self.assertEqual((task["kind"], sorted(task["schema"]["properties"])), ("screen", ["items"]))

    def test_both_readings_are_told_the_same_standard(self):
        screen, second = review.prompt("screen"), review.prompt("review")
        standard = review.STANDARD.read_text(encoding="utf-8").strip()
        for shared in (standard, "带没带新事实，决定填 V 还是 L", "| V 有价值 |", "对别人的产品做的实测和评测填讨论",
                       "作者介绍自己的项目填\"一手\"", "把你最推荐的一个放在第一位"):
            self.assertIn(shared, screen)
            self.assertIn(shared, second)
        for other in ("**公众号**", "**GitHub**", "**官网**", "RitOnchain"):
            self.assertNotIn(other, screen)
        self.assertIn("Qwen4-35B-A3B running on a 2020 OnePlus Nord", screen)
        self.assertNotIn("{{", screen + second)
        for claim in ("个人实测", "开发者自荐的项目", "产品功能和权益变化", "有具体新信息的转述", "不是降级的理由"):
            self.assertIn(claim, standard)
        with patch.object(review, "SCREEN", review.STANDARD), self.assertRaisesRegex(ValueError, "占位"):
            review.prompt("screen")

    def test_a_quote_is_found_whatever_happened_to_its_line_breaks(self):
        m = self.seed()
        self.execute(collect_only=True, bodies=[self.file((m, "第一行写了速度\n第二行写了价格，每月 20 美元"))])
        m, = [x for x in self.materials() if x.uid == "1"]
        row = dict(id=m.id, quote="速度 第二行写了价格", reason="理由", label="O", role="", title_zh="标题",
                   what="", need_more=False)
        title, checked = review._check(m, row)
        self.assertEqual((title, checked["facts"][0]["quote"]), ("标题", "速度 第二行写了价格"))
        for field, bad in (("quote", "别处的话"), ("id", "other"), ("role", "编辑"), ("title_zh", "English only"),
                           ("label", "?"), ("label", ["V"]), ("title_zh", None), ("what", 3)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                review._check(m, dict(row, **{field: bad}))
        self.assertEqual(review._check(m, dict(row, quote=m.title))[1]["facts"][0]["quote"], m.title)
        # Curly quotes, a dash, a zero-width space and case are a copy's doing, not a different sentence.
        self.assertEqual(review._span("“Fast” mode—2X", 'the "fast"\nmode-2\u200bx is out'), '"fast"\nmode-2\u200bx')
        self.assertEqual(review._span("不在里面", "正文"), "")
        with judge.screened(self.root) as db:
            known = judge._known(db)
        # Without a first pass in force, only the poster's own words can be read at once.
        self.assertEqual(review.standing(known, m, "4").stage, "待读全文")
        self.assertEqual(review.standing(known, dataclasses.replace(m, body_kind="原文"), "4").stage, "待初筛")
        for text in ("\n".join("字" for _ in range(20000)), "x" * 99999):
            self.assertLessEqual(len(body.outline(text)[0]), body.WHOLE)
        spaced = "开头" + "\n" * 13000 + "结尾"
        self.assertEqual(body.outline(spaced), (spaced, False))

    def test_direct_fetch_never_takes_replies_or_arbitrary_links(self):
        m = self.seed()
        self.seed("2", feed="reddit/test", url="https://www.reddit.com/r/test/comments/2/")
        page = ('<html><link rel="canonical" href="'+m.url+'"><h1>'+m.title+'</h1><div id="Main">'
                '<div class="cell"><div class="topic_content">有效正文</div></div>回复</div></html>').encode()
        with patch.object(review.http.Client, "get", return_value=page) as get:
            text = review.execute(self.root, since=DAY, client="codex")
            get.assert_called_once_with(m.url, follow=False)
        self.assertIn("待补正文（等程序或浏览器读取）：需浏览器 1", text)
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
        issue = self.seed("2", feed="hn", url="https://github.com/org/tool/issues/7")
        doc = (b'<div data-testid="issue-body"><div data-testid="markdown-body"><p>It broke</p></div></div>'
               b'<div data-testid="markdown-body"><p>Same here</p></div>')
        self.assertEqual(body.parse(issue, doc), ("原文", "It broke"))
        ph = self.seed("2025-02-03/app", feed="producthunt", url="https://www.producthunt.com/products/app")
        self.assertEqual(body.browser_kind(ph, ph.url), "产品介绍")
        self.assertEqual(body.browser_kind(ph, ph.url + "/launches/test-app-2"), "产品介绍")
        with self.assertRaises(ValueError):
            body.browser_kind(ph, ph.url + "/launches/another-app")

    def test_a_spot_check_keeps_its_list_of_posts_turned_down_on_their_title(self):
        skipped = [self.seed(str(n), "L") for n in range(6)]
        self.verdict(skipped[0], "O", "model", need_more=False)
        self.assertIn("待补正文 0", self.execute(status=True))
        self.assertIn("待补正文 2", review.execute(self.root, since=DAY, status=True, audit=2))
        self.assertEqual(review.sampled(self.root), set())  # Looking picks nothing.
        out = self.root / "todo.json"
        self.execute(audit=2, collect_only=True, tasks=out)
        chosen = [m for m in skipped if self.stages()[m.uid] == "待补正文"]
        self.assertEqual({r["id"] for r in json.loads(out.read_text())}, {m.id for m in chosen})
        self.assertEqual(len(chosen), 2)
        # More posts arrive. The list stays, and the text is taken in without naming the option again.
        for n in range(6, 30):
            self.seed(str(n), "L")
        self.assertEqual(sorted(uid for uid, stage in self.stages().items() if stage == "待补正文"),
                         sorted(m.uid for m in chosen))
        path = self.file((chosen[0], "作者实测了模型的两项新能力"), (chosen[1], "其实只是闲聊"))
        text = self.execute(bodies=[path])
        self.assertIn("抽检：按标题略过的帖子里取了 2 条读正文，已读 2 条，其中 1 条读后入选。", text)
        self.assertEqual(len(self.calls), 1)
        self.execute(audit=2)
        self.assertEqual(len(self.calls), 1)
        self.assertIn("待补正文 1", review.execute(self.root, since=DAY, status=True, audit=3))
        self.assertEqual(sorted(self.stages().values()), ["已复核"] * 2 + ["按标题略过"] * 28)
        lib = web.Library(self.root)
        self.assertEqual(lib.feed(dict(QUERY, review="added"))["matched"], 1)
        self.assertEqual(lib.entries[chosen[1].id].info["reading"], "已复核")

    def test_a_post_judged_from_its_title_keeps_that_when_its_text_arrives_later(self):
        read, skipped, chosen = self.seed("1"), self.seed("2", "L"), self.seed("3")
        self.execute(bodies=[self.file((read, "浏览器读到的主帖正文"))])
        self.assertEqual(self.stages(), {"1": "已复核", "2": "按标题略过", "3": "待补正文"})
        before = {m.uid: (m.initial or m).digest for m in self.materials()}
        fresh = self.seed("4", None)
        for uid in "1234":
            self.later(uid, "再次采集时带回来的主帖正文")
        # Nothing judged is thrown away. What still wanted a body has one now, with nothing fetched.
        self.assertEqual({m.uid: (m.initial or m).digest for m in self.materials() if m.uid != "4"}, before)
        self.assertEqual(self.stages(), {"1": "已复核", "2": "按标题略过", "3": "待复核", "4": "待读全文"})
        lib = web.Library(self.root)
        self.assertEqual([lib.entries[m.id].info["label"] for m in (read, skipped, chosen)], ["V", "L", "V"])
        self.assertEqual(lib.entries[read.id].detail["body"], "浏览器读到的主帖正文")
        with patch.object(review.http.Client, "get", side_effect=AssertionError):
            review.execute(self.root, since=DAY, client="codex")
        sent = self.calls[-1]["items"]  # One reading each, and none of the opening alone.
        self.assertEqual({r["id"]: (r["kind"], r["body"]) for r in sent},
                         dict.fromkeys((chosen.id, fresh.id), ("主帖", "再次采集时带回来的主帖正文")))
        self.assertEqual((len(self.calls), self.stages()["3"], self.stages()["4"]), (2, "已复核", "读全文定案"))

    def test_a_first_pass_quote_may_lose_its_line_breaks_and_a_bad_row_does_not_block_a_limited_run(self):
        old = self.seed("1", None, published="2025-02-03T01:00:00+00:00")
        new = self.seed("2", None, text="第一行写了速度\n第二行写了价格", published="2025-02-03T09:00:00+00:00")
        bad = self.seed("3", None, published="2025-02-03T09:00:00+00:00")

        def joined(task):
            out, model, counts = self.read(task)
            for row in out["items"]:
                if row["id"] == new.id:
                    row.update(quote="速度第二行写了价格", facts=[dict(fact="价格", quote="速度第二行写了价格")])
                if row["id"] == bad.id:
                    row["quote"] = "材料里没有的话"
            return out, model, counts

        self.reader.return_value = joined, 1
        with self.assertRaisesRegex(ValueError, "已写入 2 条"):
            self.execute(stage="screen")
        with judge.screened(self.root) as db:
            row = db.execute("SELECT facts FROM judgments WHERE uid='2'").fetchone()
            self.assertEqual(json.loads(row["facts"])[0]["quote"], "速度 第二行写了价格")
            noted = [tuple(r) for r in db.execute("SELECT uid,kind,judge,reason FROM community_failures")]
        self.assertEqual(noted, [("3", "初筛", "mock", "依据在素材里找不到：材料里没有的话")])
        self.assertIn("其中 1 条上次没通过校验，会排在后面重试。", self.execute(status=True))
        with patch.object(brief_clients, "review_window", return_value="2000-01-01"):
            self.assertIn("未调用模型", self.execute(stage="screen"))
        # The order is newest first, and a post that failed its checks waits behind the others.
        self.seed("4", None, published="2025-02-03T02:00:00+00:00")
        self.reader.return_value = self.read, 1
        self.execute(stage="screen", limit=1)
        self.assertEqual([r["id"] for r in self.calls[-1]["items"]], [self.materials()[-1].id])
        self.execute(stage="screen", limit=1)
        self.assertEqual([r["id"] for r in self.calls[-1]["items"]], [bad.id])
        self.assertEqual(old.id in {r["id"] for task in self.calls[:2] for r in task["items"]}, True)

    def test_a_plain_http_link_is_left_to_the_browser_and_one_page_is_asked_for_once(self):
        thread = "https://news.ycombinator.com/item?id="
        plain = self.seed("5", feed="hn", url="http://www.example.org/chip", via=thread + "5")
        a = self.seed("6", feed="hn", url="https://openai.com/index/x", via=thread + "6")
        b = self.seed("7", feed="reddit/test", url="https://openai.com/index/x",
                      via="https://www.reddit.com/r/test/comments/7/")
        out = self.root / "todo.json"
        count, text = self.collect(http.CollectionError("HTTP 500"), limit=2, tasks=out)
        self.assertEqual(count, 1)  # Two posts, one page, one request.
        self.assertIn("请求失败 2", text)
        self.assertEqual({r["id"]: r["reason"] for r in json.loads(out.read_text())},
                         {plain.id: "需浏览器", a.id: "请求失败", b.id: "请求失败"})
        self.assertEqual(self.collect(AssertionError)[0], 0)  # The wait is the page's, not each post's.
        with patch.object(review, "datetime") as clock:
            clock.now.return_value = datetime.now(timezone.utc) + timedelta(hours=13)
            self.assertEqual(self.collect(http.CollectionError("HTTP 500"), limit=1)[0], 1)
        with state.read_database(self.root) as db:
            self.assertEqual(body.attempts(db)["url", a.url][0], 2)
            self.assertEqual([r[0] for r in db.execute("SELECT method FROM community_body_attempts")],
                             ["自动", "同页", "自动"])
        added = self.execute(collect_only=True, bodies=[self.file((plain, "浏览器读到的原文，写了芯片的细节"))])
        self.assertIn("浏览器正文新增 1 条", added)
        self.assertEqual(self.stages()["5"], "待复核")
        target = self.root / "exists.json"
        target.write_text("[]")
        with self.assertRaisesRegex(ValueError, "已存在"):
            self.execute(tasks=target)
        self.assertEqual(self.calls, [])

    def test_a_long_post_waits_in_view_for_its_whole_text_and_an_edit_while_reading_is_not_saved(self):
        m = self.seed("1", None, text="开头就要全文\n" + "\n".join(f"第{n}段。" + "细节" * 200 for n in range(60)))

        def edited(task):
            with state.database(self.root) as db, db:
                db.execute("UPDATE channel_bodies SET body=body||'作者补了一句'")
            return self.read(task)

        self.reader.return_value = edited, 1
        self.assertIn("已写入 0 条", self.execute())
        self.assertEqual(self.stages(), {"1": "待读全文"})

        def outline_only(task):
            out, model, counts = self.read(task)
            if "coverage" not in task["items"][0]:
                out["items"][0]["quote"] = "全文里没有的话"
            return out, model, counts

        self.reader.return_value = outline_only, 1
        with self.assertRaisesRegex(ValueError, "补跑后仍有 1 条未通过校验"):
            self.execute()
        self.assertEqual(self.stages(), {"1": "待复核"})
        lib = web.Library(self.root)
        info = lib.entries[m.id].info
        self.assertEqual((info["reading"], info["body_reviewed"], info["has_body"]), ("待复核", False, True))
        self.assertNotIn("initial_label", info)
        self.assertEqual([lib.feed(dict(QUERY, review=kind))["matched"] for kind in ("all", "pending", "done")], [1, 1, 0])
        self.reader.return_value = self.read, 1
        self.execute()
        self.assertEqual(self.stages(), {"1": "读全文定案"})
        with judge.screened(self.root) as db:
            self.assertEqual([r["level"] for r in db.execute("SELECT level FROM judgments ORDER BY id")], ["节选", "全文"])

    def test_the_newest_posts_are_read_first(self):
        with state.database(self.root) as db, db:
            for uid, day in (("1", "03"), ("2", "06"), ("3", "04")):
                item = dict(uid=uid, title="标题" + uid, url="https://www.v2ex.com/t/" + uid,
                            published=f"2025-02-{day}T08:00:00+00:00", via="", metrics={})
                db.execute("INSERT INTO channel_entries VALUES ('v2ex',?,?,1,1)", (uid, json.dumps(item)))
        for expected in "231":
            self.execute(stage="screen", limit=1)
            self.assertEqual([r["id"] for r in self.calls[-1]["items"]], [judge.item_id("v2ex", expected)])

    def test_older_posts_wait_until_the_range_is_widened(self):
        self.seed("1", None)
        text = review.execute(self.root, status=True)
        self.assertIn("更早还有 1 条没初筛", text)
        self.assertIn("合计 | 0 |", text)
        review.execute(self.root, offline=True, client="codex")
        self.assertEqual(self.calls, [])
