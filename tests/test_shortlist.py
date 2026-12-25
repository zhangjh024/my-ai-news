from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news.__main__ import main
from my_ai_news.gather import Batch, Signal, _record, _SCHEMA
from my_ai_news.shortlist import render, select
from my_ai_news.state import database, read_database
from test_events import NOW
from test_state import SOURCE, run

DAY = date.fromisoformat(NOW[:10])
ORIGINAL = "https://example.org/launch"
THREAD = "https://news.ycombinator.com/item?id=5"


class TestShortlist(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        with database(self.root) as db:
            db.executescript(_SCHEMA)
            run(db, f"""<rss><channel>
                <item><link>{ORIGINAL}</link><title>Introducing Demo 2</title>
                <pubDate>2026-02-02</pubDate></item>
                <item><link>https://example.org/old</link><title>Introducing Demo 1</title>
                <pubDate>2025-01-01</pubDate></item></channel></rss>""".encode())
            _record(db, "hn", NOW, Batch([
                Signal("5", "Demo 2", ORIGINAL + "?utm_source=hn", NOW, via=THREAD, metrics=dict(points=60)),
                Signal("7", "Rail tickets", "https://example.org/train", NOW, metrics=dict(points=5000)),
                Signal("9", "Show HN: LLM app", "https://example.org/demo", NOW, metrics=dict(points=80)),
                Signal("8", "Ask HN: Claude?", "https://example.org/chat", NOW, metrics=dict(points=90)),
                Signal("4", "Show HN: AI tool", "https://example.org/tool", NOW, metrics=dict(points=150)),
            ]))
            _record(db, "papers", NOW, Batch([
                Signal("2601.12345", "Study", "https://huggingface.co/papers/2601.12345",
                       "2025-12-31", metrics=dict(listed="2026-02-03", votes=3, repo="team/tool"))]))

    def query(self, **opts):
        with read_database(self.root) as db:
            return select(db, [SOURCE], DAY, **opts)

    def test_window_counts_limits_and_tie_breaking_without_comparing_votes_to_stars(self):
        result = self.query(limit=2)
        self.assertEqual(result["since"], "2026-01-28")
        self.assertEqual(result["observations"], 7)
        self.assertEqual(result["events"], 6)
        self.assertEqual(result["matched"], 4)
        self.assertEqual(result["counts"], dict(priority=1, keep=3, skip=1, review=1))
        self.assertEqual([i["level"] for i in result["items"]], ["priority", "keep"])
        self.assertEqual(len(self.query(level="all")["items"]), 6)
        hn = self.query(channels=["hn"], level="keep")
        self.assertEqual([i["title"] for i in hn["items"]], ["Show HN: AI tool", "Show HN: LLM app"])
        self.assertEqual(self.query(level="review")["items"][0]["title"], "Ask HN: Claude?")
        self.assertEqual(self.query(level="skip")["items"][0]["title"], "Rail tickets")

    def test_channel_filter_preserves_all_sources_and_their_distinct_timestamps(self):
        query = self.query(cross_platform=True, channels=["hn"])
        item, = query["items"]
        self.assertEqual(item["url"], ORIGINAL)
        self.assertEqual(item["day"], "2026-02-02")
        self.assertEqual([s["feed"] for s in item["sources"]], ["official/a", "hn"])
        self.assertEqual(item["sources"][1]["via"], THREAD)
        self.assertEqual(item["sources"][1]["published"], NOW)
        self.assertIn(THREAD, render(query))
        self.assertIn(ORIGINAL, render(query))

    def test_papers_filter_by_list_day_and_retain_publication_day(self):
        item, = self.query(since=DAY, channels=["papers"])["items"]
        self.assertEqual((item["date_basis"], item["day"]), ("上榜", "2026-02-03"))
        self.assertEqual(item["sources"][0]["published"], "2025-12-31")

    def test_new_since_checks_all_sources_before_channel_filter_and_limit(self):
        original, = self.query(cross_platform=True)["items"]
        self.assertEqual(original["known_since"], "2026-02-01T00:00:00+00:00")
        self.assertEqual(self.query(channels=["hn"], cross_platform=True, new_since=NOW)["events"], 0)
        result = self.query(channels=["hn"], new_since="2026-02-03T08:15:00+08:00", limit=1)
        self.assertEqual(result["new_since"], NOW)
        self.assertEqual((result["events"], result["matched"]), (4, 2))
        self.assertEqual(result["items"][0]["title"], "Show HN: AI tool")
        self.assertIn("首次见到", render(result))
        self.assertEqual(self.query(new_since="2026-02-03T00:15:01Z")["events"], 0)

    def test_old_paper_edition_can_precede_its_first_unified_run(self):
        with database(self.root) as db:
            db.execute("INSERT INTO paper_editions VALUES (1, '2026-02-03', NULL, ?, '')",
                       ("2026-02-03T00:05:00Z",))
            db.execute("INSERT INTO daily_papers VALUES (1, 1, '2601.12345', 'Study', '2025-12-31', 1, '', NULL)")
            db.commit()
        row, = self.query(channels=["papers"])["items"]
        source, = row["sources"]
        self.assertEqual(row["known_since"], "2026-02-03T00:05:00+00:00")
        self.assertEqual(source["prior_observation"], row["known_since"])
        self.assertEqual(source["first_seen"], NOW)
        self.assertEqual(self.query(channels=["papers"], new_since=NOW)["events"], 0)

    def test_project_history_matches_by_id_across_rename_and_ignores_reused_names(self):
        with database(self.root) as db:
            db.executemany("INSERT INTO github_trending(day, observed, rank, repo, stars, today, repo_id, description) "
                           "VALUES ('2026-02-01', ?, ?, ?, 5, 1, ?, '')", [
                ("2026-02-01T00:00:00Z", 1, "lab/old", 42),
                ("2026-02-01T00:00:00Z", 2, "lab/other", 43),
                ("2026-02-01T00:00:00Z", 3, "lab/unknown", None)])
            _record(db, "github-search", NOW, Batch([
                Signal(str(rid), name, "https://github.com/" + name,
                       metrics=dict(repo_id=rid, repo=name, observed=NOW, rank=rank))
                for rank, (rid, name) in enumerate([(42, "lab/new"), (44, "lab/other"), (45, "lab/unknown")], 1)
            ]))
        result = self.query(channels=["github"], level="all", new_since=NOW)
        self.assertEqual([row["title"] for row in result["items"]], ["lab/other", "lab/unknown"])

    def test_recheck_and_unknown_first_seen_do_not_qualify_as_new(self):
        with database(self.root) as db:
            db.execute("UPDATE channel_runs SET observed='2026-02-02' WHERE feed='papers'")
            _record(db, "hn", "2026-02-03T00:30:00Z", Batch([
                Signal("9", "Show HN: LLM app", "https://example.org/demo", NOW, metrics=dict(points=99))]))
        self.assertEqual(self.query(channels=["papers"])["items"][0]["known_since"], "")
        self.assertEqual(self.query(new_since="2026-02-03T00:16:00Z")["events"], 0)

    def test_discovery_cannot_override_an_explicit_month_outside_the_window(self):
        for stamp, visible in (("2025-12", False), ("2026-01", True), ("2026-02", True),
                               ("2026-03", False), ("", True)):
            with self.subTest(stamp=stamp), database(self.root) as db:
                db.execute("UPDATE entries SET item=json_set(item, '$.published', ?) WHERE link=?",
                           (stamp, ORIGINAL))
                db.commit()
                result = self.query(cross_platform=True, level="all")
                self.assertEqual(result["events"], int(visible))
                if visible:
                    row, = result["items"]
                    self.assertEqual((row["level"], row["date_basis"]), ("review", "首次发现"))
                    self.assertEqual(row["sources"][0]["published"], stamp)
                if stamp == "2025-12":
                    restored = self.query(since=date(2025, 12, 31), cross_platform=True, level="all")
                    self.assertEqual(restored["events"], 1)

    def test_dated_discussions_precede_single_board_snapshots_in_review(self):
        with database(self.root) as db:
            _record(db, "models", NOW, Batch([
                Signal("lab/a", "New model", "https://huggingface.co/lab/a", metrics=dict(rank=1, group="lab/a"))]))
            _record(db, "wechat/News", "2026-02-01", Batch([
                Signal("b", "AI 讨论", "https://example.org/story", "2026-01-30")]))
        rows = self.query(level="review")["items"]
        self.assertEqual([s["title"] for s in rows], ["Ask HN: Claude?", "AI 讨论", "New model"])

    def test_cli_never_fetches_or_changes_the_archive(self):
        data = self.root / "news.sqlite3"
        before = data.read_bytes()
        cmd = ["news", "shortlist", "--data-dir", str(self.root), "--since", "2026-01-01"]
        out, errors = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(errors), patch("my_ai_news.catalog.load", return_value=[SOURCE]), \
                patch("my_ai_news.http.Client") as client:
            with patch("sys.argv", [*cmd, "--json", "--cross-platform"]):
                self.assertEqual(main(), 0)
            result = json.loads(out.getvalue())
            self.assertEqual(result["events"], 1)
            for bad in (["--limit", "0"], ["--since", "2999-01-01"], ["--new-since", "invalid"],
                        ["--new-since", "2026-01-01T00:00:00"], ["--new-since", "2999-01-01T00:00:00Z"]):
                with patch("sys.argv", [*cmd, *bad]):
                    self.assertEqual(main(), 1)
            client.assert_not_called()
        self.assertEqual(data.read_bytes(), before)
        self.assertEqual(sorted(i.name for i in self.root.iterdir()), [".lock", "news.sqlite3"])

    def test_prior_items_show_a_gap_for_failed_latest_check_even_with_limit(self):
        from my_ai_news.http import Restricted

        with database(self.root) as db:
            run(db, Restricted("按指定跳过 example.org", host="example.org"))
        result = self.query(limit=1)
        gap, = result["gaps"]
        self.assertEqual((gap["feed"], gap["status"]), ("official/a", "error"))
        self.assertIn("按指定跳过", render(result))
        self.assertEqual(result["items"][0]["url"], ORIGINAL)
        self.assertEqual(self.query(channels=["hn"])["gaps"], [])
        self.assertEqual(self.query(channels=["v2ex"])["gaps"][0]["status"], "missing")

    def test_wechat_gaps_follow_the_whole_saved_batch_and_publication_window(self):
        def article(account, idx):
            return Signal(f"{account}:7:{idx}", "AI news", f"https://example.org/{account}/{idx}",
                          "2026-02-03T01:00:00+08:00", metrics=dict(account=account, mid="7", idx=idx))

        with database(self.root) as db:
            _record(db, "wechat/A", NOW, Batch([article("A", 2), article("A", 3)]))
            _record(db, "wechat/B", NOW, Batch([article("B", 1)]))
        result = self.query(channels=["wechat"], level="priority", limit=1)
        self.assertEqual(result["items"], [])
        gap, = result["gaps"]
        self.assertEqual((gap["feed"], gap["day"], gap["status"]), ("wechat/A", "2026-02-02", "partial"))
        self.assertIn("序号 2、3", render(result))
        self.assertEqual(self.query(since=DAY)["gaps"], [])
        self.assertEqual(self.query(channels=["hn"])["gaps"], [])
        with database(self.root) as db:
            _record(db, "wechat/A", NOW, Batch([article("A", 1), article("A", 3)]))
        self.assertEqual(self.query()["gaps"], [])

    def test_wechat_feed_limit_is_not_a_gap_but_a_hole_is(self):
        def article(account, idx):
            return Signal(f"{account}:7:{idx}", "AI news", f"https://example.org/{account}/{idx}",
                          "2026-02-03T01:00:00+08:00",
                          metrics=dict(account=account, mid="7", idx=idx, window_edge=True))

        with database(self.root) as db:
            _record(db, "wechat/A", NOW, Batch([article("A", 3), article("A", 4)]))
            _record(db, "wechat/B", NOW, Batch([article("B", 2), article("B", 4)]))
        gap, = self.query(channels=["wechat"])["gaps"]
        self.assertEqual(gap["feed"], "wechat/B")
        self.assertIn("序号 2、4", gap["note"])

    def test_old_runs_without_day_column_still_surface_failures_without_migration(self):
        with database(self.root) as db:
            db.execute("ALTER TABLE channel_runs DROP COLUMN query_day")
            db.execute("UPDATE channel_runs SET status='error', note='网络失败' WHERE feed='papers'")
            db.commit()
        data = self.root / "news.sqlite3"
        before = data.read_bytes()
        self.assertEqual(self.query()["gaps"][0]["note"], "网络失败")
        self.assertEqual(before, data.read_bytes())

    def test_terminal_control_characters_are_not_executed(self):
        result = self.query()
        result["items"][0]["title"] = "\x1b[2J\u202etest"
        text = render(result)
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\u202e", text)
