"""No live browser or model. Exercise the opt-in reader's limits and import boundaries."""

from datetime import date, datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from my_ai_news import board_browser, chrome_boards as boards, chrome_posts, daily, gather, judge, linuxdo, producthunt
from my_ai_news.state import database, read_database


class Connection(unittest.TestCase):
    def test_only_the_new_matching_page(self):
        m = board_browser.Client(None, None)
        m.call = Mock(side_effect=["3: previous tab",
                                  f"3: previous tab\n4: other tab\n5: Top ({linuxdo.SOURCE}) [selected]"])
        self.assertEqual(m.open(linuxdo.SOURCE).number, 5)
        for label in [f"3: {linuxdo.SOURCE} [selected]", f"4: {linuxdo.SOURCE} [selected]\n5: {linuxdo.SOURCE} [selected]",
                      f"4: {linuxdo.SOURCE}#changed [selected]", f"4: {linuxdo.SOURCE}"]:
            m.call = Mock(side_effect=["3: previous tab", label])
            with self.assertRaises(board_browser.Unavailable):
                m.open(linuxdo.SOURCE)

    def test_only_closes_its_own_unmoved_tab(self):
        client = Mock()
        page = board_browser.Page(client, 4, linuxdo.SOURCE)
        client.call.return_value = 'response\n```json\n{"moved":true}\n```'
        with self.assertRaises(board_browser.Unavailable):
            page.close()
        self.assertEqual(client.call.call_count, 1)
        self.assertIn(linuxdo.SOURCE, client.call.call_args.kwargs['function'])
        client.call.return_value = 'response\n```json\n{}\n```'
        page.close()
        client.call.assert_called_with("close_page", pageId=4)


class ChromeBoards(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.client = Mock()
        self.page = self.client.open.return_value
        self.task = dict(data_dir=tmp.name, task="linuxdo")

    def test_block_stays_open_and_only_one_site_pauses(self):
        self.page.read.return_value = {"blocked": True}
        with self.assertRaises(board_browser.Stopped):
            boards.collect(self.client, self.task)
        self.client.open.assert_called_once_with(linuxdo.SOURCE)
        self.page.read.assert_called_once()
        self.page.close.assert_not_called()
        with daily.book(self.folder) as db:
            todo = db.execute('SELECT key,state,page FROM todos').fetchall()
            self.assertEqual([tuple(row) for row in todo], [("linuxdo", "blocked", linuxdo.SOURCE)])

    @patch.object(boards, "sleep")
    def test_wait_does_not_reload_or_click(self, sleep):
        self.page.read.return_value = {"checking": True}
        with self.assertRaises(board_browser.Stopped):
            boards.ready(self.page)
        self.assertEqual(sum(c.args[0] for c in sleep.call_args_list), 30)
        self.assertEqual(self.page.method_calls, self.page.read.call_count * [unittest.mock.call.read(boards.STATUS)])

    def test_other_tasks_and_unfinished_days_do_not_open_tabs(self):
        today = datetime.now(producthunt.PACIFIC).date()
        for task in [dict(self.task, task="news-chrome"),
                     dict(self.task, task="producthunt", detail={"days": [str(today)]}),
                     dict(self.task, task="producthunt", detail={"days": []})]:
            with self.assertRaises(board_browser.Unavailable):
                boards.collect(self.client, task)
        self.client.open.assert_not_called()

    def test_producthunt_contiguous_prefix_and_gap_after_qualifying_launch(self):
        day = date(2026, 3, 15)
        def row(rank, votes, suffix=""):
            return dict(rank=rank, votes=votes, url=f"https://www.producthunt.com/products/item-{rank}{suffix}")
        rows = [row(1, 65), row(1, 65), row(2, 60), row(2, 51, "b"), row(290, 1)]
        rows.extend(row(n, 2) for n in range(4, 14))
        result = boards._ranked(reversed(rows), day, "now")
        self.assertEqual(result["source"], producthunt.source(day))
        self.assertEqual([r["rank"] for r in result["launches"]], [1, 2, 2])
        self.assertEqual(len(result["below"]), 10)
        self.assertIsNone(boards._ranked(rows[:-1], day, "now"))
        self.assertIsNone(boards._ranked(rows[2:], day, "now"))
        self.assertIsNone(boards._ranked(rows + [row(22, 51)], day, "now"))

    @patch.object(boards, "sleep")
    @patch.object(boards.subprocess, "run")
    def test_lock_retry_does_not_repeat_reads(self, run, sleep):
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        topic = dict(id=3311, title="AI", category="技术", like_count=52, tags=[], created_at=now,
                     posts_count=2, views=300)
        run.side_effect = [Mock(returncode=1, stdout="", stderr=daily.BUSY), Mock(returncode=0)]
        self.page.read.side_effect = [{"ready": True}, dict(source=linuxdo.SOURCE, pages=1, seen=1,
                                                           observed=now, topics=[topic])]
        boards.collect(self.client, self.task)
        self.assertEqual(self.page.read.call_count, 2)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args.args[0][-1], str(self.folder))
        sleep.assert_called_once_with(5)
        self.page.close.assert_called_once()


