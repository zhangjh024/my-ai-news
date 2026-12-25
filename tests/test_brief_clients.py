"""What the reviewers say when a client gives out. No client is started."""
from subprocess import CompletedProcess
from unittest import TestCase

from my_ai_news import brief_clients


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
