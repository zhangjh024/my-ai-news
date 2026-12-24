from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import re
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import grok_build, x_posts
from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError, Redirect
from my_ai_news.shortlist import select
from my_ai_news.state import read_database

DAY = date(2026, 1, 10)
STAMP = "2026-01-10T03:04:05Z"
ID = str((int(datetime.fromisoformat(STAMP).timestamp() * 1000) - 1288834974657) << 22)
URL = "https://x.com/OpenAI/status/" + ID
BODY = "Original\n" + "a" * 300 + "\nhttps://github.com/Org/Repo\nhttps://github.com/Org/Repo/issues/1"
POST = dict(url=URL, published=STAMP, kind="original", text=BODY,
            full=True, likes=2, replies=None, reposts=0)


class XPostsTest(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.job = self.root / "job"
        self.archive = self.root / "data"
        self.reply = self.job / "reply.json"
        self.task = x_posts.create(self.job, ["@openAI"], DAY)
        self.client = self.enterContext(patch("my_ai_news.http.Client")).return_value

    def cli(self, *args):
        out, err = StringIO(), StringIO()
        with patch("sys.argv", ["news", *map(str, args)]), redirect_stdout(out), redirect_stderr(err):
            code = main()
        return code, out.getvalue(), err.getvalue()

    def gather(self, *args):
        return self.cli("gather", "--channel", "x", "--x-task", self.job, "--data-dir", self.archive, *args)

    def respond(self, *posts, status="ok", others=()):
        rows = [dict(handle="OpenAI", status=status, posts=posts), *others]
        self.reply.write_text(json.dumps(dict(request=self.task.request, accounts=rows)))

    def test_task_selects_from_list_and_keeps_standalone_parameters(self):
        folder = self.root / "second"
        code, text, _ = self.cli("x-task", "--handle", "alexalbert__", "--handle", "@OPENAI",
                                 "--date", DAY, "--output", folder)
        self.assertEqual(code, 0)
        self.assertEqual(text, (folder / "prompt.txt").read_text())
        self.assertIn("from:OpenAI since:2026-01-10 until:2026-01-11", text)
        self.assertIn("from:alexalbert__", text)
        self.assertIn(x_posts.load_task(folder).request, text)
        self.assertNotEqual(self.task.request, x_posts.load_task(folder).request)
        self.assertEqual(self.cli("x-task", "--handle", "OpenAI", "--output", folder)[0], 1)
        self.client.get.assert_not_called()

    def test_invalid_arguments_do_not_start_other_channels(self):
        for names in ([], ["OpenAI", "@openai"], ["OpenAI\nother"], ["unlisted"]):
            with self.assertRaises(ValueError):
                x_posts.create(self.root / "bad", names, DAY)
        with self.assertRaises(ValueError):
            x_posts.create(self.root / "future", ["OpenAI"], datetime.now(timezone.utc).date())
        for args in [("--channel", "x", "--x-build"), ("--channel", "hn", "--x-task", self.job),
                     ("--channel", "x", "--x-task", self.job, "--x-build"), ("--x-build",),
                     ("--x-timeout", 3), ("--channel", "x", "--x-task", self.job, "--x-timeout", -1),
                     ("--x-hours", 4), ("--channel", "x", "--x-hours", 0), ("--channel", "x", "--x-date", DAY),
                     ("--channel", "x", "--x-timeout", 3), ("--channel", "x", "--x-handle", "unlisted"),
                     ("--channel", "x", "--x-bot", "--x-handle", "OpenAI", "--x-hours", 4)]:
            self.assertEqual(self.cli("gather", "--data-dir", self.archive, *args)[0], 1)
        self.assertFalse(self.archive.exists())
        self.client.get.assert_not_called()

    def test_same_post_updates_counts_preserves_body_and_first_discovery(self):
        self.respond(POST)
        self.assertEqual(self.gather()[0], 0)
        self.respond(dict(POST, likes=3))
        code, out, err = self.gather()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("首次入库 0", out)
        with read_database(self.archive) as db:
            entry, = db.execute("SELECT * FROM channel_entries")
            body, = db.execute("SELECT * FROM channel_bodies")
            self.assertEqual((entry["uid"], entry["first_run"], entry["last_run"]), (ID, 1, 2))
            self.assertEqual((body["run"], body["body"]), (1, BODY))
            result = select(db, [], DAY, channels=["x"], level="all")
            self.assertEqual(result["gaps"], [])
            item, = result["items"]
            self.assertEqual((item["date_basis"], item["level"]), ("发帖", "review"))
            metrics = item["sources"][0]["metrics"]
            self.assertEqual(metrics["likes"], 3)
            self.assertIsNone(metrics["replies"])
            self.assertEqual([r["kind"] for r in metrics["references"]], ["项目", "issue"])
            self.assertEqual(db.execute("SELECT count(*) FROM reports").fetchone()[0], 0)
        self.client.get.assert_not_called()

    def test_invalid_post_rejects_account_as_a_unit(self):
        for change in [dict(text="abc…"), dict(text="long https://t.co/short"), dict(text="Show more"),
                       dict(text="long\nBlog: "), dict(text="a https://t.co/short end"),
                       dict(full=False), dict(text="bad\x1b"), dict(text=""), dict(likes=True),
                       dict(likes=-2), dict(kind="repost"), dict(kind="quote"), dict(published=STAMP[:-1]),
                       dict(published="2026-01-10T03:03:05Z"), dict(url=URL.replace("OpenAI", "sama")),
                       dict(url=URL+"?unsafe=1"), dict(url="https://x.com@evil.test/OpenAI/status/"+ID)]:
            with self.subTest(change=change):
                self.respond(POST, dict(POST, url=URL[:-1]+str((int(ID[-1])+1)%10)) | change)
                self.assertEqual(self.gather()[0], 1)
        self.respond(POST, POST)
        self.assertEqual(self.gather()[0], 1)
        with read_database(self.archive) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM channel_entries").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM channel_bodies").fetchone()[0], 0)

    def test_timeout_late_result_and_failures_never_erase_success(self):
        with patch.object(x_posts.time, "monotonic", side_effect=[1, 10]):
            code, _, err = self.gather("--x-timeout", "4")
        self.assertEqual(code, 1)
        self.assertIn("超时", err)
        self.respond(POST)
        self.assertEqual(self.gather()[0], 0)
        with read_database(self.archive) as db:
            self.assertFalse(select(db, [], DAY, channels=["x"])["gaps"])
        for status in ("empty", "incomplete", "error"):
            self.respond(status=status)
            self.assertEqual(self.gather()[0], 1)
        self.respond(dict(POST, text="a shorter variant"))
        self.assertEqual(self.gather()[0], 1)
        with read_database(self.archive) as db:
            self.assertEqual(db.execute("SELECT body FROM channel_bodies").fetchone()[0], BODY)
            gap, = select(db, [], DAY, channels=["x"])["gaps"]
            self.assertEqual((gap["day"], gap["feed"], gap["status"]), (str(DAY), "x/openai", "error"))

    def test_malformed_mismatched_and_unexpected_responses(self):
        for bad in ["{", '{"request":"x","request":"y"}', "[]", '{"request":"wrong","accounts":[]}']:
            self.reply.write_text(bad)
            self.assertEqual(self.gather()[0], 1)
        for name in ("OpenAI", "sama", None, []):
            self.respond(POST, others=[dict(handle=name, status="empty", posts=[])])
            self.assertEqual(self.gather()[0], 1)
        with read_database(self.archive) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM channel_entries").fetchone()[0], 0)

    def test_missing_account_does_not_hide_another_success(self):
        self.job = self.root / "pair"
        self.task = x_posts.create(self.job, ["sama", "OpenAI"], DAY)
        self.reply = self.job / "reply.json"
        self.respond(POST)
        self.assertEqual(self.gather()[0], 1)
        with read_database(self.archive) as db:
            result = select(db, [], DAY, channels=["x"], level="all")
            self.assertEqual(result["observations"], 1)
            self.assertEqual([x["feed"] for x in result["gaps"]], ["x/sama"])
        self.respond(POST, others=[dict(handle="sama", status="empty", posts=[])])
        self.assertEqual(self.gather()[0], 0)
        self.respond(POST, others=[dict(handle="sama", status="ok",
                                        posts=[dict(POST, url=URL.replace("OpenAI", "sama"))])])
        self.assertIn("多个账号", self.gather()[2])

    def test_cli_errors_even_with_success_exit(self):
        for code, err, part in [(1, "Not signed in", "未登录"), (0, "permission required: tool", "授权"),
                                (0, '"XSearch" names no tool', "没有识别"), (1, "token", "退出码"),
                                (0, "", "XSearch")]:
            with self.assertRaisesRegex(CollectionError, part):
                grok_build._answer(CompletedProcess([], code, "", err))

    def build_events(self, number, post=POST):
        events = []
        for name, params in [("x_keyword_search", dict(mode="Latest", limit="10", query=grok_build._searches(self.task)[0])),
                             ("x_thread_fetch", dict(post_id=ID))]:
            call = dict(type="tool_use", name="X search:", id=name, input=dict(variant="XSearch", backend=True))
            result = dict(type="tool_result", tool_use_id=name, is_error=False,
                          content=json.dumps(dict(name=name, input=json.dumps(params))))
            events.append(dict(type="assistant", message=dict(content=[call])))
            events.append(dict(type="user", message=dict(content=[result])))
        lookup = dict(type="server_tool_use", id="w", name="web_search", input=dict(query="site:"+URL[8:]))
        hit = dict(type="web_search_tool_result", tool_use_id="w", content=[dict(url=URL)])
        events.append(dict(type="assistant", message=dict(content=[lookup, hit])))
        reply = dict(request=number, accounts=[dict(handle="OpenAI", status="ok", posts=[post])])
        events.append(dict(type="result", subtype="success", is_error=False, stop_reason="end_turn",
                           result="```json\n" + json.dumps(reply) + "\n```"))
        return events

    def test_build_requires_tool_evidence(self):
        events = self.build_events(self.task.request)

        def answer(frames):
            stream = "\n".join(map(json.dumps, frames))
            return grok_build._answer(CompletedProcess([], 0, stream, ""))

        text, evidence = answer(events)
        self.assertEqual(json.loads(text)["request"], self.task.request)
        self.assertEqual(evidence, dict(searches=grok_build._searches(self.task), fetched=[ID],
                                        indexes=[URL], mode="Latest", limit=10))
        for bad in [events[4:], events[:3]+events[4:], events[:-1]+[dict(events[-1], stop_reason="max_tokens")]]:
            with self.assertRaises(CollectionError):
                answer(bad)
        for idx, offset, change in [(1, 0, dict(is_error=True)), (0, 0, dict(input={}, name="Shell")),
                                    (4, 0, dict(input=dict(query="site:x.com"))),
                                    (4, 1, dict(content=[dict(url="https://example.org/")]))]:
            bad = self.build_events(self.task.request)
            bad[idx]["message"]["content"][offset].update(change)
            with self.assertRaises(CollectionError):
                answer(bad)

    def test_build_gather_resolves_only_short_link_and_replays_offline(self):
        short = "https://t.co/aB12345678"
        target = "https://github.com/Org/Repo"

        def response(prompt, timeout):
            self.assertEqual(timeout, 180)
            request = re.search(r'"request":"([a-f0-9]+)"', prompt)[1]
            post = dict(POST, text="See " + short + "\n" + short)
            stream = "\n".join(map(json.dumps, self.build_events(request, post)))
            return grok_build._answer(CompletedProcess([], 0, stream, ""))

        with patch.object(grok_build, "_run", side_effect=response) as run, patch.object(grok_build, "Client") as client:
            client.return_value.get.side_effect = Redirect(target)
            code, _, err = self.cli("gather", "--channel", "x", "--x-build", "--x-date", DAY,
                                    "--x-handle", "OpenAI", "--data-dir", self.archive)
            self.assertEqual((code, err), (0, ""))
            self.job, = (self.archive / "x-tasks").iterdir()
            self.assertIn(short, (self.job / "build-raw.json").read_text())
            self.assertNotIn(short, (self.job / "reply.json").read_text())
            self.assertIn("首次入库 0", self.gather()[1])
            run.assert_called_once()
            client.return_value.get.assert_called_once_with(short, follow=False)
        with read_database(self.archive) as db:
            self.assertEqual(db.execute("SELECT body FROM channel_bodies").fetchone()[0],
                             "See " + target + "\n" + target)

    def test_build_rejected_replies_never_publish_importable_file(self):
        for i, change in enumerate([dict(fetched=[]), dict(searches=["from:sama"]), dict(indexes=[]),
                                    dict(indexes=[URL.replace("OpenAI", "sama")])]):
            directory = self.root / str(i)
            task = x_posts.create(directory, ["OpenAI"], DAY)
            text = json.dumps(dict(request=task.request, accounts=[dict(handle="OpenAI", status="ok", posts=[POST])]))
            evidence = dict(searches=grok_build._searches(task), fetched=[ID], indexes=[URL]) | change
            with patch.object(grok_build, "_run", return_value=(text, evidence)):
                self.assertEqual(self.cli("x-build-probe", "--task", directory)[0], 1)
            self.assertFalse((directory / "reply.json").exists())

    def test_build_incomplete_and_unverified_link_do_not_publish_or_change_db(self):
        self.respond(POST)
        self.assertEqual(self.gather()[0], 0)
        for status in ("incomplete", "ok"):
            def response(prompt, timeout):
                request = re.search(r'"request":"([a-f0-9]+)"', prompt)[1]
                post = dict(POST, text="See https://t.co/aB12345678")
                row = dict(handle="OpenAI", status=status, posts=[post])
                return (json.dumps(dict(request=request, accounts=[row])),
                        dict(searches=grok_build._searches(self.task), fetched=[ID], indexes=[URL]))

            with patch.object(grok_build, "_run", side_effect=response), patch.object(grok_build, "Client") as client:
                client.return_value.get.side_effect = CollectionError("HTTP 429")
                result = self.cli("gather", "--channel", "x", "--x-build", "--x-date", DAY,
                                  "--x-handle", "OpenAI", "--data-dir", self.archive)
                self.assertEqual(result[0], 1)
                self.assertEqual(client.return_value.get.call_count, int(status == "ok"))
        self.assertFalse(list((self.archive / "x-tasks").glob("*/reply.json")))
        with read_database(self.archive) as db:
            self.assertEqual(db.execute("SELECT body FROM channel_bodies").fetchone()[0], BODY)
            self.assertIn("429", select(db, [], DAY, channels=["x"])["gaps"][0]["note"])

    def test_build_skipped_host_stops_before_submission(self):
        with patch.object(grok_build, "_run") as run:
            result = self.cli("gather", "--channel", "x", "--x-build", "--x-date", DAY,
                              "--x-handle", "OpenAI", "--data-dir", self.archive, "--skip-host", "X.com")
        self.assertEqual(result[0], 1)
        run.assert_not_called()

    def test_formatting_differences_keep_first_body(self):
        original = "A\xa0B \nNext"
        self.respond(dict(POST, text=original))
        self.assertEqual(self.gather()[0], 0)
        self.respond(dict(POST, text="A B Next"))
        self.assertEqual(self.gather()[0], 0)
        self.respond(dict(POST, text="AB\nNext"))
        self.assertEqual(self.gather()[0], 1)
        with read_database(self.archive) as db:
            self.assertEqual(db.execute("SELECT body FROM channel_bodies").fetchone()[0], original)

    def test_probe_timeout_with_real_child_and_closed_stdin(self):
        fake = self.root / "grok"
        fake.write_text("#!/bin/sh\nread value && exit 2\nsleep 20\n")
        fake.chmod(0o700)
        with patch.dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"]):
            code, _, err = self.cli("x-build-probe", "--task", self.job, "--timeout", 1)
        self.assertEqual(code, 1)
        self.assertIn("超时", err)
        self.assertFalse(self.reply.exists())

    def test_desktop_uses_generated_prompt_once_and_recovery_only_reads(self):
        def return_reply(cmd, **kwargs):
            self.assertEqual(cmd[-2], "read")
            self.assertEqual(kwargs["input"], "")
            self.assertEqual(kwargs["timeout"], 12)
            row = dict(handle="OpenAI", status="ok", posts=[POST])
            return CompletedProcess(cmd, 0, json.dumps(dict(request=cmd[-1], accounts=[row])), "")

        from subprocess import TimeoutExpired
        with patch.object(x_posts.sys, "platform", "darwin"), patch.object(x_posts.subprocess, "run") as run:
            run.side_effect = TimeoutExpired("swift", 1)
            code, _, err = self.cli("gather", "--channel", "x", "--x-bot", "--x-date", DAY,
                                    "--x-handle", "@OpenAI", "--data-dir", self.archive, "--x-timeout", 1)
            self.assertEqual(code, 1)
            self.assertIn("云端任务", err)
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[-2], "send")
            self.job = self.archive / "x-tasks" / cmd[-1]
            self.assertEqual((self.job / "prompt.txt").read_text(), run.call_args.kwargs["input"])
            run.side_effect = return_reply
            self.assertEqual(self.gather("--x-bot", "--x-timeout", 12)[0], 0)
            self.assertEqual(self.gather("--x-bot")[0], 0)
            self.assertEqual(run.call_count, 2)
        with read_database(self.archive) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM channel_bodies").fetchone()[0], 1)
            self.assertFalse(select(db, [], DAY, channels=["x"])["gaps"])

    def test_desktop_before_send_failure_and_offline_fallback(self):
        with patch.object(x_posts.sys, "platform", "linux"):
            self.assertIn("macOS", self.gather("--x-bot")[2])
        with patch.object(x_posts.sys, "platform", "darwin"), patch.object(x_posts.subprocess, "run") as run:
            run.return_value = CompletedProcess([], 1, "", "没有 macOS 辅助功能权限")
            self.assertIn("辅助功能权限", self.gather("--x-bot")[2])
            self.assertFalse(self.reply.exists())
            self.respond(POST)
            self.assertEqual(self.gather()[0], 0)
            run.assert_called_once()
