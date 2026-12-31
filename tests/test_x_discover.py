from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import grok_build, state, x_discover
from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError


class LoginTest(TestCase):
    def test_first_answer_after_idle_days_does_not_count(self):
        def answers(*texts):
            return [CompletedProcess([], 0, text, "") for text in texts]

        out, there = "You are not authenticated.\n", "You are logged in with grok.com.\n"
        for given, wanted, calls in ((answers(there), True, 1), (answers(out, there), True, 2), (answers(out, out), False, 2),
                                     (TimeoutExpired("grok", 40), True, 1)):
            with self.subTest(given=given), patch.object(grok_build.subprocess, "run", side_effect=given) as run:
                self.assertEqual((grok_build.signed_in("/fake/grok"), run.call_count), (wanted, calls))


class DiscoverTest(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(state, "DEFAULT_DIR", self.home))
        self.https = self.enterContext(patch("my_ai_news.x_discover.http.client.HTTPSConnection"))
        self.executable = self.enterContext(patch.object(grok_build, "discovery_executable", return_value="/fake/grok"))
        self.build = self.enterContext(patch.object(grok_build, "_run", side_effect=self.answer))
        self.signed_in = self.enterContext(patch.object(grok_build, "signed_in", return_value=True))
        self.post = self.https.return_value.request
        self.response = self.https.return_value.getresponse.return_value
        self.response.status = 200
        self.root = self.home / "x-discover"
        self.root.mkdir(mode=0o700)
        profile = self.home / "bot-webhook-private-test"
        profile.mkdir(mode=0o700)
        self.endpoint = profile / "endpoint.json"
        self.url = "https://api2.cursor.sh/automations/webhook/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        self.key = "secret-test-key-" * 3
        x_discover._write(self.endpoint, json.dumps(dict(url=self.url, key=self.key)).encode())
        x_discover._write(self.root / "profile", profile.name.encode())
        # Reading the posts again is tested on its own, in test_x_found.
        self.keep = self.enterContext(patch("my_ai_news.x_found.save", return_value=True))
        self.saved = self.home / "readback.txt"
        self.saved.write_text(x_discover.RULE.read_text().strip())
        self.assertEqual(self.cli("--record-bot-rule", str(self.saved))[0], 0)

    def cli(self, *args):
        out = StringIO()
        with patch("sys.argv", ["news", "x-discover", *args]), redirect_stdout(out), redirect_stderr(out):
            try:
                code = main()
            except SystemExit as exc:
                code = exc.code
        text = out.getvalue()
        self.assertNotIn(self.key, text)
        self.assertNotIn(self.url, text)
        self.assertNotIn(self.url.split("/")[-1], text)
        return code, text

    def deliver(self, method, path, body, headers):
        self.assertEqual((method, path), ("POST", self.url.split(".sh")[-1]))
        self.assertEqual(headers["Authorization"], "Bearer " + self.key)
        msg = json.loads(body)
        self.assertEqual(set(msg), {"mode", "request", "nonce"})
        self.assertEqual(msg.pop("mode"), "x-discover-v1")
        self.assertRegex(msg["nonce"], "^[a-f0-9]{32}$")
        self.task = self.root / msg["request"]
        self.assertEqual((self.task / "request.json").read_bytes(), body)
        self.outbox = self.task / "outbox"
        self.assertFalse(list(self.outbox.iterdir()))
        window = json.loads((self.task / "window.json").read_text())
        start, stop = map(datetime.fromisoformat, (window["start"], window["stop"]))
        self.assertEqual(stop - start, timedelta(hours=48))
        self.assertEqual(window["lang"], "en")
        self.assertEqual(stop.utcoffset(), timedelta())
        self.reply = self.sample(msg, stop)
        (self.outbox / "started.json").write_text(json.dumps(msg))
        self.save_result()

    def sample(self, msg, stop):
        stamp = stop - timedelta(hours=1)
        pid = str((int(stamp.timestamp() * 1000) - 1288834974657) << 22)
        event = dict(title="测试 [link](javascript:void)", what="模型", why="首次公开",
                     url="https://x.com/OpenAI/status/" + pid, published=x_discover._timestamp(stamp),
                     author="@OpenAI", likes=0, replies=1, reposts=None,
                     links=[], text="English original " + ("长文🧪" * 12000), full=True)
        return dict(**msg, events=[event], queries=["new lang:en"], accounts=[],
                    gaps=[], count=1, end=msg["nonce"])

    def answer(self, prompt, timeout, *, discovery_binary):
        self.assertEqual(discovery_binary, "/fake/grok")
        self.assertGreater(timeout, 0)
        line = next(s for s in prompt.splitlines() if s.startswith("本次参数为 "))
        params = json.loads(line.removeprefix("本次参数为 "))
        msg = {k: params.pop(k) for k in ("request", "nonce")}
        task = self.root / msg["request"]
        self.assertEqual(params, json.loads((task / "window.json").read_text()))
        self.assertEqual(prompt, (task / "build/prompt.txt").read_text())
        self.assertNotIn(self.key, prompt)
        self.assertNotIn(self.url, prompt)
        self.assertNotIn("OpenAI", prompt)
        reply = self.sample(msg, datetime.fromisoformat(params["stop"]))
        reply["queries"] = ["different lang:en"]
        calls = [dict(tool="x_keyword_search", args=dict(query=reply["queries"][0]))]
        return json.dumps(reply, ensure_ascii=False), dict(model="test", calls=calls)

    def save_result(self):
        data = json.dumps(self.reply, ensure_ascii=False).encode()
        (self.outbox / "reply.json").write_bytes(data)
        entry = dict(name="reply.json", cloud_bytes=len(data), cloud_sha256=hashlib.sha256(data).hexdigest())
        manifest = dict(request=self.reply["request"], nonce=self.reply["nonce"],
                        count=self.reply["count"], files=[entry])
        (self.outbox / "manifest.json").write_text(json.dumps(manifest))

    def test_check_and_preflight_do_not_send(self):
        self.assertIn("READY", self.cli("--check")[1])
        for args in ((), ("--o", "sample"), ("--once", "../bad"), ("--verify", "missing"),
                     ("--once", "ab", "--timeout", "-1"), ("--once", "ab", "--timeout", "0"),
                     ("--once", "ab", "--check")):
            self.assertNotEqual(self.cli(*args)[0], 0)
        self.https.assert_not_called()
        self.build.assert_not_called()
        self.assertEqual({p.name for p in self.root.iterdir()}, {"profile", "bot-rule.sha256"})

    def test_bad_profile_does_not_send_or_leak(self):
        self.endpoint.chmod(0o644)
        self.assertNotEqual(self.cli("--once", "bad")[0], 0)
        self.endpoint.chmod(0o600)
        self.endpoint.write_text(json.dumps(dict(url=self.url.replace(".sh/", ".sh.invalid/"), key=self.key)))
        self.assertNotEqual(self.cli("--once", "bad")[0], 0)
        self.endpoint.write_text(self.key)
        self.assertNotEqual(self.cli("--check")[0], 0)
        (self.root / "profile").unlink()
        self.assertNotEqual(self.cli("--check")[0], 0)
        self.https.assert_not_called()
        self.build.assert_not_called()
        self.assertFalse(list(self.root.glob("*.job")))

    def test_rule_and_executable_are_checked_before_reserving_a_name(self):
        (self.root / "bot-rule.sha256").unlink()
        self.assertIn("PENDING_BOT_RULE", self.cli("--once", "new")[1])
        self.assertNotEqual(self.cli("--record-bot-rule", str(x_discover.RULE))[0], 0)
        saved = self.saved.read_text()
        self.saved.write_text(saved.replace("低赞新项目", "热门项目"))
        self.assertNotEqual(self.cli("--record-bot-rule", str(self.saved))[0], 0)
        self.saved.write_text(saved.replace("\n\n", "\n") + "\n附录（只适用于第 1 条的单字段回声分支）")
        self.assertEqual(self.cli("--record-bot-rule", str(self.saved))[0], 0)
        self.assertIn("READY", self.cli("--check")[1])
        self.saved.write_text(saved.replace("新玩法", "新产品"))
        with patch.object(x_discover, "RULE", self.saved):
            self.assertIn("PENDING_BOT_RULE", self.cli("--once", "new")[1])
        self.executable.side_effect = CollectionError("missing")
        self.assertIn("missing", self.cli("--once", "new")[1])
        self.assertEqual(self.cli("--preview")[0], 0)
        self.https.assert_not_called()
        self.build.assert_not_called()
        self.assertFalse(list(self.root.glob("*.job")))

    def test_daily_force_pays_once_per_round_even_when_saving_fails(self):
        from my_ai_news import daily

        self.post.side_effect = self.deliver
        self.keep.side_effect = [False, True, True]
        commands = []

        def runner(argv, **kwargs):
            commands.append(argv[:3])
            code, text = self.cli(*argv[1:])
            return daily.Ran(code, err=text if code else "", argv=tuple(argv))

        def run(**kwargs):
            with redirect_stdout(StringIO()):
                return daily.run(self.home, runner=runner, config=daily.load([daily.CONFIG]), **kwargs)

        start = dict(force=True, tasks=("x-discover",))
        self.assertEqual(run(**start), 1)
        self.assertEqual((self.post.call_count, self.build.call_count), (1, 1))
        self.assertEqual(run(resume_force=1), 0)
        self.assertEqual(run(resume_force=1), 0)
        self.assertEqual((self.post.call_count, self.build.call_count), (1, 1))
        self.assertEqual(run(**start), 0)
        self.assertEqual([a[1] for a in commands], ["--once", "--verify", "--save", "--once"])
        self.assertEqual(len({a[2] for a in commands[:3]}), 1)
        self.assertNotEqual(commands[0][2], commands[-1][2])
        self.assertEqual((self.post.call_count, self.build.call_count), (2, 2))

    def test_send_once_verify_offline_and_keep_files_private(self):
        self.post.side_effect = self.deliver
        code, text = self.cli("--once", "claude-first", "--timeout", "60")
        self.assertEqual(code, 0, text)
        self.assertIn("VERIFIED", text)
        self.assertIn("results.md", text)
        report = (self.task / "results.md").read_text()
        self.assertIn("点赞 0", report)
        self.assertNotIn("[link](", report)
        self.assertNotIn(self.key, (self.task / "status.jsonl").read_text())
        stats = json.loads((self.task / "validation.json").read_text())
        self.assertGreater(stats["bot"]["chars"], 30000)
        self.assertGreater(stats["build"]["chars"], 30000)
        self.assertEqual((stats["count"], stats["overlap"], stats["build_only"]), (1, 1, 0))
        self.assertEqual(stats["bot"]["window"], stats["build"]["window"])
        search = self.cli("--preview")[1].strip()
        self.assertEqual(search, self.build.call_args.args[0].splitlines()[0])
        self.assertIn("3. " + search + "\n", (self.task / "bot-rule.txt").read_text())
        self.assertEqual(hashlib.sha256(search.encode()).hexdigest(), stats["build"]["search_sha256"])
        self.assertIn("低赞新项目", search)
        self.assertNotIn(self.reply["nonce"], text)
        self.assertNotEqual(self.cli("--once", "claude-first")[0], 0)
        self.endpoint.unlink()
        self.executable.side_effect = AssertionError("offline")
        with patch.object(x_discover, "listed_accounts", return_value={}):
            self.assertEqual(self.cli("--verify", "claude-first")[0], 0)
        self.assertEqual(self.post.call_count, 1)
        self.build.assert_called_once()
        self.assertFalse(list(self.home.rglob("*.sqlite3")))
        self.assertEqual(os.stat(self.task).st_mode & 0o077, 0)

    def test_timeout_and_late_files_never_resubmit(self):
        code, message = self.cli("--once", "late", "--timeout", "1")
        self.assertNotEqual(code, 0)
        self.assertIn("--verify late", message)
        self.assertIn("PARTIAL", message)
        self.assertNotEqual(self.cli("--verify", "late")[0], 0)
        self.assertNotEqual(self.cli("--once", "late")[0], 0)
        self.deliver(*self.post.call_args.args)
        self.assertTrue((self.task / "build-results.md").exists())
        self.assertFalse((self.task / "results.md").exists())
        self.assertEqual(self.cli("--verify", "late")[0], 0)
        self.post.assert_called_once()
        self.build.assert_called_once()

    def test_disconnect_and_redirect_do_not_retry(self):
        self.post.side_effect = TimeoutError(self.key)
        self.assertIn("uncertain", self.cli("--once", "unknown", "--timeout", "1")[1])
        self.post.side_effect = None
        self.response.status = 302
        self.assertIn("HTTP 302", self.cli("--once", "redirect")[1])
        for name in ("unknown", "redirect"):
            self.assertNotEqual(self.cli("--once", name)[0], 0)
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(self.build.call_count, 2)

    def test_build_failure_keeps_bot_and_never_falls_back_to_legacy_success(self):
        self.post.side_effect = self.deliver
        self.build.side_effect = OSError(self.key)
        code, text = self.cli("--once", "failed-build")
        self.assertNotEqual(code, 0)
        self.assertIn("PARTIAL", text)
        self.assertTrue((self.task / "bot-results.md").exists())
        self.assertNotIn(self.key, (self.task / "build-error.json").read_text())
        self.assertFalse((self.task / "merged.json").exists())
        self.assertNotEqual(self.cli("--verify", "failed-build")[0], 0)
        (self.task / "build").rename(self.task / "unavailable")
        self.assertIn("PARTIAL", self.cli("--verify", "failed-build")[1])
        self.assertNotEqual(self.cli("--once", "failed-build")[0], 0)
        self.post.assert_called_once()
        self.build.assert_called_once()

    def test_finds_are_saved_after_a_search_and_again_on_request_without_grok(self):
        self.post.side_effect = self.deliver
        library = self.home / "library"
        self.assertEqual(self.cli("--once", "first", "--data-dir", str(library))[0], 0)
        folder, name, events = self.keep.call_args.args
        self.assertEqual((folder, name), (library, "first"))
        self.assertEqual([e["ranks"] for e in events], [dict(bot=1, build=1)])
        # One search failed. What the other one found is kept, and the job still counts as unfinished.
        self.build.side_effect = OSError("no")
        code, text = self.cli("--once", "half")
        self.assertNotEqual(code, 0)
        self.assertIn("PARTIAL", text)
        self.assertEqual([e["ranks"] for e in self.keep.call_args.args[2]], [dict(bot=1)])
        self.assertEqual(self.keep.call_args.args[0], self.home)
        sent, saved = self.post.call_count, self.keep.call_count
        self.assertNotEqual(self.cli("--save", "half")[0], 0)
        self.assertEqual(self.cli("--save", "first")[0], 0)
        self.assertEqual(self.cli("--verify", "first")[0], 0)
        self.keep.return_value = False
        code, text = self.cli("--save", "first")
        self.assertNotEqual(code, 0)
        self.assertIn("--save first", text)
        self.assertEqual((self.post.call_count, self.keep.call_count), (sent, saved + 3))
        self.assertNotEqual(self.cli("--save", "never-ran")[0], 0)

    def test_nothing_is_submitted_or_used_up_without_a_login(self):
        self.signed_in.return_value = False
        code, text = self.cli("--once", "first")
        self.assertNotEqual(code, 0)
        self.assertIn("grok login", text)
        self.post.assert_not_called()
        self.build.assert_not_called()
        self.signed_in.return_value = True
        self.post.side_effect = self.deliver
        self.assertEqual(self.cli("--once", "first")[0], 0)  # The name is still free.

    def test_legacy_bot_job_can_be_verified_without_build_or_configuration(self):
        with redirect_stdout(StringIO()):
            task, body, _ = x_discover._prepare(self.root, "legacy", self.saved.read_text())
        (self.root / "legacy.job").write_text(task.name)
        (task / "build/prompt.txt").unlink()
        (task / "build").rmdir()
        (task / "bot-rule.txt").unlink()
        self.deliver("POST", self.url.split(".sh")[-1], body, {"Authorization": "Bearer " + self.key})
        self.endpoint.unlink()
        self.assertEqual(self.cli("--verify", "legacy")[0], 0)
        self.assertEqual(json.loads((task / "validation.json").read_text())["count"], 1)
        self.assertFalse((task / "merged.json").exists())
        self.executable.assert_not_called()
        self.https.assert_not_called()
        self.build.assert_not_called()

    def test_merge_retains_unique_posts_threads_and_links_and_both_ranks(self):
        def extra(row, offset):
            pid = int(row["url"].rsplit("/", 1)[1]) + offset
            return dict(row, author="indie", url=f"https://x.com/indie/status/{pid}", likes=0)

        def bot_answer(*args):
            self.deliver(*args)
            row = self.reply["events"][0]
            row.update(text="Root", links=["https://one.test"], full=False, likes=27)
            self.reply.update(events=[row, extra(row, 1) | {"full": True}], count=2)
            self.save_result()

        def build_answer(*args, **kwargs):
            text, tools = self.answer(*args, **kwargs)
            doc = json.loads(text)
            row = doc["events"][0]
            row.update(text="Root\n\nFollow up", links=["https://two.test"], likes=None)
            doc.update(events=[extra(row, 2), row], count=2)
            return json.dumps(doc), tools

        self.post.side_effect = bot_answer
        self.build.side_effect = build_answer
        code, output = self.cli("--once", "union")
        self.assertEqual(code, 0, output)
        merged = json.loads((self.task / "merged.json").read_text())
        summary = merged["summary"]
        self.assertEqual([summary[k] for k in ("count", "bot_only", "build_only", "overlap",
                                                "needs_review", "outside_list")], [3, 1, 1, 1, 1, 2])
        common, build, bot = merged["events"]
        self.assertEqual(common["ranks"], {"bot": 1, "build": 2})
        self.assertEqual((build["ranks"], bot["ranks"]), ({"build": 1}, {"bot": 2}))
        self.assertEqual(common["text"], "Root\n\nFollow up")
        self.assertEqual(common["text_source"], "build")
        self.assertEqual(common["likes"], 27)
        self.assertEqual(common["links"], ["https://one.test", "https://two.test"])
        self.assertEqual(len(common["review"]), 3)
        self.assertIn("正文或续帖有差异", (self.task / "results.md").read_text())
        self.assertEqual(json.loads((self.outbox / "reply.json").read_text())["events"][0]["text"], "Root")
        self.assertEqual(self.cli("--verify", "union")[0], 0)
        self.build.assert_called_once()
        self.post.assert_called_once()

    def test_one_bad_build_time_keeps_the_other_fifteen_at_their_original_ranks(self):
        def build_answer(*args, **kwargs):
            text, tools = self.answer(*args, **kwargs)
            doc = json.loads(text)
            row = doc["events"][0]
            base, uid = row["url"].rsplit("/", 1)
            rows = [dict(row, url=f"{base}/{int(uid) + n}", text="English post") for n in range(1, 17)]
            rows[1]["published"] = "2020-01-01T00:00:00Z"
            return json.dumps(dict(doc, events=rows, count=16)), tools

        self.post.side_effect = self.deliver
        self.build.side_effect = build_answer
        code, output = self.cli("--once", "one-bad")
        self.assertEqual(code, 0, output)
        self.assertIn("跳过 Build 第 2 条", output)
        reply = self.task / "build/reply.json"
        original = reply.read_bytes()
        bad = json.loads(original)["events"][1]["url"]
        stats = json.loads((self.task / "validation.json").read_text())
        self.assertEqual((stats["count"], stats["build"]["received"], stats["build"]["count"]), (16, 16, 15))
        issue, = stats["build"]["skipped"]
        self.assertEqual((issue["ranks"], issue["post_id"]), ({"build": 2}, bad.rsplit("/", 1)[1]))
        self.assertIn("48 小时", issue["reason"])
        self.assertIn("2020-01-01", issue["reason"])
        self.assertEqual(json.loads((self.task / "build-skipped.json").read_text()), [issue])
        self.assertIn("跳过 Build 第 2 条", (self.task / "results.md").read_text())
        self.assertIn("## 16. ", (self.task / "build-results.md").read_text())
        events = json.loads((self.task / "merged.json").read_text())["events"]
        self.assertEqual([e["ranks"]["build"] for e in events if "build" in e["ranks"]], [1, *range(3, 17)])
        self.assertNotIn(bad, [e["url"] for e in events])
        self.assertEqual(self.cli("--verify", "one-bad")[0], 0)
        self.assertEqual(self.cli("--save", "one-bad")[0], 0)
        self.assertEqual(reply.read_bytes(), original)
        self.assertEqual([c.args[2] for c in self.keep.call_args_list], [events, events])
        self.post.assert_called_once()
        self.build.assert_called_once()

    def test_save_without_verify_records_bad_bot_rows_and_keeps_first_valid_duplicate(self):
        # The Bot finished late, so its receipt has never been through --verify.
        self.cli("--once", "late-rows", "--timeout", "1")
        self.deliver(*self.post.call_args.args)
        row = self.reply["events"][0]
        rows = [None, dict(row, url="not a link"), dict(row, author="wrong"), dict(row, full=1),
                dict(row, likes=-1), dict(row, published="bad"), row, row]
        self.reply.update(events=rows, count=len(rows))
        self.save_result()
        code, output = self.cli("--save", "late-rows")
        self.assertEqual(code, 0, output)
        issues = json.loads((self.task / "bot-skipped.json").read_text())
        self.assertEqual([r["ranks"]["bot"] for r in issues], [1, 2, 3, 4, 5, 6, 8])
        self.assertIsNone(issues[0]["post_id"])
        self.assertIn("重复", issues[-1]["reason"])
        self.assertNotIn("not a link", output)
        event, = self.keep.call_args.args[2]
        self.assertEqual(event["ranks"], dict(bot=7, build=1))
        self.assertEqual(self.cli("--verify", "late-rows")[0], 0)
        self.post.assert_called_once()
        self.build.assert_called_once()

    def test_one_unusable_source_still_saves_the_other_with_original_ranks(self):
        def bot_answer(*args):
            self.deliver(*args)
            row = self.reply["events"][0]
            self.reply.update(events=[{}, row], count=2)
            self.save_result()

        def invalid_build(*args, **kwargs):
            text, tools = self.answer(*args, **kwargs)
            doc = json.loads(text)
            doc["events"][0]["published"] = "2020-01-01T00:00:00Z"
            return json.dumps(doc), tools

        self.post.side_effect = bot_answer
        self.build.side_effect = invalid_build
        code, output = self.cli("--once", "bad-side")
        self.assertNotEqual(code, 0)
        self.assertIn("PARTIAL", output)
        self.assertIn("没有可用候选", output)
        self.assertTrue((self.task / "build-skipped.json").exists())
        self.assertEqual([e["ranks"] for e in self.keep.call_args.args[2]], [{"bot": 2}])

    def test_author_conflict_only_removes_the_contested_post(self):
        def build_answer(*args, **kwargs):
            text, tools = self.answer(*args, **kwargs)
            doc = json.loads(text.replace("OpenAI", "AnotherAuthor"))
            row = doc["events"][0]
            base, uid = row["url"].rsplit("/", 1)
            doc.update(events=[row, dict(row, url=f"{base}/{int(uid) + 1}")], count=2)
            return json.dumps(doc), tools

        self.post.side_effect = self.deliver
        self.build.side_effect = build_answer
        code, output = self.cli("--once", "one-conflict")
        self.assertEqual(code, 0, output)
        self.assertIn("作者不一致", output)
        summary = json.loads((self.task / "validation.json").read_text())
        self.assertEqual([summary[k] for k in ("count", "overlap", "bot_only", "build_only")], [1, 0, 0, 1])
        self.assertEqual(summary["conflicts"][0]["ranks"], dict(bot=1, build=1))
        self.assertEqual([e["ranks"] for e in self.keep.call_args.args[2]], [{"build": 2}])

    def test_mismatched_authors_for_one_id_prevent_merge(self):
        def conflict(*args, **kwargs):
            text, tools = self.answer(*args, **kwargs)
            return text.replace("OpenAI", "AnotherAuthor"), tools

        self.post.side_effect = self.deliver
        self.build.side_effect = conflict
        code, output = self.cli("--once", "conflict")
        self.assertNotEqual(code, 0)
        self.assertIn("作者不一致", output)
        self.assertFalse((self.task / "merged.json").exists())
        self.keep.assert_not_called()

    def test_tool_record_exposes_filters_omitted_in_build_reply(self):
        def filtered(*args, **kwargs):
            text, tools = self.answer(*args, **kwargs)
            tools["calls"][0]["args"]["query"] += " min_faves:10"
            return text, tools

        self.post.side_effect = self.deliver
        self.build.side_effect = filtered
        code, output = self.cli("--once", "filter")
        self.assertNotEqual(code, 0)
        self.assertIn("REVIEW", output)
        self.assertNotIn("VERIFIED", output)
        stats = json.loads((self.task / "validation.json").read_text())
        self.assertTrue(stats["like_filter_warning"])
        self.assertEqual((stats["build"]["like_filters"], stats["build"]["tool_like_filters"]), (0, 1))
        self.assertIn("REVIEW", self.cli("--verify", "filter")[1])
        self.post.assert_called_once()
        self.build.assert_called_once()

    def test_build_files_and_task_prompt_are_checked_on_every_replay(self):
        self.post.side_effect = self.deliver
        self.assertEqual(self.cli("--once", "checked")[0], 0)
        for filename in ("build/reply.json", "build/tools.json", "build/prompt.txt",
                         "build/receipt.json", "bot-rule.txt"):
            with self.subTest(filename=filename):
                path = self.task / filename
                before = path.read_bytes()
                path.write_bytes(before.replace("低赞".encode(), "热门".encode()) if filename == "bot-rule.txt"
                                 else before + b"x")
                code, output = self.cli("--verify", "checked")
                self.assertNotEqual(code, 0)
                self.assertNotIn("VERIFIED", output)
                path.write_bytes(before)
        self.assertEqual(self.cli("--verify", "checked")[0], 0)
        self.post.assert_called_once()
        self.build.assert_called_once()

    def test_invalid_payload_cannot_be_reported_as_verified(self):
        self.cli("--once", "bad", "--timeout", "1")
        for bad in ("short", "hash", "count", "end", "nonce", "date", "link", "empty", "symlink"):
            with self.subTest(bad=bad):
                self.deliver(*self.post.call_args.args)
                reply_path = self.outbox / "reply.json"
                if bad == "short":
                    reply_path.write_bytes(reply_path.read_bytes()[:-1])
                elif bad == "hash":
                    reply_path.write_bytes(reply_path.read_bytes().replace(b"English", b"Changed"))
                elif bad == "symlink":
                    reply_path.unlink()
                    reply_path.symlink_to(self.endpoint)
                else:
                    if bad == "date":
                        self.reply["events"][0]["published"] = "2020-01-01T00:00:00Z"
                    elif bad == "link":
                        self.reply["events"][0]["url"] = "https://invalid.example/"
                    elif bad == "empty":
                        self.reply.update(count=0, events=[])
                    else:
                        self.reply[bad] = 99 if bad == "count" else "0" * 32
                    self.save_result()
                code, out = self.cli("--verify", "bad")
                self.assertNotEqual(code, 0)
                self.assertNotIn("VERIFIED", out)
                self.assertFalse((self.task / "results.md").exists())
                skipped = self.task / "bot-skipped.json"
                self.assertEqual(skipped.exists(), bad in ("date", "link"))
                skipped.unlink(missing_ok=True)
                for child in self.outbox.iterdir():
                    child.unlink()
        self.post.assert_called_once()


