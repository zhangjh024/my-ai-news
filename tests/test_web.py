"""Exercise the reader entirely offline, including both versions of a judgment."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import gather, judge, news_text, reader_zh, web
from my_ai_news.state import database, read_database

SEEN = "2026-03-09T12:00:00+00:00"
URL = "https://example.org/post"
LONG = "测试号 2026-03-09 09:00 北京\n" + "正文" * 1200 + "\n最后一行"


class WebTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        doc = self.root / "method.md"
        doc.write_text("> 标准版本：2\n", encoding="utf-8")
        self.enterContext(patch.object(judge, "DOC", doc))

    def seed(self):
        with database(self.root) as db, db:
            db.executescript(gather._SCHEMA + news_text.SCHEMA)
            db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                       "VALUES ('test',?,'ok',3,'','')", (SEEN,))
            for feed, title, metrics in (
                ("wechat/测试号", "测试文章", {}),
                ("reddit/example", "A discussion", {"comments": 18}),
                ("models", "模型量化版", {"rank": 1, "group": "original"}),
            ):
                item = dict(uid="same", title=title, published="2026-03-09T04:00:00+08:00",
                            url=URL, metrics=metrics)
                db.execute("INSERT INTO channel_entries VALUES (?, 'same', ?, 1, 1)", (feed, json.dumps(item)))
            db.execute("INSERT INTO channel_bodies VALUES ('wechat/测试号', 'same', ?, 1)", (LONG,))
            db.execute("INSERT INTO news_articles(key,site,url,first_seen,read_at,via,level,title,body) "
                       "VALUES('a','bbc',?,?,?,'feed','只有开头','A news story','BBC article lead')",
                       (URL, SEEN, SEEN))

    def judge_post(self, version, label, source="model"):
        with read_database(self.root) as db:
            post, = judge.materials(db, [], "2026-03-01", "2026-03-10", ["wechat"])
        result = dict(label=label, role="一手", subjects=[], what="筛选概括", facts=[], points_to=[],
                      need_more=False, reason="判断依据")
        with judge.screened(self.root) as db, db:
            judge._store(db, judge._snapshot(post), version, source, "tester", SEEN, None, result)

    def test_missing_files_are_never_created(self):
        self.assertFalse(web.Library(self.root).feed({})["has_db"])
        self.assertFalse((self.root / "news.sqlite3").exists())
        self.seed()
        self.assertEqual(web.Library(self.root).feed({"tab": "screened"})["matched"], 0)
        self.assertFalse((self.root / "screened.sqlite3").exists())

    def test_all_sources_and_separate_news_table(self):
        self.seed()
        lib = web.Library(self.root)
        result = lib.feed({})
        self.assertEqual(result["total"], 4)
        self.assertEqual({n["key"] for n in result["tree"] if not n["parent"]},
                         {"@official", "@wechat", "@news", "@x", "@code", "@community", "@papers"})
        self.assertEqual(result["counts"]["@reddit"], 1)
        self.assertEqual(result["counts"]["@community"], 1)
        self.assertEqual(result["counts"]["@code"], 1)
        self.assertEqual(lib.feed({"source": "@x"})["matched"], 0)
        self.assertEqual(lib.feed({"source": "models", "state": "衍生模型", "level": "结构化"})["matched"], 1)
        news, = lib.feed({"source": "@news", "level": "开头", "q": "bbc LEAD"})["items"]
        self.assertEqual(news["feed"], "news/bbc")
        self.assertEqual(lib.entries[news["id"]].detail["body"], "BBC article lead")
        collected_day = web._collection_day(SEEN)
        self.assertEqual(lib.feed({"start": collected_day, "end": collected_day})["matched"], 4)
        oldest = lib.feed({"order": "oldest"})["items"][0]
        self.assertEqual(oldest["day"], "2026-03-08")
        self.assertEqual(oldest["published_utc"], "2026-03-08T20:00:00+00:00")
        self.assertFalse(news["published_utc"])

    def test_archived_boards_stay_out_of_the_tree_search_and_item_index(self):
        self.seed()
        original = web.Library(self.root).feed({})
        boards = {"arena", "skills", "terminal-bench"}
        with database(self.root) as db:
            for feed in sorted(boards):
                row = gather.Signal("old", "榜单记录", URL, metrics={"rank": 1, "origin": "org/tools"})
                gather._record(db, feed, "2026-03-10T00:00:00Z", gather.Batch([row]))
        before = (self.root / "news.sqlite3").read_bytes()
        lib = web.Library(self.root)
        self.assertEqual(lib.feed({}), original)
        self.assertTrue((boards | {"@boards"}).isdisjoint(lib.tree))
        self.assertEqual(lib.feed({"q": "榜单记录"})["matched"], 0)
        self.assertEqual(len(lib.entries), original["total"])
        self.assertEqual((self.root / "news.sqlite3").read_bytes(), before)

    def test_recent_first_keeps_subsecond_order_across_sources(self):
        self.seed()
        with database(self.root) as db, db:
            db.execute("UPDATE channel_runs SET observed='2026-03-09T12:00:00.069Z'")
            db.execute("UPDATE news_articles SET first_seen='2026-03-09T20:00:00.226+08:00'")
        lib = web.Library(self.root)
        page = lib.feed({"tab": "raw", "order": "collected"})
        self.assertEqual(page["items"][0]["feed"], "news/bbc")
        self.assertEqual(page["latest"], "2026-03-09T12:00:00.226000+00:00")
        self.assertLess(web._stamp(SEEN), web._stamp("2026-03-09T12:00:00.000001Z"))

    def test_first_collection_filters_raw_and_screened_across_local_midnight(self):
        self.seed()
        self.judge_post("2", "V")
        with database(self.root) as db, db:
            # In New York these are 23:59 on March 8 and midnight on March 9.
            db.execute("UPDATE channel_runs SET observed='2026-03-09T03:59:59+00:00'")
            db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                       "VALUES ('test','2026-03-10T12:00:00+00:00','ok',3,'','')")
            db.execute("UPDATE channel_entries SET last_run=2")
            db.execute("UPDATE news_articles SET first_seen='2026-03-09T04:00:00+00:00', "
                       "published='2025-01-01', read_at='2026-03-10T00:00:00+00:00'")
        try:
            with patch.dict(os.environ, TZ="America/New_York"):
                time.tzset()
                lib = web.Library(self.root)
                self.assertEqual(web._collection_day("2026-03-08T04:59:59Z"), "2026-03-07")
        finally:
            time.tzset()
        earlier = {"start": "2026-03-08", "end": "2026-03-08"}
        self.assertEqual(lib.feed(earlier)["matched"], 3)
        self.assertEqual(lib.feed({**earlier, "tab": "screened"})["matched"], 1)
        later = {"start": "2026-03-09", "end": "2026-03-09"}
        article, = lib.feed(later)["items"]
        self.assertEqual(article["published"], "2025-01-01")
        self.assertEqual(article["collected_day"], "2026-03-09")
        self.assertEqual(lib.feed({})["items"][0]["id"], article["id"])
        self.assertEqual(lib.feed({**later, "tab": "screened"})["matched"], 0)
        self.assertEqual(lib.feed({"start": "2026-03-10"})["matched"], 0)

    def test_date_only_does_not_invent_a_time_on_hover(self):
        self.seed()
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET published='2026-03-07'")
        article, = web.Library(self.root).feed({"source": "@news"})["items"]
        self.assertEqual(article["day"], "2026-03-07")
        self.assertFalse(article["published_utc"])

    def test_translations_are_searchable_but_do_not_change_the_original(self):
        self.seed()
        reader_zh.save_cache(self.root, {
            reader_zh.fingerprint("A news story"): "新闻标题",
            reader_zh.fingerprint("BBC article lead"): "文章开头",
        })
        lib = web.Library(self.root)
        article, = lib.feed({"q": "新闻标题 文章开头"})["items"]
        self.assertEqual((article["title"], article["zh_title"]), ("A news story", "新闻标题"))
        self.assertEqual((article["preview"], article["zh_preview"]), ("BBC article lead", "文章开头"))
        self.assertEqual(lib.entries[article["id"]].detail["body"], "BBC article lead")
        self.assertEqual(lib.feed({"q": "A news story"})["matched"], 1)
        self.assertEqual(lib.feed({"tab": "screened"})["matched"], 0)
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET title='Changed story'")
        changed, = web.Library(self.root).feed({"q": "Changed"})["items"]
        self.assertNotIn("zh_title", changed)
        self.assertEqual(changed["zh_preview"], "文章开头")

    def test_processing_skips_the_search_index_without_changing_materials(self):
        self.seed()
        self.judge_post(judge.standard(), "V")
        full = web.Library(self.root)
        with patch.object(web.Library, "_tell", side_effect=AssertionError):
            items = web.Library(self.root, entries_only=True)
        self.assertEqual(list(items.entries), list(full.entries))
        self.assertFalse(any(e.text for e in items.entries.values()))
        for key, entry in items.entries.items():
            self.assertEqual(entry.info, full.entries[key].info)
            self.assertEqual(reader_zh.brief_digest(entry.detail), reader_zh.brief_digest(full.entries[key].detail))
        self.assertEqual(reader_zh.pending(items.entries.values(), {}), reader_zh.pending(full.entries.values(), {}))

    def test_refresh_shares_unchanged_text_but_a_body_change_updates_only_the_new_index(self):
        self.seed()
        with web.Reader(self.root, 0) as reader:
            first = reader.library()
            key = first.feed({"q": "最后一行"})["items"][0]["id"]
            same = reader.library(refresh=True)
            self.assertIs(same.entries[key].detail["body"], first.entries[key].detail["body"])
            self.assertIs(same.entries[key].text, first.entries[key].text)
            self.assertIsNot(same.entries[key].detail, first.entries[key].detail)
            self.assertEqual(same.revision, first.revision)
            with database(self.root) as db, db:
                db.execute("UPDATE channel_bodies SET body=?", (LONG.replace("最后一行", "变更末行"),))
            fresh = reader.library(refresh=True)
            self.assertNotEqual(fresh.revision, first.revision)
            self.assertEqual(fresh.feed({"q": "最后一行"})["matched"], 0)
            self.assertEqual(fresh.feed({"q": "变更末行"})["items"][0]["id"], key)
            self.assertEqual(first.feed({"q": "最后一行"})["items"][0]["id"], key)

    def test_same_page_reading_uses_the_external_body_in_this_event_only(self):
        lib = web.Library(self.root)
        source = dict(id="site", channel="official", url=URL, discussion="", event={"id": "event:1"})
        post = dict(id="hn", channel="hn", origin="Hacker News", title="帖名", body="外链正文",
                    body_kind="原文", body_source=URL, body_at=SEEN, url=URL + "/?utm_medium=forum")
        start = dict(post, id="other", channel="reddit", body_kind="开头", body_at="2026-03-10")
        for d in (source, post, start):
            lib.entries[d["id"]] = web.Entry({}, d, [], "", "", "")
        cards = [SimpleNamespace(id=k) for k in lib.entries]
        lib.told["event:1"] = web.Told({}, SimpleNamespace(cards=cards), set(), "", "", "")
        self.assertEqual(lib.item("site")["other_reading"], dict(id="hn", origin="Hacker News", kind="原文"))
        self.assertNotIn("other_reading", source)
        self.assertNotIn("_links", vars(lib))
        source["official_body"] = "官网已另存原文"
        self.assertIs(lib.item("site"), source)
        del source["official_body"]
        cards.pop(1)  # Same address, manually separated.
        self.assertEqual(lib.item("site")["other_reading"]["kind"], "开头")
        for change in (dict(url=URL + "#2"), dict(body_source=URL + "?day=2"), dict(body_kind="主帖"),
                       dict(body=""), dict(body=start["title"]), dict(channel="producthunt")):
            with self.subTest(change=change):
                lib.entries["other"].detail = dict(start, **change)
                self.assertIs(lib.item("site"), source)
        self.assertIsNone(lib.item("missing"))

    def test_saved_copies_point_to_the_latest_different_text_in_the_same_story(self):
        lib = web.Library(self.root)
        url = "https://github.com/team/project"
        repo = dict(id="repo", channel="github", url=url, event={"id": "event:1"},
                    title="仓库", readme_at=SEEN, body="早期 版本")
        hn = dict(id="hn", channel="hn", url=url, event=repo["event"], title="介绍", body_kind="README",
                  body_source=url, body_at="2026-03-10T11:00:00+08:00", body="后续版本")
        newer = dict(hn, id="more", channel="reddit", body_at="2026-03-10T04:00:00Z", body="后续版本\n")
        for d in (repo, hn, newer):
            lib.entries[d["id"]] = web.Entry({}, d, [], "", "", "", identity=("1", ("repo", 42)))
        cards = [SimpleNamespace(id=k) for k in lib.entries]
        lib.told["event:1"] = web.Told({}, SimpleNamespace(cards=cards), set(), "", "", "")
        self.assertEqual(lib.item("repo")["other_reading"], dict(id="more", at=newer["body_at"]))
        self.assertEqual(lib.item("more")["other_reading"], dict(id="repo", at=SEEN))
        self.assertNotIn("other_reading", repo)
        cards.pop()  # The newer post was manually separated.
        self.assertEqual(lib.item("repo")["other_reading"], dict(id="hn", at=hn["body_at"]))
        for change in (dict(body="  早期\n版本 "), dict(body="介绍"), dict(body=""), dict(body_kind="开头"),
                       dict(body_kind="主帖"), dict(body_kind="原文"), dict(body_source=url + "/issues"),
                       dict(url=url + "#part", body_source=url + "#part"), dict(body_at="2026-03-10"),
                       dict(body_at="2026-03-09T20:00:00+08:00")):
            with self.subTest(change=change):
                lib.entries["hn"].detail = dict(hn, **change)
                self.assertIs(lib.item("repo"), repo)
        lib.entries["hn"].detail = hn
        lib.entries["hn"].identity = ("1", ("repo", 43))
        self.assertIs(lib.item("repo"), repo)

    def test_undecided_post_can_open_a_news_review_but_does_not_inherit_it(self):
        lib = web.Library(self.root)
        post = dict(id="hn", channel="hn", reading="待补正文", url=URL, discussion=URL + "/talk", label="?")
        news = dict(id="n", channel="news", origin="新闻 · BBC", url=URL, news_review=dict(access="读到文末"))
        for d in (post, news):
            lib.entries[d["id"]] = web.Entry({}, d, [], "", "", "")
        detail = lib.item("hn").copy()
        self.assertEqual(detail.pop("other_reading"), dict(id="n", origin="新闻 · BBC", kind="新闻复核"))
        self.assertEqual(detail, post)
        for change in (dict(label="V"), dict(reading="已复核"), dict(discussion=URL)):
            lib.entries["hn"].detail = dict(post, **change)
            self.assertNotIn("other_reading", lib.item("hn"))
        lib.entries["hn"].detail = post
        news["news_review"]["access"] = "仅开头"
        self.assertIs(lib.item("hn"), post)
        news["news_review"]["access"] = "读到文末"
        post["url"] = news["url"] = "https://example.org"
        self.assertIs(lib.item("hn"), post)

    def test_link_search_preserves_filters_anchors_and_path_case(self):
        self.seed()
        self.judge_post(judge.standard(), "V")
        lib = web.Library(self.root)
        self.assertEqual(lib.feed({"q": "example.org"})["matched"], 0)
        self.assertNotIn("_links", vars(lib))
        link = {"q": "  https://EXAMPLE.org/post/?utm_source=test  "}
        self.assertEqual(lib.feed(link)["matched"], 4)
        self.assertEqual(lib.feed(dict(link, tab="screened"))["matched"], 1)
        self.assertEqual(lib.feed(dict(link, tab="events"))["matched"], 1)
        self.assertEqual(lib.feed(dict(link, source="@news"))["matched"], 1)
        self.assertEqual(lib.feed(dict(link, start="2026-03-10"))["matched"], 0)
        for other in (URL + "#2026-03", URL + "?page=2", URL + " 测试", URL.upper(), "https://[bad"):
            with self.subTest(q=other):
                self.assertEqual(lib.feed({"q": other})["matched"], 0)

    def test_thread_member_and_discussion_are_links_but_quotes_and_parents_are_not(self):
        self.seed()
        lib = web.Library(self.root)
        entry = next(iter(lib.entries.values()))
        entry.detail["discussion"] = "https://example.org/talk/99"
        post = "https://x.com/example/status/"
        entry.detail["post"] = {"posts": [{"url": post + "22", "quoted": [{"url": post + "21"}]}],
                                "parent": {"url": post + "20"}}
        for q in (post + "22", "https://twitter.com/old/status/22?s=3", "https://x.com/i/web/status/22",
                  entry.detail["discussion"]):
            self.assertEqual([i["id"] for i in lib.feed({"q": q})["items"]], [entry.info["id"]])
        for q in (post + "2", post + "20", post + "21", "https://notx.com/example/status/22"):
            self.assertEqual(lib.feed({"q": q})["matched"], 0)

    def test_corrupted_cache_still_allows_reading(self):
        self.seed()
        path = self.root / reader_zh.CACHE
        for broken in ("[", '["a"]', '{"bad": false}'):
            path.write_text(broken, encoding="utf-8")
            feed = web.Library(self.root).feed({})
            self.assertTrue(feed["cache_error"])
            self.assertEqual(feed["matched"], 4)
            self.assertEqual(path.read_text(encoding="utf-8"), broken)

    def test_reading_briefs_are_searchable_and_independent_of_translation_and_judgment(self):
        self.seed()
        self.judge_post("2", "V")
        reader_zh.save_cache(self.root, {reader_zh.fingerprint("A news story"): "本机标题"})
        before = {p: p.read_bytes() for p in self.root.glob("*.sqlite3")}
        lib = web.Library(self.root)
        items = lib.feed({})["items"]
        rows = {item["id"]: dict(digest=reader_zh.brief_digest(lib.entries[item["id"]].detail),
                                title_zh="新中文标题", summary_zh="一句话概括。", model="测试模型")
                for item in items if item["channel"] in ("news", "wechat")}
        (self.root / reader_zh.BRIEFS).write_text(json.dumps(rows))
        lib = web.Library(self.root)
        news, = lib.feed({"briefs": "1", "q": "新中文标题 一句话概括 BBC"})["items"]
        self.assertEqual((news["title"], news["zh_title"]), ("A news story", "本机标题"))
        self.assertEqual(news["brief"]["title_zh"], "新中文标题")
        self.assertEqual(lib.entries[news["id"]].detail["brief"], news["brief"])
        self.assertEqual(lib.feed({"briefs": "1"})["total"], 2)
        self.assertEqual(lib.feed({})["total"], 4)
        reviewed, = lib.feed({"tab": "screened"})["items"]
        self.assertEqual(reviewed["preview"], "筛选概括")
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.glob("*.sqlite3")})

    def test_reading_brief_cache_is_optional_and_reloads_without_stale_summaries(self):
        self.seed()
        with patch.object(web.ThreadingHTTPServer, "__init__", return_value=None):
            reader = web.Reader(self.root, 0)
        lib = reader.library()
        self.assertEqual(lib.feed({"briefs": "1"})["matched"], 0)
        item, = lib.feed({"source": "@news"})["items"]
        detail = lib.entries[item["id"]].detail
        digest = reader_zh.brief_digest(detail)
        for field in ("id", "title", "published", "url", "body", "preview"):
            self.assertNotEqual(digest, reader_zh.brief_digest({**detail, field: "changed"}))
        path = self.root / reader_zh.BRIEFS
        path.write_text(json.dumps({item["id"]: dict(digest=digest, title_zh="中文标题",
                                                    summary_zh="新增功能。", model="测试模型")}))
        self.assertEqual(reader.library().feed({"briefs": "1"})["matched"], 1)
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET body='Changed lead'")
        fresh = reader.library(refresh=True)
        self.assertEqual(fresh.feed({"q": "新增功能"})["matched"], 0)
        self.assertNotIn("brief", fresh.entries[item["id"]].detail)
        for broken in ("[", '[]', '{"item": {"title_zh": "title"}}'):
            path.write_text(broken)
            data = reader.library(refresh=True).feed({})
            self.assertTrue(data["brief_error"])
            self.assertEqual(data["matched"], 4)
            self.assertFalse(data["cache_error"])

    def test_reader_automatically_prepares_only_new_translations_when_enabled(self):
        self.seed()
        before = {p: p.read_bytes() for p in self.root.glob("*.sqlite3")}
        with patch.object(web.ThreadingHTTPServer, "__init__", return_value=None), \
                patch.object(reader_zh, "MODEL", self.root), patch.object(reader_zh, "Engine") as model:
            model.return_value.translate.side_effect = lambda texts: ["本机翻译"] * len(texts)
            readonly = web.Reader(self.root, 0, translate=False)
            self.assertEqual(readonly.library().feed({})["matched"], 4)
            self.assertIsNone(readonly.worker)
            self.assertFalse((self.root / reader_zh.CACHE).exists())
            reader = web.Reader(self.root, 0, translate=True)
            first = reader.library()
            self.assertEqual(first.feed({"q": "本机翻译"})["matched"], 0)
            reader.worker.join(timeout=3)
            self.assertFalse(reader.worker.is_alive())
            self.assertEqual(reader.library().feed({"q": "本机翻译"})["matched"], 2)
            reader.library(refresh=True)
            model.assert_called_once()
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.glob("*.sqlite3")})

    def test_news_prefers_a_separate_lead_and_limits_unusually_long_descriptions(self):
        self.seed()
        full = "Full body. " * 500
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET level='全文',body=?,dek='This is the lead.'", (full,))
        news, = web.Library(self.root).feed({"source": "@news"})["items"]
        self.assertEqual(news["preview"], "This is the lead.")
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET dek=?", (full,))
        lib = web.Library(self.root)
        news, = lib.feed({"source": "@news"})["items"]
        self.assertLessEqual(len(news["preview"]), 421)
        self.assertTrue(news["preview"].endswith("."))
        self.assertEqual(lib.entries[news["id"]].detail["body"], full)

    def test_jike_card_uses_post_text_instead_of_the_short_heading(self):
        self.seed()
        feed = "jike/测试圈"
        body = "讨论" * 50 + "\n" + "后续描述" * 80 + "最后一句"
        heading = body[:100] + "…"
        item = dict(uid="post", title=heading, url=URL, published=SEEN, metrics={"excerpt": True})
        with database(self.root) as db, db:
            db.execute("INSERT INTO channel_entries VALUES (?, 'post', ?, 1, 1)", (feed, json.dumps(item)))
        partial, = web.Library(self.root).feed({"source": feed})["items"]
        self.assertEqual((partial["title"], partial["level"]), (heading, "开头"))
        with database(self.root) as db, db:
            db.execute("INSERT INTO channel_bodies VALUES (?, 'post', ?, 1)", (feed, body))
        lib = web.Library(self.root)
        full, = lib.feed({"source": feed, "q": "最后一句"})["items"]
        self.assertEqual((full["title"], full["level"]), (body, "全文"))
        self.assertEqual(full["id"], partial["id"])
        self.assertEqual(lib.entries[full["id"]].detail["body"], body)

    def test_long_bodies_current_labels_and_original_text(self):
        self.seed()
        self.judge_post("1", "O")
        self.judge_post("2", "V")
        before = {p: p.read_bytes() for p in self.root.glob("*.sqlite3")}
        lib = web.Library(self.root)
        raw = lib.feed({"source": "@wechat", "q": "最后一行"})
        self.assertEqual((raw["total"], raw["judged"]), (1, 1))
        item, = raw["items"]
        self.assertTrue(item["preview"].startswith("正文"))
        self.assertNotIn("body", item)
        self.assertEqual(lib.entries[item["id"]].detail["body"], LONG)
        screened = lib.feed({"tab": "screened", "label": "V", "q": "判断依据"})
        self.assertEqual(screened["labels"], {"V": 1})
        self.assertEqual(screened["items"][0]["id"], item["id"])
        self.assertEqual(screened["items"][0]["preview"], "筛选概括")
        self.assertEqual(screened["items"][0]["raw_preview"], item["preview"])
        self.assertEqual(lib.feed({"tab": "screened", "label": "O"})["matched"], 0)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.glob("*.sqlite3")})

    def test_stale_model_and_human_override(self):
        self.seed()
        self.judge_post("2", "V")
        with database(self.root) as db, db:
            db.execute("UPDATE channel_bodies SET body='新素材'")
        lib = web.Library(self.root)
        self.assertEqual(lib.feed({"tab": "screened"})["matched"], 0)
        self.assertEqual(lib.feed({"state": "待重判"})["matched"], 1)
        self.judge_post("1", "O", "human")
        self.judge_post("2", "V")
        result = web.Library(self.root).feed({"tab": "screened"})
        self.assertEqual(result["labels"], {"O": 1})
        self.assertEqual(result["items"], [])
        result = web.Library(self.root).feed({"tab": "screened", "label": "all"})
        self.assertEqual(result["items"][0]["feed"], "wechat/测试号")

    def test_screened_count_uses_the_active_label_and_filters_before_paging(self):
        self.seed()
        self.judge_post("2", "V")
        lib = web.Library(self.root)
        for entry in lib.entries.values():
            if entry.info["channel"] in ("news", "reddit"):
                entry.info.update(label="?" if entry.info["channel"] == "news" else "V", more=True)
                entry.detail["review"] = {"what": "概括", "reason": "说明"}
        raw = lib.feed({})
        self.assertEqual((raw["total"], raw["judged"], raw["screened_count"]), (4, 3, 2))
        with patch.object(web, "PAGE", 1):
            default = lib.feed({"tab": "screened"})
            self.assertEqual((default["label"], default["screened_count"], default["matched"]), ("V", 2, 2))
            self.assertEqual(len(default["items"]), 1)
            self.assertEqual(default["counts"][""], 2)
        for label, count in (("all", 2), ("?", 1), ("V", 1), ("O", 0), ("bad", 1)):
            result = lib.feed({"tab": "screened", "label": label, "more": "1"})
            self.assertEqual((result["screened_count"], result["matched"]), (count, count))
            self.assertEqual(result["labels"], {"V": 1, "?": 1})
        self.assertEqual(lib.feed({"tab": "screened", "source": "@news"})["screened_count"], 0)
        unresolved = lib.feed({"tab": "screened", "source": "@news", "label": "待核对"})
        self.assertIn("待核对", unresolved["tiers"])
        self.assertEqual((unresolved["label"], unresolved["matched"]), ("待核对", 1))

    def test_old_raw_links_ignore_result_filters_but_keep_the_requested_scope(self):
        self.seed()
        self.judge_post("2", "V")
        lib = web.Library(self.root)
        day = web._collection_day(SEEN)
        scope = dict(source="@wechat", start=day, end=day, q="最后一行", level="全文")
        raw = lib.feed(dict(scope, tab="raw", label="O", readme="added"))
        self.assertEqual(raw, lib.feed(dict(scope, tab="raw")))
        self.assertEqual((raw["total"], raw["matched"], raw["screened_count"]), (1, 1, 1))
        for key, value in (("source", "@news"), ("start", "2026-03-11"),
                           ("level", "导语"), ("q", "未命中的关键词"), ("state", "待判断")):
            filtered = lib.feed(dict(scope, tab="raw", label="O", readme="all", **{key: value}))
            self.assertEqual((filtered["total"], filtered["matched"]), (0, 0))

    def test_judgment_uses_the_exported_excerpt_but_reader_keeps_whitespace(self):
        self.seed()
        body = "文" * (judge.LIMIT - 1) + "\n最后一行"
        with database(self.root) as db, db:
            db.execute("UPDATE channel_bodies SET body=?", (body,))
        self.judge_post("1", "O")
        self.assertEqual(web.Library(self.root).feed({"state": "待重判"})["matched"], 1)
        self.judge_post("2", "V")
        lib = web.Library(self.root)
        result, = lib.feed({"tab": "screened"})["items"]
        self.assertEqual(result["label"], "V")
        self.assertEqual(lib.entries[result["id"]].detail["body"], body)
        # A WeChat article is judged on its whole text, so a change past the excerpt other channels get counts.
        with database(self.root) as db, db:
            db.execute("UPDATE channel_bodies SET body=?", (body + "，后来改了一个字",))
        self.assertEqual(web.Library(self.root).feed({"state": "待重判"})["matched"], 1)

    def test_paging_does_not_lose_items(self):
        self.seed()
        with patch.object(web, "PAGE", 2):
            lib = web.Library(self.root)
            page = lib.feed({})
            more = lib.feed({"offset": "2"})
            self.assertEqual(len(page["items"]), 2)
            self.assertEqual(len(more["items"]), 2)
            self.assertEqual({r["id"] for r in page["items"] + more["items"]}, set(lib.entries))
