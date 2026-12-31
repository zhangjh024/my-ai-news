from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from my_ai_news.__main__ import main
from my_ai_news import gather
from my_ai_news.gather import Batch, Signal, _record
from my_ai_news.http import Client, CollectionError, Restricted
from my_ai_news.state import database, read_database
from test_papers import DAY, page, paper
from test_state import SOURCE, OTHER, feed


class GatherTest(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.catalog = self.enterContext(patch("my_ai_news.catalog.load", return_value=[SOURCE, OTHER]))
        self.client = self.enterContext(patch("my_ai_news.http.Client")).return_value

    def call(self, *args):
        out, err = StringIO(), StringIO()
        with patch("sys.argv", ["news", "gather", "--data-dir", str(self.directory), *args]), \
                redirect_stdout(out), redirect_stderr(err):
            code = main()
        return code, out.getvalue(), err.getvalue()

    def test_default_collection_skips_boards_but_keeps_github_and_papers(self):
        self.catalog.return_value = []
        with patch("my_ai_news.wechat.default_subscriptions", return_value={}), \
                patch("my_ai_news.reddit.subreddits", return_value=["example"]), \
                patch("my_ai_news.gather.collect_feed", return_value=True) as collect:
            self.assertEqual(self.call()[0], 0)
        self.assertEqual({call.args[1] for call in collect.call_args_list},
                         {"trending", "github-search", "hn", "reddit/example", "papers", "hf-blog"})

    def test_collect_together_one_failure_does_not_skip_next_source_or_publish(self):
        self.client.get.side_effect = [feed("new"), CollectionError("未连通"), page(paper())]
        code, out, err = self.call("--channel", "official", "--channel", "papers")
        self.assertEqual(code, 1)
        self.assertIn("official/b 没能核实", err)
        self.assertIn("papers 保留 1", out)
        with read_database(self.directory) as db:
            self.assertEqual(db.execute("SELECT source FROM entries").fetchone()[0], SOURCE.id)
            self.assertEqual(db.execute("SELECT feed FROM channel_entries").fetchone()[0], "papers")
            self.assertEqual(db.execute("SELECT count(*) FROM reports").fetchone()[0], 0)
        self.assertFalse((self.directory / "reports").exists())

    def test_official_reads_independent_hosts_ahead_but_keeps_checkpoints_in_order(self):
        other = replace(OTHER, url="https://other.example", feed="https://other.example/feed")
        self.catalog.return_value = [SOURCE, other]
        ready = Event()

        def page_at(url):
            if url == SOURCE.feed:
                self.assertTrue(ready.wait(3))
                return feed("old-a")
            self.assertEqual(url, other.feed)
            ready.set()
            return feed("old-b")

        with patch.dict(os.environ, MY_AI_NEWS_OFFICIAL_PARALLEL="1"):
            self.client.get.side_effect = page_at
            code, out, err = self.call("--channel", "official")
            self.assertEqual((code, err), (0, ""))
            self.assertLess(out.index("official/a"), out.index("official/b"))
            self.client.get.side_effect = lambda url: (feed("fresh", "old-a") if url == SOURCE.feed
                                                        else feed("fresh", "old-b"))
            for _ in range(2):
                self.assertEqual(self.call("--channel", "official")[0], 0)
        with read_database(self.directory) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT source FROM runs ORDER BY id")], ["a", "b"] * 3)
            self.assertEqual([r[0] for r in db.execute("SELECT source FROM changes ORDER BY run")], ["a", "b"])

    def test_parallel_full_official_read_checks_all_prompt_pages(self):
        from test_prompts import SOURCE as prompts, BASE, index, page as model
        self.catalog.return_value = [prompts]
        pages = {BASE + f"claude-{i}": model(2, 1) for i in range(9)}
        pages[prompts.url] = index(range(9))
        self.client.get.side_effect = pages.__getitem__
        with patch.dict(os.environ, MY_AI_NEWS_OFFICIAL_PARALLEL="1"):
            self.assertEqual(self.call("--channel", "official", "--all-prompts")[0], 0)
            self.assertCountEqual([r.args[0] for r in self.client.get.call_args_list], pages)
            self.client.get.reset_mock()
            self.assertEqual(self.call("--channel", "official")[0], 0)
            self.assertEqual(self.client.get.call_count, 7)

    def test_official_read_ahead_respects_prior_skips_and_current_stops(self):
        other = replace(OTHER, id="c", url="https://other.example", feed="https://other.example/feed")
        last = replace(OTHER, id="d", url="https://safe.example", feed="https://safe.example/feed")
        self.catalog.return_value = [SOURCE, OTHER, other, last]

        def fetch(url, host, follow):
            if host == "example.org":
                raise Restricted("HTTP 403")
            return feed("ok")

        with patch.dict(os.environ, MY_AI_NEWS_OFFICIAL_PARALLEL="1"), patch("my_ai_news.http.Client", Client), \
                patch.object(Client, "_fetch", side_effect=fetch) as read:
            code, out, err = self.call("--channel", "official", "--skip-host", "other.example")
        self.assertCountEqual([c.args[0] for c in read.call_args_list], [SOURCE.feed, last.feed])
        self.assertEqual(code, 1)
        self.assertIn("同域名本轮已遇到访问限制", err)
        self.assertIn("按指定跳过", err)
        self.assertIn("official/d 首次建基线", out)
        with read_database(self.directory) as db:
            self.assertEqual([tuple(r) for r in db.execute("SELECT * FROM access_stops ORDER BY run")],
                             [(1, "example.org"), (3, "other.example")])

    def test_invalid_source_never_falls_back_to_all(self):
        self.assertEqual(self.call("--channel", "papers", "--source", "a")[0], 1)
        self.assertEqual(self.call("--channel", "official", "--source", "missing")[0], 1)
        self.assertEqual(self.call("--check-paper-repo", "2602.12345")[0], 1)
        self.assertEqual(self.call("--channel", "github", "--check-paper-repo", "../demo")[0], 1)
        self.assertEqual(self.call("--channel", "hn", "--check-paper-repo", "2602.12345")[0], 1)
        self.assertEqual(self.call("--check-repo", "Org/Tool")[0], 1)
        for name in ("../Tool", "Org/..", "Org/Tool/pull/4", "https://example.org", "Org/Changelog"):
            self.assertEqual(self.call("--channel", "github", "--check-repo", name)[0], 1)
        self.client.get.assert_not_called()
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_project_check_needs_prior_root_link_and_matching_public_metadata(self):
        from my_ai_news.gather import _community_project, _SCHEMA
        from test_paper_links import PAGE, NAME, URL

        html = ('<meta property="og:description" content="AI demo - Org/Tool">'
                '<h2>About</h2><p>AI demo</p>' + PAGE)
        with database(self.directory) as db:
            db.executescript(_SCHEMA)
            _record(db, "hn", "now", Batch([Signal("1", "Feedback", URL + "/issues/1")]))
            with self.assertRaises(CollectionError):
                _community_project(db, self.client, NAME)
            self.client.get.assert_not_called()
            ref = dict(kind="项目", repo=NAME.lower(), url=URL)
            topic = Signal("2", "Introducing Tool", "https://www.v2ex.com/t/2", metrics=dict(references=[ref]))
            _record(db, "v2ex", "now", Batch([topic]))
            self.client.get.return_value = html.encode()
            batch = _community_project(db, self.client, NAME)
            self.client.get.assert_called_once_with(URL, follow=False)
            item, = batch.items
            self.assertEqual((item.title, item.url, item.summary, item.uid), (NAME, URL, "AI demo", "id:51"))
            self.assertEqual(item.metrics["repo_id"], 51)
            _record(db, "github/org/tool", "now", batch)
            for bad in (html.replace("51", "71"), html.replace("AI demo -", "Other -"),
                        html.replace("true", "false"), html.replace("<article", "<div")):
                self.client.get.return_value = bad.encode()
                with self.assertRaises(CollectionError):
                    _community_project(db, self.client, NAME)

    def test_one_call_collects_across_five_channels_and_reuses_snapshots(self):
        from datetime import datetime, timezone
        from test_discussions import DAY, result, story
        from test_github_search import api
        from test_trending import with_id
        from test_wechat import entry, xml, SOURCE as CATALOG

        now = datetime.now(timezone.utc)
        site = feed("News")
        repo = with_id("Org/Project", 12)
        hits = api((13, "Org/Tool", 120), day=now.date())
        message = xml(entry(7, 1))
        thread = result(dict(story(7, "https://example.org/News"), title="AI"))
        board = page(paper())
        # The second call reads the trending board again. The search of the day is not repeated.
        self.client.get.side_effect = [site, repo, hits, message, thread, board,
                                       site, repo, message, thread, board]
        args = ("--channel", "official", "--source", "a", "--channel", "github",
                "--channel", "wechat", "--account", "Sample", "--channel", "hn", "--hn-date", str(DAY),
                "--channel", "papers")
        with patch("my_ai_news.wechat.LIST") as sources:
            sources.read_text.return_value = CATALOG
            self.assertEqual(self.call(*args)[0], 0)
            code, out, err = self.call(*args)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.count("首次入库 0"), 5)
        self.assertIn("当天第 2 次读取", out)
        self.assertEqual(self.client.get.call_count, 11)
        with read_database(self.directory) as db:
            self.assertEqual({r[0] for r in db.execute("SELECT feed FROM channel_entries")},
                             {"trending", "github-search", "wechat/Sample", "hn", "papers"})
            self.assertEqual(db.execute("SELECT count(*) FROM entries").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM changes").fetchone()[0], 0)

    def test_github_manual_round_reuses_only_its_own_complete_search(self):
        from datetime import datetime, timezone
        from test_github_search import api

        day = datetime.now(timezone.utc).date()
        args = ("--channel", "github", "--github", "search")
        old, new = (12, "org/old", 302), (13, "org/new", 202)
        self.client.get.side_effect = [api(old, day=day), api((12, "org/old", 410), new, day=day),
                                       api(new, (14, "org/third", 105), day=day)]
        self.assertIn("搜索 1 / 1", self.call(*args)[1])
        first = (*args, "--github-refresh", "manual-a")
        with patch.object(gather, "_record", side_effect=CollectionError("入库失败")):
            self.assertEqual(self.call(*first)[0], 1)
        self.assertIn("复用本轮", self.call(*first)[1])
        self.assertIn("本轮重新搜索", self.call(*args, "--github-refresh", "manual-b")[1])
        self.assertIn("搜索 1 / 1", self.call(*args)[1])
        self.assertEqual(self.client.get.call_count, 3)
        with read_database(self.directory) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT repo_id FROM github_search")], [12])
            current = db.execute("SELECT item FROM channel_entries WHERE uid='id:12'").fetchone()
            self.assertEqual(json.loads(current[0])["metrics"]["stars"], 410)
            self.assertEqual([r[0] for r in db.execute("SELECT uid FROM channel_entries ORDER BY uid")],
                             ["id:12", "id:13", "id:14"])

    def test_short_daily_snapshot_reports_coverage_without_repeating_the_search(self):
        from datetime import datetime, timezone
        from test_github_search import search

        self.client.get.side_effect = [CollectionError("无响应"),
                                       search((12, "org/old", 302), (13, "org/new", 202), pages=3,
                                              total=30, day=datetime.now(timezone.utc).date())]
        for _ in range(2):
            code, out, _ = self.call("--channel", "github", "--github", "search", "--github-pages", "1")
            self.assertEqual(code, 0)
            self.assertIn("搜索 2 / 30", out)
            self.assertIn("搜索覆盖不完整", out)
        self.assertEqual(self.client.get.call_count, 2)

    def test_github_short_web_fallback_is_partial_and_does_not_erase_api_fields(self):
        from datetime import datetime, timezone
        from test_github_search import api, search

        day = datetime.now(timezone.utc).date()
        args = ("--channel", "github", "--github", "search", "--github-pages", "1")
        old, new = (12, "org/old", 302), (13, "org/new", 202)
        self.client.get.side_effect = [api((*old, "tools"), day=day), CollectionError("无响应"),
                                       search(old, new, pages=3, total=30, day=day),
                                       api((*old, "tools"), new, day=day)]
        self.assertEqual(self.call(*args)[0], 0)
        refresh = (*args, "--github-refresh", "manual-fallback")
        code, out, err = self.call(*refresh)
        self.assertIn("搜索 2 / 30", out + err)
        with read_database(self.directory) as db:
            self.assertEqual(db.execute("SELECT status FROM channel_runs ORDER BY id DESC LIMIT 1").fetchone()[0],
                             "partial")
            self.assertEqual(db.execute("SELECT json_extract(item, '$.summary') FROM channel_entries "
                                        "WHERE uid='id:12'").fetchone()[0], "tools")
            self.assertEqual(db.execute("SELECT count(*) FROM channel_entries").fetchone()[0], 2)
        self.assertIn("搜索 2 / 2", self.call(*refresh)[1])
        self.assertIn("复用本轮", self.call(*refresh)[1])
        self.assertEqual(self.client.get.call_count, 4)

    def test_better_partial_api_result_still_resumes_without_repaying_for_earlier_pages(self):
        from datetime import datetime, timezone
        from test_github_search import api, api_url, search

        day = datetime.now(timezone.utc).date()
        args = ("--channel", "github", "--github", "search", "--github-pages", "1",
                "--github-refresh", "manual-prefix")
        first = [(i, f"org/r{i}", 300 - i) for i in range(1, 101)]
        self.client.get.side_effect = [api(*first, day=day, total=101), CollectionError("中断"),
                                       search(first[0], pages=11, total=101, day=day),
                                       api((101, "org/last", 123), day=day, total=101)]
        _, out, err = self.call(*args)
        self.assertIn("搜索 100 / 101", out + err)
        self.assertIn("搜索覆盖不完整", out + err)
        self.assertIn("搜索 101 / 101", self.call(*args)[1])
        self.assertEqual(self.client.get.call_args.args[0], api_url(day, 2))
        self.assertIn("复用本轮", self.call(*args)[1])
        self.assertEqual(self.client.get.call_count, 4)
        with read_database(self.directory) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM github_search").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM channel_entries").fetchone()[0], 101)

    def test_interrupted_manual_search_resumes_at_failed_page_and_does_not_consume_scheduled_search(self):
        from datetime import datetime, timezone
        from test_github_search import api, api_url

        day = datetime.now(timezone.utc).date()
        args = ("--channel", "github", "--github", "search")
        refresh = (*args, "--github-refresh", "manual-pages")
        first = api(*[(i, f"org/r{i}", 300 - i) for i in range(1, 101)], day=day, total=101)
        last = api((101, "org/last", 123), day=day, total=101)
        self.client.get.side_effect = [first, CollectionError("第二页超时"), CollectionError("网页也不可用"),
                                       last, api((102, "org/scheduled", 120), day=day)]
        self.assertEqual(self.call(*refresh)[0], 1)
        self.assertIn("搜索 101 / 101", self.call(*refresh)[1])
        self.assertEqual(self.client.get.call_args.args[0], api_url(day, 2))
        self.assertIn("搜索 1 / 1", self.call(*args)[1])
        self.assertEqual(self.client.get.call_count, 5)
        with read_database(self.directory) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT repo_id FROM github_search")], [102])
            self.assertEqual([r[0] for r in db.execute("SELECT part FROM github_search_manual")], ["snapshot"])

    def test_github_resuming_an_older_page_does_not_undo_a_newer_round(self):
        from datetime import datetime, timezone
        from test_github_search import api, api_url

        day = datetime.now(timezone.utc).date()
        args = ("--channel", "github", "--github", "search", "--github-refresh")
        first = [(i, f"org/r{i}", 300 - i) for i in range(1, 101)]
        self.client.get.side_effect = [api(*first, day=day, total=101), CollectionError("中断"),
                                       CollectionError("无网页"), api((1, "org/r1", 501, "new"), day=day),
                                       api((101, "org/last", 123), day=day, total=101)]
        times = [f"{day}T00:00:0{n}+00:00" for n in (1, 2, 3)]
        with patch("my_ai_news.github_search._stamp", side_effect=times):
            self.assertEqual(self.call(*args, "older")[0], 1)
            self.assertEqual(self.call(*args, "newer")[0], 0)
            self.assertIn("搜索 101 / 101", self.call(*args, "older")[1])
        self.assertEqual(self.client.get.call_count, 5)
        self.assertEqual(self.client.get.call_args.args[0], api_url(day, 2))
        with read_database(self.directory) as db:
            row = db.execute("SELECT item,first_run,last_run FROM channel_entries WHERE uid='id:1'").fetchone()
            self.assertEqual(json.loads(row["item"])["metrics"]["stars"], 501)
            self.assertEqual(json.loads(row["item"])["summary"], "new")
            self.assertEqual(row["first_run"], row["last_run"])
            self.assertEqual(db.execute("SELECT count(*) FROM channel_entries").fetchone()[0], 101)

    def test_github_same_repository_two_observations_and_no_fake_publish_date(self):
        from datetime import datetime, timezone
        from test_github_search import api
        from test_trending import with_id

        now = datetime.now(timezone.utc)
        home = with_id("Org/Tool", 14).replace(b"</h2>", b"</h2><p>AI tool</p>")
        hits = api((14, "Org/Tool", 121, "For AI"), (21, "Other/App", 102), day=now.date(), total=4)
        self.client.get.side_effect = [home, hits, home]
        args = ("--channel", "github")
        self.assertIn("搜索 2 / 4", self.call(*args)[1])
        self.assertIn("首次入库 0", self.call(*args)[1])
        self.assertEqual(self.client.get.call_count, 3)
        with read_database(self.directory) as db:
            rows = {r["feed"]: json.loads(r["item"]) for r in db.execute(
                "SELECT * FROM channel_entries WHERE uid='id:14'")}
            self.assertEqual(rows["trending"]["summary"], "AI tool")
            self.assertEqual(rows["github-search"]["summary"], "For AI")
            self.assertEqual(rows["trending"]["metrics"]["today"], 35)
            self.assertIsNone(rows["github-search"]["metrics"]["growth"])
            self.assertTrue(rows["github-search"]["metrics"]["fresh"])
            self.assertNotIn("batch", rows["github-search"]["metrics"])
            self.assertTrue(all(not r["published"] for r in rows.values()))
            self.assertEqual(json.loads(db.execute(
                "SELECT item FROM channel_entries WHERE uid='id:21'").fetchone()[0])["summary"], "")

    def test_a_repository_recognized_later_is_marked_where_it_already_is(self):
        """What passes for genuine on its first day would otherwise keep that verdict: it is passed on only once."""
        from datetime import datetime, timedelta, timezone
        from my_ai_news import github_search, judge
        from test_github_search import api

        now = datetime.now(timezone.utc)
        made = {n: f"{(now - timedelta(days=1)).date()}T08:00:{10 * n}Z" for n in (1, 2, 3)}

        def hits(day, pushed, *more):
            page = json.loads(api((1, "ann/skills", 492), (2, "bob/orca", 412), (3, "cy/t3code", 319), (4, "real/tool", 300),
                                  *more, day=day.date(), created=made))
            for item in page["items"]:
                item["pushed_at"] = pushed.get(item["id"], f"{(day - timedelta(days=1)).date()}T09:00:00Z")
            return json.dumps(page).encode()

        apart = {n: f"{(now - timedelta(days=1)).date()}T{10 + n}:00:00Z" for n in (1, 2, 3)}
        together = {n: f"{now.date()}T00:00:{10 * n}Z" for n in (1, 2, 3)}
        marks = lambda: {r[0]: r[1] for r in db.execute(  # noqa: E731
            "SELECT uid, json_extract(item,'$.metrics.batch.accounts') FROM channel_entries WHERE feed='github-search'")}
        with database(self.directory) as db, patch.object(github_search, "datetime", wraps=datetime) as clock:
            db.executescript(gather._SCHEMA)
            clock.now.return_value = now
            self.client.get.side_effect = [hits(now, apart), hits(now + timedelta(days=1), together, (5, "new/one", 150))]
            gather.collect_feed(db, "github-search", lambda: gather._github(db, self.client, search_pages=1))
            self.assertEqual(marks(), {"id:1": None, "id:2": None, "id:3": None, "id:4": None})
            clock.now.return_value = now + timedelta(days=1)
            gather.collect_feed(db, "github-search", lambda: gather._github(db, self.client, search_pages=1))
            self.assertEqual(marks(), {"id:1": 3, "id:2": 3, "id:3": 3, "id:4": None, "id:5": None})
            note, = db.execute("SELECT note FROM channel_runs ORDER BY id DESC LIMIT 1").fetchone()
            self.assertIn("另给已入库的 3 个补上刷量标记", note)
            found = {m.uid: m for m in judge.materials(db, [], "2020-01-01", "2099-01-01", {"github"})}
        self.assertEqual(judge._rule(found["id:1"]), ("?", "疑似成批刷量，3 个账号在几分钟内接连建库和推送，名下共 3 个，"
                                                           "只按数字规律标出，没有逐个核实"))
        self.assertIsNone(judge._rule(found["id:4"]))

    def test_paper_uses_publication_and_listing_days_rechecks_votes_without_duplicate(self):
        self.client.get.side_effect = [page(paper()), page(paper(votes=20)), Restricted("停止", host="example.org")]
        args = ("--channel", "papers")
        self.assertIn("首次入库 1", self.call(*args)[1])
        self.assertIn("首次入库 0", self.call(*args)[1])
        self.assertEqual(self.call(*args)[0], 1)
        self.catalog.assert_not_called()
        with read_database(self.directory) as db:
            row, = db.execute("SELECT * FROM channel_entries")
            item = json.loads(row["item"])
            self.assertEqual((row["first_run"], row["last_run"]), (1, 2))
            self.assertEqual((item["published"], item["metrics"]["listed"]), ("2026-01-24", str(DAY)))
            self.assertEqual(item["metrics"]["votes"], 20)
            self.assertEqual(db.execute("SELECT count(*) FROM paper_editions").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT stopped_host FROM channel_runs WHERE status='error'").fetchone()[0],
                             "example.org")

    def test_wechat_feed_aliases_batch_order_and_recovery_after_missing_batch(self):
        from test_wechat import FEED, SOURCE as CATALOG, entry, xml

        catalog = CATALOG + CATALOG.replace("| Sample |", "| Old |")
        self.client.get.side_effect = [
            xml(entry(7, 2), entry(7, 1), entry(3, 4)),
            xml(entry(7, 1, query="&tracking=1")),
            xml(entry(8, 1, account="different")),
            xml(entry(8, 1)),
        ]
        args = ("--channel", "wechat", "--account", "Old")
        with patch("my_ai_news.wechat.LIST") as sources:
            sources.read_text.return_value = catalog
            first = self.call(*args, "--account", "Sample")[1]
            self.assertIn("最早一批只剩第 4 篇", first)
            self.assertNotIn("缺号", first)
            self.client.get.assert_called_once_with(FEED)
            self.assertIn("首次入库 0", self.call(*args)[1])
            self.assertIn("标识变化", self.call(*args)[2])
            self.assertIn("可能漏收", self.call(*args)[1])
        self.assertEqual([c.args for c in self.client.get.call_args_list], [(FEED,)] * 4)
        with read_database(self.directory) as db:
            rows = db.execute("SELECT * FROM channel_entries ORDER BY rowid").fetchall()
            self.assertEqual({r["feed"] for r in rows}, {"wechat/Sample"})
            self.assertEqual([r["uid"] for r in rows], ["abc:7:1", "abc:7:2", "abc:3:4", "abc:8:1"])
            self.assertEqual(json.loads(rows[0]["item"])["published"], "2026-01-03T03:30:00+08:00")
            self.assertTrue(json.loads(rows[2]["item"])["metrics"]["window_edge"])
            self.assertNotIn("window_edge", json.loads(rows[0]["item"])["metrics"])

    def test_wechat_defaults_to_listed_tiers_and_keeps_full_text(self):
        from test_wechat import entry, feed_url, xml

        catalog = "".join(f"| {name} | {feed_url(name.lower())} | {tier} | | |\n"
                          for name, tier in (("A", "一级"), ("B", "按篇过滤"), ("C", "二级")))
        text = "<p>正文第一段</p><p>跳转微信打开</p>"
        first = xml(entry(5, 1, body=text), entry(5, 2))
        self.client.get.side_effect = [first, xml(entry(6, 1, account="c", body=text)), first,
                                       xml(entry(5, 1, body=text.replace("</p>", "</p><p>补充</p>", 1)), entry(5, 2)),
                                       xml(entry(7, 1, account="b"))]

        def bodies():
            with read_database(self.directory) as db:
                return {(r["feed"], r["uid"]): (r["body"], r["run"])
                        for r in db.execute("SELECT * FROM channel_bodies")}

        with patch("my_ai_news.wechat.LIST") as sources:
            sources.read_text.return_value = catalog
            code, out, err = self.call("--channel", "wechat")
            self.assertEqual((code, err), (0, ""))
            self.assertEqual([c.args[0] for c in self.client.get.call_args_list], [feed_url("a"), feed_url("c")])
            self.assertNotIn("wechat/B", out)
            self.assertIn("正文取自订阅", out)
            self.assertEqual(out.count("1 篇订阅里没有正文"), 1)
            saved = bodies()
            self.assertEqual(saved.keys(), {("wechat/A", "abc:5:1"), ("wechat/C", "c:6:1")})
            self.assertEqual(saved["wechat/A", "abc:5:1"][0], "正文第一段")
            with read_database(self.directory) as db:
                self.assertNotIn("正文第一段", "".join(r[0] for r in db.execute("SELECT item FROM channel_entries")))
            # The same text keeps the run that first saw it. A revised text replaces it.
            self.call("--channel", "wechat", "--account", "A")
            self.assertEqual(bodies(), saved)
            self.call("--channel", "wechat", "--account", "A")
            body, run = bodies()["wechat/A", "abc:5:1"]
            self.assertEqual(body, "正文第一段\n补充")
            self.assertGreater(run, saved["wechat/A", "abc:5:1"][1])
            # Named explicitly, an account that waits for per-article judging can still be checked.
            self.assertEqual(self.call("--channel", "wechat", "--account", "B")[0], 0)
        self.assertEqual(self.client.get.call_args_list[-1].args[0], feed_url("b"))

    def test_wechat_hole_is_a_gap_but_the_feed_limit_is_not(self):
        from datetime import date
        from test_wechat import SOURCE as CATALOG, entry, xml
        from my_ai_news.shortlist import select

        self.client.get.side_effect = [xml(entry(9, 1), entry(8, 3), entry(8, 1), entry(5, 4), entry(5, 3))]
        with patch("my_ai_news.wechat.LIST") as sources:
            sources.read_text.return_value = CATALOG
            out = self.call("--channel", "wechat", "--account", "Sample")[1]
        self.assertIn("1 批有缺号", out)
        self.assertIn("最早一批只剩第 3、4 篇", out)
        with read_database(self.directory) as db:
            gap, = select(db, [], date(2026, 1, 3))["gaps"]
        self.assertIn("推送 8 本地只保留序号 1、3", gap["note"])

    def test_paper_date_checks_one_edition_and_reuses_ids_from_home(self):
        from my_ai_news.papers import URL
        from my_ai_news.shortlist import select

        args = ("--channel", "papers", "--papers-date")
        self.assertEqual(self.call(*args, "2999-01-01")[0], 1)
        self.assertEqual(self.call("--channel", "hn", "--papers-date", str(DAY))[0], 1)
        self.client.get.assert_not_called()
        self.client.get.return_value = page(paper())
        self.assertIn("首次入库 1", self.call("--channel", "papers")[1])
        self.assertIn("首次入库 0", self.call(*args, str(DAY))[1])
        self.assertIn("日期不一致", self.call(*args, "2026-02-01")[2])
        self.assertEqual([c.args for c in self.client.get.call_args_list],
                         [(URL,), (f"{URL}/date/{DAY}",), (URL + "/date/2026-02-01",)])
        with read_database(self.directory) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM paper_editions").fetchone()[0], 1)
            result = select(db, [], DAY, level="all")
            item, = result["items"]
            self.assertEqual(item["sources"][0]["via"], f"{URL}/date/{DAY}")
            self.assertEqual(result["gaps"][0]["day"], "2026-02-01")

    def test_bad_wechat_name_rejected_before_network_or_writing(self):
        self.assertEqual(self.call("--account", "Missing Account")[0], 1)
        self.assertEqual(self.call("--channel", "papers", "--account", "量子位")[0], 1)
        self.client.get.assert_not_called()
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_hn_preserves_individual_discussion_urls_and_refreshes_the_same_post(self):
        from test_discussions import DAY, result, story

        shared = "https://example.org/model/?utm_source=hn"
        a, b = [dict(story(n, shared), title="AI model") for n in [1, 2]]
        no_link = dict(story(3, None), title="Ask HN: AI?", story_text="Which agent do you use?<p>I&#x27;m on <i>two</i>.")
        log = dict(story(4, "https://example.org/changelog/"), title="Model")
        self.client.get.side_effect = [result(a, b, no_link, log), result(dict(a, points=105), b, no_link)]
        args = ("--channel", "hn", "--hn-date", str(DAY))
        self.assertIn("保留 3", self.call(*args)[1])
        self.assertIn("首次入库 0", self.call(*args)[1])
        self.assertTrue(all(c.args[0].startswith("https://hn.algolia.com/") for c in self.client.get.call_args_list))
        with read_database(self.directory) as db:
            a, b, c = [json.loads(r[0]) for r in db.execute("SELECT item FROM channel_entries ORDER BY uid")]
            self.assertEqual((a["url"], b["url"]), (shared, shared))
            self.assertEqual(a["metrics"]["points"], 105)
            self.assertNotEqual(a["via"], b["via"])
            self.assertEqual(c["url"], c["via"])
            # Only what the author wrote under the title is kept, as text. A bare link has nothing to keep.
            self.assertEqual([tuple(r) for r in db.execute("SELECT uid,body,run FROM channel_bodies")],
                             [("3", "Which agent do you use?\nI'm on two.", 1)])

    def test_hn_overlapping_recheck_keeps_the_good_day_if_the_other_failed(self):
        from datetime import datetime, timezone
        from my_ai_news.discussions import Discussion
        from my_ai_news.shortlist import select

        post = Discussion(11, datetime.now(timezone.utc), 60, 5, "", "Ask HN")
        with patch("my_ai_news.discussions.lookup", side_effect=[CollectionError("分页变化"), [post]]) as fetch:
            code, out, err = self.call("--channel", "hn")
        self.assertEqual(code, 1)
        self.assertIn("分页变化", err)
        self.assertIn("保留 1", out)
        first, second = [c.args[1] for c in fetch.call_args_list]
        self.assertEqual((first - second).days, 1)
        self.assertIn(str(first), err)
        with read_database(self.directory) as db:
            gap, = select(db, [], post.created.date())["gaps"]
            self.assertEqual((gap["feed"], gap["day"], gap["note"]), ("hn", str(first), "分页变化"))
            self.assertEqual(select(db, [], post.created.date(), since=post.created.date())["gaps"], [])
        with patch("my_ai_news.discussions.lookup", return_value=[post]):
            self.assertEqual(self.call("--channel", "hn", "--hn-date", str(first))[0], 0)
        with read_database(self.directory) as db:
            self.assertEqual(select(db, [], post.created.date())["gaps"], [])
        self.assertEqual(self.call("--channel", "hn", "--hn-date", "2999-01-01")[0], 1)
        self.assertEqual(self.call("--channel", "papers", "--hn-date", str(first))[0], 1)

    def test_hn_days_missed_since_the_last_runs_are_read_too_but_a_new_library_starts_with_two(self):
        from datetime import datetime, timedelta, timezone
        from my_ai_news.discussions import Discussion

        today = datetime.now(timezone.utc).date()
        post = Discussion(11, datetime.now(timezone.utc), 60, 5, "", "Ask HN")

        def days(*args):
            with patch("my_ai_news.discussions.lookup", return_value=[post]) as fetch:
                self.assertEqual(self.call("--channel", "hn", *args)[0], 0)
            return [(today - c.args[1]).days for c in fetch.call_args_list]

        self.assertEqual(days(), [1, 2])
        self.assertEqual(days("--hn-date", str(today - timedelta(days=6))), [6])
        self.assertEqual(days(), [1, 2, 3, 4, 5])
        self.assertEqual(days(), [1, 2])

    def test_interruption_is_visible_until_a_success_and_does_not_erase_last_entry(self):
        self.client.get.side_effect = [page(paper()), KeyboardInterrupt(), page(paper())]
        args = ("--channel", "papers")
        self.assertEqual(self.call(*args)[0], 0)
        with self.assertRaises(KeyboardInterrupt):
            self.call(*args)
        with read_database(self.directory) as db:
            self.assertEqual(db.execute("SELECT status FROM channel_runs WHERE id=2").fetchone()[0], "running")
            self.assertEqual(db.execute("SELECT last_run FROM channel_entries").fetchone()[0], 1)
        self.assertEqual(self.call(*args)[0], 0)
        with read_database(self.directory) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT status FROM channel_runs ORDER BY id")],
                             ["ok", "error", "ok"])
            self.assertEqual(tuple(db.execute("SELECT first_run,last_run FROM channel_entries").fetchone()),
                             (1, 3))

    def test_public_v2ex_topics_preserve_only_explicit_repository_links_and_post_time(self):
        thread = "https://www.v2ex.com/t/8"
        repo = "https://github.com/Team/Demo"
        body = "<p>做了个 Agent 工具<img src='a.png'></p>" + "".join(f'<a href="{url}">link</a>' for url in (
            repo, repo, repo + "/issues/9", repo + "/blob/main/CHANGELOG.md", "https://other.org"))
        post = dict(id=8, title="AI Agent", url=thread, created=1769904000, last_touched=1,
                    replies=0, deleted=0, node=dict(name="share"), content_rendered=body,
                    member=dict(username="private_user"))
        inputs = [[post], [dict(post, replies=5)], [], [post, post], [dict(post, deleted=1)],
                  [dict(post, url="https://example.org/t/8")], [dict(post, replies=True)],
                  [post, dict(post, id=9, url=thread[:-1] + "9", created=post["created"] + 1)]]
        self.client.get.side_effect = [json.dumps(x).encode() for x in inputs]
        args = ("--channel", "v2ex")
        self.assertIn("首次入库 1", self.call(*args)[1])
        self.assertIn("首次入库 0", self.call(*args)[1])
        for _ in inputs[2:]:
            self.assertEqual(self.call(*args)[0], 1)
        self.assertTrue(all(c.args == ("https://www.v2ex.com/api/topics/latest.json",)
                            for c in self.client.get.call_args_list))
        with read_database(self.directory) as db:
            row, = db.execute("SELECT * FROM channel_entries")
            self.assertNotIn("private_user", row["item"])
            item = json.loads(row["item"])
            self.assertEqual(item["published"], "2026-02-01T00:00:00+00:00")
            self.assertEqual(item["metrics"]["comments"], 5)
            self.assertEqual([r["kind"] for r in item["metrics"]["references"]], ["项目", "issue"])
            # The first post comes with the list. It is saved once and replies never are.
            self.assertEqual([tuple(r) for r in db.execute("SELECT uid,body,run FROM channel_bodies")],
                             [("8", "做了个 Agent 工具 [图片]\nlinklinklinklinklink", 1)])

    def test_invalid_batch_not_partially_recorded_and_changelogs_not_selected(self):
        self.client.get.return_value = page(paper())
        self.call("--channel", "papers")
        post = Signal("a", "Tool 2.0", "https://example.org/post")
        with database(self.directory) as db:
            for bad in [post, Signal("", "Title", post.url), Signal("b", "Article", "file:///etc/passwd")]:
                with self.assertRaises(CollectionError):
                    _record(db, "other", "now", Batch([post, bad]))
            self.assertEqual(db.execute("SELECT count(*) FROM channel_runs").fetchone()[0], 1)
            _record(db, "other", "now", Batch([post, Signal("log", "Release Notes", post.url),
                                               Signal("log2", "News", "https://example.org/changelog/")]))
            self.assertEqual([r[0] for r in db.execute("SELECT uid FROM channel_entries WHERE feed='other'")],
                             ["a"])

    def test_hf_blog_keeps_mixed_attribution_apart_and_skips_logs_and_suggestions(self):
        from test_hf_blog import article, listing

        self.client.get.return_value = listing([
            article("all", [True, True]), article("mixed", [True, False]),
            article("unknown", [True], numCoauthors=2), article("outside", [False]),
            article("news", [True], isHFChangelog=True), article("release-notes", [True])])
        code, out, _ = self.call("--channel", "hf-blog")
        self.assertEqual(code, 0)
        self.assertIn("1 篇作者均有 HF 标记", out)
        self.client.get.assert_called_once_with("https://huggingface.co/blog")
        with read_database(self.directory) as db:
            posts = [json.loads(r[0]) for r in db.execute("SELECT item FROM channel_entries ORDER BY rowid")]
            self.assertEqual([i["title"] for i in posts], ["all", "mixed", "unknown", "outside"])
            self.assertEqual([i["metrics"]["all_hf"] for i in posts], [True, False, False, False])

    def test_models_keep_original_links_and_stop_before_any_gated_selection(self):
        from test_models import NAMES, home, detail

        self.client.get.side_effect = [home(), detail(NAMES[0]), detail(NAMES[1], "quantized"),
                                       detail(NAMES[2], "adapter"), home().replace(b'"gated": false', b'"gated": true')]
        args = ("--channel", "models")
        self.assertIn("保留 3", self.call(*args)[1])
        self.assertIn("受限", self.call(*args)[2])
        self.assertEqual(self.client.get.call_count, 5)
        with read_database(self.directory) as db:
            items = [json.loads(r[0]) for r in db.execute("SELECT item FROM channel_entries ORDER BY rowid")]
            self.assertEqual([i["metrics"]["group"] for i in items], [NAMES[0], NAMES[0], NAMES[2]])
            self.assertEqual(len({i["url"] for i in items}), 3)

    def test_every_reading_of_a_board_is_kept_row_by_row_also_what_never_became_an_entry(self):
        from test_models import detail, home

        names = ("Lab/App", "Lab/Small", "Lab/Extension", "Lab/Gated", "Lab/Bare")

        def listed(*likes):
            rows = [dict(id=name, private=False, gated=False, likes=count, downloads=count * 10,
                         lastModified="2026-01-02T03:04:05.000Z", pipeline_tag="text-generation")
                    for name, count in zip(names, likes)]
            rows[3]["gated"] = "auto"
            rows[4] = dict(id=names[4], private=False, gated=False, likes="many", downloads=None)
            return rows

        pages = [detail(names[0]), detail(names[1], "quantized"), detail(names[2], "adapter")]
        self.client.get.side_effect = [home(names, models=listed(50, 40, 30, 20, 10)), *pages,
                                       home(names, models=listed(55, 40, 30, 20, 10)), *pages, b"<html/>"]
        args = ("--channel", "models")
        self.assertIn("首页 5 行的名次和读数另存", self.call(*args)[1])
        self.assertIn("首次入库 0", self.call(*args)[1])
        self.assertEqual(self.call(*args)[0], 1)  # A page that cannot be read leaves no reading behind.
        with read_database(self.directory) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM channel_entries").fetchone()[0], 3)
            runs = [r[0] for r in db.execute("SELECT id FROM channel_runs WHERE status='ok' ORDER BY id")]
            read = [[(r["uid"], r["rank"], json.loads(r["metrics"])) for r in db.execute(
                "SELECT * FROM channel_readings WHERE run=? ORDER BY rank", (run,))] for run in runs]
            self.assertEqual(db.execute("SELECT count(*) FROM channel_readings").fetchone()[0], 10)
            self.assertEqual([(uid, rank) for uid, rank, _ in read[0]], list(zip(names, range(1, 6))))
            self.assertEqual(read[0][0][2], dict(likes=50, downloads=500, modified="2026-01-02T03:04:05+00:00",
                                                 task="text-generation"))
            self.assertEqual(read[1][0][2]["likes"], 55)
            self.assertIs(read[0][3][2]["gated"], True)  # Listed with that said, and never opened.
            self.assertEqual(read[0][4][2], {})  # An odd value stays empty.

        # Anything that is not a board has an entry and nothing else. A board never keeps half a reading.
        with database(self.directory) as db:
            _record(db, "hn", "now", Batch([Signal("1", "Post", "https://example.org/post", metrics={"rank": 1})]))
            self.assertFalse(db.execute("SELECT 1 FROM channel_readings WHERE feed='hn'").fetchall())
            before = db.execute("SELECT count(*) FROM channel_readings").fetchone()[0]
            row = Signal("m", "Model", "https://example.org/m")
            for board in [(("m", 1, {}), ("m", 2, {})), (("", 1, {}),)]:
                with self.assertRaises(CollectionError):
                    _record(db, "models", "now", Batch([row], board=board))
            self.assertEqual(db.execute("SELECT count(*) FROM channel_readings").fetchone()[0], before)
            # A rank that is not a whole number stays in what the board said only.
            _record(db, "models", "now", Batch([row], board=(("m", "first", {"rank": "first"}),)))
            self.assertEqual(db.execute("SELECT rank, metrics FROM channel_readings ORDER BY run DESC").fetchone()[:],
                             (None, '{"rank": "first"}'))

    def test_after_days_without_a_search_snapshot_the_run_says_how_far_back_it_asked(self):
        from datetime import datetime, timedelta, timezone
        from test_github_search import api

        today = datetime.now(timezone.utc).date()
        with database(self.directory) as db, db:
            db.execute("INSERT INTO github_search(day, position, page, observed, total, pages, repo_id, repo, stars, "
                       "source) VALUES (?, 1, 1, 'then', 1, 1, 5, 'Old/Seen', 300, 'api')",
                       ((today - timedelta(days=3)).isoformat(),))
        old = {9: f"{today - timedelta(days=8)}T08:00:00Z"}
        self.client.get.side_effect = [api((5, "Old/Seen", 400), (9, "Left/Window", 150), day=today, created=old)]
        code, out, _ = self.call("--channel", "github", "--github", "search")
        self.assertEqual(code, 0)
        self.assertIn("今天第一次出现 1 个", out)
        self.assertIn("断档后把建库日期的范围往前多查了 2 天", out)
        self.assertIn(f"created%3A%3E{today - timedelta(days=9)}", self.client.get.call_args.args[0])
        with read_database(self.directory) as db:
            item, = (json.loads(r[0]) for r in db.execute("SELECT item FROM channel_entries"))
            self.assertEqual(item["title"], "Left/Window")
            self.assertIn(f"created%3A%3E{today - timedelta(days=9)}", item["via"])
