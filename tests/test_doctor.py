"""Real source lists, but no real client, browser, model or data directory."""
from contextlib import closing, redirect_stdout
from importlib import metadata
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from subprocess import CompletedProcess, TimeoutExpired
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

# Load modules that derive their paths before the tests replace judge.DOC and Path.home.
from my_ai_news import (brief_clients, catalog, doctor, github_review, judge, news_review, reader_zh, redlisten,
                        state, wechat, wechat_review, x_discover)
from my_ai_news.__main__ import main

LOGIN = dict(loggedIn=True, authMethod="claude.ai", apiProvider="firstParty", subscriptionType="pro")
OPTIONAL = {"Codex", "Claude Code", "Chrome 浏览器", "Playwright", "本地翻译模型", "Grok Build", "Grok Bot（Webhook）",
            "公众号本机处理程序"}
SOURCES = {"官网", "公众号", "新闻媒体", "社区", "X", "GitHub 与 Hugging Face", "论文", "通用筛选", "事件合并",
           "日常运行"}


class TestDoctor(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.data = self.root / "data"
        self.programs = {"codex", "claude", "grok"}
        self.packages = {"lxml": "6.2.1", "playwright": "1.66.0", "ctranslate2": "4.9.3", "sentencepiece": "0.2.3"}
        self.replies = {"codex": CompletedProcess([], 0, "", "Logged in using ChatGPT"),
                        "claude": CompletedProcess([], 0, json.dumps(LOGIN), "")}
        self.chrome = self.root / "chrome"
        self.chrome.touch()
        self.model = self.root / "model"
        self.model.mkdir()
        # The user's own WeChat reader. Doctor only looks at the file and must never start it.
        self.reader = self.root / ".config/my-ai-news/briefs" / wechat_review.LOCAL
        self.reader.parent.mkdir(parents=True)
        self.reader.write_text("#!/bin/sh\nexit 9\n")
        self.reader.chmod(0o700)
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(patch.object(redlisten, "KEY_FILE", self.root / "redlisten.key"))
        self.enterContext(patch.object(state, "DEFAULT_DIR", self.data))
        self.enterContext(patch.object(doctor, "CHROME", {sys.platform: str(self.chrome)}))
        self.enterContext(patch.object(reader_zh, "MODEL", self.model))
        self.enterContext(patch.object(metadata, "version", side_effect=self.version))
        self.enterContext(patch("shutil.which", side_effect=lambda name: name if name in self.programs else None))
        self.enterContext(patch.object(brief_clients.subprocess, "run", side_effect=self.client))

    def version(self, name):
        if name not in self.packages:
            raise metadata.PackageNotFoundError(name)
        return self.packages[name]

    def client(self, cmd, **options):
        # Anything beyond a login check would spend the user's subscription.
        self.assertIn(cmd[1:], (["login", "status"], ["--restricted", "auth", "status", "--json"]))
        if cmd[0] not in self.programs:
            raise FileNotFoundError(2, "No such file or directory", cmd[0])
        if isinstance(self.replies[cmd[0]], Exception):
            raise self.replies[cmd[0]]
        return self.replies[cmd[0]]

    def connect_bot(self):
        root = self.data / "x-discover"
        profile = self.data / "bot-webhook-private-test"
        for folder in (root, profile):
            folder.mkdir(mode=0o700, parents=True)
        self.url = "https://api2.cursor.sh/automations/webhook/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        self.key = "secret-test-key-" * 3
        x_discover._write(profile / "endpoint.json", json.dumps(dict(url=self.url, key=self.key)).encode())
        x_discover._write(root / "profile", profile.name.encode())
        target, _ = x_discover._connection(root)
        rule = x_discover.RULE.read_text(encoding="utf-8")
        x_discover._write(root / "bot-rule.sha256", x_discover._binding(target, rule))
        return profile / "endpoint.json"

    def doctor(self, *args):
        with patch("sys.argv", ["news", "doctor", *args]), redirect_stdout(StringIO()) as out:
            code = main()
        self.text = out.getvalue()
        rows = [line.strip().split(" ", 1) for line in self.text.splitlines() if line.startswith("  ")]
        self.notes = {name: note for _, line in rows for name, note in [line.split("：", 1)]}
        marks = {line.split("：", 1)[0]: mark for mark, line in rows}
        return code, {mark: {n for n, m in marks.items() if m == mark} for mark in "✓✗-"}

    def test_ready_machine_passes_and_nothing_is_written(self):
        self.connect_bot()
        credential = self.root / "redlisten.key"
        credential.write_text("rl_live_" + "test" * 7)
        credential.chmod(0o600)
        with closing(sqlite3.connect(self.data / "news.sqlite3")) as db:
            db.execute("CREATE TABLE runs (id INTEGER)")
        before = {p: p.stat().st_mtime_ns for p in self.root.rglob("*")}
        code, marks = self.doctor()
        self.assertEqual((code, marks["✗"], marks["-"]), (0, set(), set()), self.text)
        self.assertLessEqual(OPTIONAL | SOURCES, marks["✓"])
        self.assertIn("筛选库还没建", self.notes["SQLite 数据库"])
        self.assertIn("Redlisten 密钥已配置", self.notes["社区"])
        self.assertNotIn(credential.read_text(), self.text)
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.root.rglob("*")}, before)

    def test_missing_optional_tools_are_explained_but_never_fail(self):
        self.programs.clear()
        self.packages = {"lxml": "6.2.1"}
        self.chrome.unlink()
        self.model.rmdir()
        self.reader.unlink()
        code, marks = self.doctor()
        self.assertEqual((code, marks["✗"], marks["-"]), (0, set(), OPTIONAL), self.text)
        self.assertLessEqual(SOURCES, marks["✓"])
        self.assertIn("首次采集时自动创建", self.notes["数据目录"])
        self.assertIn("redlisten.key", self.notes["社区"])
        self.assertFalse(self.data.exists())
        self.assertIn("标 - 的 8 项是可选的", self.text)
        self.assertIn("wechat-review --client local", self.notes["公众号本机处理程序"])
        for name in OPTIONAL:
            self.assertNotIn("Errno", self.notes[name])

    def test_signed_out_or_stuck_clients_say_what_to_run(self):
        self.replies = {"codex": CompletedProcess([], 1, "", "Not logged in"),
                        "claude": CompletedProcess([], 1, json.dumps(dict(LOGIN, loggedIn=False)), "")}
        code, marks = self.doctor()
        self.assertEqual(code, 0)
        self.assertLessEqual({"Codex", "Claude Code"}, marks["-"])
        self.assertIn("codex login", self.notes["Codex"])
        self.assertIn("claude auth login", self.notes["Claude Code"])
        self.replies["claude"] = CompletedProcess([], 0, json.dumps(dict(LOGIN, authMethod="apiKey")), "")
        self.replies["codex"] = TimeoutExpired("codex", 15)
        code, marks = self.doctor()
        self.assertLessEqual({"Codex", "Claude Code"}, marks["-"])
        self.assertIn("15 秒没有回应", self.notes["Codex"])

    def test_a_real_run_reports_a_missing_client_in_the_same_words(self):
        self.programs.clear()
        for run, name in ((brief_clients.codex, "Codex"), (brief_clients.claude, "Claude Code")):
            with self.assertRaisesRegex(ValueError, "^没有安装 " + name):
                run({}, "model", "low")

    def test_package_versions_follow_the_requirements_files(self):
        self.packages.update(lxml="4.9.3", ctranslate2="4.8.0")
        code, marks = self.doctor()
        self.assertEqual((code, marks["✗"]), (1, {"Python 依赖"}))
        self.assertIn("需要 lxml>=5.3,<7，现在是 4.9.3", self.notes["Python 依赖"])
        self.assertIn("本地翻译模型", marks["-"])
        self.assertIn("requirements-translate.txt", self.notes["本地翻译模型"])
        self.assertLessEqual(SOURCES, marks["✓"])

    def test_install_command_creates_the_environment_only_when_it_is_missing(self):
        (self.root / "requirements.txt").write_text("# note\nlxml>=5.3,<7\n")
        self.packages.clear()
        with patch.object(catalog, "ROOT", self.root):
            with self.assertRaisesRegex(ValueError, "缺少 lxml。.*python3 -m venv .venv && "):
                doctor._requirements("requirements.txt")
            (self.root / ".venv/bin").mkdir(parents=True)
            (self.root / ".venv/bin/python").touch()
            # Recreating it with a different python3 would break a working environment.
            with self.assertRaisesRegex(ValueError, "运行 .venv/bin/python -m pip"):
                doctor._requirements("requirements.txt")

    def test_a_broken_list_or_missing_prompt_fails_only_its_own_line(self):
        listing = self.root / "wechat.md"
        listing.write_text("| 名称 | 订阅地址 | 分级 |\n|---|---|---|\n| 某号 | https://example.org/feed | 一级 |\n")
        method = self.root / "method.md"
        method.write_text("> 标准版本：3\n\n## 第一遍\n", encoding="utf-8")
        with patch.object(wechat, "LIST", listing), patch.object(judge, "DOC", method), \
                patch.object(github_review, "PROMPT", self.root / "review.txt"):
            code, marks = self.doctor()
        # The community prompts are cut from the same method document as the general one.
        self.assertEqual((code, marks["✗"]), (1, {"公众号", "社区", "GitHub 与 Hugging Face", "通用筛选", "事件合并"}))
        self.assertIn("第一遍：逐条读", self.notes["通用筛选"])
        self.assertIn("什么算同一件事", self.notes["事件合并"])
        self.assertIn("第一遍：逐条读", self.notes["社区"])
        self.assertIn("第 3 行（docs/sources/wechat/wechat.md）", self.notes["公众号"])
        self.assertEqual(self.notes["GitHub 与 Hugging Face"], "找不到 ~/review.txt")
        self.assertIn("有 5 项要先处理", self.text)

    def test_the_wechat_prompt_must_be_brought_up_to_a_newer_standard_first(self):
        method = self.root / "method.md"
        current = f"> 标准版本：{wechat_review.STANDARD}"
        text = judge.DOC.read_text(encoding="utf-8")
        self.assertIn(current, text)  # The prompt was written for the standard now in the method document.
        method.write_text(text.replace(current, "> 标准版本：999"), encoding="utf-8")
        with patch.object(judge, "DOC", method):
            code, marks = self.doctor()
        self.assertEqual((code, marks["✗"]), (1, {"公众号"}), self.text)
        self.assertIn(f"还是按第 {wechat_review.STANDARD} 版写的", self.notes["公众号"])
        self.reader.chmod(0o722)
        code, marks = self.doctor()
        self.assertEqual(code, 0, self.text)
        self.assertIn("公众号本机处理程序", marks["-"])
        self.assertIn("不可由其他用户写入", self.notes["公众号本机处理程序"])

    def test_a_fault_in_the_program_is_not_blamed_on_the_packages(self):
        with patch.dict(sys.modules, {"my_ai_news.jike": None}), self.assertRaises(ImportError):
            self.doctor()

    def test_unreadable_databases_are_reported_before_collection(self):
        self.data.mkdir()
        path = self.data / "news.sqlite3"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE entries (body TEXT)")
            db.executemany("INSERT INTO entries VALUES (?)", [("text" * 900,)] * 50)
            db.commit()
        whole = path.read_bytes()
        self.assertEqual(self.doctor()[0], 0, self.text)
        for damaged in (whole[:len(whole) // 2], b"not a database " * 100):
            path.write_bytes(damaged)
            code, marks = self.doctor("--data-dir", str(self.data))
            self.assertEqual((code, marks["✗"]), (1, {"SQLite 数据库"}))
            self.assertIn("采集库 news.sqlite3 打不开", self.notes["SQLite 数据库"])
            self.assertEqual(path.read_bytes(), damaged)

    @skipIf(os.geteuid() == 0, "root ignores permissions")
    def test_data_directory_needs_write_access(self):
        self.data.mkdir(mode=0o500)
        for folder in (self.data, self.data / "new"):
            code, marks = self.doctor("--data-dir", str(folder))
            self.assertEqual((code, marks["✗"]), (1, {"数据目录"}))
            self.assertIn("~/data 没有读写权限", self.notes["数据目录"])

    def test_webhook_problems_are_reported_without_the_address_or_key(self):
        endpoint = self.connect_bot()
        self.doctor()
        output = self.text
        endpoint.chmod(0o644)
        code, marks = self.doctor()
        self.assertEqual((code, marks["-"]), (0, {"Grok Bot（Webhook）"}))
        for secret in (self.url, self.key, self.url.rsplit("/", 1)[1]):
            self.assertNotIn(secret, output + self.text)

    def test_grok_outside_path_works_for_discovery_only(self):
        self.programs = {"codex", "claude", str(self.root / ".grok/bin/grok")}
        code, marks = self.doctor()
        self.assertIn("Grok Build", marks["✓"])
        self.assertIn("--x-build 会找不到", self.notes["Grok Build"])


class TestStart(TestCase):
    def test_missing_packages_still_give_a_full_report(self):
        with TemporaryDirectory() as home:
            result = subprocess.run([sys.executable, "-S", "-m", "my_ai_news", "doctor"], cwd=catalog.ROOT / "src",
                                    env=dict(HOME=home, PATH="", PYTHONUTF8="1"), capture_output=True, text=True,
                                    encoding="utf-8")
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        self.assertIn("✗ Python 依赖：缺少 lxml", result.stdout)
        self.assertIn("- 公众号：没检查", result.stdout)
        self.assertIn("✓ 官网", result.stdout)
        self.assertIn("有 1 项要先处理", result.stdout)

    def test_old_python_is_named_instead_of_a_missing_module(self):
        result = subprocess.run([sys.executable, "-c", "import sys; sys.version_info = (3, 10, 4); import my_ai_news"],
                                cwd=catalog.ROOT / "src", env=dict(os.environ, PYTHONUTF8="1"), capture_output=True,
                                text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stderr.startswith("需要 Python 3.11 或更新版本"), result.stderr)
