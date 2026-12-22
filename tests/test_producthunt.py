from contextlib import redirect_stdout, redirect_stderr
from datetime import date, datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import producthunt
from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError
from my_ai_news.shortlist import select
from my_ai_news.state import read_database

DAY = date(2026, 3, 9)
NOW = datetime(2026, 3, 10, 12, 0, tzinfo=timezone.utc)


def launch(rank, votes, **kw):
    row = dict(rank=rank, name=f"Agent Tool {rank}", tagline="An AI agent for your inbox",
               topics=["Productivity", "Artificial Intelligence"],
               url=f"https://www.producthunt.com/products/tool-{rank}", votes=votes, comments=4)
    row.update(kw)
    return row


def board(*launches, day=DAY, **kw):
    data = dict(source=producthunt.source(day), day=day.isoformat(), observed="2026-03-10T09:00:00Z",
                launches=list(launches), next_votes=40)
    data.update(kw)
    return data


class FileTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "ph.json"

    def save(self, data):
        self.path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return self.path

    def test_read_one_finished_day_in_rank_order(self):
        got = producthunt.load(self.save(board(launch(1, 300), launch(2, 300), launch(3, 51))), NOW)
        self.assertEqual((got.day, got.next_votes, len(got.launches)), (DAY, 40, 3))
        self.assertEqual(got.launches[0].slug, "tool-1")
        self.assertEqual(producthunt.source(DAY), "https://www.producthunt.com/leaderboard/daily/2026/3/9/all")
        last = producthunt.load(self.save(board(launch(1, 60), next_votes=None)), NOW)
        self.assertIsNone(last.next_votes)

    def test_refuse_unfinished_days_gaps_disorder_and_a_cut_list(self):
        # 2026-03-09 is in US daylight time, so that Pacific day ends at 07:00 UTC.
        bad = [board(), board(launch(2, 90)), board(launch(1, 90), launch(3, 80)), board(launch(1, 80), launch(2, 90)),
               board(launch(1, 90), launch(2, 49)), board(launch(1, 90), next_votes=50),
               board(launch(1, 90), next_votes=True), board(launch(1, 90), launch(2, 80, url=launch(1, 0)["url"])),
               board(launch(1, 90, url="https://www.producthunt.com/posts/tool")),
               board(launch(1, 90, url="https://example.com/products/tool")),
               board(launch(1, 90, maker="profile-name")), board(dict(launch(1, 90), votes="90")),
               board(launch(1, 90, topics="AI")), board(launch(1, 90, name="")),
               board(launch(1, 90), source=producthunt.source(date(2026, 3, 8))),
               board(launch(1, 90), observed="2026-03-10T06:59:00Z"), board(launch(1, 90), observed="2026-03-10T09:00:00"),
               board(launch(1, 90), observed="2026-03-10T12:10:00Z"), dict(board(launch(1, 90)), day="2026/03/09"),
               board(launch(1, 90), day=date(2026, 2, 1), observed="2026-03-10T09:00:00Z"),
               dict(board(launch(1, 90)), extra=1), "[]", "{"]
        for data in bad:
            with self.subTest(data=str(data)[:80]), self.assertRaises(CollectionError):
                producthunt.load(self.save(data), NOW)


class GatherTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.file = self.root / "in.json"
        self.data = self.root / "data"
        self.enterContext(patch("my_ai_news.catalog.load", return_value=[]))
        self.client = self.enterContext(patch("my_ai_news.http.Client"))

    def call(self, *args):
        out, err = StringIO(), StringIO()
        with patch("sys.argv", ["news", "gather", "--data-dir", str(self.data), *args]), \
                redirect_stdout(out), redirect_stderr(err):
            return main(), out.getvalue(), err.getvalue()

    def test_import_keep_ai_launches_and_refresh_the_same_day(self):
        day = datetime.now(timezone.utc).date() - timedelta(days=2)
        seen = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
        plain = launch(2, 80, name="Gym Log", tagline="A workout log", topics=["Fitness"])
        self.file.write_text(json.dumps(board(launch(1, 120), plain, day=day, observed=seen)), encoding="utf-8")
        self.assertEqual(self.call("--channel", "producthunt")[0], 1)
        args = ("--channel", "producthunt", "--producthunt-file", str(self.file))
        code, out, _ = self.call(*args)
        self.assertEqual(code, 0)
        self.assertIn("producthunt 保留 2，本入口首次入库 2", out)
        self.assertIn("下一名 40 票", out)
        self.file.write_text(json.dumps(board(launch(1, 150), plain, day=day, observed=seen)), encoding="utf-8")
        self.assertIn("本入口首次入库 0", self.call(*args)[1])
        self.client.return_value.get.assert_not_called()
        with read_database(self.data) as db:
            rows = {json.loads(r[0])["uid"]: json.loads(r[0]) for r in db.execute("SELECT item FROM channel_entries")}
            top = rows[f"{day}/tool-1"]
            self.assertEqual(top["metrics"]["votes"], 150)
            self.assertEqual((top["published"], top["metrics"]["listed"]), (day.isoformat(), day.isoformat()))
            self.assertEqual(top["via"], producthunt.source(day))
            result = select(db, [], datetime.now(timezone.utc).date(), level="all", channels=["producthunt"])
        found = {i["title"]: i for i in result["items"]}
        self.assertEqual((found["Agent Tool 1"]["level"], found["Gym Log"]["level"]), ("keep", "skip"))
        self.assertEqual((found["Agent Tool 1"]["date_basis"], found["Agent Tool 1"]["day"]), ("上榜", day.isoformat()))
