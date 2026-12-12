from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from my_ai_news.http import CollectionError
from my_ai_news.state import database
from my_ai_news.trending import capture, parse_daily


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


class TestDaily(TestCase):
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
