"""The second reader is a client of the local, read-only news library."""
from datetime import datetime, timedelta
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase

from my_ai_news import gather, judge, news_chrome, news_text, web, web_v2
from my_ai_news.state import database, read_database


class ReaderV2Tests(TestCase):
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

    def test_separate_documents_and_exact_allowlist(self):
        self.serve()
        for url, (name, mime) in web.ASSETS.items():
            self.assertEqual(self.get(url), (mime, (web.STATIC / name).read_bytes()))
        for url, (name, mime) in web_v2.ASSETS.items():
            self.assertEqual(self.get(url), (mime, (web_v2.STATIC / name).read_bytes()))
        reader = self.get("/v2?tab=events")[1]
        daily = self.get("/v2/overview")[1]
        self.assertNotIn(b'id="metrics"', reader)
        self.assertNotIn(b'id="warning"', reader)
        self.assertNotIn(b'id="feed"', daily)
        self.assertIn(b'id="metrics"', daily)
        for path in ("/v2/index.html", "/v2/../web.py", "/v2/%2e%2e/reader.js", "/api/v2/other"):
            self.get(path, 404)
        self.get("/v2", 403, {"Host": "other.example"})
        for site in ("cross-site", "same-site"):
            self.get("/api/v2/overview", 403, {"Sec-Fetch-Site": site})
        mime, body = self.get("/api/v2/overview?refresh=1")
        self.assertEqual(mime, "application/json")
        page = json.loads(body)
        self.assertFalse(page["has_db"])
        self.assertFalse(page["issues"] or page["items"])
        self.assertEqual(len(page["history"]), 14)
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
        daily = json.loads(self.get("/api/v2/overview")[1])
        self.assertEqual(daily["history"][-1], dict(day=self.today, raw=1, judged=1, selected=1,
                                                     ready=0, pending=1, multiple=0))
        self.assertEqual(daily["history"][-2]["raw"], 1)
        self.assertEqual(sum(s["raw"] for s in daily["sources"]), 1)
        self.assertEqual([s["key"] for s in daily["sources"] if s["count"]], ["@wechat"])
        feed = json.loads(self.get("/api/feed?tab=screened&start=" + self.today)[1])
        self.assertEqual(daily["items"], feed["items"])
        article = json.loads(self.get("/api/item?id=" + feed["items"][0]["id"])[1])
        self.assertEqual(article["review"]["reason"], "保留理由")
        for kind, size in (("ready", 0), ("multiple", 0), ("pending", 1)):
            page = json.loads(self.get("/api/feed?tab=events&event_kind=" + kind)[1])
            self.assertEqual(page["matched"], size)
        self.assertEqual(before, {p:p.read_bytes() for p in self.root.glob("*.sqlite3")})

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
        daily = web_v2.overview(web.Library(self.root), self.root)
        self.assertNotIn("secret", json.dumps(daily))
        issues = {r["feed"]:r for r in daily["issues"]}
        self.assertEqual(set(issues), {"hn", "news/reuters", "news/bbc"})
        self.assertEqual((issues["hn"]["day"], issues["hn"]["note"]), ("2020-01-01", "HTTP 403"))
        self.assertEqual(issues["news/reuters"]["section"], "ai")
        self.assertEqual(issues["news/bbc"]["note"], "请求超时")
        self.assertFalse((self.root / "screened.sqlite3").exists())

    def test_event_filter_precedes_related_folding_and_pagination(self):
        library = web.Library(self.root)
        # Only the child meets the filter. It must appear even with its parent folded.
        for i in range(web.PAGE + 3):
            key = "event:" + str(i)
            info = dict(id=key, collected_day=self.today, day=self.today, pending=False,
                        count=1 if i == 0 else 2, top=i == 1, parent="event:0" if i == 1 else "", weight=i)
            library.told[key] = web.Told(info, None, {"", "@news"}, "topic", self.seen, self.seen)
        top = library.feed({"tab": "events", "event_kind": "top", "source": "@news"})
        self.assertEqual(top["matched"], 1)
        self.assertFalse(top["items"][0]["nested"])
        multi = library.feed({"tab": "events", "event_kind": "multiple", "offset": web.PAGE})
        self.assertEqual(multi["counts"]["@news"], web.PAGE + 2)
        self.assertEqual(len(multi["items"]), 2)
        self.assertEqual(library.feed({"tab": "events", "related": "flat"})["matched"], web.PAGE + 3)
        self.assertEqual(library.feed({"tab": "events"})["matched"], web.PAGE + 2)