class OpeningPosts(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.file = self.folder / "daily-community-bodies.json"
        self.task = dict(task="community-bodies", data_dir=str(self.folder), detail={"file": str(self.file)})
        self.item = judge.Material("linuxdo", "72", "linuxdo", "Linux.do", "项目", "https://linux.do/t/topic/72",
                                   "", "2026-12-20", "发表", "标题")
        self.now = datetime.now(timezone.utc).isoformat()
        with database(self.folder) as db, db:
            db.executescript(gather._SCHEMA)
            db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                       "VALUES ('linuxdo',?,'ok',1,'','')", (self.now,))
            db.execute("INSERT INTO channel_entries VALUES ('linuxdo','72','{}',1,1)")

    def test_a_block_on_the_board_also_prevents_visiting_posts(self):
        self.file.write_text(json.dumps([dict(channel="linuxdo", id="test", reason="需浏览器")]))
        daily.note_todo(self.folder, "linuxdo", block=True, page=linuxdo.SOURCE, note="等待本人验证")
        with patch.object(board_browser, "connect") as start:
            chrome_posts.collect("unused", self.task, boards.ready)
        start.assert_not_called()

    def test_other_hosts_and_unrelated_requests_never_start_chrome(self):
        self.file.write_text(json.dumps([dict(channel="reddit", id="test", reason="需浏览器"),
                                        dict(channel="linuxdo", id="refused", reason="访问受限")]))
        with patch.object(board_browser, "connect") as start:
            chrome_posts.collect("unused", self.task, boards.ready)
            with self.assertRaises(board_browser.Unavailable):
                chrome_posts._eligible(self.folder, {"file": str(self.folder / 'arbitrary.json')})
        start.assert_not_called()

    @patch.object(chrome_posts, "sleep")
    def test_posts_already_read_survive_a_check_and_only_queue_their_own_review(self, _):
        with patch.object(chrome_posts, "_eligible", return_value=[self.item, self.item]), \
                patch.object(board_browser, "connect") as start:
            client = start.return_value.__enter__.return_value
            first, stopped = Mock(), Mock()
            client.open.side_effect = [first, stopped]
            first.read.side_effect = [dict(ready=True), dict(observed=self.now, title="项目", body="正文[图片]")]
            stopped.read.return_value = dict(blocked=True)
            with self.assertRaises(board_browser.Stopped):
                chrome_posts.collect("unused", self.task, boards.ready)
            first.close.assert_called_once()
            stopped.close.assert_not_called()
        self.assertTrue(chrome_posts._paused(self.folder))
        with daily.book(self.folder) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT key FROM inbox")], ["linuxdo-review"])
        self.assertIn("community-bodies", daily.note_todo(self.folder, "linuxdo"))
        self.assertFalse(chrome_posts._paused(self.folder))
        with daily.book(self.folder) as db:
            self.assertEqual({r[0] for r in db.execute("SELECT key FROM inbox")}, {"community-bodies", "linuxdo-review"})
        with read_database(self.folder) as db:
            self.assertEqual(db.execute("SELECT body FROM community_bodies").fetchone()[0], "正文[图片]")

    def test_unconfirmed_title_leaves_a_record_and_no_invented_body(self):
        read = dict(observed=self.now, title="另一篇", body="不可用")
        self.assertFalse(chrome_posts._record(self.folder, self.item, read, self.file))
        with read_database(self.folder) as db:
            self.assertFalse(db.execute("SELECT * FROM community_bodies").fetchall())
            self.assertEqual(db.execute("SELECT outcome FROM community_body_attempts").fetchone()[0], "无法核实")
