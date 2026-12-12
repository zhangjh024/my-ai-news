from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news.__main__ import main
from my_ai_news.http import Restricted
from test_state import SOURCE, OTHER, feed


class TestCLI(TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch("my_ai_news.catalog.load", return_value=[SOURCE, OTHER]))
        self.client = self.enterContext(patch("my_ai_news.http.Client")).return_value

    def call(self, cmd, *args):
        out, err = StringIO(), StringIO()
        with patch("sys.argv", ["news", cmd, "--data-dir", self.directory, *args]), \
                redirect_stdout(out), redirect_stderr(err):
            try:
                code = main()
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_typo_cannot_trigger_full_collection(self):
        code, _, error = self.call("collect", "--source", SOURCE.id, "--source", "typo")
        self.assertEqual(code, 2)
        self.assertIn("typo", error)
        self.client.get.assert_not_called()
        self.assertFalse(list(Path(self.directory).iterdir()))

    def test_partial_failure_exit_recovery_and_saved_report(self):
        self.client.get.side_effect = [Restricted("访问受限"), feed("base"),
                                       feed("recovered"), feed("new", "base")]
        code, result, err = self.call("collect")
        self.assertEqual(code, 1)
        self.assertIn("访问受限", err)
        self.assertIn("首次建基线", result)
        self.assertIn("失败 1 个", self.call("report")[1])
        self.assertEqual(self.call("collect", "--source", SOURCE.id)[0], 0)
        self.assertEqual(self.call("collect", "--source", OTHER.id)[0], 0)
        self.assertEqual(self.client.get.call_count, 4)
        code, preview, _ = self.call("report")
        self.assertEqual(code, 0)
        self.assertIn("曾失败，已恢复", preview)
        self.assertIn("新增 **1**", preview)
        code, path, _ = self.call("report", "--save")
        self.assertEqual(code, 0)
        self.assertEqual(Path(path.strip()).read_text(), preview)
        self.assertNotIn("[new]", self.call("report")[1])
        self.assertEqual(self.call("report", "--save")[1], path)
        self.assertEqual(self.client.get.call_count, 4)
