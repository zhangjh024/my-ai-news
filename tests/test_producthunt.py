from contextlib import redirect_stdout, redirect_stderr
from datetime import date, datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import judge, producthunt, web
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


def under(last, votes=40, places=10):
    """The places read after the last launch that counts."""
    return [[last + n, votes] for n in range(1, places + 1)]


def board(*launches, day=DAY, **kw):
    data = dict(source=producthunt.source(day), day=day.isoformat(), observed="2026-03-10T09:00:00Z",
                launches=list(launches), below=under(len(launches)))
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
        self.assertEqual((got.day, len(got.below), len(got.launches)), (DAY, 10, 3))
        self.assertEqual(got.launches[0].slug, "tool-1")
        self.assertEqual(producthunt.source(DAY), "https://www.producthunt.com/leaderboard/daily/2026/3/9/all")

    def test_votes_that_moved_after_the_ranking_and_shared_ranks_are_no_gap(self):
        moved = board(launch(1, 85), launch(2, 86), launch(3, 60), launch(3, 60, url=launch(9, 0)["url"]), launch(6, 69),
                      below=[[5, 48], *under(6)])
        self.assertEqual([(l.rank, l.votes) for l in producthunt.load(self.save(moved), NOW).launches],
                         [(1, 85), (2, 86), (3, 60), (3, 60), (6, 69)])
        for name, below in (("缺口", under(6)), ("截断", [[5, 48], *under(6, places=9)]), ("只写进", [[5, 50], *under(6)]),
                            ("缺口", [[5, 48], *under(7)]), ("逐个写", [5, 48]), ("逐个写", None)):
            with self.subTest(below=below), self.assertRaisesRegex(CollectionError, name):
                producthunt.load(self.save(dict(moved, below=below)), NOW)

    def test_refuse_unfinished_days_gaps_disorder_and_a_cut_list(self):
        # 2026-03-09 is in US daylight time, so that Pacific day ends at 07:00 UTC.
        bad = [board(), board(launch(2, 90)), board(launch(1, 90), launch(3, 80)),
               board(launch(1, 90), launch(2, 49)), board(launch(1, 90), below=under(1, 50)),
               board(launch(1, 90), below=under(1, True)), board(launch(1, 90), launch(2, 80, url=launch(1, 0)["url"])),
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

    def test_a_product_page_rename_keeps_one_launch_and_its_previous_judgment_key(self):
        day = datetime.now(timezone.utc).date() - timedelta(days=2)
        seen = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")

        def read(date, *rows):
            self.file.write_text(json.dumps(board(*rows, day=date, observed=seen)), encoding="utf-8")
            code, out, err = self.call("--channel", "producthunt", "--producthunt-file", str(self.file))
            self.assertEqual(code, 0, err)
            return out

        def material():
            with read_database(self.data) as db:
                item, = judge.materials(db, [], "2000-01-01", "2999-01-01", ["producthunt"])
                return item

        top = launch(1, 80)
        moved = launch(1, 89, url=launch(8, 0)["url"])
        read(day, top)
        first = material()
        self.assertIn("本入口首次入库 0", read(day, moved))
        second = material()
        self.assertEqual((first.id, first.digest), (second.id, second.digest))
        self.assertEqual(second.heat["votes"], 89)
        lib = web.Library(self.data)
        for url in (top["url"], moved["url"]):
            self.assertEqual(lib.feed({"q": url})["items"][0]["id"], first.id)
        self.assertIn("本入口首次入库 1", read(day - timedelta(days=1), moved))
        self.assertIn("本入口首次入库 1", read(day, dict(moved, tagline="A different launch")))
        self.client.return_value.get.assert_not_called()

    def test_a_tied_rank_or_an_existing_product_link_must_not_replace_a_second_product(self):
        day = datetime.now(timezone.utc).date() - timedelta(days=2)
        seen = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
        args = ("--channel", "producthunt", "--producthunt-file", str(self.file))
        one, two, three = [launch(1, 80, url=launch(n, 0)["url"]) for n in (1, 2, 3)]
        for rows, added in (((one,), 1), ((one, two), 1), ((three,), 1)):
            self.file.write_text(json.dumps(board(*rows, day=day, observed=seen)), encoding="utf-8")
            self.assertIn(f"本入口首次入库 {added}", self.call(*args)[1])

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
        self.assertIn("之后又读了 10 名，最高 40 票", out)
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
        entries = {e.info["title"]: e for e in web.Library(self.data).entries.values()}
        for title, rank in (("Agent Tool 1", 1), ("Gym Log", 2)):
            entry = entries[title]
            self.assertEqual(entry.detail["fields"]["leaderboard"], producthunt.source(day))
            self.assertEqual(entry.detail["heat"]["rank"], rank)
            self.assertNotIn("leaderboard", entry.info)
