from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import arena
from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError
from my_ai_news.shortlist import select
from my_ai_news.state import read_database

NOW = datetime(2026, 3, 9, 12, 0, tzinfo=timezone.utc)


def row(rank, score, **kw):
    data = dict(rank=rank, model=f"Model {rank} (High)", slug=f"model-{rank}-high-ab12", score=score, price="$0.09")
    data.update(kw)
    return data


def board(path="/leaderboard/chat/text", *rows, **kw):
    agent = path == "/leaderboard/agent"
    rows = rows or (row(1, 1500), row(2, 1490))
    if agent:
        rows = [dict(r, time="12.6 min") for r in rows]
    data = dict(path=path, shown="2026-03-01", total=9000, unit="sessions" if agent else "votes", models=400,
                rows=list(rows))
    data.update(kw)
    return data


def reading(*boards, **kw):
    data = dict(source="https://arena.ai/leaderboard", observed="2026-03-09T10:00:00Z", boards=list(boards))
    data.update(kw)
    return data


class FileTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "arena.json"

    def save(self, data):
        self.path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return self.path

    def test_read_each_board_with_its_own_columns(self):
        observed, boards = arena.load(self.save(reading(board(), board("/leaderboard/agent"))), NOW)
        self.assertEqual(observed, datetime(2026, 3, 9, 10, 0, tzinfo=timezone.utc))
        text, agent = boards
        self.assertEqual((text.unit, agent.unit, text.rows[0].minutes, agent.rows[0].minutes),
                         ("votes", "sessions", "", "12.6 min"))
        self.assertEqual(text.rows[1].url, "https://arena.ai/leaderboard/chat/text/models/model-2-high-ab12")
        tie = arena.load(self.save(reading(board("/leaderboard/chat/text", row(1, 1512), row(2, 1512)))), NOW)
        self.assertEqual([r.rank for r in tie[1][0].rows], [1, 2])

    def test_refuse_unknown_boards_gaps_disorder_and_wrong_columns(self):
        sixteen = [row(n, 2000 - n) for n in range(1, 17)]
        bad = [reading(), reading(board(), board()), reading(board("/leaderboard/chat/vision")),
               reading(board("/leaderboard/chat/text", row(2, 1500))), reading(board("/leaderboard/chat/text", row(1, 1400), row(2, 1500))),
               reading(board("/leaderboard/chat/text", row(1, 1500), row(2, 1490, slug="model-1-high-ab12"))),
               reading(board("/leaderboard/chat/text", *sixteen)), reading(board(models=1)),
               reading(board(shown="2026-03-10")), reading(board(shown="2024-01-01")), reading(board(unit="sessions")),
               reading(board("/leaderboard/agent", unit="votes")), reading(board("/leaderboard/chat/text", row(1, 1500, time="3 min"))),
               reading(dict(board("/leaderboard/agent"), rows=[dict(row(1, 1500), time=None)])),
               reading(dict(board("/leaderboard/agent"), rows=[row(1, 1500)])),
               reading(board("/leaderboard/chat/text", row(1, 1500, price="9 dollars"))),
               reading(board("/leaderboard/chat/text", row(1, 1500, slug="../x"))),
               reading(board("/leaderboard/chat/text", row(1, 1500, model=""))),
               reading(board("/leaderboard/chat/text", dict(row(1, 1500), score="1500"))),
               reading(board(), source="https://lmarena.ai/leaderboard"), reading(board(), observed="2026-03-09T10:00:00"),
               reading(board(), observed="2026-03-01T00:00:00Z"), dict(reading(board()), extra=1), "{}"]
        for data in bad:
            with self.subTest(data=str(data)[:80]), self.assertRaises(CollectionError):
                arena.load(self.save(data), NOW)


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

    def test_import_keeps_board_and_model_apart_and_names_missing_boards(self):
        seen = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
        same = row(1, 1500, slug="shared-model-x1")
        self.file.write_text(json.dumps(reading(board("/leaderboard/chat/text", same),
                                                board("/leaderboard/agent", same), observed=seen)), encoding="utf-8")
        self.assertEqual(self.call("--channel", "arena")[0], 1)
        code, out, _ = self.call("--channel", "arena", "--arena-file", str(self.file))
        self.assertEqual(code, 0)
        self.assertIn("arena 保留 2，本入口首次入库 2", out)
        self.assertIn("缺少子榜：WebDev、文生图、文生视频", out)
        self.client.return_value.get.assert_not_called()
        with read_database(self.data) as db:
            rows = {json.loads(r[0])["uid"]: json.loads(r[0]) for r in db.execute("SELECT item FROM channel_entries")}
            self.assertEqual(set(rows), {"chat/text/shared-model-x1", "agent/shared-model-x1"})
            agent = rows["agent/shared-model-x1"]
            self.assertEqual(agent["title"], "Model 1 (High) · Arena Agent")
            self.assertEqual((agent["metrics"]["minutes"], agent["metrics"]["shown"]), ("12.6 min", "2026-03-01"))
            result = select(db, [], datetime.now(timezone.utc).date(), level="all", channels=["arena"])
        self.assertEqual(len(result["items"]), 2)
        self.assertTrue(all(i["level"] == "review" and i["date_basis"] == "观察" for i in result["items"]))
