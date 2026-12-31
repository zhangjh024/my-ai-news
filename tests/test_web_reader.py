"""The reader is a client of the local, read-only news library."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase
from urllib.parse import parse_qs, urlsplit

from my_ai_news import community_body, gather, judge, news_chrome, news_text, reader_zh, web, web_overview
from my_ai_news.state import database, read_database


class ReaderTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        now = datetime.now().astimezone()
        self.today = now.date().isoformat()
        self.seen = now.isoformat()
        self.yesterday = (now - timedelta(days=1)).isoformat()

    def serve(self):
        server = self.enterContext(web.Reader(self.root, 0))
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        self.port = server.server_port

    def get(self, path, status=200, headers=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", path, headers=headers or {})
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(response.status, status, (path, body[:150]))
            self.assertIn("default-src 'self'", response.getheader("Content-Security-Policy"))
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.getheader("Content-Type").split(";")[0], body
        finally:
            conn.close()

    def test_shared_reader_shell_and_exact_allowlist(self):
        self.serve()
        for url, (name, mime) in web.ASSETS.items():
            self.assertEqual(self.get(url), (mime, (web.STATIC / name).read_bytes()))
        self.assertEqual({name for name, _ in web.ASSETS.values()}, {p.name for p in web.STATIC.iterdir()})
        reader = self.get("/?tab=events")[1]
        daily = self.get("/overview")[1]
        self.assertEqual(reader, daily)
        self.assertEqual(reader, self.get("/overview/?date=2024-02-29")[1])
        self.assertIn(b'id="feed"', reader)
        self.assertIn(b'id="metrics"', reader)
        self.assertIn(b'id="warning"', reader)
        self.assertLess(reader.index(b'id="rail"'), reader.index(b'id="overviewLink"'))
        self.assertLess(reader.index(b'id="overviewLink"'), reader.index(b'id="all"'))
        self.assertLess(reader.index(b'<main>'), reader.index(b'id="daily"'))
        for path in ("/index.html", "/../web.py", "/overview/%2e%2e/web.py", "/api/other", "/v2", "/papers.js"):
            self.get(path, 404)
        self.get("/", 403, {"Host": "other.example"})
        for site in ("cross-site", "same-site"):
            self.get("/api/overview", 403, {"Sec-Fetch-Site": site})
        mime, body = self.get("/api/overview?refresh=1")
        self.assertEqual(mime, "application/json")
        page = json.loads(body)
        self.assertFalse(page["has_db"])
        self.assertFalse(page["issues"] or page["items"])
        self.assertEqual(len(page["history"]), 14)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_offline_sample_is_a_fixed_download_and_leaves_the_library_empty(self):
        self.serve()
        mime, sample = self.get("/sample.html")
        self.assertEqual(mime, "text/html")
        self.assertEqual(sample, (Path(__file__).resolve().parents[1] / "docs/sample.html").read_bytes())
        self.assertIn("精选样例".encode(), sample)
        self.assertEqual(sample.count(b"<article "), 10)
        self.assertNotIn(b"<script", sample)
        self.assertNotIn(b"127.0.0.1", sample)
        self.get("/docs/sample.html", 404)
        self.get("/sample.html", 403, {"Host": "other.example"})
        self.assertFalse(json.loads(self.get("/api/overview")[1])["has_db"])
        self.assertEqual(list(self.root.iterdir()), [])

    def seed(self):
        with database(self.root) as db, db:
            db.executescript(gather._SCHEMA + news_text.SCHEMA + news_chrome.SCHEMA)
            db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                       "VALUES ('wechat/测试号',?,'ok',1,'','')", (self.seen,))
            row = dict(uid="a", title="刚入库", published=self.yesterday, url="https://example.org/a", metrics={})
            db.execute("INSERT INTO channel_entries VALUES ('wechat/测试号','a',?,1,1)", (json.dumps(row),))
            db.execute("INSERT INTO news_articles(key,site,url,first_seen,read_at,via,level,title,body) "
                       "VALUES ('b','bbc','https://example.org/b',?,?,'feed','只有开头','昨天入库','一段文字')",
                       (self.yesterday, self.yesterday))

    @contextmanager
    def chrome(self):
        try:
            from playwright.sync_api import Error, sync_playwright
        except ImportError:
            self.skipTest("本机没有安装 Playwright")
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="chrome")
            except Error as exc:
                if "not found" in str(exc) or "doesn't exist" in str(exc):
                    self.skipTest("本机没有安装 Chrome")
                raise
            try:
                yield browser
            finally:
                browser.close()

    def test_daily_landing_and_history_in_one_reader(self):
        self.seed()
        self.serve()
        origin = f"http://127.0.0.1:{self.port}"
        with self.chrome() as browser:
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            page.set_default_timeout(5000)
            page.goto(origin)
            page.wait_for_selector("#metrics .metric")
            self.assertEqual(page.url, origin + "/overview")
            start = page.evaluate("performance.timeOrigin")
            page.click("#backReading")
            page.click('#tabs [data-tab="raw"]')
            page.wait_for_selector("#articleScroll article")
            reading = page.url
            self.assertIn("id=", reading)
            page.click("#overviewLink")
            page.click("#prevDay")
            page.wait_for_selector('#distribution a[href*="@news"]')
            past = origin + "/overview?date=" + self.yesterday[:10]
            self.assertEqual(page.url, past)
            page.click('#distribution a[href*="@news"]')
            page.wait_for_selector("#articleScroll article")
            self.assertIn("date=" + self.yesterday[:10], page.url)
            self.assertIn("source=@news", page.url)
            page.click("#overviewLink")
            page.wait_for_selector("#metrics .metric")
            self.assertEqual(page.url, past)
            page.click("#backReading")
            page.wait_for_selector("#articleScroll article")
            self.assertEqual(page.url, reading)
            self.assertEqual(page.evaluate("performance.timeOrigin"), start)
            page.goto(origin)
            page.wait_for_selector("#articleScroll article")
            self.assertEqual(page.url, reading)

    def test_before_first_selection_only_the_preview_links_to_yesterday(self):
        self.seed()
        with database(self.root) as db, db:
            db.execute("UPDATE channel_runs SET observed=?", (self.yesterday,))
            db.execute("UPDATE news_articles SET first_seen=?,read_at=?", (self.seen, self.seen))
        with read_database(self.root) as db:
            post, = judge.materials(db, [], "2000-01-01", "2999-01-01", ["wechat"])
        with judge.screened(self.root) as db, db:
            result = dict(label="V", role="一手", subjects=[], what="昨日摘要", facts=[],
                          points_to=[], need_more=False, reason="保留理由")
            judge._store(db, judge._snapshot(post), judge.standard(), "human", "tester", self.yesterday, None, result)
        self.serve()
        data = json.loads(self.get("/api/overview")[1])
        self.assertEqual((data["history"][-1]["raw"], data["history"][-1]["selected"]), (1, 0))
        self.assertEqual((data["items"], data["digest"]), ([], []))
        self.assertFalse(data["download"])
        self.get("/api/overview?download=1", 400)
        yesterday = self.yesterday[:10]
        prior = json.loads(self.get("/api/overview?date=" + yesterday)[1])
        self.assertEqual(data["yesterday"], prior["digest"])
        self.assertFalse(prior["yesterday"])
        with self.chrome() as browser:
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.set_default_timeout(5000)
            page.goto(f"http://127.0.0.1:{self.port}/overview")
            page.wait_for_selector("#waitingToday")
            self.assertIn("昨日精选", page.locator("#priorityLabel").inner_text())
            self.assertEqual(page.locator("#overviewDate").input_value(), self.today)
            self.assertIn("days=1", page.locator("#waitingToday a").get_attribute("href"))
            self.assertIn("date=" + yesterday, page.locator("#allSelected").get_attribute("href"))
            page.click(".priorityLink")
            page.wait_for_selector("#articleScroll article")
            self.assertIn("date=" + yesterday, page.url)
            page.go_back()
            page.wait_for_selector("#waitingToday")
            self.assertEqual(page.locator("#overviewDate").input_value(), self.today)

    def test_seven_days_end_at_the_selected_day_and_use_collection_dates(self):
        self.seed()
        start = (datetime.fromisoformat(self.seen) - timedelta(days=6)).date().isoformat()
        with database(self.root) as db, db:
            for offset in (6, 7):
                stamp = (datetime.fromisoformat(self.seen) - timedelta(days=offset)).isoformat()
                run = db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                                 "VALUES ('wechat/测试号',?,'ok',1,'','')", (stamp,)).lastrowid
                slug = str(offset)
                item = dict(uid=slug, title="消息 " + slug, published=stamp,
                            url="https://example.org/" + slug, metrics={})
                db.execute("INSERT INTO channel_entries VALUES ('wechat/测试号',?,?,?,?)",
                           (slug, json.dumps(item), run, run))
        with read_database(self.root) as db:
            posts = list(judge.materials(db, [], "2000-01-01", "2999-01-01", ["wechat"]))
        with judge.screened(self.root) as db, db:
            for post in posts:
                result = dict(label="V", role="一手", subjects=[], what="本期摘要 " + post.uid, facts=[],
                              points_to=[], need_more=False, reason="保留理由")
                judge._store(db, judge._snapshot(post), judge.standard(), "human", "tester", self.seen, None, result)
        self.serve()
        self.assertEqual(json.loads(self.get("/api/overview")[1])["week_start"], start)
        mime, body = self.get("/api/overview?download=week")
        self.assertEqual(mime, "text/html")
        self.assertEqual(body.count(b"<article "), 2)
        self.assertIn("本期摘要 a", body.decode())
        self.assertIn("本期摘要 6", body.decode())
        self.assertNotIn("本期摘要 7", body.decode())
        older = self.get("/api/overview?download=week&date=" + start)[1].decode()
        self.assertIn("本期摘要 7", older)
        self.assertNotIn("本期摘要 a", older)
        self.get("/api/overview?download=week&date=2001-01-01", 400)

    def test_overview_picks_return_to_the_same_group_and_do_not_fetch_summaries(self):
        self.seed()
        with database(self.root) as db, db:
            for slug in "bcdef":
                row = dict(uid=slug, title="消息 " + slug, published=self.yesterday,
                           url="https://example.org/item/" + slug, metrics={})
                db.execute("INSERT INTO channel_entries VALUES ('wechat/测试号',?,?,1,1)", (slug, json.dumps(row)))
        with read_database(self.root) as db:
            materials = list(judge.materials(db, [], "2000-01-01", "2999-01-01", ["wechat"]))
        with judge.screened(self.root) as db, db:
            for post in materials:
                result = dict(label="V", role="一手", subjects=[], what="摘要 " + post.uid,
                              facts=[], points_to=[], need_more=False, reason="保留理由")
                judge._store(db, judge._snapshot(post), judge.standard(), "human", "tester", self.seen, None, result)
        self.serve()
        origin = f"http://127.0.0.1:{self.port}"
        with self.chrome() as browser:
            page = browser.new_page(viewport={"width": 320, "height": 690})
            page.set_default_timeout(5000)
            seen = []
            page.on("request", lambda request: seen.append(request.url) if "/api/item" in request.url else None)
            page.goto(origin + "/overview")
            page.wait_for_selector("[data-pick=digest][aria-pressed=true]")
            self.assertTrue(page.locator("[data-pick=tools]").is_hidden())
            self.assertTrue(page.locator("#saveWeek").is_hidden())
            self.assertEqual(page.locator(".priorityLink").count(), 5)
            recent = page.locator("#recentPreview")
            self.assertTrue(recent.is_hidden())
            page.set_viewport_size({"width": 1366, "height": 820})
            self.assertTrue(recent.is_visible())
            extra = recent.locator(".recentLink").evaluate("a => a.href")
            self.assertTrue(recent.locator("time").get_attribute("datetime"))
            self.assertNotIn(extra, page.locator(".priorityLink").evaluate_all("links => links.map(a => a.href)"))
            page.click("[data-pick=recent]")
            self.assertTrue(recent.is_hidden())
            page.set_viewport_size({"width": 320, "height": 690})
            self.assertIn("入选", page.locator("#priority time").first.inner_text())
            first = page.locator(".priorityLink").evaluate_all("links => links.map(a => a.href)")
            self.assertEqual(len(first), 5)
            page.click("#nextPicks")
            self.assertEqual(page.locator(".priorityLink").count(), 1)
            self.assertNotIn(page.locator(".priorityLink").evaluate("a => a.href"), first)
            self.assertIn("入选", page.locator("#priority time").inner_text())
            self.assertTrue(page.locator("#savePicks").is_hidden())
            page.click("[data-pick=items]")
            self.assertTrue(page.locator("#nextPicks").is_hidden())
            self.assertNotIn("tab=events", page.locator(".priorityLink").first.get_attribute("href"))
            page.click("[data-pick=digest]")
            self.assertFalse(page.locator("#priority .pickSource").count())
            page.click("#summaries")
            self.assertEqual(page.locator(".pickSummary").count(), 5)
            self.assertEqual(page.locator("#priority .pickSource").count(), 5)
            self.assertFalse(page.locator("#priority a a").count())
            yesterday = datetime.fromisoformat(self.yesterday).strftime("%m/%d")
            self.assertIn(yesterday, page.locator(".pickDate").first.inner_text())
            page.click("#nextPicks")
            self.assertEqual(page.locator(".pickRank").inner_text(), "06")
            self.assertEqual(page.locator(".priorityLink").evaluate("a => a.href"), extra)
            self.assertTrue(page.locator(".priorityLink").evaluate("a => document.activeElement === a"))
            link = page.locator(".pickSource")
            self.assertEqual(link.get_attribute("rel"), "noopener noreferrer")
            self.assertTrue(link.get_attribute("href").startswith("https://example.org/"))
            self.assertFalse(seen)
            with page.expect_download() as saved:
                page.click("#savePicks")
            self.assertEqual(saved.value.suggested_filename, "my-ai-news-" + self.today + ".html")
            digest = saved.value.path().read_text()
            self.assertEqual(digest.count("<article "), 6)
            self.assertIn("摘要 a", digest)
            self.assertIn(yesterday, digest)
            self.assertNotIn(origin, digest)
            self.assertNotIn("保留理由", digest)
            page.click(".priorityLink")
            page.wait_for_selector("#articleScroll article")
            self.assertIn("tab=events", page.url)
            page.go_back()
            page.wait_for_selector(".pickSummary")
            self.assertEqual(page.locator(".pickRank").inner_text(), "06")
            page.set_viewport_size({"width": 1366, "height": 820})
            links = recent.locator(".recentLink")
            self.assertEqual(links.count(), 3)
            self.assertNotIn(extra, links.evaluate_all("links => links.map(a => a.href)"))
            target = links.first.evaluate("a => a.href")
            links.first.click()
            page.wait_for_selector("#articleScroll article")
            self.assertEqual(parse_qs(urlsplit(page.url).query), parse_qs(urlsplit(target).query))
            page.go_back()
            page.wait_for_selector("#recentPreview .recentLink")
            self.assertEqual(page.locator(".pickRank").inner_text(), "06")

    def test_news_listing_links_keep_pages_and_distinguish_feeds(self):
        company = "https://www.ft.com/companies"
        feeds = "https://rss.nytimes.com/services/xml/rss/nyt/"
        ft = news_chrome.Candidate("ft", "https://www.ft.com/content/example", "公司报道", self.seen,
                                   self.today, "listing", sources=[
                                       ["公司", company], ["companies", company],
                                       ["companies", company + "?page=2"], ["科技", "https://www.ft.com/technology?page=3"]])
        nyt = news_chrome.Candidate("nyt", "https://www.nytimes.com/2025/01/02/example.html", "科技报道",
                                    self.seen, self.today, "listing", sources=[
                                        ["官方订阅", feeds + k + ".xml"] for k in ("Technology", "Business", "NYRegion")])
        with database(self.root) as db:
            news_chrome.ingest(db, [ft, nyt])
        self.serve()
        with self.chrome() as browser:
            page = browser.new_page(viewport={"width": 320, "height": 568})
            page.set_default_timeout(5000)
            for item, labels in ((ft, ["公司", "公司 第2页", "科技"]), (nyt, ["科技订阅", "商业订阅", "纽约本地订阅"])):
                page.goto(f"http://127.0.0.1:{self.port}/?tab=raw&days=all&id={item.id}")
                links = page.locator("article .articleBlock .textLinks a")
                links.first.wait_for()
                self.assertEqual(links.all_inner_texts(), labels)
                heading = page.locator("article .articleBlock:has(.textLinks a) h2")
                self.assertEqual(heading.inner_text(), "浏览器补采" if item is ft else "官方订阅补采")
                self.assertEqual(links.evaluate_all("xs => xs.map(a => a.href)"),
                                 list(dict.fromkeys(url for _, url in item.sources)))
                if item is ft:
                    self.assertIn("companies", links.first.get_attribute("title"))
                    self.assertEqual(links.last.get_attribute("aria-label"), "科技 第3页")

    def test_a_search_can_find_the_translation_behind_an_editorial_headline(self):
        self.seed()
        title = "An assistant in Flow"
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET title=? WHERE key='b'", (title,))
        item = judge.item_id("news/bbc", "b")
        reader_zh.save_cache(self.root, {reader_zh.fingerprint(title): "流程里的助手"})
        brief = dict(digest=reader_zh.brief_digest(web.Library(self.root).entries[item].detail),
                     title_zh="Flow 新增助手", summary_zh="帮用户制作视频", model="test")
        (self.root / reader_zh.BRIEFS).write_text(json.dumps({item: brief}), encoding="utf-8")
        self.serve()
        url = f"http://127.0.0.1:{self.port}/?tab=raw&days=all&id={item}&q="
        with self.chrome() as browser:
            page = browser.new_page()
            page.set_default_timeout(5000)
            for term in ("流程", "助手"):
                page.goto(url + term)
                page.wait_for_selector("article .itemContent")
                self.assertEqual(page.locator("article h1").inner_text(), "Flow 新增助手")
                hint = page.locator("article summary").filter(has_text="标题译文")
                if term == "流程":
                    self.assertNotIn("流程里的助手", page.locator("article").inner_text())
                    hint.click()
                    self.assertIn("流程里的助手", page.locator("article").inner_text())
                    self.assertIn(title, hint.locator("..").inner_text())
                else:
                    self.assertEqual(hint.count(), 0)

    def test_search_marks_the_paper_tab_and_the_fold_with_the_quote(self):
        self.seed()
        item = judge.item_id("news/bbc", "b")
        detail = web.Library(self.root).entries[item].detail
        detail.update(paper=dict(id="2601.11111", types=["B"]),
                      screening=dict(summary="概括", quote=detail["body"]),
                      analysis=dict(takeaway="结论", findings=[], applications=[]))
        self.serve()
        with self.chrome() as browser:
            page = browser.new_page(viewport={"width": 320, "height": 568})
            page.set_default_timeout(5000)
            page.route("**/api/item?*", lambda route: route.fulfill(json=detail))
            page.goto(f"http://127.0.0.1:{self.port}/?tab=raw&days=all&id={item}&q=一段文字")
            tab = page.locator(".paperTabs button").filter(has_text="初筛")
            self.assertEqual(tab.locator(".tag").inner_text(), "匹配")
            self.assertEqual(tab.get_attribute("aria-pressed"), "false")
            tab.click()
            hint = page.locator(".paperPanel summary").filter(has_text="含搜索词")
            self.assertNotIn("一段文字", page.locator(".paperPanel").inner_text())
            hint.press("Enter")
            self.assertIn("一段文字", page.locator(".paperPanel").inner_text())
            page.locator(".paperTabs button").first.click()
            tab.click()
            self.assertIn("一段文字", page.locator(".paperPanel").inner_text())

    def test_paper_search_explains_a_number_and_the_repository_in_the_detail(self):
        self.seed()
        pid = "2601.11111"
        paper = dict(uid=pid, title="Interface benchmark", url=f"https://huggingface.co/papers/{pid}",
                     published=self.yesterday, summary="Results.", metrics=dict(
                         rank=1, listed=self.today, repo="lab/benchmark", stars=1241, votes=2456))
        with database(self.root) as db, db:
            run = db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                             "VALUES ('papers',?,'ok',1,'','')", (self.seen,)).lastrowid
            db.execute("INSERT INTO channel_entries VALUES ('papers',?,?,?,?)",
                       (pid, json.dumps(paper), run, run))
        self.serve()
        query = "2601.11111+lab/benchmark+1241+2456"
        matches = json.loads(self.get(f"/api/feed?tab=raw&q={query}")[1])["items"]
        self.assertEqual(len(matches), 1)
        with self.chrome() as browser:
            page = browser.new_page(viewport={"width": 320, "height": 568})
            page.set_default_timeout(5000)
            page.goto(f"http://127.0.0.1:{self.port}/?tab=raw&days=all&id={matches[0]['id']}&q={query}")
            page.wait_for_selector("article .paperPanel")
            text = page.locator("article").inner_text()
            for hint in ("arXiv 编号 · 2601.11111", "GitHub 仓库 · lab/benchmark",
                         "GitHub 星数 · 1241", "HF 票数 · 2456"):
                self.assertIn(hint, text)

    def test_post_keeps_markdown_text_and_links_only_the_destination(self):
        self.seed()
        feed, uid = "reddit/ClaudeAI", "abc123"
        url = f"https://www.reddit.com/r/ClaudeAI/comments/{uid}/"
        repo = "https://github.com/example/illustrate"
        doc = "https://example.org/Guide_(v2)?lang=en&n=1#usage"
        plain = "https://example.org/api#read(int)"
        body = (f"[{repo}]({repo}) [https://other.example/path]({doc}). {plain} "
                "[<b>text</b>](https://name@example.org/a) [file](file:///tmp/abc)")
        with database(self.root) as db, db:
            run = db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                             "VALUES (?,?,'ok',1,'','')", (feed, self.seen)).lastrowid
            row = dict(uid=uid, title="Two references", published=self.seen, url=url, via=url, metrics={})
            db.execute("INSERT INTO channel_entries VALUES (?,?,?,?,?)", (feed, uid, json.dumps(row), run, run))
            db.execute("INSERT INTO channel_bodies VALUES (?,?,?,?)", (feed, uid, body, run))
        self.serve()
        with self.chrome() as browser:
            page = browser.new_page(viewport={"width": 320, "height": 568})
            page.set_default_timeout(5000)
            page.goto(f"http://127.0.0.1:{self.port}/?tab=raw&days=all&id={judge.item_id(feed, uid)}")
            text = page.locator("article .bodyCopy")
            self.assertEqual(text.text_content(), body)
            self.assertEqual(text.locator("b").count(), 0)
            links = text.locator("a").evaluate_all("xs => xs.map(x => [x.textContent, x.href, x.rel, x.target])")
            self.assertEqual(links, [[u, u, "noopener noreferrer", "_blank"] for u in (repo, doc, plain)])

    def test_saved_reddit_post_links_only_explicit_targets_and_keeps_linked_articles_plain(self):
        self.seed()
        feed = "reddit/ClaudeAI"
        paper = "https://example.org/paper"
        body = ("x" * judge.LIMIT + "\nhttps://example.org/raw\n"
                "`[code](https://example.org/inline)`\n~~~\n[code](https://example.org/block)\n~~~\n"
                f"[[1234] Paper]({paper}) ![image](https://example.org/image)")
        with database(self.root) as db, db:
            run = db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                             "VALUES (?,?,'ok',1,'','')", (feed, self.seen)).lastrowid
            for uid in ("post", "article"):
                thread = f"https://www.reddit.com/r/ClaudeAI/comments/{uid}/"
                row = dict(uid=uid, title=uid, published=self.seen, via=thread, metrics={},
                           url=thread if uid == "post" else "https://example.org/report")
                db.execute("INSERT INTO channel_entries VALUES (?,?,?,?,?)", (feed, uid, json.dumps(row), run, run))
            db.execute("INSERT INTO channel_bodies VALUES (?,?,?,?)", (feed, "post", body, run))
        with read_database(self.root) as db:
            article = next(m for m in judge.materials(db, [], "2000-01-01", "2999-01-01", ["reddit"])
                           if m.uid == "article")
        community_body.save(self.root, [(article, article.url, self.seen, "原文", body)])
        self.serve()
        with self.chrome() as browser:
            page = browser.new_page()
            page.set_default_timeout(5000)
            for uid, expected in (("post", [paper]), ("article", [])):
                page.goto(f"http://127.0.0.1:{self.port}/?tab=raw&days=all&id={judge.item_id(feed, uid)}")
                page.wait_for_selector("article .bodyCopy")
                self.assertIn(paper, page.locator("article .bodyCopy").text_content())
                self.assertEqual(page.locator("article .bodyCopy a").evaluate_all("xs => xs.map(a => a.href)"),
                                 expected)

    def test_feed_code_stays_text_and_a_search_reaches_the_end_of_the_line(self):
        from unittest.mock import Mock
        from my_ai_news import catalog, state

        source = next(s for s in catalog.load() if s.id == "pydantic-articles")
        snippet = "if a < b:\n    " + " " * 62 + "needle('<img src=x>')"
        client = Mock()
        client.get.return_value = f"""<rss xmlns:c="http://purl.org/rss/1.0/modules/content/"><channel>
            <item><title>Guide</title><link>/articles/test</link><description>Summary</description>
            <category>MCP</category><pubDate>{self.today}</pubDate><c:encoded><![CDATA[
            <p>{"Details " * 120}</p><pre><code>{snippet.replace("<", "&lt;")}</code></pre>
            <table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>
            ]]></c:encoded></item></channel></rss>""".encode()
        with database(self.root) as db:
            state.update(db, source, client, self.seen)
        self.serve()
        row, = json.loads(self.get("/api/feed?tab=raw&q=needle")[1])["items"]
        with self.chrome() as browser:
            page = browser.new_page(viewport={"width": 320, "height": 568}, reduced_motion="reduce")
            page.set_default_timeout(5000)
            page.goto(f"http://127.0.0.1:{self.port}/?tab=raw&days=all&q=needle&id={row['id']}")
            page.locator(".matchJump").click()
            self.assertEqual(page.locator(".feedCode code").text_content(), snippet)
            self.assertEqual(page.locator(".feedCode img").count(), 0)
            self.assertEqual(page.locator(".bodyTable td").all_text_contents(), ["1", "2"])
            self.assertTrue(page.evaluate("""() => {
                const hit = [...CSS.highlights.get('article-matches')][0];
                const r = hit.getBoundingClientRect();
                return hit.startContainer.parentElement.contains(document.elementFromPoint(r.x + 1, r.y + 1));
            }"""))

    def test_jump_to_a_search_hit_deep_in_one_paragraph(self):
        self.seed()
        with database(self.root) as db, db:
            body = "首段 " + "长文中的一句话。" * 300 + "needle " + "后续内容。" * 80
            db.execute("UPDATE news_articles SET body=? WHERE key='b'", (body,))
        self.serve()
        rows = json.loads(self.get("/api/feed?tab=raw&q=needle")[1])["items"]
        url = f"http://127.0.0.1:{self.port}/?tab=raw&days=all&id={rows[0]['id']}"
        with self.chrome() as browser:
            page = browser.new_page(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
            page.set_default_timeout(5000)
            page.goto(url + "&q=needle")
            jump = page.wait_for_selector(".matchJump")
            before = page.url
            visible = """() => {
                const hit = [...CSS.highlights.get('article-matches')][0];
                const r = hit.getClientRects()[0];
                return hit.startContainer.parentElement.contains(document.elementFromPoint(r.x + 1, r.y + 1));
            }"""
            self.assertFalse(page.evaluate(visible))
            jump.click()
            self.assertTrue(page.evaluate(visible))
            self.assertEqual(page.url, before)
            page.goto(url)
            page.wait_for_selector("article .itemContent")
            self.assertEqual(page.locator(".matchJump").count(), 0)

    def test_repository_and_purpose_remain_separate_in_the_list_and_event(self):
        from my_ai_news import github_review

        name = "Example/" + "long-project-name-" * 3 + "editor"
        signal = gather.Signal("id:2", name, "https://github.com/" + name, summary="An editor",
                               metrics=dict(repo=name, repo_id=2, observed=self.seen))
        with database(self.root) as db, db:
            db.executescript(gather._SCHEMA)
            gather._record(db, "github-search", self.seen, gather.Batch([signal]))
        with read_database(self.root) as db:
            row, = judge.materials(db, [], "2000-01-01", "2999-01-01", ["github"])
        with judge.screened(self.root) as db, db:
            db.execute(github_review.ANALYSIS)
            n = judge._store(db, judge._snapshot(row), judge.standard(), "model", "test", self.seen, None,
                             dict(label="V", role="一手", subjects=[], what="编辑代码", facts=[], points_to=[],
                                  need_more=False, reason="保留"))
            db.execute("INSERT INTO github_analysis VALUES (?, ?, ?)", (n, "AI 应用与工具", "代码编辑器"))
        self.serve()
        with self.chrome() as browser:
            page = browser.new_page(viewport={"width": 320, "height": 568}, reduced_motion="reduce")
            page.set_default_timeout(5000)
            url = f"http://127.0.0.1:{self.port}/?days=all&source=%40github&tab="
            card = page.locator("#rows .entry")
            for tab in ("raw", "screened", "events"):
                page.goto(url + tab)
                self.assertEqual(card.locator(".entryTitle").inner_text(), "代码编辑器")
                self.assertEqual(card.locator(".repository").inner_text(), name)
                self.assertEqual(card.locator(".sourceName").text_content(), "GitHub 搜索")
                self.assertTrue(card.evaluate("e => e.scrollWidth <= e.clientWidth + 1"))
            card.click()
            self.assertEqual(page.locator("article .member .repository").inner_text(), name)
            page.evaluate("localStorage.setItem('my-ai-news:v2:language', JSON.stringify('original'))")
            page.goto(url + "raw")
            self.assertEqual(card.locator(".entryTitle").inner_text(), name)
            self.assertEqual(card.locator(".repository").count(), 0)

    def test_locate_the_saved_project_spelling_without_linking_the_query(self):
        self.seed()
        original, query = "http://github.com/Team/Tool", "https://github.com/team/tool.git"
        with database(self.root) as db, db:
            body = "一段介绍文字。" * 450 + " 文末引用 " + original + "。"
            db.execute("UPDATE news_articles SET body=? WHERE key='b'", (body,))
        self.serve()
        row, = json.loads(self.get("/api/feed?tab=raw&q=" + query)[1])["items"]
        with self.chrome() as browser:
            page = browser.new_page(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
            page.set_default_timeout(5000)
            url = f"http://127.0.0.1:{self.port}/?tab=raw&days=all&id={row['id']}"
            page.goto(url)
            links = page.locator('article a[href*="github.com"]')
            self.assertEqual(links.first.get_attribute("href"), original)
            page.goto(url + "&q=" + query)
            page.locator(".matchJump").click()
            self.assertEqual(page.evaluate("[...CSS.highlights.get('article-matches')][0].toString()"), original)
            self.assertEqual(links.count(), 1)
            self.assertEqual(links.first.get_attribute("href"), original)

    def test_pagination_detects_a_changed_index_even_when_count_and_newest_time_are_unchanged(self):
        self.seed()
        self.serve()
        before = json.loads(self.get("/api/feed?tab=raw")[1])
        same = json.loads(self.get("/api/feed?tab=raw&offset=1")[1])
        self.assertEqual(before["revision"], same["revision"])
        refreshed = json.loads(self.get("/api/feed?tab=raw&refresh=1")[1])
        self.assertEqual(before["revision"], refreshed["revision"])
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET title='修改后的标题' WHERE key='b'")
        after = json.loads(self.get("/api/feed?tab=raw")[1])
        self.assertEqual((before["matched"], before["latest"]), (after["matched"], after["latest"]))
        self.assertNotEqual(before["revision"], after["revision"])
        self.assertIn("修改后的标题", {item["title"] for item in after["items"]})

    def test_a_judgment_alone_invalidates_the_live_marker_and_hard_matches_stay_eligible(self):
        self.seed()
        with database(self.root) as raw, raw:
            raw.execute("INSERT INTO news_articles(key,site,url,first_seen,read_at,via,level,title,body) "
                        "VALUES ('c','bbc','https://example.org/b',?,?,'feed','只有开头','同一报道','开头')",
                        (self.yesterday, self.yesterday))
        with read_database(self.root) as raw:
            rows = list(judge.materials(raw, [], "2000-01-01", "2999-01-01", ["news"]))
        self.serve()
        initial = json.loads(self.get("/api/feed?tab=screened")[1])
        self.assertEqual(json.loads(self.get("/api/revision")[1]), dict(marker=initial["marker"]))
        self.get("/api/revision", 403, {"Sec-Fetch-Site": "cross-site"})
        with judge.screened(self.root) as db, db:
            for item in rows:
                judge._store(db, judge._snapshot(item), judge.standard(), "human", "test", self.seen, None,
                             dict(label="V", role="一手", subjects=[], what="入选", facts=[], points_to=[],
                                  need_more=False, reason="保留"))
        marker = json.loads(self.get("/api/revision")[1])["marker"]
        self.assertNotEqual(marker, initial["marker"])
        page = json.loads(self.get("/api/feed?tab=events")[1])
        self.assertEqual(page["marker"], marker)
        event, = page["items"]
        self.assertTrue(event["pending"])
        self.assertEqual(event["count"], 2)
        self.assertEqual(json.loads(self.get("/api/feed?tab=screened")[1])["matched"], 1)
        self.assertEqual(json.loads(self.get("/api/feed?tab=screened&source=news/bbc")[1])["matched"], 2)
        self.assertEqual(json.loads(self.get("/api/feed?tab=raw&source=news/bbc")[1])["matched"], 2)
        for item in rows:
            self.assertEqual(json.loads(self.get("/api/item?id=event:i" + item.id)[1])["id"], event["id"])
        with judge.screened(self.root, create=False) as db:
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='event_items'").fetchone())

    def test_only_unchanged_cards_reuse_rendered_data_and_the_old_page_stays_intact(self):
        self.seed()
        with read_database(self.root) as raw:
            item, = list(judge.materials(raw, [], "2000-01-01", "2999-01-01", ["news"]))
        other = judge.item_id("wechat/测试号", "a")
        before = web.Library(self.root, raw_marker="same")
        with judge.screened(self.root) as db, db:
            judge._store(db, judge._snapshot(item), judge.standard(), "human", "test", self.seen, None,
                         dict(label="V", role="一手", subjects=[], what="入选", facts=[], points_to=[],
                              need_more=False, reason="保留"))
        after = web.Library(self.root, previous=before, raw_marker="same")
        self.assertTrue(after.same_pages(web.Library(self.root)))
        self.assertEqual(before.entries[item.id].info["label"], "")
        self.assertEqual(after.entries[item.id].info["label"], "V")
        self.assertIsNot(before.entries[other], after.entries[other])
        self.assertIs(before.entries[other].detail, after.entries[other].detail)
        self.assertIsNot(before.entries[item.id].detail, after.entries[item.id].detail)
        self.assertEqual(before.told, {})
        self.assertTrue(after.told)

    def test_a_later_verdict_reuses_raw_material_but_body_edits_and_manual_refresh_replace_it(self):
        self.seed()
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET dek='原有导语' WHERE key='b'")
        with web.Reader(self.root, 0) as server:
            first = server.library()
            with judge.screened(self.root) as db, db:
                db.execute("CREATE TABLE extra_test (entry TEXT)")
            second = server.library()
            self.assertIs(first.records, second.records)
            self.assertTrue(first.same_pages(second))
            self.assertTrue(second.same_pages(web.Library(self.root)))
            self.assertIsNot(server.library(refresh=True).records, second.records)
            with database(self.root) as db, db:
                db.execute("UPDATE news_articles SET body='补上的正文' WHERE key='b'")
            third = server.library()
            self.assertFalse(first.same_pages(third))
            self.assertTrue(third.same_pages(web.Library(self.root)))

    def test_raw_updates_reuse_only_cards_with_the_same_metrics_text_and_browser_notes(self):
        self.seed()
        post, article = judge.item_id("wechat/测试号", "a"), judge.item_id("news/bbc", "b")
        first = web.Library(self.root, raw_marker="one")
        with database(self.root) as db, db:
            db.execute("UPDATE channel_entries SET item=json_set(item,'$.metrics.likes',42) WHERE uid='a'")
        second = web.Library(self.root, previous=first, raw_marker="two")
        self.assertIs(second.entries[article].detail, first.entries[article].detail)
        self.assertEqual(second.entries[post].info["heat"]["likes"], 42)
        self.assertNotIn("likes", first.entries[post].info["heat"])
        self.assertTrue(second.same_pages(web.Library(self.root)))
        with database(self.root) as db, db:
            db.execute("INSERT INTO news_chrome VALUES ('b','[]',?,'','','浏览器核实后的标题','','')", (self.seen,))
        third = web.Library(self.root, previous=second, raw_marker="three")
        self.assertEqual(third.entries[article].detail["zh_title"], "浏览器核实后的标题")
        self.assertNotIn("zh_title", second.entries[article].detail)
        self.assertIs(third.entries[post].detail, second.entries[post].detail)
        self.assertTrue(third.same_pages(web.Library(self.root)))

    def test_new_or_removed_translations_and_briefs_only_replace_affected_entries(self):
        self.seed()
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET title='A news story', body='BBC article lead' WHERE key='b'")
        post, article = judge.item_id("wechat/测试号", "a"), judge.item_id("news/bbc", "b")
        first = web.Library(self.root, raw_marker="same")
        reader_zh.save_cache(self.root, {reader_zh.fingerprint("BBC article lead"): "导语译文"})
        second = web.Library(self.root, previous=first, raw_marker="same")
        self.assertEqual(second.entries[article].info["zh_preview"], "导语译文")
        self.assertIs(second.entries[post].detail, first.entries[post].detail)
        brief = dict(digest=reader_zh.brief_digest(second.entries[post].detail),
                     title_zh="提炼标题", summary_zh="提炼内容", model="test")
        (self.root / reader_zh.BRIEFS).write_text(json.dumps({post: brief}), encoding="utf-8")
        third = web.Library(self.root, previous=second, raw_marker="same")
        self.assertIs(third.entries[article].detail, second.entries[article].detail)
        self.assertEqual(third.entries[post].info["brief"]["title_zh"], "提炼标题")
        (self.root / reader_zh.BRIEFS).unlink()
        reader_zh.save_cache(self.root, {})
        last = web.Library(self.root, previous=third, raw_marker="same")
        self.assertTrue(last.same_pages(first))
        self.assertTrue(last.same_pages(web.Library(self.root)))

    def test_automatic_refresh_coalesces_raw_writes_but_screening_bypasses_the_wait(self):
        self.seed()
        with web.Reader(self.root, 0) as server:
            before = server.library().marker
            with database(self.root) as db, db:
                db.execute("UPDATE news_articles SET title='有新原始数据' WHERE key='b'")
            self.assertEqual(server.marker(automatic=True), before)
            self.assertNotEqual(server.marker(), before)
            with judge.screened(self.root) as db, db:
                db.execute("CREATE TABLE extra_test (entry TEXT)")
            self.assertNotEqual(server.marker(automatic=True), before)
            self.assertEqual(server.marker(automatic=True), server.library().marker)

    def test_real_feed_matches_today_and_does_not_mistake_pending_items_for_ready_events(self):
        self.seed()
        with read_database(self.root) as db:
            post, = judge.materials(db, [], "2000-01-01", "2999-01-01", ["wechat"])
        result = dict(label="V", role="一手", subjects=[], what="今日摘要", facts=[], points_to=[],
                      need_more=False, reason="保留理由")
        with judge.screened(self.root) as db, db:
            judge._store(db, judge._snapshot(post), judge.standard(), "human", "tester", self.seen, None, result)
        before = {p:p.read_bytes() for p in self.root.glob("*.sqlite3")}
        self.serve()
        daily = json.loads(self.get("/api/overview")[1])
        self.assertEqual(daily["history"][-1], dict(day=self.today, raw=1, judged=1, selected=1,
                                                     ready=0, pending=1, multiple=0))
        self.assertEqual(daily["history"][-2]["raw"], 1)
        self.assertEqual(sum(s["raw"] for s in daily["sources"]), 1)
        self.assertEqual([s["key"] for s in daily["sources"] if s["count"]], ["@wechat"])
        feed = json.loads(self.get("/api/feed?tab=screened&start=" + self.today)[1])
        self.assertEqual(daily["items"], feed["items"])
        events = json.loads(self.get("/api/feed?tab=events&start=" + self.today)[1])
        self.assertEqual(daily["digest"], events["items"])
        self.assertEqual(daily["primary"][events["items"][0]["id"]]["url"], "https://example.org/a")
        self.assertEqual(daily["recent"][0]["id"], events["items"][0]["id"])
        self.assertEqual(datetime.fromisoformat(daily["recent"][0]["selected_at"]), datetime.fromisoformat(self.seen))
        self.assertTrue(daily["digest"][0]["pending"])
        self.assertFalse(daily["tools"])
        article = json.loads(self.get("/api/item?id=" + feed["items"][0]["id"])[1])
        self.assertEqual(article["review"]["reason"], "保留理由")
        for kind, size in (("ready", 0), ("multiple", 0), ("pending", 1)):
            page = json.loads(self.get("/api/feed?tab=events&event_kind=" + kind)[1])
            self.assertEqual(page["matched"], size)
        self.assertEqual(before, {p:p.read_bytes() for p in self.root.glob("*.sqlite3")})

    def test_overview_date_moves_the_full_window_and_links_to_the_same_feed(self):
        self.seed()
        # At local midnight the UTC day can still be the previous day.
        seen = datetime(2024, 2, 29, 0, 5).astimezone(timezone.utc).isoformat()
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET first_seen=? WHERE key='b'", (seen,))
        with read_database(self.root) as db:
            article, = judge.materials(db, [], "2000-01-01", "2999-01-01", ["news"])
        with judge.screened(self.root) as db, db:
            judge._store(db, judge._snapshot(article), judge.standard(), "human", "tester", self.seen, None,
                         dict(label="V", role="一手", subjects=[], what="后来入选", facts=[], points_to=[],
                              need_more=False, reason="保留"))
        self.serve()
        daily = json.loads(self.get("/api/overview?date=2024-02-29&refresh=1")[1])
        self.assertEqual(len(daily["history"]), 14)
        self.assertEqual(daily["history"][0]["day"], "2024-02-16")
        self.assertEqual(daily["history"][-1], dict(day="2024-02-29", raw=1, judged=1, selected=1,
                                                    ready=0, pending=1, multiple=0))
        self.assertEqual(daily["latest"], seen)
        self.assertEqual([(s["key"], s["count"]) for s in daily["sources"] if s["raw"]], [("@news", 1)])
        feed = json.loads(self.get("/api/feed?tab=screened&start=2024-02-29&end=2024-02-29")[1])
        self.assertEqual(daily["items"], feed["items"])
        self.assertEqual(daily["tree"], feed["tree"])
        self.assertEqual(daily["counts"], feed["counts"])
        empty = json.loads(self.get("/api/overview?date=2024-03-01")[1])
        self.assertEqual(empty["history"][-2], daily["history"][-1])
        self.assertEqual(empty["history"][-1]["raw"], 0)
        self.assertTrue(empty["has_db"])
        self.assertFalse(empty["latest"] or empty["items"] or any(s["raw"] for s in empty["sources"]))
        self.assertFalse(any(empty["counts"].values()))
        self.assertEqual(json.loads(self.get("/api/overview")[1])["history"][-1]["day"], self.today)

    def test_legacy_official_verdict_stays_in_mixed_list_but_distribution_matches_its_link(self):
        self.seed()
        library = web.Library(self.root)
        # A retained generic V without a later official screening.
        entry = library.entries[judge.item_id("news/bbc", "b")]
        entry.path = ["@official"]
        entry.info.update(channel="official", label="V", state="已判断")
        entry.detail["review"] = dict(what="早期通用判断")
        day = entry.info["collected_day"]
        daily = web_overview.overview(library, self.root, day)
        scoped = library.feed(dict(start=day, end=day, tab="screened", source="@official"))
        row = next(s for s in daily["sources"] if s["key"] == "@official")
        self.assertEqual((daily["history"][-1]["selected"], row["mixed_count"], row["raw"]), (1, 1, 1))
        self.assertEqual(row["count"], scoped["matched"])
        self.assertEqual(daily["counts"]["@official"], scoped["matched"])
        self.assertEqual(daily["counts"][""], 1)

    def test_overview_rejects_impossible_noncanonical_and_future_dates(self):
        self.serve()
        for bad in ("2024-02-30", "20240229", "0001-01-01", "9999-12-31", "yesterday"):
            with self.subTest(date=bad):
                self.get("/api/overview?date=" + bad, 400)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_overview_uses_last_attempt_per_local_day_before_looking_for_failures(self):
        self.seed()
        feed = next(k for k in web.Library(self.root).tree if k.startswith("official/"))
        with database(self.root) as db, db:
            for i, (stamp, status) in enumerate(((self.yesterday, "error"), (self.seen, "ok"))):
                db.execute("INSERT INTO runs(source,observed,status,note) VALUES (?,?,?,'HTTP 503 secret')",
                           (feed.split("/")[1], stamp, status))
                db.execute("INSERT INTO news_listings VALUES (?,'bbc',?,?,0,0,0,0,0,NULL,'[]','timeout')",
                           (i + 1, stamp, status))
                db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host,query_day) "
                           "VALUES ('hn',?,?,0,'HTTP 403 secret','','2020-01-01')", (stamp, status))
            for status in ("partial", "ok"):
                db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                           "VALUES ('v2ex',?,?,0,'','')", (self.yesterday, status))
        self.serve()
        daily = json.loads(self.get("/api/overview?date=" + self.yesterday[:10])[1])
        self.assertEqual({r["feed"]: r["note"] for r in daily["issues"]},
                         {feed: "HTTP 503", "news/bbc": "请求超时", "hn": "HTTP 403"})
        self.assertFalse(json.loads(self.get("/api/overview")[1])["issues"])

    def test_only_current_unresolved_attempts_and_no_raw_secrets(self):
        self.seed()
        with database(self.root) as db, db:
            for feed, stamp, status, query_day in (
                ("v2ex", self.seen, "error", ""),
                ("v2ex", self.seen, "ok", ""),
                ("producthunt", self.yesterday, "error", ""),
                ("hn", self.seen, "partial", "2020-01-01"),
                ("hn", self.seen, "ok", "2020-01-02"),
            ):
                db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host,query_day) "
                           "VALUES (?,?,?,0,'HTTP 403 https://example.org?token=secret','',?)",
                           (feed, stamp, status, query_day))
            db.execute("INSERT INTO news_listings VALUES (1,'bbc',?,'error',0,0,0,0,0,NULL,'[]','timeout')",
                       (self.seen,))
            for section, state in (("ai", "paused"), ("finance", "done")):
                db.execute("INSERT INTO news_chrome_progress VALUES ('reuters',?,'',?,'secret',?,'secret')",
                           (section, state, self.seen))
        daily = web_overview.overview(web.Library(self.root), self.root)
        self.assertNotIn("secret", json.dumps(daily))
        issues = {r["feed"]:r for r in daily["issues"]}
        self.assertEqual(set(issues), {"hn", "news/reuters", "news/bbc"})
        self.assertEqual((issues["hn"]["day"], issues["hn"]["note"]), ("2020-01-01", "HTTP 403"))
        self.assertEqual(issues["news/reuters"]["section"], "ai")
        self.assertEqual(issues["news/bbc"]["note"], "请求超时")
        self.assertFalse((self.root / "screened.sqlite3").exists())

    def test_admission_uses_import_time_and_ignores_invalid_or_superseded_rows(self):
        early = "2026-12-01T01:00:00+00:00"
        middle = "2026-12-01T02:00:00+00:00"
        late = "2026-12-01T03:00:00+00:00"
        key = judge.item_id("hn", "one")
        article = SimpleNamespace(info=dict(label="V", seen=early), original="")
        source = SimpleNamespace(info=dict(label="V", seen=middle), original="https://example.org/")
        gone = SimpleNamespace(info=dict(label="M", seen=early), original="https://example.org/")
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE judgments(feed, uid, label, judged_at, import_id);
            CREATE TABLE imports(id, at);
            CREATE TABLE official_screenings(link, created_at, decision);
            INSERT INTO official_screenings VALUES
                ('https://example.org/', '2026-12-01T01:00:00Z', '重点关注'),
                ('https://example.org/', '2026-12-01T03:00:00Z', '普通收录');
        """)
        db.execute("INSERT INTO imports VALUES (1, ?)", (middle,))
        db.executemany("INSERT INTO judgments VALUES ('hn', 'one', ?, ?, ?)",
                       [("V", early, 1), ("V", late, None), ("M", early, None)])
        times = web_overview.first_selections(db, {key: article, "new": source, "rejected": gone})
        self.assertEqual(times, {key: datetime.fromisoformat(middle), "new": datetime.fromisoformat(late)})

    def test_picks_fold_related_events_and_limit_the_bonus_not_the_channel(self):
        library = web.Library(self.root)
        # The two highest eligible cards per primary channel get a point. Ties keep event order.
        for i, (source, weight, direct) in enumerate([
                ("news", 3, True), ("x", 2.5, False), ("x", 2.4, True), ("x", 2.3, True),
                ("x", 2.2, True), ("github", 2, True), ("producthunt", 1.8, True), ("github", 8, True)]):
            key = f"event:{i}"
            row = dict(id=key, channel=source, places=[source], weight=weight, collected_day=self.today,
                       pending=False, count=1, root="event:0" if i == 7 else "")
            card = SimpleNamespace(id=str(i), role="一手" if direct else "转述", channel=source)
            library.told[key] = web.Told(row, SimpleNamespace(cards=[card]), {""}, "", self.seen, self.seen)
        library.told["event:0"].story.cards.append(SimpleNamespace(id="extra", role="转述", channel="news"))
        for n, key in enumerate(("0", "1", "extra", "7")):
            library.selected_at[key] = datetime.fromisoformat(self.seen) + timedelta(minutes=n)
        page = library.feed({"tab": "events"})
        picks = web_overview._picks(library, self.today)
        self.assertEqual([x["id"] for x in picks["digest"]], [f"event:{i}" for i in (2, 3, 0, 5, 6, 1, 4)])
        self.assertEqual([x["id"] for x in picks["tools"]], ["event:5", "event:6"])
        self.assertEqual([x["id"] for x in picks["recent"]], ["event:1", "event:0"])
        self.assertEqual(library.told["event:2"].info["weight"], 2.4)
        self.assertEqual(library.feed({"tab": "events"}), page)
        self.assertFalse(web_overview._picks(library, self.yesterday[:10])["digest"])

    def test_event_filter_precedes_related_folding_and_pagination(self):
        library = web.Library(self.root)
        # Only the child meets the filter. It must appear even with its parent folded.
        for i in range(web.PAGE + 3):
            key = "event:" + str(i)
            info = dict(id=key, collected_day=self.today, day=self.today, pending=False,
                        count=1 if i == 0 else 2, top=i == 1, parent="event:0" if i == 1 else "", weight=i)
            info["root"] = info["parent"]
            library.told[key] = web.Told(info, None, {"", "@news"}, "topic", self.seen, self.seen)
        top = library.feed({"tab": "events", "event_kind": "top", "source": "@news"})
        self.assertEqual(top["matched"], 1)
        self.assertFalse(top["items"][0]["nested"])
        multi = library.feed({"tab": "events", "event_kind": "multiple", "offset": web.PAGE})
        self.assertEqual(multi["counts"]["@news"], web.PAGE + 2)
        self.assertEqual(len(multi["items"]), 2)
        self.assertEqual(library.feed({"tab": "events", "related": "flat"})["matched"], web.PAGE + 3)
        self.assertEqual(library.feed({"tab": "events"})["matched"], web.PAGE + 2)
