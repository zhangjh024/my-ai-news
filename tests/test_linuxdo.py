from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import linuxdo
from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError
from my_ai_news.shortlist import select
from my_ai_news.state import read_database

NOW = datetime(2026, 3, 9, 8, 0, tzinfo=timezone.utc)


def topic(n, **kw):
    row = dict(id=n, title=f"新的 AI 模型发布 {n}", category="前沿快讯", tags=["人工智能"],
               created_at="2026-03-08T10:00:00.000Z", posts_count=12, views=900, like_count=80)
    row.update(kw)
    return row


def reading(*topics, **kw):
    data = dict(source=linuxdo.SOURCE, observed="2026-03-09T07:50:00Z", pages=2, seen=100, topics=list(topics))
    data.update(kw)
    return data


class FileTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "linuxdo.json"

    def save(self, data):
        self.path.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return self.path

    def test_read_topics_times_and_counts_without_ever_requesting_the_site(self):
        got = linuxdo.load(self.save(reading(topic(1), topic(2, tags=[], created_at="2026-03-09T15:00:00+08:00"))), NOW)
        self.assertEqual((got.pages, got.seen, len(got.topics)), (2, 100, 2))
        self.assertEqual(got.observed, datetime(2026, 3, 9, 7, 50, tzinfo=timezone.utc))
        first, second = got.topics
        self.assertEqual((first.url, first.likes, first.replies, first.views), ("https://linux.do/t/topic/1", 80, 11, 900))
        self.assertEqual(second.created, datetime(2026, 3, 9, 7, 0, tzinfo=timezone.utc))
        self.assertEqual((first.tags, second.tags), (("人工智能",), ()))

    def test_refuse_the_whole_file_on_any_doubt(self):
        good = reading(topic(1))
        bad = [reading(), reading(topic(1), topic(1)), reading(topic(1), source="https://linux.do/latest"),
               reading(topic(1), observed="2026-03-09T07:50:00"), reading(topic(1), observed="2026-03-09T09:00:00Z"),
               reading(topic(1), observed="2026-03-01T07:50:00Z"), reading(topic(1), pages=0),
               reading(topic(1), pages=1, seen=51), reading(topic(1), topic(2), seen=1), reading(topic(1), pages=True),
               reading(topic(1, id="1")), reading(topic(1, id=0)), reading(topic(1, title=" ")),
               reading(topic(1, like_count=-1)), reading(topic(1, like_count=True)), reading(topic(1, posts_count=0)),
               reading(topic(1, tags="人工智能")), reading(topic(1, category="")),
               reading(topic(1, created_at="2026-03-09T07:51:00Z")), reading(topic(1, created_at="2026-03-05T00:00:00Z")),
               reading(topic(1, created_at="2026-03-08")), reading(topic(1, author="profile-name")),
               reading({k: v for k, v in topic(1).items() if k != "views"}), dict(good, extra=1),
               {k: v for k, v in good.items() if k != "seen"}, [good], "not json",
               '{"source": "a", "source": "' + linuxdo.SOURCE + '"}', "x" * 2_000_001]
        for data in bad:
            with self.subTest(data=str(data)[:70]), self.assertRaises(CollectionError):
                linuxdo.load(self.save(data), NOW)
        with self.assertRaises(CollectionError):
            linuxdo.load(self.root / "missing.json", NOW)
        link = self.root / "link.json"
        link.symlink_to(self.save(good))
        with self.assertRaises(CollectionError):
            linuxdo.load(link, NOW)


class GatherTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.file = self.root / "in.json"
        self.data = self.root / "data"
        self.enterContext(patch("my_ai_news.catalog.load", return_value=[]))
        self.client = self.enterContext(patch("my_ai_news.http.Client"))

    def save(self, *topics, **kw):
        now = datetime.now(timezone.utc)
        stamp = lambda hours: (now - timedelta(hours=hours)).isoformat(timespec="seconds")
        rows = [dict(t, created_at=stamp(20)) for t in topics]
        self.file.write_text(json.dumps(reading(*rows, observed=stamp(1), **kw), ensure_ascii=False), encoding="utf-8")

    def call(self, *args):
        out, err = StringIO(), StringIO()
        with patch("sys.argv", ["news", "gather", "--data-dir", str(self.data), *args]), \
                redirect_stdout(out), redirect_stderr(err):
            return main(), out.getvalue(), err.getvalue()

    def test_the_channel_and_its_file_only_work_together(self):
        self.save(topic(1))
        self.assertEqual(self.call("--channel", "linuxdo")[0], 1)
        self.assertEqual(self.call("--channel", "hn", "--linuxdo-file", str(self.file))[0], 1)
        self.assertEqual(self.call("--linuxdo-file", str(self.file))[0], 1)
        self.client.assert_not_called()
        self.assertFalse(self.data.exists())

    def test_keep_liked_topics_refresh_counts_and_record_a_bad_file_as_a_gap(self):
        chat = topic(3, title="周末去哪玩", category="搞七捻三", tags=["纯水"])
        self.save(topic(1), topic(2, like_count=49), chat)
        args = ("--channel", "linuxdo", "--linuxdo-file", str(self.file))
        code, out, _ = self.call(*args)
        self.assertEqual(code, 0)
        self.assertIn("linuxdo 保留 2，本入口首次入库 2", out)
        self.assertIn("2 页共 100 个主题，文件里 3 个，点赞不少于 50 的 2 个", out)
        self.save(topic(1, like_count=300), topic(2, like_count=51), chat)
        self.assertIn("保留 3，本入口首次入库 1", self.call(*args)[1])
        self.file.write_text("{}", encoding="utf-8")
        code, _, err = self.call(*args)
        self.assertEqual(code, 1)
        self.assertIn("没能通过校验", err)
        self.client.return_value.get.assert_not_called()
        with read_database(self.data) as db:
            rows = {json.loads(r[0])["uid"]: json.loads(r[0]) for r in db.execute("SELECT item FROM channel_entries")}
            self.assertEqual(rows["1"]["metrics"], dict(likes=300, comments=11, views=900, category="前沿快讯", tags=["人工智能"]))
            self.assertEqual((rows["1"]["url"], rows["1"]["via"]), ("https://linux.do/t/topic/1", linuxdo.SOURCE))
            self.assertEqual([r[0] for r in db.execute("SELECT status FROM channel_runs ORDER BY id")], ["ok", "ok", "error"])
            result = select(db, [], datetime.now(timezone.utc).date(), level="all", channels=["linuxdo"])
        found = {i["title"]: i for i in result["items"]}
        self.assertEqual(found["周末去哪玩"]["level"], "skip")
        self.assertEqual(found[rows["1"]["title"]]["level"], "keep")
        self.assertEqual(found[rows["1"]["title"]]["date_basis"], "发帖")
        self.assertEqual(found[rows["1"]["title"]]["sources"][0]["label"], "Linux.do")
