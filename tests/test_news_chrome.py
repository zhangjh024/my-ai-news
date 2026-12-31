"""Offline coverage of the shared browser handoff. No user profile, articles or subscriptions."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import article, brief_clients, judge, news_chrome as chrome, news_text, state, web
from my_ai_news.__main__ import main
from my_ai_news.http import Restricted
from scripts import nyt_feeds

NOW = datetime.now(timezone.utc).replace(microsecond=0)
DAY = (NOW - timedelta(days=1)).date().isoformat()
TIME = (NOW - timedelta(hours=1)).isoformat()
URL = f"https://www.reuters.com/technology/a-test-story-{DAY}/"
KEY = article.article_key(URL)
ORIGIN = "https://www.reuters.com/technology/"
TITLE = "Lab launches AI assistant"
LEAD = "The new assistant helps developers find test failures."


def page(url=URL, *, source=ORIGIN, site="reuters", seen=TIME, **updates):
    row = dict(url=url, title=TITLE, lead=LEAD, title_zh="实验室发布 AI 助手", published=DAY, basis="listing")
    row.update(updates)
    return dict(source=source, section="科技", site=site, seen=seen, items=[row])


class Handoff(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.file = self.directory / "capture.json"
        self.enterContext(patch.object(brief_clients.subprocess, "run", side_effect=AssertionError("external client")))
        self.enterContext(patch.object(news_text.Client, "get", side_effect=AssertionError("network")))

    def cli(self, *args, error=False, raw=False):
        argv = ["news", "news-chrome", *map(str, args), "--data-dir", str(self.directory)]
        output = StringIO()
        with patch("sys.argv", argv), redirect_stderr(StringIO()) as err, redirect_stdout(output):
            self.assertEqual(main(), int(error), err.getvalue())
        return err.getvalue() if error else output.getvalue() if raw else json.loads(output.getvalue())

    def put(self, obj):
        self.file.write_text(json.dumps(obj, ensure_ascii=False))
        return self.file

    def save(self, obj=None, *args):
        return self.cli("import", "--all", self.put(obj or page()), *args)

    def article(self):
        with state.read_database(self.directory) as db:
            return dict(db.execute("SELECT * FROM news_articles WHERE key=?", (KEY,)).fetchone())

    def test_plan_all_six_resume_by_section_and_leave_gap(self):
        tasks = self.cli("plan")["tasks"]
        self.assertEqual({t["site"] for t in tasks}, set(chrome.SITES))
        self.assertEqual(sum(t["section"] == "search" for t in tasks), 6)
        self.assertFalse((self.directory / "news.sqlite3").exists())
        old = (NOW - timedelta(days=5)).date().isoformat()
        opts = ("mark", "--site", "reuters", "--section", "technology")
        self.cli(*opts, "--state", "done", "--until", old)
        self.cli(*opts, "--state", "blocked", "--cursor", "第 3 页，等待验证")
        rt = self.cli("plan", "--site", "reuters")["tasks"]
        tech = next(i for i in rt if i["section"] == "technology")
        self.assertEqual((tech["last"], tech["since"], tech["cursor"]), ("blocked", old, "第 3 页，等待验证"))
        self.assertTrue(all(not i["cursor"] for i in rt if i != tech))
        self.cli(*opts, "--state", "done", "--until", "2019-01-01")
        self.assertEqual(self.cli("status")["progress"][0]["through"], old)
        self.cli(*opts, "--state", "done", "--until", "2999-01-01", error=True)

    def test_script_for_each_site_only_on_publisher_page(self):
        for site, config in chrome.sites().items():
            script = self.cli("script", "--site", site, "--section", "ai", raw=True)
            self.assertIn(json.dumps(config.hosts[0]), script)
            self.assertIn(')("ai")', script)
        self.cli("script", "--site", "ft", "--section", "search", error=True)

    def test_interrupted_first_collection_keeps_original_start(self):
        opts = ("mark", "--site", "ft", "--section", "news")
        self.cli(*opts, "--state", "partial", "--since", "2025-01-01", "--cursor", "第 4 页")
        self.cli(*opts, "--state", "blocked", "--cursor", "第 6 页")
        ft = self.cli("plan", "--site", "ft")["tasks"]
        task = next(x for x in ft if x["section"] == "news")
        self.assertEqual((task["since"], task["cursor"]), ("2025-01-01", "第 6 页"))
        self.cli(*opts, "--state", "done", "--until", DAY)
        self.assertEqual(self.cli("status")["progress"][0]["resume_from"], "")

    def test_dry_run_pick_repeat_and_origins(self):
        a = page(url=URL+"?utm_source=ignored#test", lead="")
        b = page(url=KEY, source=ORIGIN+"?page=2&token=no")
        self.put([a, b, page(url=URL.replace("test", "another"))])
        preview = self.cli("preview", self.file)
        self.assertEqual((preview["input"], preview["unique"]), (3, 2))
        self.assertEqual(preview["items"][0]["lead"], LEAD)
        pick = self.directory / "selection"
        pick.write_text(preview["items"][0]["id"]+"\n")
        args = ("import", "--pick", pick, self.file)
        self.assertEqual(self.cli(*args, "--dry-run")["results"], {"added": 1})
        self.assertFalse((self.directory / "news.sqlite3").exists())
        self.assertEqual(self.cli(*args)["results"], {"added": 1})
        self.assertEqual(self.cli(*args)["results"], {"unchanged": 1})
        self.assertEqual(self.article()["body"], "")
        self.assertNotIn("utm_", self.article()["url"])
        with state.read_database(self.directory) as db:
            entry, = judge._news(db, "2000", "2999")
            self.assertEqual(entry.text, LEAD)
            self.assertEqual(len(chrome.metadata(db)[KEY]["sources"]), 2)
            self.assertNotIn("token=", str(chrome.metadata(db)))
        self.assertEqual(self.cli("status", "--site", "reuters")["sites"][0]["total"], 1)
        pick.write_text("unknown")
        self.cli(*args, error=True)

    def test_same_page_lead_supplement_is_counted_once(self):
        self.put(page(lead=""))
        args = ("import", "--all", self.file)
        self.assertEqual(self.cli(*args)["results"], {"added": 1})
        self.put(page())
        self.assertEqual(self.cli(*args)["results"], {"merged": 1})
        self.assertEqual(self.article()["dek"], LEAD)
        self.assertEqual(self.cli(*args)["results"], {"unchanged": 1})

    def test_spacing_only_does_not_change_the_stored_material_or_read_clock(self):
        original = LEAD.replace(" helps", " \u2060helps")
        self.save(page(lead=original))
        before = self.article()
        later = (NOW - timedelta(minutes=10)).isoformat()
        self.save(page(title="Lab \u200blaunches AI assistant", lead=LEAD.replace(" ", " \u200c"), seen=later))
        self.assertEqual(self.article(), before)
        self.assertNotEqual(self.save(page(lead=LEAD + " More.", seen=later))["results"], {"unchanged": 1})
        self.assertEqual(self.article()["dek"], LEAD + " More.")
        self.assertEqual(self.article()["read_at"], later)
        # Don't strip marks inside a word, or normalize real changes of case or quantity.
        title = "Lab launches A\u200cI assistant 2"
        self.save(page(title=title, seen=NOW.isoformat()))
        self.assertEqual(self.article()["title"], title)

    def test_bad_input_rejected_before_any_write(self):
        invalid = [page("https://www.nytimes.com/2026/10/10/test.html"), page("https://x@www.reuters.com/a"),
                   page(ORIGIN), page(body="not allowed"), page(published="2026-05-02T11:00"),
                   page(published="2999-01-02"), page(basis="url"), page(access="读到文末"),
                   page(source="https://news.google.com/search?q=foo"), page(seen="2026-05-02"),
                   page(source="https://www.reuters.com.example.org/"), page(lead=123)]
        for bad in invalid:
            with self.subTest(bad=bad):
                self.cli("import", "--all", self.put([page(), bad]), error=True)
                self.assertFalse((self.directory / "news.sqlite3").exists())
        self.file.write_text('{"site":"nyt","site":"ft"}')
        self.assertIn("重复", self.cli("import", "--all", self.file, error=True))

    def test_nyt_feeds_keep_partial_results_and_stop_on_restriction(self):
        xml = b"""<rss><channel>
        <item><title>A.I. news</title><link>https://www.nytimes.com/2026/01/05/tech/ai.html?utm_source=x</link>
        <description>Lead</description><pubDate>Mon, 05 Jan 2026 14:00:00 GMT</pubDate></item>
        <item><title>Undated</title><link>https://www.nytimes.com/2026/01/04/tech/second.html</link></item>
        <item><title>Other site</title><link>https://other.example/news</link></item>
        </channel></rss>"""
        output = StringIO()
        with patch.object(news_text.Client, "get", side_effect=[xml, Restricted("stop")]) as get, \
                redirect_stdout(output), redirect_stderr(StringIO()):
            self.assertEqual(nyt_feeds.main(), 1)
        self.assertEqual([c.args[0] for c in get.call_args_list],
                         [f"https://rss.nytimes.com/services/xml/rss/nyt/{s}.xml" for s in ("Technology", "Business")])
        self.assertTrue(all(c.kwargs == {"follow": False} for c in get.call_args_list))
        data = json.loads(output.getvalue())
        self.assertEqual(data[0]["items"][0]["basis"], "feed")
        self.assertNotIn("published", data[0]["items"][1])
        preview = self.cli("preview", self.put(data))
        self.assertEqual((preview["unique"], preview["excluded"]), (2, {"日期待核": 1}))
        self.assertFalse((self.directory / "news.sqlite3").exists())

    def test_nyt_feed_only_and_feed_dating_a_browser_listing(self):
        source = "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml"
        base = f"https://www.nytimes.com/{DAY.replace('-', '/')}/business/"
        feed = page(base + "shopping.html", site="nyt", source=source, basis="feed")
        dated = page(base + "chips.html", site="nyt", source=source, basis="feed")
        listing = page(base + "chips.html", site="nyt", source="https://www.nytimes.com/section/business",
                       basis="", published="")
        self.assertEqual(self.save([feed, dated, listing])["results"], {"added": 2})
        with state.read_database(self.directory) as db:
            rows = {row["url"]: (row["via"], row["method"], row["published"])
                    for row in db.execute("SELECT * FROM news_articles")}
        self.assertEqual(rows[base + "shopping.html"], ("订阅摘要", "", DAY))
        self.assertEqual(rows[base + "chips.html"], ("本机 Chrome", "chrome-list", DAY))
        site, = self.cli("status", "--site", "nyt")["sites"]
        self.assertEqual((site["total"], site["chrome"]), (2, 1))
        listing["items"][0]["url"] = base + "shopping.html"
        self.save(listing)
        self.assertEqual(self.cli("status", "--site", "nyt")["sites"][0]["chrome"], 2)

    def test_one_bad_feed_field_cannot_invalidate_other_articles_in_the_preview(self):
        url = f"https://www.nytimes.com/{DAY.replace('-', '/')}/technology/"
        rows = [article.Listed(url + "ok.html", "A.I. news", published=DAY),
                article.Listed(url + "late.html", "Next article", published="unverified"),
                article.Listed(url + "long.html", "A" * 601)]
        output = StringIO()
        with patch.object(news_text.Client, "get", side_effect=[b"feed", Restricted("stop")]), \
                patch.object(article, "read_feed", return_value=rows), redirect_stdout(output), redirect_stderr(StringIO()):
            self.assertEqual(nyt_feeds.main(), 1)
        preview = self.cli("preview", self.put(json.loads(output.getvalue())))
        self.assertEqual((preview["unique"], preview["excluded"]), (2, {"日期待核": 1}))

    def test_nyt_interactive_story_needs_article_path_and_separate_date_evidence(self):
        base = "https://www.nytimes.com"
        source = base + "/section/technology"
        story = base + "/interactive/2025/01/02/world/europe/data-centers.html"
        undated = page(story, site="nyt", source=source, published="", basis="")
        self.assertEqual(self.cli("preview", self.put(undated))["excluded"], {"日期待核": 1})
        dated = page(story + "?campaign=copy#top", site="nyt", source=source)
        self.assertEqual(self.save([undated, dated])["results"], {"added": 1})
        with state.read_database(self.directory) as db:
            row, = db.execute("SELECT url, published FROM news_articles")
            self.assertEqual(tuple(row), (story, DAY))
        for url in (base + "/interactive/today.html", story.rsplit("/", 1)[0] + "/",
                    story.replace(".html", ".jpg"), story.replace("/interactive/", "/article/")):
            with self.subTest(url=url):
                self.cli("preview", self.put(page(url, site="nyt", source=source)), error=True)

    def test_undated_only_in_preview_until_confirmed(self):
        pending = page(published="", basis="")
        res = self.save([pending, page(URL.replace("test", "two")), page(URL.replace("test", "old"),
                         published="2020-01-01")], "--since", DAY)
        self.assertEqual(res["excluded"], {"日期待核": 1, "范围外": 1})
        self.assertEqual(len(res["pending"]), 1)
        self.assertEqual(self.save([pending, page()])["results"], {"added": 1})
        self.cli("preview", self.put(page(basis="relative", marker="2 hr ago",
                 seen="2024-03-02T02:20:00Z", published="2024-03-02")), error=True)

    def test_relative_time_uses_publication_zone_and_keeps_midnight_uncertain(self):
        obj = page("https://www.bloomberg.com/news/articles/2025-01-01/test", site="bloomberg",
                   source="https://www.bloomberg.com/ai", seen="2025-01-02T04:00:00Z",
                   published="2025-01-01", basis="relative", marker="2 hr ago")
        self.assertEqual(self.cli("preview", self.put(obj))["eligible"], 1)
        obj["seen"] = "2025-01-02T07:00:00Z"
        self.cli("preview", self.put(obj), error=True)

    def test_dated_article_can_accept_second_undated_listing(self):
        self.save(page(lead=""))
        self.put(page(source="https://www.reuters.com/legal/", published="", basis=""))
        row, = self.cli("preview", self.file)["items"]
        self.assertEqual((row["known"], row["published"], row["skip"]), (True, DAY, ""))
        self.assertEqual(self.cli("import", "--all", self.file)["results"], {"merged": 1})
        self.assertEqual(self.article()["dek"], LEAD)
        self.assertEqual(self.article()["published"], DAY)

    def test_existing_richer_article_keeps_context_and_first_seen(self):
        with state.database(self.directory) as db, db:
            db.executescript(news_text.SCHEMA)
            news_text._save(db, news_text.Record(KEY, "reuters", URL, "文章页", article.FULL, "Article",
                            body="existing", words=1, published=TIME, authors=("Author",)), TIME)
            db.execute("""UPDATE news_articles SET related='{"techmeme":{"title":"Original"}}' """)
        self.save(page(seen=NOW.isoformat()))
        row = self.article()
        self.assertEqual((row["body"],row["level"],row["title"],row["published"],row["first_seen"]),
                         ("existing",article.FULL,"Article",TIME,TIME))
        self.assertIn("techmeme",row["related"])
        self.assertEqual(json.loads(row["authors"]), ["Author"])

    def test_techmeme_and_chrome_in_either_order(self):
        site = chrome.sites()["reuters"]
        cluster = article.Listed(URL+"?rss=1", TITLE, summary="Short")
        with state.database(self.directory) as db, db:
            db.executescript(news_text.SCHEMA)
            news_text._techmeme(db, [site], [cluster], TIME)
        self.assertEqual(self.save()["results"], {"merged": 1})
        self.assertEqual(self.article()["dek"], LEAD)
        with state.database(self.directory) as db, db:
            news_text._techmeme(db, [site], [cluster], TIME)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM news_articles").fetchone()[0], 1)
        self.assertEqual(self.article()["dek"], LEAD)
        self.assertIn("techmeme", self.article()["related"])

    def test_later_rss_can_add_a_lead_without_a_second_article(self):
        site = chrome.sites()["ft"]
        url = "https://www.ft.com/content/11111111-2222-3333-4444-555555555555"
        self.save(page(url, site="ft", source="https://www.ft.com/technology", lead=""))
        feed = article.Listed(url+"?ref=1", "Old feed headline", summary=LEAD, published=TIME)
        with state.database(self.directory) as db:
            with patch.object(news_text.Client,"get",return_value=b"feed"), patch.object(article,"read_feed",return_value=[feed]):
                news_text.collect(db, [site], all_sites=[site], limit=1, keep_days=14)
            art, = db.execute("SELECT * FROM news_articles")
            self.assertEqual(art["dek"], LEAD)
            self.assertEqual(art["title"], TITLE)
            self.assertEqual(art["level"], article.SUMMARY)
            self.assertEqual(len(chrome.metadata(db)[url]["sources"]), 2)

    def judge(self, label="?", source="model"):
        with state.read_database(self.directory) as db:
            story, = judge._news(db,"2000","2999")
        result = dict(label=label, role="一手", subjects=[], what="初筛", facts=[], points_to=[],
                      need_more=label == "?", reason="判断依据")
        with judge.screened(self.directory) as db, db:
            judge._store(db,judge._snapshot(story),judge.standard(),source,"tester",TIME,None,result)

    def reading(self, task, **changes):
        data = dict(id=task["id"], version=task["version"], url=task["url"], access="读到文末",
                    evidence="末段后有编辑署名", decision="重点关注", summary="新功能介绍", analysis="用途和使用条件")
        return self.put([{**data,**changes}])

    def test_recheck_in_reader_without_saving_full_text_or_losing_first_pass(self):
        self.save()
        self.assertEqual(self.cli("queue"), [])
        self.judge()
        task, = self.cli("queue")
        self.assertEqual(task["site"], "reuters")
        self.cli("review", self.reading(task, access="仅开头"), error=True)
        self.cli("review", self.reading(task))
        self.assertEqual(self.cli("queue"), [])
        lib = web.Library(self.directory)
        info = lib.entries[task["id"]].detail
        self.assertEqual(info["review"]["label"], "?")
        self.assertEqual(info["news_review"]["summary"], "新功能介绍")
        self.assertEqual(info["label"], "V")
        self.assertEqual(lib.selected_at[task["id"]], datetime.fromisoformat(info["news_review"]["at"]))
        self.assertEqual(info["zh_title"], "实验室发布 AI 助手")
        self.assertEqual(info["body"], LEAD)
        self.assertEqual(lib.feed({"source":"news/reuters","tab":"screened"})["items"][0]["preview"],"新功能介绍")
        member, = lib.event("event:i" + task["id"])["members"]
        self.assertEqual((member["news_access"], member["level"], member["summary"]),
                         ("读到文末", "导语", "新功能介绍"))
        self.assertFalse(member["more"])
        self.assertEqual(self.article()["body"], "")
        self.save(page(seen=NOW.isoformat(), title="Updated report"))
        self.assertNotIn("news_review", web.Library(self.directory).entries[task["id"]].detail)
        self.cli("review",self.reading(task),error=True)

    def test_ordinary_no_article_and_human_override(self):
        self.save()
        self.judge(label="V")
        task, = self.cli("queue")
        self.cli("review",self.reading(task, access="未打开", decision="普通收录",
                                        evidence="只有日常更新",summary="",analysis=""))
        self.assertEqual(self.cli("queue"), [])
        self.judge(label="O",source="human")
        self.assertNotIn("news_review",web.Library(self.directory).entries[task["id"]].detail)
        self.assertEqual(self.cli("queue", "--retry"), [])

    def test_partial_reading_keeps_first_pass_in_event_and_list(self):
        self.save()
        self.judge(label="V")
        task, = self.cli("queue")
        self.cli("review", self.reading(task, access="仅开头", evidence="只能看到开头",
                                      decision="待核对", summary="开头的补充", analysis=""))
        lib = web.Library(self.directory)
        member, = lib.event("event:i" + task["id"])["members"]
        self.assertEqual(member["news_access"], "仅开头")
        self.assertEqual(member["summary"], "初筛")
        self.assertEqual(lib.feed({"source": "news/reuters", "tab": "screened"})["items"][0]["preview"], "初筛")
        self.assertEqual(lib.entries[task["id"]].detail["news_review"]["summary"], "开头的补充")
        self.judge(label="V", source="human")
        member, = web.Library(self.directory).event("event:i" + task["id"])["members"]
        self.assertFalse(member.get("news_access"))

    def test_incomplete_keeps_original_and_can_retry(self):
        self.save()
        self.judge()
        task, = self.cli("queue")
        self.cli("review",self.reading(task, access="正文未核实", evidence="出现订阅提示",
                                        decision="待核对",summary="",analysis=""))
        self.assertEqual(self.cli("queue"),[])
        self.assertEqual(self.cli("queue","--retry"),[task])
        self.assertEqual(web.Library(self.directory).entries[task["id"]].info["label"],"?")
        self.cli("review",self.reading(task))
        self.assertEqual(self.cli("queue","--retry"),[])

    def test_clients_exclusive_and_scope_and_reuse(self):
        def reply(prompt, *args, **kwargs):
            items = json.loads(prompt.split("待筛选新闻：")[-1])
            return {"items":[dict(id=x["id"],quote=x["title"],reason="有具体变化",decision="重点关注",role="一手",
                            title_zh="标题",what="介绍",subjects=[],facts=[],source_indices=[],need_more=True,
                            check_points=["有哪些具体变化？"])
                            for x in items]}
        for name in ("codex", "claude"):
            with self.subTest(client=name):
                self.save(page(title=TITLE+name, seen=(NOW-timedelta(seconds=name=="codex")).isoformat()))
                with patch.object(brief_clients,name,side_effect=reply) as used, patch.object(
                        brief_clients,"claude" if name=="codex" else "codex",side_effect=AssertionError):
                    self.cli("screen","--site","ft","--client",name,raw=True)
                    self.assertFalse(used.called)
                    self.cli("screen","--client",name,raw=True)
                    self.cli("screen","--client",name,raw=True)
                    self.assertEqual(used.call_count,1)
                    self.assertIn(LEAD,used.call_args.args[0])
                    self.assertEqual(len(self.cli("queue")),1)
                    self.assertEqual(self.cli("queue")[0]["task"], "重点关注")
                    self.assertEqual(self.cli("queue")[0]["check_points"], ["有哪些具体变化？"])