class DiscoveryStreamTest(TestCase):
    def stream(self, tools):
        frames = []
        for i, (tool, params) in enumerate(tools):
            info = dict(variant="XSearch", backend=True)
            use = dict(type="tool_use", name="X search:", id=str(i), input=info)
            result = dict(type="tool_result", tool_use_id=str(i), is_error=False,
                          content=json.dumps(dict(name=tool, input=json.dumps(params))))
            frames.append(dict(type="assistant", message=dict(content=[use])))
            frames.append(dict(type="user", message=dict(content=[result])))
        frames.append(dict(type="result", subtype="success", is_error=False, stop_reason="end_turn",
                           session_id="not-to-archive", result='{"events": []}'))
        return frames

    def test_search_and_thread_only_in_temporary_directory(self):
        tools = [("x_keyword_search", dict(query="AI lang:en", limit=25, mode="Top")),
                 ("x_semantic_search", dict(query="hands on", private="not-to-archive")),
                 ("x_thread_fetch", dict(post_id="2133231120334385338"))]
        stream = "\n".join(map(json.dumps, self.stream(tools)))
        with patch.object(grok_build.subprocess, "Popen") as popen:
            child = popen.return_value.__enter__.return_value
            child.returncode = 0
            child.communicate.return_value = (stream, "")
            text, evidence = grok_build._run("shared", 60, discovery_binary="/fake/grok")
        self.assertEqual(json.loads(text), {"events": []})
        self.assertEqual([x["tool"] for x in evidence["calls"]], [t[0] for t in tools])
        self.assertNotIn("not-to-archive", json.dumps(evidence))
        popen.assert_called_once()
        args, = popen.call_args.args
        self.assertEqual(args[0], "/fake/grok")
        self.assertEqual(args[args.index("-p") + 1], "shared")
        self.assertIn("--no-memory", args)
        self.assertIn("web_search", args[args.index("--disallowed-tools") + 1].split(","))
        self.assertIn("--no-subagents", args)
        self.assertFalse(Path(popen.call_args.kwargs["cwd"]).exists())
        self.assertEqual(popen.call_args.kwargs["env"]["GROK_WORKFLOWS"], "0")

    def test_missing_search_unpaired_return_and_unexpected_tool_rejected(self):
        events = self.stream([("x_keyword_search", dict(query="demo"))])
        web = self.stream([("x_keyword_search", dict(query="demo"))])
        web[0]["message"]["content"][0].update(name="web_search", input=dict(query="site:x.com/a/status/123"))
        for bad in (events[:1] + events[-1:], events[1:], events[-1:], web,
                    self.stream([("x_thread_fetch", dict(post_id="2133231120334385338"))]),
                    self.stream([("unexpected", dict(query="demo"))])):
            with self.assertRaises(CollectionError):
                result = CompletedProcess([], 0, "\n".join(map(json.dumps, bad)), "")
                grok_build._answer(result, discovery=True)
