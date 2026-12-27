"""Review scheduling, failures and recoveries. No client is started."""
import os
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import brief_clients, daily_process


class ClientFailureTests(TestCase):
    def test_a_client_that_gave_up_is_quoted_on_why(self):
        limit = '{"is_error": true, "result": "You\'ve hit your 5-hour limit\\n· resets 7am"}'
        for out, why in ((limit, "：You've hit your 5-hour limit · resets 7am"), ("warning\n" + limit, "：You've hit your 5-hour limit · resets 7am"),
                         ("", ""), (None, ""), ("not json", ""), ('{"result": 3}', ""), ("[1]", ""),
                         ('{"result": "' + "长" * 400 + '"}', "：" + "长" * 160)):
            with self.subTest(out=out), self.assertRaises(ValueError) as caught:
                brief_clients._object(CompletedProcess([], 1, out, ""), "Claude Code")
            self.assertEqual(str(caught.exception), "Claude Code未完成，退出码 1" + why)

    def test_batches_that_failed_for_one_reason_say_it_once(self):
        tasks = iter([dict(items=[dict(id=str(n))]) for n in range(3)])

        def read(task):
            raise ValueError("Claude Code未完成，退出码 1" if task["items"][0]["id"] != "2" else "Claude Code 超时")

        with self.assertRaises(ValueError) as caught:
            brief_clients.run_batches(tasks, read, 3, None, None, "测试")
        self.assertEqual(str(caught.exception),
                         "Claude Code未完成，退出码 1（2 批）。Claude Code 超时。已写入 0 条，未完成条目下次继续")


class AutomaticBatches(TestCase):
    @patch.dict(os.environ, MY_AI_NEWS_BATCH_WORKERS="2")
    def test_refills_a_free_worker_without_waiting_for_its_sibling(self):
        third = Event()
        saved = []

        def read(task):
            first = task["items"][0]["id"]
            if first == "one":
                self.assertTrue(third.wait(3))
            return task, "mock", {}

        def save(task, *_):
            saved.append(task["items"][0]["id"])
            if saved[-1] == "three":
                third.set()
            return 1

        tasks = (dict(items=[dict(id=n)]) for n in ("one", "two", "three"))
        brief_clients.run_batches(tasks, read, 4, save, lambda *_: None, "测试")
        self.assertEqual(saved, ["two", "three", "one"])

    @patch.dict(os.environ, MY_AI_NEWS_BATCH_WORKERS="1")
    def test_retries_only_missing_rows_packed_by_the_channel_after_new_work(self):
        sent, saved = [], []

        def batches(rows):
            return (dict(items=rows[i:i+2]) for i in range(0, len(rows), 2))

        def read(task):
            rows = task["items"]
            sent.append("".join(r["id"] for r in rows))
            return dict(items=rows[1:] if len(sent) <= 3 else rows), "mock", {}

        def save(task, *_):
            saved.extend(row["id"] for row in task["items"])
            return len(task["items"])

        with TemporaryDirectory() as folder:
            target = Path(folder) / "usage"
            with patch.dict(os.environ, MY_AI_NEWS_USAGE=str(target)):
                answer = brief_clients.run_batches(batches([dict(id=n) for n in "abcdef"]), read, 4,
                                                   save, lambda *_: None, "试跑", defer_invalid=True, rebatch=batches)
            used, _ = daily_process._used(target)
            self.assertEqual((used["calls"], used["retry_calls"], used["retry_items"]), (5, 2, 3))
        self.assertIn("已写入 6 条", answer)
        self.assertEqual(sent, ["ab", "cd", "ef", "ac", "e"])
        self.assertEqual(saved, list("bdface"))

    @patch.dict(os.environ, MY_AI_NEWS_BATCH_WORKERS="1")
    def test_only_one_retry_and_a_hard_error_stops_new_requests(self):
        def stream():
            return (dict(items=[dict(id=n)]) for n in "abc")

        sent = []

        def read(task):
            sent.append(task["items"][0]["id"])
            return dict(items=[]), "mock", {}

        with self.assertRaises(brief_clients.InvalidItems):
            brief_clients.run_batches(stream(), read, 2, None, None, "测试", defer_invalid=True)
        self.assertEqual(sent, list("abcabc"))

        def down(task):
            sent.append(task["items"][0]["id"])
            raise ValueError("offline")

        sent.clear()
        with self.assertRaisesRegex(ValueError, "offline"):
            brief_clients.run_batches(stream(), down, 2, None, None, "测试")
        self.assertEqual(sent, ["a"])
