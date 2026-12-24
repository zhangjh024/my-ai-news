from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from my_ai_news.http import CollectionError
from my_ai_news.state import database, read_database
from my_ai_news.trending import capture, parse_daily, render_daily


def daily(*repos):
    cards = "".join(f"""<article class="Box-row">
        <h2><a href="/{name}">{name.replace("/", " / ")}</a></h2>
        <a href="/{name}/stargazers"><svg></svg>{total}</a>
        <a href="/{name}/forks">27</a>
        <span><svg></svg>{today} stars today</span>
        </article>""" for name, total, today in repos)
    return f"""<main><summary>Spoken Language: <span>Any</span></summary>
        <summary>Language: <span>Any</span></summary>
        <summary>Date range: <span>Today</span></summary>{cards}</main>""".encode()


def with_id(name, number, target="REPOSITORY"):
    payload = json.dumps({"payload": {"record_id": number, "click_target": target, "actor_id": 99}})
    return daily((name, 120, 35)).replace(b"<h2><a ", f"<h2><a data-hydro-click='{payload}' ".encode())


class TestDaily(TestCase):
    def test_repository_id_survives_a_rename_but_not_name_reuse(self):
        client = Mock()
        client.get.side_effect = [with_id("team/old", 41), with_id("org/new", 41),
                                  with_id("org/new", 42)]
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            days = [capture(db, client, start + timedelta(days=i)) for i in range(3)]
            self.assertIn("120 | 35 | 2 |", render_daily(db, days[1]))
            self.assertIn("120 | 35 | 1 |", render_daily(db, days[2]))
            self.assertIn("team/old", render_daily(db, days[0]))
            self.assertIn("120 | 35 | 1 |", render_daily(db, days[0]))

    def test_reject_repeated_id_and_never_use_an_unrelated_identifier(self):
        duplicate = with_id("lab/demo", 7).replace(
            b"</main>", with_id("team/new", 7).split(b"</summary>")[-1])
        with self.assertRaises(CollectionError):
            parse_daily(duplicate)
        for number, target in [(1, "USER"), (-5, "REPOSITORY"), (True, "REPOSITORY"),
                               ("not-an-id", "REPOSITORY"), (2**64, "REPOSITORY")]:
            self.assertIsNone(parse_daily(with_id("team/app", number, target))[0].repo_id)

    def test_an_unidentified_row_cannot_bridge_two_uses_of_a_name(self):
        client = Mock()
        old = daily(("lab/demo", 20, 4))
        client.get.side_effect = [old, with_id("lab/demo", 5), with_id("lab/demo", 6), old]
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            days = [capture(db, client, start + timedelta(days=i)) for i in range(4)]
            self.assertIn("120 | 35 | 2 |", render_daily(db, days[1]))
            self.assertIn("120 | 35 | 1 |", render_daily(db, days[2]))
            self.assertIn("20 | 4 | 1 |", render_daily(db, days[3]))

    def test_old_snapshots_can_be_read_before_upgrade_and_counted_by_name(self):
        now = datetime(2026, 1, 2, tzinfo=timezone.utc)
        client = Mock()
        client.get.return_value = with_id("team/name", 5)
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with sqlite3.connect(directory / "news.sqlite3") as db:
                db.execute("CREATE TABLE github_trending(day,observed,rank,repo COLLATE NOCASE,stars,today)")
                db.execute("INSERT INTO github_trending VALUES ('2026-01-01','then',1,'Team/Name',85,7)")
            db.close()
            with read_database(directory) as db:
                old = render_daily(db, now.date() - timedelta(days=1))
                self.assertIn("按仓库全名", old)
                self.assertIn("Team/Name", old)
            with database(directory) as db:
                self.assertIn("120 | 35 | 2 |", render_daily(db, capture(db, client, now)))
                self.assertEqual(render_daily(db, now.date() - timedelta(days=1)), old)

    def test_failed_write_does_not_leave_a_short_day(self):
        client = Mock()
        client.get.return_value = daily(("team/first", 105, 18), ("lab/next", 200, 100))
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            db.execute("""CREATE TRIGGER stop_at_second BEFORE INSERT ON github_trending
                        WHEN NEW.rank=2 BEGIN SELECT RAISE(ABORT, 'stop'); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                capture(db, client, now)
            self.assertEqual(db.execute("SELECT count(*) FROM github_trending").fetchone()[0], 0)
            db.execute("DROP TRIGGER stop_at_second")
            capture(db, client, now)
            self.assertEqual(db.execute("SELECT count(*) FROM github_trending").fetchone()[0], 2)

    def test_order_is_not_the_order_of_star_counts(self):
        items = parse_daily(daily(("team/demo", "2,101", "81"), ("lab/agent", "3,234", "1,528")))
        self.assertEqual([(r.name, r.stars, r.today) for r in items],
                         [("team/demo", 2101, 81), ("lab/agent", 3234, 1528)])

    def test_do_not_save_missing_or_mixed_data(self):
        row = ("team/demo", 501, 24)
        data = daily(row)
        for bad in (daily(), daily(row, ("Team/demo", 501, 24)), data.replace(b"Today", b"This week"),
                    data.replace(b"Any", b"Python"), data.replace(b"/stargazers", b"/forks"),
                    data.replace(b"501", b"1.2k"), data.replace(b"24 stars today", b""),
                    data.replace(b"team / demo", b"another / demo"),
                    data.replace(b"/team/demo", b"https://example.org/demo"),
                    daily(row, ("x/name", "12,20", "11")), daily(row, ("x/..", "25", "5"))):
            with self.subTest(input=bad[:32]), self.assertRaises(CollectionError):
                parse_daily(bad)


class TestReadAgain(TestCase):
    T0 = datetime(2026, 1, 1, 0, 10, tzinfo=timezone.utc)

    def test_a_later_reading_keeps_what_left_the_board_and_a_day_counts_once(self):
        client = Mock()
        client.get.side_effect = [daily(("team/a", 100, 10), ("lab/b", 200, 20)),
                                  daily(("org/c", 300, 30), ("Team/A", 110, 12)),
                                  daily(("org/c", 310, 31))]
        first, later = self.T0.isoformat(), (self.T0 + timedelta(hours=6)).isoformat()
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            day = capture(db, client, self.T0)
            self.assertNotIn("当天读了", render_daily(db, day))
            self.assertEqual(capture(db, client, self.T0 + timedelta(hours=6)), day)
            rows = [tuple(r) for r in db.execute(
                "SELECT rank, repo, stars, today, readings, listed, observed, seen FROM github_trending ORDER BY rank")]
            # The board as it is now comes first. What it dropped keeps the numbers of its last sighting.
            self.assertEqual(rows, [(1, "org/c", 300, 30, 1, 1, later, later),
                                    (2, "Team/A", 110, 12, 2, 1, first, later),
                                    (3, "lab/b", 200, 20, 1, 0, first, first)])
            text = render_daily(db, day)
            self.assertIn("当天读了 2 次。1 个仓库后来掉出榜单", text)
            self.assertIn(f"观察时间 {later}", text)
            # Asked not to read again, a day that has a reading is left as it is.
            self.assertEqual(capture(db, client, self.T0 + timedelta(hours=7), again=False), day)
            self.assertEqual(client.get.call_count, 2)
            # The next day starts over, and each repository has been listed on one more day, not one more reading.
            capture(db, client, self.T0 + timedelta(days=1))
            self.assertEqual(db.execute("SELECT count(*) FROM github_trending").fetchone()[0], 4)
            self.assertIn("310 | 31 | 2 |", render_daily(db, day + timedelta(days=1)))

    def test_days_are_counted_by_repository_number_and_a_reused_name_is_another_repository(self):
        from my_ai_news.trending import days_listed
        client = Mock()
        client.get.side_effect = [with_id("lab/demo", 5), with_id("lab/demo", 5), with_id("lab/renamed", 5),
                                  with_id("lab/demo", 6)]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            capture(db, client, self.T0 - timedelta(days=1))
            day = capture(db, client, self.T0)
            capture(db, client, self.T0 + timedelta(hours=6))
            self.assertEqual(days_listed(db, day), {5: 2})
            self.assertEqual([tuple(r) for r in db.execute(
                "SELECT repo, repo_id, readings FROM github_trending WHERE day=?", (str(day),))], [("lab/renamed", 5, 2)])
            # Another repository takes the old name later the same day. Both are kept apart.
            capture(db, client, self.T0 + timedelta(hours=12))
            self.assertEqual([tuple(r) for r in db.execute(
                "SELECT repo, repo_id, readings, listed FROM github_trending WHERE day=? ORDER BY rank", (str(day),))],
                [("lab/demo", 6, 1, 1), ("lab/renamed", 5, 2, 0)])

    def test_a_reading_that_cannot_be_checked_changes_nothing(self):
        client = Mock()
        client.get.side_effect = [daily(("team/a", 100, 10)), daily(), CollectionError("HTTP 503")]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            capture(db, client, self.T0)
            for _ in range(2):
                with self.assertRaises(CollectionError):
                    capture(db, client, self.T0 + timedelta(hours=6))
            self.assertEqual([tuple(r) for r in db.execute("SELECT repo, readings, listed FROM github_trending")],
                             [("team/a", 1, 1)])


class TestDailyDetails(TestCase):
    def test_language_and_forks_are_kept_with_the_page_as_it_was(self):
        from my_ai_news import raw_files
        page = daily(("team/demo", "2,101", "81")).replace(
            b"<span><svg></svg>81", b'<span itemprop="programmingLanguage">Rust</span><span><svg></svg>81')
        item, = parse_daily(page)
        self.assertEqual((item.language, item.forks), ("Rust", 27))
        self.assertEqual(parse_daily(page.replace(b">27<", b">1.2k<"))[0].forks, None)
        client = Mock()
        client.get.return_value = page
        now = datetime(2026, 1, 1, 6, 30, tzinfo=timezone.utc)
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            capture(db, client, now)
            row = db.execute("SELECT language, forks FROM github_trending").fetchone()
            self.assertEqual(tuple(row), ("Rust", 27))
            run = Path(tmp) / "raw" / "github" / "2026-01-01" / "trending-063000"
            (entry, data), = raw_files.read(run)
            self.assertEqual((entry["url"], data), ("https://github.com/trending", page))
