"""The daily routine with every command replaced by a stand-in that writes what the real one would."""

from contextlib import closing, redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
import os
from pathlib import Path
import plistlib
import signal
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Event
import time
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import brief_clients, daily, daily_collect, daily_process, daily_queue, daily_report, gather, judge, news_text
from my_ai_news.__main__ import main
from my_ai_news.daily import Ran
from my_ai_news.gather import Batch, Signal, _record
from my_ai_news.state import database

NOW = datetime(2026, 12, 23, 12, 5, tzinfo=timezone.utc)  # 07:05 on the wall in New York, just past a review hour.
# What the lists name, as far as these tests go. Nothing here hangs on what the user's own lists hold today.
LISTS = dict(wechat=["APPSO", "量子位", "新智元"], x=["OpenAI", "claudeai"], official=["a", "b", "c"],
             news=["cnbc", "wired", "verge", "techmeme"], jike=["AI探索站"], reddit=["LocalLLaMA"])


def named(kind, only=()):
    return [name for name in LISTS[kind] if not only or name in only]


def config(**changes):
    """The schedule of the repository, never the one in the user's home. Tasks can be switched or retimed by id."""
    base = daily.load([daily.CONFIG])
    changes.setdefault("browser_client", "")  # No test hands work to a real agent unless it says so.
    tasks = dict(base.tasks)
    for name, change in changes.pop("tasks", {}).items():
        tasks[name] = replace(tasks[name], **change)
    return replace(base, tasks=tasks, **changes)


def only(*names, **changes):
    """A schedule with nothing enabled but these tasks."""
    base = config(**changes)
    return replace(base, tasks={name: replace(task, enabled=name in names) for name, task in base.tasks.items()})


class Commands:
    """Stands in for every command. A handler writes to the libraries as the real command would, then says how it ended."""

    def __init__(self, directory):
        self.directory, self.calls, self.handlers, self.clock = directory, [], {}, NOW

    def on(self, *prefix):
        def register(handler):
            self.handlers[prefix] = handler
            return handler
        return register

    def __call__(self, argv, *, timeout, env=None, echo=None):
        # Every command must be told which directory to work in, or it would write to the user's everyday one.
        assert argv[-2:] == ["--data-dir", str(self.directory)], argv
        argv = argv[:-2]
        self.calls.append(list(argv))
        result = None
        for prefix, handler in sorted(self.handlers.items(), key=lambda pair: -len(pair[0])):
            if tuple(argv[:len(prefix)]) == prefix or all(word in argv for word in prefix):
                result = handler(argv, env or {})
                break
        result = result if isinstance(result, Ran) else Ran(0, argv=tuple(argv))
        self.clock += timedelta(seconds=result.seconds)  # Time passes while a command runs.
        return result

    def started(self, *words):
        return [call for call in self.calls if all(word in call for word in words)]

    def read(self, feed, *uids, status="ok", day=None, note="没读到", host=""):
        """One reading of a feed, as gather leaves it."""
        at = daily.stamp(self.clock)
        with database(self.directory) as db:
            gather.prepare(db)
            with db:
                run = gather._begin(db, feed, at, day)
            if status == "ok":
                _record(db, feed, at, Batch([Signal(str(uid), f"Title {uid}", f"https://example.org/{feed}/{uid}",
                                                    at) for uid in uids]), run=run)
            else:
                with db:
                    db.execute("UPDATE channel_runs SET status=?, note=?, stopped_host=? WHERE id=?",
                               (status, note, host, run))


class RoutineCase(TestCase):
    part = "collect"  # Which half a call does unless a test says otherwise.

    def setUp(self):
        # Every time on the wall these tests expect is New York's, whatever zone they are run in.
        self.addCleanup(time.tzset)
        self.enterContext(patch.dict(os.environ, TZ="America/New_York"))
        time.tzset()
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.commands = Commands(self.directory)
        self.enterContext(patch.object(daily, "AGENT", self.directory / "no-agent"))
        self.enterContext(patch.object(daily, "PERSONAL", self.directory / "no-personal.toml"))
        self.enterContext(patch.object(daily_process, "client_problem", return_value=""))
        self.enterContext(patch("my_ai_news.reader_zh.MODEL", self.directory / "no-model"))
        self.enterContext(patch.object(daily_collect, "discover_root", return_value=self.directory / "x-discover"))
        self.enterContext(patch.object(daily_collect, "named", side_effect=named))
        self.enterContext(patch.object(daily_collect, "_handles",
                                       return_value={"x/openai": "OpenAI", "x/claudeai": "claudeai"}))

    def run_once(self, setup, *, at=NOW, **options):
        self.commands.clock = at
        options.setdefault("only", self.part)
        out = StringIO()
        with redirect_stdout(out):
            code = daily.run(self.directory, now=at, runner=self.commands, config=setup,
                             clock=lambda: self.commands.clock, **options)
        return code, out.getvalue()

    def book(self, query, *args):
        with daily.book(self.directory, create=False) as db:
            return [tuple(row) for row in db.execute(query, args)]

    def state(self, name):
        with daily.book(self.directory, create=False) as db:
            return daily._state(db, name)

    def status(self, setup, at=NOW):
        return daily_report.status(self.directory, setup, at)


class Schedule(TestCase):
    def test_the_repository_schedule_names_every_task_with_the_agreed_frequency(self):
        setup = config()
        self.assertEqual(set(setup.tasks), set(daily.KINDS))
        every = {name: daily.spoken(task.every) for name, task in setup.tasks.items()}
        self.assertEqual(every["techmeme"], "30 分钟")
        self.assertFalse(setup.tasks["v2ex"].enabled)  # Dropped from the community list on 2026-12-24.
        self.assertEqual({every[name] for name in ("jike", "news")}, {"2 小时"})
        self.assertEqual(every["models"], "4 小时")
        self.assertEqual({every[name] for name in ("official", "wechat-frequent", "x", "trending", "forum-grok", "hn")},
                         {"6 小时"})
        self.assertEqual({every[name] for name in ("wechat", "papers", "hf-blog", "linuxdo")}, {"12 小时"})
        self.assertEqual({every[name] for name in ("hn-recheck", "papers-recheck", "github-search", "reddit",
                                                   "forum-google", "producthunt", "news-chrome", "x-discover")},
                         {"24 小时"})
        self.assertTrue(setup.tasks["x-discover"].enabled)  # Switched on by the user on 2026-12-24.
        self.assertEqual((setup.tasks["hn-recheck"].options["days"], setup.tasks["reddit"].options["back"],
                          setup.tasks["papers-recheck"].options["back"]), ([1, 2, 3, 6], 4, 2))
        self.assertEqual(setup.tasks["reddit"].options["source"], "redlisten")
        self.assertEqual(len(setup.tasks["wechat-frequent"].options["accounts"]), 7)
        self.assertEqual(len(setup.hours), 2)
        with patch.object(daily, "PERSONAL", Path("/nonexistent/daily.toml")):
            self.assertIn("22 个任务启用", daily.check())

    def test_a_personal_file_changes_only_what_it_names(self):
        with TemporaryDirectory() as folder:
            own = Path(folder) / "daily.toml"
            own.write_text('[ai]\nwechat = "local"\nevents = ""\n[process]\nhours = [6]\n'
                           '[[task]]\nid = "x-discover"\nenabled = false\n[[task]]\nid = "reddit"\nback = 5\n',
                           encoding="utf-8")
            setup = daily.load([daily.CONFIG, own])
            self.assertEqual((setup.ai["wechat"], setup.ai["events"], setup.ai["official"]), ("local", "", "claude"))
            self.assertEqual(setup.hours, (6,))
            self.assertFalse(setup.tasks["x-discover"].enabled)  # For a machine without Grok.
            self.assertEqual((setup.tasks["reddit"].options["back"], setup.tasks["reddit"].every), (5, timedelta(days=1)))
            for text in ('[[task]]\nid = "nonsense"\nevery = "1h"\n', '[ai]\nofficial = "local"\n',
                         '[[task]]\nid = "v2ex"\nevery = "5m"\n', '[run]\nsurprise = 1\n', '[process]\nhours = [25]\n',
                         '[[task]]\nid = "reddit"\nback = 9\n', '[[task]]\nid = "v2ex"\nevery = "soon"\n',
                         '[[task]]\nid = "reddit"\nsource = "other"\n',
                         '[ai.limit]\nwechat = 0\n', 'not toml at all ['):
                own.write_text(text, encoding="utf-8")
                with self.subTest(text=text), self.assertRaises(ValueError):
                    daily.load([daily.CONFIG, own])
            own.write_text('[[task]]\nid = "v2ex"\nevery = "30m"\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "缺这些任务"):
                daily.load([own])

    def test_slots_are_counted_in_utc_and_review_hours_by_the_clock_on_the_wall(self):
        half, day = timedelta(minutes=30), timedelta(days=1)
        self.assertEqual(daily.slot(NOW, half), NOW.replace(minute=0))
        self.assertEqual(daily.slot(NOW.replace(minute=30), half), NOW.replace(minute=30))
        self.assertEqual(daily.slot(NOW, day, timedelta(hours=8, minutes=30)), datetime(2026, 12, 23, 8, 30, tzinfo=timezone.utc))
        self.assertEqual(daily.slot(NOW.replace(hour=8), day, timedelta(hours=8, minutes=30)),
                         datetime(2026, 12, 22, 8, 30, tzinfo=timezone.utc))
        local = NOW.astimezone()
        early = local.replace(hour=3, minute=0)
        self.assertEqual(daily.process_slot(local.replace(hour=20), (7, 19)).astimezone().hour, 19)
        self.assertEqual(daily.process_slot(local.replace(hour=8), (7, 19)).astimezone().hour, 7)
        before = daily.process_slot(early, (7, 19)).astimezone()
        self.assertEqual((before.hour, (early.date() - before.date()).days), (19, 1))
        self.assertEqual(daily.span("8h30m"), timedelta(hours=8, minutes=30))

    def test_an_evening_pass_is_the_same_one_before_and_after_the_clocks_change(self):
        zone = os.environ.get("TZ")
        os.environ["TZ"] = "America/New_York"
        time.tzset()
        try:
            # Seven in the evening of 13 March 2027 is midnight UTC. At two that night the clocks go forward.
            before = datetime(2027, 3, 14, 0, 10, tzinfo=timezone.utc)
            after = datetime(2027, 3, 14, 8, 0, tzinfo=timezone.utc)  # Four in the morning, summer time.
            evening = datetime(2027, 3, 14, 0, 0, tzinfo=timezone.utc)
            self.assertEqual((daily.process_slot(before, (7, 19)), daily.process_slot(after, (7, 19))), (evening, evening))
            # And back in the autumn: seven in the evening of 6 November is eleven at night UTC.
            evening = datetime(2027, 11, 6, 23, 0, tzinfo=timezone.utc)
            self.assertEqual((daily.process_slot(evening + timedelta(minutes=10), (7, 19)),
                              daily.process_slot(evening + timedelta(hours=10), (7, 19))), (evening, evening))
        finally:
            os.environ.pop("TZ") if zone is None else os.environ.__setitem__("TZ", zone)
            time.tzset()


class Collecting(RoutineCase):
    def test_only_what_is_due_runs_and_each_ending_is_told_apart(self):
        setup = only("v2ex", "forum-google", "models", "hf-blog")
        self.commands.on("--channel", "v2ex")(lambda argv, env: self.commands.read("v2ex", 1, 2))
        self.commands.on("--forum", "google")(lambda argv, env: self.commands.read("forum/google", status="error",
                                                                              note="HTTP 500"))
        self.commands.on("--channel", "models")(lambda argv, env: self.commands.read("models"))
        code, out = self.run_once(setup)
        self.assertEqual(code, 1)
        self.assertEqual([call[:3] for call in self.commands.calls],
                         [["gather", "--channel", "v2ex"], ["gather", "--channel", "models"],
                          ["gather", "--channel", "hf-blog"], ["gather", "--channel", "forum"]])
        self.assertEqual({name: self.state(name)["outcome"] for name in ("v2ex", "forum-google", "models", "hf-blog")},
                         dict(zip(("v2ex", "forum-google", "models", "hf-blog"), ("ok", "error", "empty", "empty"))))
        self.assertIn("有新增 1，确认无新增 2，失败 1", out)
        self.assertEqual(self.book("SELECT task, outcome, new FROM attempts ORDER BY id"),
                         [("v2ex", "ok", 2), ("models", "empty", 0), ("hf-blog", "empty", 0),
                          ("forum-google", "error", 0)])
        text = self.status(setup)
        for wanted in ("V2EX | 30 分钟 | 12-23 07:05 | 12-23 07:05 | 有新增", "失败，07:15 后再试",
                       "Hugging Face 热门模型 | 4 小时 | 12-23 07:05 | 12-23 07:05 | 确认无新增"):
            self.assertIn(wanted, text)
        # Nothing is due a minute later. A failed task waits before it is tried again, and then only so often.
        self.commands.calls.clear()
        self.assertEqual(self.run_once(setup, at=NOW + timedelta(minutes=1))[0], 0)
        self.assertEqual(self.commands.calls, [])
        self.run_once(setup, at=NOW + timedelta(minutes=11))
        self.assertEqual([call[3:5] for call in self.commands.calls], [["--forum", "google"]])
        # The next half hour the short list is due again, the others are not.
        self.commands.calls.clear()
        self.run_once(setup, at=NOW + timedelta(minutes=30))
        self.assertEqual([call[2] for call in self.commands.calls], ["v2ex"])
        self.assertIn("确认无新增", self.status(setup, NOW + timedelta(minutes=30)))

    def test_looking_first_lists_what_a_call_with_the_same_options_would_do(self):
        setup = only("v2ex", "models", "linuxdo")

        def listed(at=NOW, **options):
            text = daily_report.plan(self.directory, setup, at, **options)
            return [line[2:line.index("（每")] for line in text.splitlines() if "（每" in line]

        self.assertEqual(listed(), ["V2EX", "Hugging Face 热门模型", "Linux.do"])
        self.assertEqual(listed(tasks=("models",)), ["Hugging Face 热门模型"])
        self.assertEqual(listed(only="process"), [])
        # A task that is switched off is done only when it is both named and forced.
        self.assertEqual((listed(tasks=("x-discover",)), listed(tasks=("x-discover",), force=True)),
                         ([], ["X 名单外发现"]))
        self.commands.on("--channel", "v2ex")(lambda argv, env: self.commands.read("v2ex", 1))
        self.commands.on("--channel", "models")(lambda argv, env: self.commands.read("models"))
        self.run_once(setup)
        # Done for this slot. Work for a browser is looked at on every call until it is in.
        later = NOW + timedelta(minutes=5)
        self.assertEqual(listed(later), ["Linux.do"])
        self.assertEqual(listed(later, force=True), ["V2EX", "Hugging Face 热门模型", "Linux.do"])
        self.commands.calls.clear()
        self.run_once(setup, at=later, force=True)
        self.assertEqual([call[2] for call in self.commands.calls], ["v2ex", "models"])

    def test_tasks_of_one_source_due_together_share_one_request(self):
        setup = only("news", "techmeme", "wechat", "wechat-frequent", "hn", "hn-recheck", "papers", "papers-recheck")
        self.run_once(setup)
        calls = self.commands.calls
        self.assertEqual(len(calls), 4)
        self.assertEqual(calls[0], ["news-text", "--limit", "5"])
        self.assertEqual(calls[1], ["gather", "--channel", "wechat"])
        self.assertEqual(calls[2], ["gather", "--channel", "hn", *sum((["--hn-date", f"2026-12-{d}"] for d in (23, 22, 21, 20, 17)), [])])
        self.assertEqual(calls[3], ["gather", "--channel", "papers", "--papers-back", "2"])
        # Six hours on only the frequent accounts and the running day are due, each by itself.
        self.commands.calls.clear()
        self.run_once(replace(setup, tasks={**setup.tasks, "news": replace(setup.tasks["news"], enabled=False)}),
                      at=NOW + timedelta(hours=6))
        self.assertEqual(self.commands.started("techmeme"), [["news-text", "--site", "techmeme"]])
        self.assertEqual(self.commands.started("wechat")[0][:3], ["gather", "--channel", "wechat"])
        self.assertEqual(self.commands.started("wechat")[0].count("--account"), 7)
        self.assertEqual(self.commands.started("hn"), [["gather", "--channel", "hn", "--hn-date", "2026-12-23"]])
        self.assertEqual(self.commands.started("papers"), [])

    def test_days_never_read_are_added_to_the_recheck(self):
        setup = only("hn-recheck")
        self.commands.clock = NOW - timedelta(days=8)
        self.commands.read("hn", 1, day="2026-12-14")
        self.commands.read("hn", status="error", day="2026-12-19")
        # Read while it was still going on, and never after: that reading saw part of the day.
        self.commands.clock = NOW - timedelta(days=5)
        self.commands.read("hn", 2, day="2026-12-18")
        self.run_once(setup)
        days = [word for word in self.commands.calls[0] if word.startswith("2026")]
        # The four regular days, then the ones of the last week that no reading covered after they had ended.
        self.assertEqual(days, ["2026-12-22", "2026-12-21", "2026-12-20", "2026-12-17", "2026-12-19", "2026-12-18",
                                "2026-12-16"])

    def test_a_reading_that_left_something_out_is_retried_for_that_part_only(self):
        setup = only("wechat", "wechat-frequent", retries=1)

        def first(argv, env):
            self.commands.read("wechat/APPSO", 1)
            self.commands.read("wechat/量子位", status="error", note="HTTP 502")
            self.commands.read("wechat/新智元", 2, 3)
            return Ran(1, argv=tuple(argv))

        self.commands.on("--channel", "wechat")(first)
        code, out = self.run_once(setup)
        self.assertIn("公众号：部分完成。读全 2/3 个号，新增 3 条", out)
        self.assertIn("公众号高频号：有新增。读全，新增 1 条", out)
        state = self.state("wechat")
        self.assertEqual((state["outcome"], json.loads(state["unfinished"]), state["done"]), ("partial", ["量子位"], ""))
        self.assertIn("没读到的：量子位", self.status(setup))
        self.commands.on("--channel", "wechat")(lambda argv, env: self.commands.read("wechat/量子位", 9))
        self.commands.calls.clear()
        self.run_once(setup, at=NOW + timedelta(minutes=5))
        self.assertEqual(self.commands.calls, [])  # Still waiting.
        self.run_once(setup, at=NOW + timedelta(minutes=12))
        self.assertEqual(self.commands.calls, [["gather", "--channel", "wechat", "--account", "量子位"]])
        self.assertEqual(self.state("wechat")["outcome"], "ok")
        detail = json.loads(self.book("SELECT detail FROM attempts WHERE task='wechat' ORDER BY id")[0][0])
        self.assertEqual(detail["failed"], [["wechat/量子位", "HTTP 502"]])

    def test_retries_are_limited_and_a_site_that_said_no_is_left_alone(self):
        setup = only("v2ex", "forum-grok", retries=1)
        self.commands.on("--channel", "v2ex")(lambda argv, env: self.commands.read("v2ex", status="error", note="超时"))
        self.commands.on("--forum", "grok")(lambda argv, env: self.commands.read(
            "forum/grok", status="error", note="遇到验证页或登录页，已停止", host="forum.cursor.com"))
        self.run_once(setup)
        self.assertEqual(daily.moment(self.state("forum-grok")["wait_until"]) - NOW, timedelta(hours=6))
        self.assertEqual(daily.moment(self.state("v2ex")["wait_until"]) - NOW, timedelta(minutes=10))
        for minutes in (11, 15, 20, 24):
            self.run_once(setup, at=NOW + timedelta(minutes=minutes))
        # Twice in the slot and no more, and never the forum that asked for a verification.
        self.assertEqual(len(self.commands.started("v2ex")), 2)
        self.assertEqual(len(self.commands.started("grok")), 1)
        self.assertIn("这个时段已试 2 次，等下一个时段", self.status(setup, NOW + timedelta(minutes=24)))
        # The next slot starts afresh for a plain failure. The forum is still left alone.
        self.run_once(setup, at=NOW + timedelta(minutes=25))
        self.assertEqual(len(self.commands.started("v2ex")), 3)
        self.run_once(setup, at=NOW + timedelta(hours=2))
        self.assertEqual(len(self.commands.started("grok")), 1)
        self.assertIn("失败，13:05 后再试", self.status(setup, NOW + timedelta(hours=2)))
        self.run_once(setup, at=NOW + timedelta(hours=6, minutes=1))
        self.assertEqual(len(self.commands.started("grok")), 2)

    def test_a_site_that_said_no_keeps_back_only_what_is_its_own(self):
        setup = only("official", "hf-blog")
        refusing = [True]

        def official(argv, env):
            passed = [argv[n + 1] for n, word in enumerate(argv) if word == "--skip-host"]
            asked = [argv[n + 1] for n, word in enumerate(argv) if word == "--source"] or ["a", "b", "c"]
            failed = False
            with database(self.directory) as db, db:
                for source in asked:
                    note = ""
                    if source == "b" and "b.example" in passed:
                        note = "按指定跳过 b.example，未发起请求"
                    elif source == "b" and refusing[0]:
                        note = "HTTP 403 访问受限，已停止"
                    run = db.execute("INSERT INTO runs (source, observed, status, note) VALUES (?,?,?,?)",
                                     (source, daily.stamp(self.commands.clock), "error" if note else "ok", note)).lastrowid
                    if note:
                        failed = True
                        db.execute("INSERT INTO access_stops VALUES (?, 'b.example')", (run,))
            return Ran(int(failed), argv=tuple(argv))

        self.commands.on("--channel", "official")(official)
        code, out = self.run_once(setup)
        self.assertIn("官网：部分完成。读全 2/3 个来源，没有新增，被 b.example 挡住，暂时不再请求", out)
        # Whatever else runs is told to pass that site over, in this round and in the ones after it.
        self.assertEqual(self.commands.calls, [["gather", "--channel", "official"],
                                               ["gather", "--channel", "hf-blog", "--skip-host", "b.example"]])
        state = self.state("official")
        self.assertEqual((json.loads(state["unfinished"]), json.loads(state["rested"])), (["b"], ["b"]))
        self.assertEqual(daily.moment(state["wait_until"]) - NOW, timedelta(hours=6))
        text = self.status(setup, NOW + timedelta(minutes=30))
        self.assertIn("暂时不请求的网站", text)
        self.assertIn("b.example：12-23 07:05 挡住了官网，12-23 13:05 前所有任务都不请求它，其余信源照常", text)
        self.assertIn("没读到的：b（其中 1 个在等网站解除限制）", text)
        self.assertIn("这些网站前不久挡住了程序，这次不请求：b.example（12-23 13:05 前）",
                      daily_report.plan(self.directory, setup, NOW + timedelta(minutes=30)))
        self.commands.calls.clear()
        self.run_once(setup, at=NOW + timedelta(minutes=30))
        self.assertEqual(self.commands.calls, [])
        # The next slot begins while the site is still resting. Everything else is read. Nothing is asked of that site.
        refusing[0] = False
        code, out = self.run_once(setup, at=NOW + timedelta(hours=5, minutes=56))
        self.assertEqual(self.commands.calls, [["gather", "--channel", "official", "--skip-host", "b.example"]])
        self.assertIn("读全 2/3 个来源，没有新增，其中 1 个因为网站前不久挡住了程序、这次没有请求", out)
        state = self.state("official")
        self.assertEqual((state["outcome"], daily.moment(state["wait_until"])), ("partial", NOW + timedelta(hours=6)))
        self.assertEqual(self.book("SELECT until FROM hosts"), [(daily.stamp(NOW + timedelta(hours=6)),)])
        # Once the rest is over only what it kept back is asked for.
        self.commands.calls.clear()
        self.run_once(setup, at=NOW + timedelta(hours=6, minutes=1))
        self.assertEqual(self.commands.calls, [["gather", "--channel", "official", "--source", "b"]])
        self.assertEqual((self.state("official")["outcome"], self.state("official")["unfinished"]), ("empty", "[]"))
        self.assertNotIn("暂时不请求的网站", self.status(setup, NOW + timedelta(hours=6, minutes=2)))

    def test_what_a_command_never_reached_is_as_unread_as_what_failed(self):
        setup = only("wechat", "wechat-frequent", "x")

        def cut_short(argv, env):
            self.commands.read("wechat/APPSO", 1)
            self.commands.read("wechat/量子位", status="error", note="HTTP 502")
            return Ran(-9, timed_out=True, argv=tuple(argv))  # The third account was never reached.

        def crashed(argv, env):
            self.commands.read("x/openai", 1)
            return Ran(1, err="Traceback (most recent call last):\nsqlite3.OperationalError: disk I/O error\n")

        self.commands.on("--channel", "wechat")(cut_short)
        self.commands.on("--channel", "x")(crashed)
        code, out = self.run_once(setup)
        state = self.state("wechat")
        self.assertEqual((state["outcome"], json.loads(state["unfinished"]), state["done"]),
                         ("timeout", ["量子位", "新智元"], ""))
        # The frequent accounts were all read before the command was ended. For them nothing was cut short.
        self.assertEqual(self.state("wechat-frequent")["outcome"], "ok")
        state = self.state("x")
        self.assertEqual((state["outcome"], json.loads(state["unfinished"])), ("partial", ["claudeai"]))
        detail = json.loads(self.book("SELECT detail FROM attempts WHERE task='x'")[0][0])
        self.assertEqual(detail["failed"], [["claudeai", "命令提前结束，没有轮到它"]])
        self.commands.on("--channel", "wechat")(
            lambda argv, env: [self.commands.read("wechat/" + name, 5) for name in ("量子位", "新智元")] and None)
        self.commands.on("--channel", "x")(lambda argv, env: self.commands.read("x/claudeai", 3))
        self.commands.calls.clear()
        self.run_once(setup, at=NOW + timedelta(minutes=11))
        # The retry asks for all of it, not only for the one that had failed outright.
        self.assertEqual(self.commands.calls, [["gather", "--channel", "x", "--x-handle", "claudeai"],
                                               ["gather", "--channel", "wechat", "--account", "量子位", "--account", "新智元"]])
        self.assertEqual((self.state("wechat")["outcome"], self.state("x")["outcome"]), ("ok", "ok"))

    def test_accounts_left_unasked_after_the_service_said_no_wait_for_its_rest(self):
        setup = only("x")

        def refused(argv, env):
            self.commands.read("x/openai", status="error", note="HTTP 429 访问受限，已停止", host="api.fxtwitter.com")
            self.commands.read("x/claudeai", status="error", note="HTTP 429 访问受限，已停止")
            return Ran(1, argv=tuple(argv))

        self.commands.on("--channel", "x")(refused)
        self.run_once(setup)
        state = self.state("x")
        self.assertEqual((json.loads(state["unfinished"]), json.loads(state["rested"])),
                         (["OpenAI", "claudeai"], ["OpenAI", "claudeai"]))
        self.assertEqual(daily.moment(state["wait_until"]) - NOW, timedelta(hours=6))
        self.commands.calls.clear()
        for minutes in (11, 31, 61):
            self.run_once(setup, at=NOW + timedelta(minutes=minutes))
        self.assertEqual(self.commands.calls, [])

    def test_a_task_that_runs_on_into_the_next_slot_leaves_that_slot_due(self):
        setup = only("v2ex")
        self.commands.on("--channel", "v2ex")(
            lambda argv, env: self.commands.read("v2ex", 1) or Ran(0, seconds=1800.0, argv=tuple(argv)))
        self.run_once(setup)  # Begun at five past, ended at twenty-five to: in the next half hour.
        self.assertEqual(self.state("v2ex")["done"], daily.stamp(NOW))
        self.commands.calls.clear()
        self.run_once(setup, at=NOW + timedelta(minutes=31))
        self.assertEqual(len(self.commands.calls), 1)

    def test_a_task_whose_companion_is_only_retried_in_part_still_gets_its_own_command(self):
        setup = only("news", "techmeme", "wechat", "wechat-frequent")

        def news(argv, env):
            asked = [argv[n + 1] for n, word in enumerate(argv) if word == "--site"] or LISTS["news"]
            with database(self.directory) as db, db:
                news_text.prepare(db)
                for site in asked:
                    db.execute("INSERT INTO news_listings (site, observed, status, listed, fresh, saved, fetched, "
                               "waiting, overlap, keys, note) VALUES (?,?,?,9,0,0,0,0,1,'[]','')",
                               (site, daily.stamp(self.commands.clock), "error" if site == "cnbc" else "ok"))

        def wechat(argv, env):
            asked = [argv[n + 1] for n, word in enumerate(argv) if word == "--account"]
            for name in [name for name in LISTS["wechat"] if not asked or name in asked]:
                self.commands.read("wechat/" + name, status="error" if name == "量子位" else "ok", note="HTTP 502")
            return Ran(1, argv=tuple(argv))

        self.commands.on("news-text")(news)
        self.commands.on("--channel", "wechat")(wechat)
        self.run_once(setup)
        self.commands.calls.clear()
        # Half an hour on Techmeme is due again and one news site is being retried. Six hours on the
        # frequent accounts are due again while one other account is being retried. Neither is left out.
        self.run_once(setup, at=NOW + timedelta(minutes=30))
        self.assertEqual(self.commands.calls, [["news-text", "--limit", "5", "--site", "cnbc"],
                                               ["news-text", "--site", "techmeme"],
                                               ["gather", "--channel", "wechat", "--account", "量子位"]])
        self.commands.calls.clear()
        self.run_once(replace(setup, tasks={**setup.tasks, "news": replace(setup.tasks["news"], enabled=False),
                                            "techmeme": replace(setup.tasks["techmeme"], enabled=False)}),
                      at=NOW + timedelta(hours=6))
        self.assertEqual([call[:3] + [call.count("--account")] for call in self.commands.calls],
                         [["gather", "--channel", "wechat", 1], ["gather", "--channel", "wechat", 7]])

    def test_sources_a_site_kept_back_get_their_turn_when_it_may_be_asked_even_after_the_tries_are_spent(self):
        setup = only("wechat")  # A slot of twelve hours, a rest of six.
        refusing = [True]

        def wechat(argv, env):
            passed = "--skip-host" in argv
            asked = [argv[n + 1] for n, word in enumerate(argv) if word == "--account"] or LISTS["wechat"]
            for name in asked:
                if name == "APPSO" and (passed or refusing[0]):
                    self.commands.read("wechat/APPSO", status="error", host="feeds.example",
                                       note="按指定跳过 feeds.example，未发起请求" if passed else "HTTP 403 访问受限，已停止")
                elif name == "量子位":
                    self.commands.read("wechat/量子位", status="error", note="HTTP 502")
                else:
                    self.commands.read("wechat/" + name, 1)
            return Ran(1, argv=tuple(argv))

        self.commands.on("--channel", "wechat")(wechat)
        for minutes in (0, 11, 32):  # Every try goes on the account that keeps failing by itself.
            self.run_once(setup, at=NOW + timedelta(minutes=minutes))
        state = self.state("wechat")
        self.assertEqual((state["tries"], json.loads(state["rested"])), (3, ["APPSO"]))
        self.assertIn("这个时段已试 3 次", self.status(setup, NOW + timedelta(hours=1)))
        self.commands.calls.clear()
        self.run_once(setup, at=NOW + timedelta(hours=3))
        self.assertEqual(self.commands.calls, [])
        # The rest is over. What that site kept back is owed a go, tries or no tries.
        refusing[0] = False
        self.run_once(setup, at=NOW + timedelta(hours=6, minutes=1))
        self.assertEqual(self.commands.calls, [["gather", "--channel", "wechat", "--account", "量子位", "--account", "APPSO"]])
        state = self.state("wechat")
        self.assertEqual((json.loads(state["unfinished"]), json.loads(state["rested"])), (["量子位"], []))
        # Nothing is kept back any more, so nothing more is owed in this slot.
        self.commands.calls.clear()
        self.run_once(setup, at=NOW + timedelta(hours=7))
        self.assertEqual(self.commands.calls, [])

    def test_a_collector_already_at_work_elsewhere_is_busy_not_broken(self):
        setup = only("x")
        answers = iter([Ran(1, err="已有 X 采集在运行\n"), None])

        def collect(argv, env):
            result = next(answers)
            if result is None:
                for feed in ("x/openai", "x/claudeai"):
                    self.commands.read(feed, 1)
            return result

        self.commands.on("--channel", "x")(collect)
        code, out = self.run_once(setup)
        self.assertEqual((len(self.commands.calls), self.state("x")["outcome"], self.state("x")["tries"]), (2, "ok", 1))

    def test_what_another_command_stored_meanwhile_is_not_taken_for_this_ones_reading(self):
        setup = only("x")
        answers = iter([True, False])

        def collect(argv, env):
            if next(answers):
                # The other X run stored one account just now. This one was turned away at the door.
                self.commands.read("x/openai", 1)
                return Ran(1, err="已有 X 采集在运行\n")
            for feed in ("x/openai", "x/claudeai"):
                self.commands.read(feed, 2)

        self.commands.on("--channel", "x")(collect)
        code, out = self.run_once(setup)
        self.assertIn("这一轮最后再试一次", out)
        self.assertEqual((self.state("x")["outcome"], self.state("x")["tries"]), ("ok", 1))

    def test_a_round_that_runs_past_a_boundary_settles_the_slot_it_began_in(self):
        setup = only("x", "hn", "linuxdo")
        early = datetime(2026, 12, 23, 23, 50, tzinfo=timezone.utc)
        self.commands.clock = early - timedelta(hours=2)
        self.commands.read("linuxdo", 1)  # Read by a person in the slot that is about to end.
        self.commands.on("--channel", "x")(lambda argv, env: Ran(0, seconds=1800.0, argv=tuple(argv)))
        self.commands.on("--channel", "hn")(lambda argv, env: self.commands.read("hn", 1, day="2026-12-23"))
        self.run_once(setup, at=early)
        self.assertEqual(self.commands.started("hn"), [["gather", "--channel", "hn", "--hn-date", "2026-12-23"]])
        self.assertEqual(self.book("SELECT count(*) FROM todos"), [(0,)])
        # It is past midnight now. The new day and the new half day have had nothing done for them yet.
        self.commands.calls.clear()
        self.commands.on("--channel", "hn")(lambda argv, env: self.commands.read("hn", 2, day="2026-12-24"))
        code, out = self.run_once(setup, at=early + timedelta(minutes=40))
        self.assertEqual(self.commands.started("hn"), [["gather", "--channel", "hn", "--hn-date", "2026-12-24"]])
        self.assertIn("Linux.do：待人工", out)
        self.assertEqual(self.book("SELECT key, state FROM todos"), [("linuxdo", "open")])

    def test_a_command_that_reads_more_than_can_be_listed_is_not_done_when_it_says_something_went_wrong(self):
        setup = only("papers", "papers-recheck")

        def papers(argv, env):
            self.commands.read("papers", 1)  # The newest edition is in. The walk back never began.
            return Ran(1, err="Traceback (most recent call last):\nsqlite3.OperationalError: disk I/O error\n")

        self.commands.on("--channel", "papers")(papers)
        self.run_once(setup)
        self.assertEqual((self.state("papers")["outcome"], self.state("papers-recheck")["outcome"]), ("ok", "partial"))

    def test_a_busy_library_is_tried_once_more_and_a_hanging_command_is_a_timeout(self):
        setup = only("v2ex", "models")
        answers = iter([Ran(1, err="该目录已有任务在运行\n"), None])

        def busy(argv, env):
            result = next(answers)
            if result is None:
                self.commands.read("v2ex", 1)
            return result

        self.commands.on("--channel", "v2ex")(busy)
        self.commands.on("--channel", "models")(lambda argv, env: Ran(-9, timed_out=True, argv=tuple(argv)))
        code, out = self.run_once(setup)
        self.assertEqual([call[2] for call in self.commands.calls], ["v2ex", "models", "v2ex"])
        self.assertIn("这一轮最后再试一次", out)
        self.assertEqual((self.state("v2ex")["outcome"], self.state("models")["outcome"]), ("ok", "timeout"))
        self.assertIn("超过 5 分钟被结束", self.state("models")["note"])
        self.assertEqual(code, 1)

    def test_a_round_that_is_full_leaves_the_rest_for_the_next_one(self):
        setup = only("v2ex", "wechat", "x")
        for name, seconds in (("v2ex", 5.0), ("wechat", 500.0), ("x", 900.0)):
            self.commands.on("--channel", name)(lambda argv, env, seconds=seconds: Ran(0, seconds=seconds, argv=tuple(argv)))
        self.run_once(setup, at=NOW - timedelta(hours=12))  # How long each takes is known from the last time.
        self.commands.calls.clear()
        code, out = self.run_once(setup, within=600.0)
        # The six-hourly one comes first and overruns. By then the round is spent, so the twelve-hourly one waits.
        self.assertEqual([call[2] for call in self.commands.calls], ["v2ex", "x"])
        self.assertIn("公众号：留到下一轮", out)
        self.assertEqual(daily.moment(self.state("wechat")["tried"]), NOW - timedelta(hours=12) + timedelta(seconds=1405))
        # The next round has only just begun when its turn comes.
        self.commands.calls.clear()
        self.run_once(setup, at=NOW + timedelta(minutes=30), within=600.0)
        self.assertEqual([call[2] for call in self.commands.calls], ["v2ex", "wechat"])

    def test_named_tasks_run_now_and_review_is_left_out(self):
        setup = config()
        code, out = self.run_once(setup, tasks=("reddit", "x-discover"), force=True, only=None)
        job, = self.book("SELECT job FROM forced_rounds")[0]
        self.assertTrue(job.startswith("manual-"))
        self.assertEqual([call[:3] for call in self.commands.calls],
                         [["gather", "--channel", "reddit"], ["x-discover", "--once", job]])
        self.assertEqual(self.commands.calls[0][3:], ["--reddit-source", "redlisten"])
        with self.assertRaisesRegex(ValueError, "不认识的任务"):
            self.run_once(setup, tasks=("nothing",))

    def test_force_is_new_even_in_the_same_second_and_leaves_the_schedule_alone(self):
        setup = only("models", "x-discover", "github-search", "official")
        root = self.directory / "x-discover"
        root.mkdir()
        (root / "daily-20261223.job").touch()
        self.commands.on("--channel", "models")(lambda a, e: self.commands.read("models", 1))
        self.run_once(setup)
        before = self.book("SELECT * FROM tasks ORDER BY id")
        self.commands.calls.clear()
        for _ in range(2):
            self.run_once(setup, force=True)
        jobs = [a[2] for a in self.commands.started("--once")]
        self.assertEqual(len(set(jobs)), 2)
        self.assertFalse(self.commands.started("--verify"))
        self.assertEqual([a[-1] for a in self.commands.started("--github-refresh")], jobs)
        self.assertEqual(len(self.commands.started("--all-prompts")), 2)
        self.assertEqual(len(self.commands.started("models")), 2)
        self.assertEqual(len(self.commands.calls), 8)
        self.assertEqual(self.book("SELECT * FROM tasks ORDER BY id"), before)
        self.commands.calls.clear()
        self.run_once(setup)
        self.assertFalse(self.commands.calls)
        self.run_once(setup, at=NOW + timedelta(days=1))
        self.assertEqual(self.commands.started("--once"), [["x-discover", "--once", "daily-20261224"]])
        self.assertFalse(self.commands.started("--github-refresh"))

    def test_retry_in_the_same_tick_after_a_busy_save_checks_the_existing_job(self):
        setup = only("x-discover")
        root = self.directory / "x-discover"
        root.mkdir()

        @self.commands.on("x-discover", "--once")
        def submitted(argv, env):
            (root / (argv[2] + ".job")).touch()
            return Ran(1, err=daily.BUSY)

        self.commands.on("x-discover", "--save")(lambda a, e: self.commands.read("x/outside-list", 12))
        code, out = self.run_once(setup, force=True)
        self.assertEqual(code, 0)
        self.assertEqual([a[1] for a in self.commands.calls], ["--once", "--verify", "--save"])
        self.assertEqual(len({a[2] for a in self.commands.calls}), 1)
        self.assertIn("未重发", out)
        self.assertEqual(self.book("SELECT new FROM attempts"), [(1,)])

    def test_resume_only_retries_unfinished_sources_and_preserves_explicit_scope(self):
        setup = only("reddit", "models", "x-discover", "github-search")
        self.enterContext(patch.dict(LISTS, reddit=["LocalLLaMA", "codex"]))
        self.commands.on("--channel", "models")(lambda a, e: self.commands.read("models", 1))

        @self.commands.on("--channel", "reddit")
        def read(argv, env):
            if "--subreddit" not in argv:
                self.commands.read("reddit/LocalLLaMA", 1)
                self.commands.read("reddit/codex", status="error")
                return Ran(1)
            self.commands.read("reddit/codex", 2)

        _, out = self.run_once(setup, tasks=("models", "reddit"), force=True)
        self.assertIn("--resume-force 1", out)
        self.commands.calls.clear()
        self.run_once(setup, resume_force=1)
        self.assertEqual(len(self.commands.calls), 1)
        self.assertEqual(self.commands.calls[0][-2:], ["--subreddit", "codex"])
        self.run_once(setup, resume_force=1)
        self.assertEqual(len(self.commands.calls), 1)
        for other in (dict(scheduled=True), dict(force=True), dict(only="process"), dict(tasks=("x",))):
            with self.assertRaises(ValueError):
                self.run_once(setup, resume_force=1, **other)
        with self.assertRaisesRegex(ValueError, "轮号"):
            self.run_once(setup, resume_force=999)

    def test_force_preview_never_reserves_a_search_or_writes_a_book(self):
        setup = only("github-search", "x-discover")
        _, out = self.run_once(setup, force=True, dry_run=True)
        self.assertIn("Grok Bot 和 Grok Build 各新搜一次", out)
        self.assertIn("重新联网搜索", out)
        self.assertFalse(self.commands.calls)
        self.assertFalse(list(self.directory.iterdir()))

    def test_two_manual_rounds_cover_every_enabled_task_even_before_the_search_slot(self):
        setup = config()
        enabled = {name for name, task in setup.tasks.items() if task.enabled}
        early = NOW.replace(hour=6)
        for tick in (1, 2):
            self.run_once(setup, at=early, force=True)
            rows = self.book("SELECT task FROM attempts WHERE tick=?", tick)
            self.assertCountEqual([name for name, in rows], enabled)
        self.assertEqual(len(self.commands.started("x-discover", "--once")), 2)
        self.assertEqual(len(self.commands.started("--github-refresh")), 2)
        self.assertEqual(len(self.commands.started("--channel", "x")), 2)
        self.assertEqual(self.book("SELECT id FROM tasks"), [])

    def test_manual_failure_does_not_change_a_scheduled_backoff_or_hide_an_explicit_task(self):
        setup = only("models")
        self.commands.on("--channel", "models")(lambda a, e: Ran(1))
        self.run_once(setup)
        before = self.state("models")
        self.commands.on("x-discover", "--once")(lambda a, e: Ran(1))
        self.run_once(setup, tasks=("models", "x-discover"), force=True)
        self.assertEqual(self.state("models"), before)
        self.commands.calls.clear()
        self.run_once(setup, resume_force=2)
        self.assertEqual(len(self.commands.started("x-discover")), 1)
        self.assertEqual(self.state("models"), before)

    def test_reddit_retries_only_the_missing_weekly_board_and_keeps_usage(self):
        setup = only("reddit", retries=1)
        self.enterContext(patch.dict(LISTS, reddit=["LocalLLaMA", "codex"]))

        @self.commands.on("--channel", "reddit")
        def collect(argv, env):
            if "--subreddit" in argv:
                self.commands.read("reddit/codex", 2)
                return Ran(0, out="Redlisten 本轮请求 2 次，返回 81 条")
            self.commands.read("reddit/LocalLLaMA", 1)
            self.commands.read("reddit/codex", status="error", note="翻页没有进展")
            return Ran(1, out="Redlisten 本轮请求 4 次，返回 163 条，本月预计还可用 904 次、45000 条\n")

        _, out = self.run_once(setup)
        self.assertIn("读全 1/2 个版块", out)
        self.assertIn("还可用 904 次、45000 条", out)
        self.assertEqual(json.loads(self.state("reddit")["unfinished"]), ["codex"])
        detail = json.loads(self.book("SELECT detail FROM attempts WHERE task='reddit'")[0][0])
        self.assertEqual((detail["requests"], detail["items"]), (4, 163))
        self.run_once(setup, at=NOW + timedelta(minutes=12))
        self.assertEqual(self.commands.calls[-1][-2:], ["--subreddit", "codex"])
        self.assertEqual(self.state("reddit")["outcome"], "ok")
        self.run_once(setup, at=NOW + timedelta(hours=3))
        self.assertEqual(len(self.commands.calls), 2)
        self.assertIn("Redlisten 日常采集共请求 6 次，返回 244 条", daily_report.report(self.directory, setup, NOW))

    def test_reddit_observes_the_monthly_reset_across_daily_slots(self):
        setup = only("reddit")

        @self.commands.on("--channel", "reddit")
        def collect(argv, env):
            skipped = "--skip-host" in argv
            self.commands.read("reddit/LocalLLaMA", status="error", host="api.redlisten.com",
                               note="按指定跳过" if skipped else "Redlisten 本月免费额度不足一页，最早重试 2027-01-01T00:00:00+00:00")
            return Ran(1)

        self.run_once(setup)
        self.assertEqual(self.state("reddit")["resume"], "2027-01-01T00:00:00+00:00")
        self.run_once(setup, at=NOW + timedelta(days=1))
        self.assertEqual(self.commands.calls[-1][-2:], ["--skip-host", "api.redlisten.com"])

    def test_a_search_that_was_sent_is_only_checked_and_saved_the_next_time(self):
        setup = only("x-discover", tasks={"x-discover": dict(enabled=True)})
        root = self.directory / "x-discover"
        root.mkdir()

        def once(argv, env):
            (root / (argv[2] + ".job")).write_text("bot+build:" + "0" * 32)
            return Ran(1, err="bot 未收到启动回执，仍缺云端校验清单。仅用 ./news x-discover --verify 复核，勿重发\n")

        self.commands.on("x-discover", "--once")(once)
        self.commands.on("x-discover", "--save")(lambda argv, env: self.commands.read("x/outside-list", 5, 6))
        at = NOW.replace(hour=10, minute=5)
        self.run_once(setup, at=at)
        self.assertEqual(self.state("x-discover")["outcome"], "error")
        self.run_once(setup, at=at + timedelta(minutes=15))
        self.assertEqual([call[:3] for call in self.commands.calls],
                         [["x-discover", "--once", "daily-20261223"], ["x-discover", "--verify", "daily-20261223"],
                          ["x-discover", "--save", "daily-20261223"]])
        self.assertEqual((self.state("x-discover")["outcome"], self.book("SELECT new FROM attempts ORDER BY id DESC LIMIT 1")),
                         ("ok", [(2,)]))


class Readback(RoutineCase):
    def test_reading_the_news_listings_leaves_a_separate_live_page_queue(self):
        setup = only("news")

        def news(argv, env):
            with database(self.directory) as db, db:
                news_text.prepare(db)
                for site in LISTS["news"][:-1]:
                    db.execute("INSERT INTO news_listings (site, observed, status, listed, fresh, saved, fetched, "
                               "waiting, overlap, keys, note) VALUES (?,?,'ok',3,3,3,1,?,1,'[]','')",
                               (site, daily.stamp(NOW), 2 if site == "cnbc" else 0))
                for key, ago, tries, note in (("old", 8, 0, ""), ("soon", 7, 0, ""), ("retry", 1, 1, ""),
                                               ("done", 1, 0, "已记录"), ("failed", 1, news_text.TRIES, "")):
                    seen = daily.stamp(NOW - timedelta(days=ago))
                    db.execute("INSERT INTO news_articles(key,site,url,first_seen,read_at,via,level,title,tries,note) "
                               "VALUES (?,'cnbc','https://example.org',?,?,?,'标题','不应显示标题',?,?)",
                               (key, seen, seen, news_text.LISTED, tries, note))

        self.commands.on("news-text")(news)
        code, out = self.run_once(setup)
        self.assertEqual(code, 0)
        self.assertIn("读全 3/3 家", out)
        self.assertIn("还有 2 篇等文章页", out)
        self.assertEqual(self.state("news")["outcome"], "ok")
        before = {p: p.read_bytes() for p in self.directory.glob("*.sqlite3")}
        data = json.loads(daily_report.status(self.directory, setup, NOW, as_json=True))
        self.assertEqual(data["news_page_queue"], dict(waiting=2, untried=1, by_site={"cnbc": 2},
                                                       first_deadline=daily.stamp(NOW), first_count=1))
        for text in (daily_report.status(self.directory, setup, NOW), daily_report.report(self.directory, setup, NOW)):
            self.assertIn("2 篇等文章页，其中 1 篇尚未尝试", text)
            self.assertIn("最早 1 篇等到 12-23 07:05", text)
            self.assertNotIn("不应显示标题", text)
        later = NOW + timedelta(seconds=1)
        self.assertIn("1 篇等文章页，其中 0 篇尚未尝试", daily_report.status(self.directory, setup, later))
        self.assertIsNone(json.loads(daily_report.status(self.directory, setup, NOW + timedelta(days=8),
                                                         as_json=True))["news_page_queue"])
        self.assertEqual({p: p.read_bytes() for p in self.directory.glob("*.sqlite3")}, before)

    def test_official_sources_and_news_sites_are_read_from_their_own_logs(self):
        setup = only("official", "news", "techmeme", retries=1)

        def official(argv, env):
            with database(self.directory) as db, db:
                for source, status, note in (("a", "ok", ""), ("b", "error", "HTTP 403 访问受限，已停止"), ("c", "partial", "少一页")):
                    run = db.execute("INSERT INTO runs (source, observed, status, note) VALUES (?,?,?,?)",
                                     (source, daily.stamp(NOW), status, note)).lastrowid
                    if source == "a":
                        db.execute("INSERT INTO changes VALUES (?, 'a', 'k', 'new', 'l', '{}', NULL)", (run,))
                    if source == "b":
                        db.execute("INSERT INTO access_stops VALUES (?, 'b.example')", (run,))
            return Ran(1, argv=tuple(argv))

        def news(argv, env):
            with database(self.directory) as db, db:
                news_text.prepare(db)
                for site, status, fresh, overlap in (("cnbc", "ok", 3, 1), ("wired", "pages-blocked", 2, 1),
                                                     ("verge", "ok", 0, 0), ("techmeme", "ok", 1, None)):
                    db.execute("INSERT INTO news_listings (site, observed, status, listed, fresh, saved, fetched, "
                               "waiting, overlap, keys, note) VALUES (?,?,?,9,?,?,0,0,?,'[]','')",
                               (site, daily.stamp(NOW), status, fresh, fresh, overlap))

        self.commands.on("--channel", "official")(official)
        self.commands.on("news-text")(news)
        code, out = self.run_once(setup)
        self.assertIn("官网：部分完成。读全 1/3 个来源，新增 1 条", out)
        self.assertIn("新闻媒体常规入口：部分完成。读全 2/3 家，新增 5 条，1 处可能有缺口", out)
        self.assertIn("Techmeme：有新增。读全，新增 1 条", out)
        self.assertIn("被 b.example 挡住，暂时不再请求", out)
        official_state = self.state("official")
        # Neither is read. Only the one that came up short is worth asking again soon.
        self.assertEqual((json.loads(official_state["unfinished"]), json.loads(official_state["rested"])),
                         (["b", "c"], ["b"]))
        self.assertEqual(daily.moment(official_state["wait_until"]) - NOW, timedelta(minutes=10))
        self.assertEqual(self.book("SELECT host, until, task FROM hosts"),
                         [("b.example", daily.stamp(NOW + timedelta(hours=6)), "official")])
        # The news reader rests a site by itself. Nothing is asked of that site before its rest is over.
        news_state = self.state("news")
        self.assertEqual((json.loads(news_state["unfinished"]), json.loads(news_state["rested"])), (["wired"], ["wired"]))
        self.assertEqual(daily.moment(news_state["wait_until"]) - NOW, timedelta(hours=6))
        detail = json.loads(self.book("SELECT detail FROM attempts WHERE task='news'")[0][0])
        self.assertEqual(("hosts" in detail, detail["gaps"][0][0]), (False, "verge"))
        self.assertIn("列表断档", self.status(setup))

    def test_the_last_reading_of_an_account_counts_and_requests_are_noted(self):
        setup = only("x")

        def collect(argv, env):
            self.commands.read("x/openai", status="partial", note="没能回读到")
            self.commands.read("x/openai", 1, 2)
            self.commands.read("x/claudeai", status="error", note="两种时间线都没读到")
            self.commands.read("x/outside-list", 7)
            return Ran(1, out="X 共 2 个账号。请求 157 次，其中重试 26 次，用时 9.9 分钟\n", argv=tuple(argv))

        self.commands.on("--channel", "x")(collect)
        self.run_once(setup)
        (outcome, new, detail), = self.book("SELECT outcome, new, detail FROM attempts")
        self.assertEqual((outcome, new, json.loads(detail)["requests"]), ("partial", 2, 157))
        self.assertEqual(json.loads(self.state("x")["unfinished"]), ["claudeai"])
        self.commands.calls.clear()
        self.commands.on("--channel", "x")(lambda argv, env: self.commands.read("x/claudeai", 3))
        self.run_once(setup, at=NOW + timedelta(minutes=11))
        self.assertEqual(self.commands.calls, [["gather", "--channel", "x", "--x-handle", "claudeai"]])

    def test_turnover_and_archive_lag_reach_the_status_page(self):
        setup = only("v2ex", "reddit", tasks={"reddit": dict(options={"source": "arctic-shift", "back": 4})})
        self.commands.clock = NOW - timedelta(hours=5)
        self.commands.read("v2ex", 1, 2)

        def reddit(argv, env):
            self.assertEqual(argv[-2:], ["--reddit-back", "4"])
            self.commands.read("reddit/LocalLLaMA", 4, day="2026-12-22")
            self.commands.read("reddit/LocalLLaMA", status="error", day="2026-12-21", note="Arctic Shift 查询超时")
            with database(self.directory) as db, db:
                gather.note_gap(db, "reddit", gather.LAG, "2026-12-22T09:30:00+00:00", "2026-12-23T00:00:00+00:00",
                                daily.stamp(NOW), "归档里 2026-12-22 最晚的帖子在 09:30 UTC")

        self.commands.on("--channel", "v2ex")(lambda argv, env: self.commands.read("v2ex", 8, 9))
        self.commands.on("--channel", "reddit")(reddit)
        code, out = self.run_once(setup)
        self.assertIn("V2EX：有新增。读全，新增 2 条，1 处可能有缺口", out)
        self.assertIn("Reddit：部分完成。读全 1/2 次读取，新增 1 条，1 处可能有缺口", out)
        text = self.status(setup)
        for wanted in ("列表断档（1）", "归档滞后（1）", "没读成功的日期（1）", "reddit/LocalLLaMA 2026-12-21 · Arctic Shift 查询超时"):
            self.assertIn(wanted, text)
        data = json.loads(daily_report.status(self.directory, setup, NOW, as_json=True))
        self.assertEqual(set(data["gaps"]), {"列表断档", "归档滞后", "没读成功的日期"})

    def test_missed_slots_even_when_the_next_listing_still_overlaps(self):
        setup = only("techmeme", "linuxdo")
        start = daily.slot(NOW, timedelta(minutes=30))
        for offset in (8, 18, 89, 95):
            self.run_once(setup, at=start + timedelta(minutes=offset), force=True)
        now = start + timedelta(hours=3)
        missed = daily_report.holes(self.directory, setup, now)["采集时段缺口"]
        self.assertEqual(len(missed), 1)
        self.assertIn("techmeme", missed[0])
        self.assertIn("1 个时段没有日常采集记录", missed[0])
        self.assertIn(daily_report.local(start + timedelta(minutes=30)), missed[0])
        self.assertIn(missed[0], self.status(setup, now))
        self.assertIn(missed[0], daily_report.report(self.directory, setup, now))
        self.assertNotIn("采集时段缺口", daily_report.holes(self.directory, only(), now))
        self.assertNotIn("采集时段缺口", daily_report.holes(self.directory, setup, start + timedelta(minutes=22)))

    def test_a_missing_edition_and_a_feed_gone_quiet_can_be_looked_up(self):
        setup = only("papers")
        self.commands.clock = NOW - timedelta(days=30)
        self.commands.read("wechat/沉寂的号", 1)
        self.commands.read("wechat/活跃的号", 1)
        self.commands.clock = NOW - timedelta(hours=3)
        self.commands.read("wechat/沉寂的号", 1)
        self.commands.read("wechat/活跃的号", 1, 2)
        with database(self.directory) as db, db:
            for day, before in (("2026-12-18", None), ("2026-12-22", "2026-12-21"), ("2026-12-23", "2026-12-22")):
                db.execute("INSERT INTO paper_editions (day, previous_day, observed, url) VALUES (?,?,?,'u')",
                           (day, before, daily.stamp(NOW)))
            # Two tries at an edition failed. One of the two has been read since.
            for day in ("2026-12-22", "2026-12-20"):
                gather.note_gap(db, "papers", gather.NO_EDITION, day, day, daily.stamp(NOW), f"{day} 这一期没读到")
        text = self.status(setup)
        self.assertIn("论文缺期（2）", text)
        self.assertIn("2026-12-20 这一期没读到", text)
        self.assertNotIn("2026-12-22 这一期没读到", text)
        self.assertIn("2026-12-21 这一期没有保存", text)
        self.assertIn("连续无新数据（1）", text)
        self.assertIn("wechat/沉寂的号 · 照常读到", text)
        self.assertNotIn("活跃的号", text)

    def test_short_daily_search_is_reported_but_not_automatically_retried(self):
        setup = only("github-search")

        def short(argv, env):
            self.commands.read("github-search", 1)
            with database(self.directory) as db, db:
                db.execute("UPDATE channel_runs SET note='搜索 20 / 568 个仓库，搜索覆盖不完整'")

        self.commands.on("--github", "search")(short)
        code, out = self.run_once(setup)
        self.assertEqual(code, 0)
        self.assertIn("部分完成", out)
        self.assertEqual(self.state("github-search")["outcome"], "ok")
        last = daily_report.last(self.directory)
        self.assertIn("快照不完整", last)
        self.assertIn("20 / 568", last)
        self.assertNotIn("读全", last)
        self.assertIn("部分完成", daily_report.status(self.directory, setup, NOW))
        self.run_once(setup, at=NOW + timedelta(minutes=10))
        self.assertEqual(len(self.commands.started("--github", "search")), 1)

    def test_manual_search_does_not_change_scheduled_budget_or_same_second_status(self):
        setup = only("github-search")

        @self.commands.on("--github", "search")
        def search(argv, env):
            self.commands.read("github-search", 1)
            if "--github-refresh" in argv:
                return Ran(0, seconds=120)
            with database(self.directory) as db, db:
                db.execute("UPDATE channel_runs SET note='搜索 20 / 568 个仓库，搜索覆盖不完整'")
            return Ran(0, seconds=6)

        self.run_once(setup)
        self.run_once(setup, force=True)
        self.assertEqual(self.book("SELECT seconds FROM attempts ORDER BY id"), [(6,), (120,)])
        with daily.book(self.directory, create=False) as db:
            self.assertEqual(daily_collect._usual(db, ["github-search"]), 6)
        self.assertIn("部分完成", daily_report.status(self.directory, setup, NOW))

    def test_collected_only_subtracts_nested_parts_of_one_command(self):
        def row(name, count, cmd="one"):
            return dict(task=name, new=count, began="same", detail=json.dumps(dict(command=cmd)))

        rows = [row("wechat", 19), row("wechat-frequent", 3), row("wechat-frequent", 2, "retry"),
                row("papers-recheck", 5), row("papers", 1), row("hn", 1), row("hn-recheck", 4),
                row("ai:wechat", 50)]
        self.assertEqual(daily_report._collected(rows), (31, 4))

    def test_a_search_snapshot_with_missing_results_is_not_a_missing_day(self):
        self.commands.read("github-search", 1)
        with database(self.directory) as db, db:
            for back, total in ((0, 3), (1, 1), (10, 2)):
                day = (NOW.date() - timedelta(days=back)).isoformat()
                db.execute("""INSERT INTO github_search
                    (day,position,page,observed,total,pages,repo_id,repo,stars,source)
                    VALUES (?,1,1,?,?,1,1,'o/r',201,'api')""", (day, daily.stamp(NOW), total))
        gaps = daily_report.holes(self.directory, only("github-search"), NOW)
        self.assertNotIn("榜单缺日", gaps)
        self.assertEqual(len(gaps["搜索快照不完整"]), 1)
        self.assertIn("2026-12-23 · 1 / 3", gaps["搜索快照不完整"][0])
        self.assertNotIn("搜索快照不完整", daily_report.holes(self.directory, only("models"), NOW))

    def test_a_day_without_a_board_snapshot_is_listed_because_it_cannot_be_read_again(self):
        setup = only("trending", "github-search")
        # Read eight, six and two days ago, and today. The models were first read three days ago, and their task is off.
        for back in (8, 6, 2, 0):
            self.commands.clock = NOW - timedelta(days=back)
            self.commands.read("trending", 1)
            if back in (3, 0):
                self.commands.read("models", 1)
        self.commands.clock = NOW - timedelta(days=3)
        self.commands.read("models", 1)
        self.commands.clock = NOW - timedelta(days=1)
        self.commands.read("trending", status="error")  # A reading that failed left no snapshot.
        for back in range(8, -1, -1):
            self.commands.clock = NOW - timedelta(days=back)
            self.commands.read("github-search", 1)
        text = self.status(setup)
        self.assertIn("榜单缺日（1）", text)
        self.assertIn("trending · 最近 7 天里有 5 天没有快照：12-16、12-18、12-19、12-20、12-22。过去的日榜要不回来", text)
        self.assertNotIn("github-search · 最近", text)
        self.assertNotIn("models · 最近", text)
        # Days before a board was first read are not missing, and today can still be read.
        data = json.loads(daily_report.status(self.directory, only("models"), NOW, as_json=True))
        self.assertEqual(data["gaps"]["榜单缺日"], ["models · 最近 7 天里有 2 天没有快照：12-21、12-22。过去的榜要不回来"])
        self.assertNotIn("榜单缺日", daily_report.status(self.directory, only("papers"), NOW))


class Browser(RoutineCase):
    def test_chrome_force_needs_new_checkpoints_including_on_resume(self):
        from my_ai_news import news_chrome

        setup = only("news-chrome")
        self.enterContext(patch.object(news_chrome, "entries", return_value={"reuters": {"ai": "/ai"}}))

        def mark(section, when):
            with database(self.directory) as db:
                news_chrome.mark(db, "reuters", section, "done", "", NOW.date(), when)

        start = NOW.replace(microsecond=500)
        mark("ai", NOW.replace(microsecond=200))
        mark("search", start)
        self.run_once(setup, at=start, force=True)
        detail = lambda: json.loads(self.book("SELECT detail FROM todos")[0][0])
        self.assertEqual(detail()["sections"], ["reuters/ai", "reuters/search"])
        mark("search", start + timedelta(seconds=1))
        self.run_once(setup, at=start + timedelta(seconds=2), resume_force=1)
        self.assertEqual(detail()["sections"], ["reuters/ai"])
        mark("ai", start + timedelta(seconds=3))
        self.run_once(setup, at=start + timedelta(seconds=4), resume_force=1)
        self.assertEqual(self.book("SELECT state FROM todos"), [("done",)])

    def test_scheduled_check_cannot_satisfy_manual_todo_with_old_data(self):
        setup = only("linuxdo")
        self.landed(NOW)
        self.run_once(setup, force=True)
        self.assertTrue(daily_report.board_notice(self.directory))
        self.run_once(setup)
        self.assertEqual(self.book("SELECT state FROM todos"), [("open",)])
        self.landed(NOW - timedelta(minutes=1))
        self.assertTrue(daily_report.board_notice(self.directory))
        self.landed(NOW)
        self.assertFalse(daily_report.board_notice(self.directory))
        self.run_once(setup, resume_force=1)
        self.assertEqual(self.book("SELECT state FROM todos"), [("done",)])

    def test_force_can_collect_browser_work_while_other_locks_are_busy(self):
        setup = only("linuxdo", "x-discover")
        with daily.only_one(self.directory, "process"), daily.only_one(self.directory, "collect"):
            code, text = self.run_once(setup, force=True, only=None)
            self.assertEqual(code, 1)
            self.assertIn("按原轮号续跑：x-discover", text)
            self.assertEqual(self.book("SELECT key FROM todos"), [("linuxdo",)])
            self.assertFalse(self.commands.calls)
        self.run_once(setup, resume_force=1, only="collect")
        self.assertEqual(len(self.commands.started("--once")), 1)

    def test_force_requires_a_new_board_import_even_in_the_same_second(self):
        setup = only("linuxdo", "producthunt")
        self.landed(NOW)

        def producthunt():
            with database(self.directory) as db:
                gather.prepare(db)
                for day in ("2026-12-21", "2026-12-22"):
                    _record(db, "producthunt", daily.stamp(NOW), Batch([Signal(
                        day + "/tool", "Tool", "https://www.producthunt.com/products/tool", day,
                        metrics=dict(listed=day))]))

        producthunt()
        self.run_once(setup)
        visits = []

        def hand(ctx, helper, key, title, detail):
            visits.append(key)
            if key == "producthunt":
                self.assertEqual(detail["days"], ["2026-12-21", "2026-12-22"])
                producthunt()
            else:
                self.commands.read("linuxdo", 1, 2, 3)
            return Ran(0)

        with patch.object(daily_collect, "agent", return_value="/reader"), patch.object(
                daily_collect, "hand_over", hand):
            self.run_once(setup, force=True)
            self.run_once(setup, resume_force=2)
        self.assertCountEqual(visits, ["linuxdo", "producthunt"])
        self.assertEqual(self.book("SELECT task,new FROM attempts WHERE tick=2 ORDER BY task"),
                         [("linuxdo", 1), ("producthunt", 0)])

    def test_force_preserves_browser_blocks_and_does_not_pay_for_two_handoffs(self):
        setup = only("linuxdo")
        with patch.object(daily_collect, "agent", return_value="/reader"), patch.object(
                daily_collect, "hand_over", return_value=Ran(1)) as hand:
            self.run_once(setup, force=True)
            self.run_once(setup, resume_force=1)
            self.assertEqual(hand.call_count, 1)
            self.run_once(setup, force=True)
            self.assertEqual(hand.call_count, 2)
            self.run_once(setup, resume_force=1)
            self.assertEqual(hand.call_count, 2)
            daily.note_todo(self.directory, "linuxdo", block=True, page="https://linux.do/top", note="验证", now=NOW)
            self.run_once(setup, force=True)
            self.assertEqual(hand.call_count, 2)
            self.assertEqual(self.book("SELECT state FROM todos"), [("blocked",)])

    def landed(self, at):
        self.commands.clock = at
        self.commands.read("linuxdo", 1, 2)

    def test_rolling_list_is_first_only_while_waiting_for_a_reading(self):
        self.assertFalse(daily_report.board_notice(self.directory))
        with daily.book(self.directory) as db:
            daily_collect.todo(db, "producthunt", "可按日补采", {}, daily.stamp(NOW - timedelta(hours=1)))
        setup = only("linuxdo")
        self.run_once(setup)
        listing = json.loads(daily_report.todo_list(self.directory, as_json=True))
        self.assertEqual(listing[0]["key"], "linuxdo")
        self.assertIn("24 小时", listing[0]["notice"])
        self.assertIn("24 小时", daily_report.todo_list(self.directory))
        # The board can arrive before the scheduler has noticed it.
        self.landed(NOW + timedelta(minutes=10))
        self.assertFalse(daily_report.board_notice(self.directory))
        self.run_once(setup, at=NOW + timedelta(minutes=30))
        later = NOW + timedelta(hours=12)
        self.run_once(setup, at=later)
        self.assertIn("上次入库", daily_report.board_notice(self.directory))
        daily.note_todo(self.directory, "linuxdo", block=True, page="https://linux.do/top?period=daily",
                        note="需人工验证", now=later)
        self.assertFalse(daily_report.board_notice(self.directory))
        self.assertEqual(json.loads(daily_report.todo_list(self.directory, as_json=True))[0]["key"], "producthunt")

    def test_manual_visit_during_scheduled_check_cannot_overwrite_a_block(self):
        setup = only("linuxdo", translate=False)
        setup = replace(setup, ai=dict.fromkeys(setup.ai, ""))
        wanted = daily_collect.wanted
        visits = []

        def check(*args):
            # The scheduled call already read the to-do. Try a manual call before it writes.
            if not visits:
                visits.append("manual")
                self.run_once(setup, tasks=("linuxdo",))
            return wanted(*args)

        def hand(ctx, helper, key, title, detail):
            visits.append(key)
            if visits.count(key) == 1:
                daily.note_todo(self.directory, key, block=True, page="https://linux.do/top",
                                note="等待人工验证", now=NOW)
                return Ran(1)
            return Ran(0)

        with patch.object(daily_collect, "wanted", check), patch.object(daily_collect, "agent", return_value="/reader"), \
                patch.object(daily_collect, "hand_over", hand):
            self.run_once(setup, only=None, scheduled=True)
        self.assertEqual(visits, ["manual", "linuxdo"])
        self.assertEqual(self.book("SELECT state, note FROM todos WHERE key='linuxdo'"), [("blocked", "等待人工验证")])

    def test_manual_and_scheduled_collection_share_the_lock_for_each_kind_of_work(self):
        setup = only("linuxdo", "models")
        self.commands.on("--channel", "models")(lambda argv, env: self.commands.read("models"))
        with daily.only_one(self.directory, "browser"):
            self.run_once(setup, tasks=("linuxdo", "models"), force=True)
            self.assertEqual(self.book("SELECT task FROM attempts"), [("models",)])
            self.assertEqual(self.book("SELECT key FROM todos"), [])
        with daily.only_one(self.directory, "collect"):
            self.run_once(setup, force=True)
            self.assertEqual(self.book("SELECT key FROM todos"), [("linuxdo",)])
            self.assertEqual(len(self.commands.started("models")), 1)

    def test_a_busy_browser_does_not_spend_the_followup_handoff(self):
        ctx = daily.Context(self.directory, only(), NOW, run=self.commands, clock=lambda: NOW)
        with daily.book(self.directory) as db, patch.object(daily_collect, "hand_over") as hand:
            args = (ctx, db, "news-review", lambda _: (1, {"count": 1}), "/reader", NOW)
            with daily.only_one(self.directory, "browser"):
                self.assertIsNone(daily_process._offer(*args))
                hand.assert_not_called()
            self.assertEqual(daily_process._offer(*args), 1)
            hand.assert_called_once()

    def test_news_review_waits_for_each_publisher_separately(self):
        ctx = daily.Context(self.directory, only(), NOW, run=self.commands, clock=lambda: NOW)
        pages = {"nyt": "https://www.nytimes.com/2026/12/25/news.html",
                 "wsj": "https://www.wsj.com/articles/test", "ft": "https://www.ft.com/content/story"}
        key = "news-review"

        def queue(_):
            return 3, dict(count=3, by_site=dict.fromkeys(pages, 1),
                           first=[dict(site=s, url=p) for s, p in pages.items()])

        def block(site):
            daily.note_todo(self.directory, key, block=True, page=pages[site], note="等待人工验证", now=NOW)

        with daily.book(self.directory) as db, patch.object(daily_collect, "hand_over") as hand:
            daily_process._offer(ctx, db, key, queue, None, NOW)
            block("nyt")
            block("wsj")
            self.assertEqual(daily_process._offer(ctx, db, key, queue, "/reader", NOW), 3)
            hand.assert_called_once()
            task = hand.call_args.args[-1]
            self.assertEqual(task["command"], "./news news-chrome queue --site ft")
            self.assertEqual(task["ready"], 1)
            self.assertEqual(task["first"], [dict(site="ft", url=pages["ft"])])
            self.assertIn(task["command"], hand.call_args.args[-2])
            self.assertIn("其中可继续复核 1 条", daily_report.todo_list(self.directory))
            with self.assertRaises(ValueError):
                daily.note_todo(self.directory, key, now=NOW)
            with self.assertRaises(ValueError):
                daily.note_todo(self.directory, key, page=pages["nyt"] + "other", now=NOW)
            with self.assertRaises(ValueError):
                daily.note_todo(self.directory, key, block=True, page="https://www.wsj.com.fake/x", note="验证")
            daily.note_todo(self.directory, key, page=pages["wsj"], now=NOW)
            daily_process._offer(ctx, db, key, queue, "/reader", NOW)
            self.assertEqual(hand.call_args.args[-1]["command"], "./news news-chrome queue --site wsj --site ft")
            self.assertEqual(list(hand.call_args.args[-1]["review_holds"]), ["nyt"])
            daily_process._offer(ctx, db, key, lambda _: (0, {}), None, NOW)
            self.assertEqual(self.book("SELECT state,page FROM todos WHERE key='news-review'"),
                             [("blocked", pages["nyt"])])

    def test_legacy_refresh_cannot_drop_per_site_holds_or_reoffer_completed_articles(self):
        ctx = daily.Context(self.directory, only(), NOW, run=self.commands, clock=lambda: NOW)
        key = "news-review"
        ny = "https://www.nytimes.com/2026/12/25/news.html"
        ws = "https://www.wsj.com/articles/story"
        for url in (ny, ws):
            daily.note_todo(self.directory, key, block=True, page=url, note="等待验证", now=NOW)
        with daily.book(self.directory) as db:
            def old_write():
                with db:
                    db.execute("UPDATE todos SET detail=?,state='open' WHERE key=?",
                               (json.dumps(dict(count=4, first=[])), key))

            old_write()
            raw = (self.directory / "daily.sqlite3").read_bytes()
            queue = dict(count=3, by_site=dict(nyt=1, wsj=1, ft=1), first=[])
            with patch.object(daily_process, "review_queue", return_value=(3, queue)):
                row, = json.loads(daily_report.todo_list(self.directory, as_json=True))
            self.assertEqual((self.directory / "daily.sqlite3").read_bytes(), raw)
            self.assertEqual(row["detail"]["count"], 3)
            self.assertEqual(row["detail"]["command"], "./news news-chrome queue --site ft")
            self.assertIn(row["detail"]["command"], row["title"])
            self.assertEqual(set(row["detail"]["review_holds"]), {"nyt", "wsj"})
            with patch.object(daily_process, "review_queue", return_value=(3, queue)):
                daily.note_todo(self.directory, key, page=ny, now=NOW)
            self.assertEqual(self.book("SELECT state, page FROM todos"), [("open", ws)])
            old_write()
            with patch.object(daily_collect, "hand_over") as hand:
                daily_process._offer(ctx, db, key, lambda _: (1, dict(count=1, by_site=dict(wsj=1))),
                                     "/reader", NOW)
                hand.assert_not_called()
            self.assertEqual(self.book("SELECT state,page FROM todos"), [("blocked", ws)])
            daily.note_todo(self.directory, key, page=ws, now=NOW)
            old_write()
            with patch.object(daily_process, "review_queue", return_value=(0, dict(count=0, by_site={}))):
                self.assertEqual(json.loads(daily_report.todo_list(self.directory, as_json=True)), [])
            self.assertEqual(self.book("SELECT site FROM news_review_holds"), [])

    def test_legacy_close_cannot_hide_unresolved_news_checks(self):
        key = "news-review"
        ny = "https://www.nytimes.com/2026/12/25/news.html"
        ws = "https://www.wsj.com/articles/story"
        for url in (ny, ws):
            daily.note_todo(self.directory, key, block=True, page=url, note="等待验证", now=NOW)
        # A scheduler unaware of the separate holds can finish the open task on an empty queue.
        with daily.book(self.directory) as db, db:
            db.execute("UPDATE todos SET detail='{}', state='done', closed=?, page='', note=''", (daily.stamp(NOW),))
        before = (self.directory / daily.BOOK).read_bytes()
        empty = dict(count=0, by_site={}, first=[])
        with patch.object(daily_process, "review_queue", return_value=(0, empty)):
            row, = json.loads(daily_report.todo_list(self.directory, as_json=True))
            status, = json.loads(daily_report.status(self.directory, only(), NOW, as_json=True))["todos"]
            for task in (row, status):
                self.assertEqual((task["state"], task["closed"]), ("blocked", ""))
                self.assertEqual(set(task["detail"]["review_holds"]), {"nyt", "wsj"})
                self.assertNotIn("news-chrome queue", task["title"])
            self.assertIn(ws, daily_report.status(self.directory, only(), NOW))
        self.assertEqual((self.directory / daily.BOOK).read_bytes(), before)
        daily.note_todo(self.directory, key, page=ny, now=NOW)
        self.assertEqual(self.book("SELECT state,closed,page FROM todos"), [("blocked", "", ws)])
        daily.note_todo(self.directory, key, page=ws, now=NOW)
        with patch.object(daily_process, "review_queue", return_value=(0, empty)):
            self.assertEqual(json.loads(daily_report.todo_list(self.directory, as_json=True)), [])

    def test_old_whole_task_hold_is_not_inferred_from_a_single_url(self):
        ctx = daily.Context(self.directory, only(), NOW, run=self.commands, clock=lambda: NOW)
        key = "news-review"
        page = "https://www.nytimes.com/2026/12/25/story.html"
        note = "两家媒体的原文都还在等待验证"
        with daily.book(self.directory) as db, patch.object(daily_collect, "hand_over") as hand:
            daily_collect.todo(db, key, "新闻复核", {}, daily.stamp(NOW), state="blocked", page=page, note=note)
            daily_process._offer(ctx, db, key, lambda _: (2, dict(count=2, by_site={"nyt": 1, "ft": 1})),
                                 "/reader", NOW)
            hand.assert_not_called()
            with self.assertRaises(ValueError):
                daily.note_todo(self.directory, key, page=page, now=NOW)
            self.assertEqual(self.book("SELECT state,page,note FROM todos"), [("blocked", page, note)])

    def test_a_browser_task_becomes_one_todo_and_closes_when_the_reading_is_in(self):
        setup = only("linuxdo", "v2ex")
        code, out = self.run_once(setup)
        self.assertIn("Linux.do：待人工。等人或有浏览器能力的 agent 来做", out)
        self.assertEqual(self.commands.started("linuxdo"), [])
        for minutes in (30, 60, 90):
            self.run_once(setup, at=NOW + timedelta(minutes=minutes))
        # Asked every half hour, written down once.
        self.assertEqual(self.book("SELECT outcome FROM attempts WHERE task='linuxdo'"), [("todo",)])
        self.assertEqual(self.book("SELECT key, state FROM todos"), [("linuxdo", "open")])
        listing = daily_report.todo_list(self.directory)
        self.assertIn("docs/sources/communities/how-to-collect-linuxdo.md", listing)
        self.assertIn("人工待办", self.status(setup))
        self.assertIn("Linux.do | 12 小时 | 12-23 07:05 | — | 待人工", self.status(setup))
        self.landed(NOW + timedelta(hours=2))
        code, out = self.run_once(setup, at=NOW + timedelta(hours=2, minutes=5))
        self.assertIn("Linux.do：有新增。浏览器读到的内容已经入库，新增 2 条", out)
        self.assertEqual(self.book("SELECT state FROM todos"), [("done",)])
        self.assertEqual(daily_report.todo_list(self.directory), "没有待办。")
        # A reading from before the slot does not count for the next one.
        code, out = self.run_once(setup, at=NOW + timedelta(hours=12))
        self.assertEqual(self.book("SELECT state FROM todos"), [("open",)])

    def test_partial_browser_arrivals_move_on_without_closing_the_other_sections(self):
        setup = only("news-chrome")
        detail = dict(new=0, sections=["wapo/ai", "wsj/tech"], blocked=["wsj/tech：等人"])
        with patch.object(daily_collect, "wanted") as inspect:
            for minute, new in enumerate((0, 2, 2, 3)):
                inspect.return_value = False, dict(detail, new=new)
                self.run_once(setup, at=NOW + timedelta(minutes=minute))
            self.assertEqual(self.book("SELECT key, state FROM todos"), [("news-chrome", "open")])
            self.assertEqual(self.book("SELECT key, generation FROM inbox"), [("news", 2)])
            inspect.return_value = True, dict(new=4)
            self.run_once(setup, at=NOW + timedelta(minutes=5))
        self.assertEqual(self.book("SELECT state FROM todos"), [("done",)])
        self.assertEqual(self.book("SELECT new FROM attempts ORDER BY id"), [(0,), (2,), (1,), (1,)])

    def test_an_extra_lead_can_change_a_browser_story_without_another_new_url(self):
        from my_ai_news import news_chrome

        setup = only("news-chrome")
        item = news_chrome.Candidate("wapo", "https://www.washingtonpost.com/business/2026/12/23/example/",
                                     "市场消息", daily.stamp(NOW), "2026-12-23", "listing",
                                     sources=[["ai", "https://www.washingtonpost.com/technology/innovations/"]])
        for i, lead in enumerate(("", "芯片公司公布收益和支出", "芯片公司公布收益和支出")):
            at = NOW + timedelta(minutes=i)
            with database(self.directory) as raw:
                news_chrome.ingest(raw, [replace(item, lead=lead, seen=daily.stamp(at))])
            self.run_once(setup, at=at)
        self.assertEqual(self.book("SELECT outcome,new FROM attempts"), [("todo", 1), ("todo", 0)])
        self.assertEqual(self.book("SELECT key,generation FROM inbox"), [("news", 2)])

    def test_a_site_waiting_for_a_person_is_left_alone_until_someone_says_so(self):
        setup = only("linuxdo")
        helper = self.directory / "agent"
        helper.write_text("#!/bin/sh\nexit 0\n")
        helper.chmod(0o700)
        calls = []

        def hand(ctx, path, key, title, detail):
            calls.append(key)
            if len(calls) == 1:
                daily.note_todo(self.directory, key, block=True, page="https://linux.do/top?period=daily",
                                note="Cloudflare 要求手动验证", now=ctx.now)
            else:
                self.landed(ctx.now)
            return Ran(0)

        with patch.object(daily, "AGENT", helper), patch.object(daily_collect, "hand_over", side_effect=hand):
            code, out = self.run_once(setup)
            self.assertIn("Linux.do：待人工验证。Cloudflare 要求手动验证", out)
            for minutes in (30, 60, 12 * 60 + 5):
                self.run_once(setup, at=NOW + timedelta(minutes=minutes))
            # However often the routine comes by, and into the next slot, the agent is not sent there again.
            self.assertEqual(calls, ["linuxdo"])
            self.assertEqual(self.book("SELECT state, page FROM todos"), [("blocked", "https://linux.do/top?period=daily")])
            listing = daily_report.todo_list(self.directory)
            self.assertIn("待人工验证，验证前程序和 agent 都不会再请求这个网站", listing)
            self.assertIn("./news daily todo --resume linuxdo", listing)
            self.assertIn("待人工验证", self.status(setup, NOW + timedelta(hours=13)))
            later = NOW + timedelta(hours=13)
            self.assertIn("已恢复 linuxdo", daily.note_todo(self.directory, "linuxdo", now=later))
            code, out = self.run_once(setup, at=later)
            self.assertEqual(calls, ["linuxdo", "linuxdo"])
            self.assertIn("浏览器 agent 读到的内容已经入库", out)
        # Written down once in each slot it stays that way, then once when it is done.
        self.assertEqual(self.book("SELECT outcome FROM attempts WHERE task='linuxdo' ORDER BY id"),
                         [("blocked",), ("blocked",), ("ok",)])

    def test_an_allowlist_limits_both_collection_and_follow_up_browser_handoffs(self):
        personal = self.directory / "browser.toml"
        personal.write_text('[browser]\nclient="codex"\ntasks=["linuxdo","producthunt"]')
        cfg = daily.load([daily.CONFIG, personal])
        with patch.object(daily_collect.shutil, "which", return_value="/bin/codex"):
            self.assertEqual(daily_collect.agent(cfg, "linuxdo"), daily_collect.BUILT_IN)
            for key in ("news-chrome", "news-review", "community-bodies"):
                self.assertIsNone(daily_collect.agent(cfg, key))
            self.assertIsNone(daily_collect.agent(replace(cfg, browser_tasks=()), "linuxdo"))
            plan = daily_report.plan(self.directory, cfg, NOW, only="collect", force=True)
            self.assertIn("交给 Codex", plan)
            self.assertIn("程序只记待办", plan)
        personal.write_text('[browser]\ntasks=["techmeme"]')
        with self.assertRaisesRegex(ValueError, "浏览器任务编号"):
            daily.load([daily.CONFIG, personal])

    def test_codex_keeps_only_news_tabs_awaiting_manual_verification(self):
        ctx = daily.Context(self.directory, config(browser_client="codex"), NOW)
        for key in ("news-chrome", "news-review"):
            with self.subTest(key=key), patch.object(daily, "_spawn", return_value=Ran(0)) as spawn:
                daily_collect.hand_over(ctx, daily_collect.BUILT_IN, key, daily_collect.BROWSER[key][0], {})
                brief = spawn.call_args.kwargs["given"]
                self.assertIn("不动、不关用户原有的标签页", brief)
                self.assertIn("自己在 Chrome 和 Firefox 新开的标签页", brief)
                self.assertIn("只保留仍需手动人机验证的页面，其余关闭", brief)
                self.assertNotIn("标签页都保留", brief)

    def test_codex_only_takes_browser_work_when_configured_and_available(self):
        self.assertEqual(daily.load([daily.CONFIG]).browser_client, "")
        setup = only("linuxdo", browser_client="codex")
        started = []

        def spawn(command, timeout, environment, echo, *, given=None, cwd=None):
            started.append((command, given, cwd))
            self.landed(self.commands.clock)
            return Ran(0)

        with patch.object(daily_collect.shutil, "which", return_value="/usr/bin/codex"), \
                patch.object(daily, "_spawn", side_effect=spawn):
            self.assertIn("Linux.do（每 12 小时），要在浏览器里做，交给 Codex 用本机 Chrome 做",
                          daily_report.plan(self.directory, setup, NOW))
            code, out = self.run_once(setup)
        self.assertIn("Linux.do：有新增。浏览器 agent 读到的内容已经入库，新增 2 条", out)
        (command, brief, cwd), = started
        work = self.directory / "browser-agent"
        self.assertEqual(command[:4], ["codex", "exec", "--ephemeral", "--skip-git-repo-check"])
        # Its shell may write inside the data directory only, and every command it runs is told which one.
        self.assertEqual((command[command.index("-C") + 1], command[command.index("--add-dir") + 1], cwd),
                         (str(work), str(self.directory), str(work)))
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", command)
        for wanted in ('"task": "linuxdo"', "docs/sources/communities/how-to-collect-linuxdo.md",
                       f"--data-dir {self.directory}", "不要操作验证控件", "不登录"):
            self.assertIn(wanted, brief)
        # Without Codex on this machine, or with the setting left empty, the work is only written down.
        for setup, there in ((setup, None), (only("linuxdo"), "/usr/bin/codex")):
            with patch.object(daily_collect.shutil, "which", return_value=there):
                self.assertIsNone(daily_collect.agent(setup))

    def test_the_agent_is_handed_a_task_once_a_slot_and_is_judged_by_the_library(self):
        setup = only("linuxdo")
        helper = self.directory / "agent"
        helper.write_text("#!/bin/sh\ncat > \"$0.task\"\necho done\n")
        helper.chmod(0o700)
        with patch.object(daily, "AGENT", helper):
            code, out = self.run_once(setup)
            task = json.loads((self.directory / "agent.task").read_text(encoding="utf-8"))
            self.assertEqual((task["task"], task["guide"], task["data_dir"]),
                             ("linuxdo", "docs/sources/communities/how-to-collect-linuxdo.md", str(self.directory)))
            # It said it was done, but nothing is in the library.
            self.assertIn("Linux.do：部分完成。浏览器 agent 运行过了，还有没读到的", out)
            (self.directory / "agent.task").unlink()
            self.run_once(setup, at=NOW + timedelta(minutes=30))
            self.assertFalse((self.directory / "agent.task").exists())
            self.run_once(setup, at=NOW + timedelta(hours=12))
            self.assertTrue((self.directory / "agent.task").exists())
            helper.chmod(0o777)
            with self.assertRaisesRegex(ValueError, "不可由其他用户写入"):
                self.run_once(setup, at=NOW + timedelta(hours=24))

    def test_product_hunt_days_and_news_sections_say_what_is_still_missing(self):
        setup = only("producthunt", "news-chrome")
        at = NOW.replace(hour=14)  # After the Pacific day has ended and both slots have begun.
        self.run_once(setup, at=at)
        todos = {key: json.loads(detail) for key, detail in self.book("SELECT key, detail FROM todos")}
        self.assertEqual(todos["producthunt"]["days"], ["2026-12-21", "2026-12-22"])
        self.assertIn("https://www.producthunt.com/leaderboard/daily/2026/12/22/all", todos["producthunt"]["pages"])
        self.assertIn("reuters/ai", todos["news-chrome"]["sections"])
        self.assertIn("bloomberg/search", todos["news-chrome"]["sections"])
        # One day is read, and one news section is waiting for a person.
        self.commands.clock = at + timedelta(minutes=10)
        with database(self.directory) as db:
            gather.prepare(db)
            _record(db, "producthunt", daily.stamp(self.commands.clock), Batch([Signal(
                "2026-12-22/tool", "Tool", "https://www.producthunt.com/products/tool", "2026-12-22",
                metrics=dict(listed="2026-12-22"))]))
            from my_ai_news import news_chrome
            news_chrome.mark(db, "reuters", "ai", "blocked", "第 2 页等待用户验证", None, self.commands.clock)
        code, out = self.run_once(setup, at=at + timedelta(minutes=30))
        todos = {key: json.loads(detail) for key, detail in self.book("SELECT key, detail FROM todos")}
        self.assertEqual(todos["producthunt"]["days"], ["2026-12-21"])
        # One site is waiting. The other five can go on, so the work as a whole is not held up.
        self.assertEqual(todos["news-chrome"]["blocked"], ["reuters/ai：第 2 页等待用户验证"])
        self.assertEqual(self.book("SELECT key, state FROM todos ORDER BY key"),
                         [("news-chrome", "open"), ("producthunt", "open")])
        listing = daily_report.todo_list(self.directory)
        self.assertIn("其中在等人工验证、先跳过的：reuters/ai：第 2 页等待用户验证", listing)
        self.assertIn("./news daily todo --resume news-chrome", listing)

    def test_news_sections_wait_for_a_person_only_when_no_site_is_left(self):
        from my_ai_news import news_chrome

        setup = only("news-chrome")
        at = NOW.replace(hour=14)
        sites = list(news_chrome.entries())

        def mark(site, state, cursor, when):
            with database(self.directory) as db:
                gather.prepare(db)
                news_text.prepare(db)
                news_chrome.mark(db, site, "search", state, cursor, None, when)

        for site in sites:
            mark(site, "blocked", "等待用户验证", at)
        code, out = self.run_once(setup, at=at + timedelta(minutes=5))
        self.assertIn("六家媒体 Chrome 补采：待人工验证。", out)
        self.assertEqual(self.book("SELECT state, page FROM todos"), [("blocked", "")])
        # A site that is read on from where it stopped lifts the block by itself.
        mark(sites[0], "partial", "读到第 3 页", at + timedelta(minutes=20))
        self.run_once(setup, at=at + timedelta(minutes=30))
        self.assertEqual(self.book("SELECT state FROM todos"), [("open",)])
        detail = json.loads(self.book("SELECT detail FROM todos")[0][0])
        self.assertEqual(len(detail["blocked"]), len(sites) - 1)
        # A person who has passed the checks says so once. What was met before that no longer counts.
        later = at + timedelta(minutes=40)
        self.assertIn("已恢复 news-chrome", daily.note_todo(self.directory, "news-chrome", now=later))
        self.run_once(setup, at=at + timedelta(minutes=60))
        self.assertEqual(json.loads(self.book("SELECT detail FROM todos")[0][0])["blocked"], [])
        # A check met after that stops its site again.
        mark(sites[1], "blocked", "又遇到验证", at + timedelta(minutes=70))
        self.run_once(setup, at=at + timedelta(minutes=90))
        self.assertEqual(len(json.loads(self.book("SELECT detail FROM todos")[0][0])["blocked"]), 1)
        self.assertEqual(self.book("SELECT state FROM todos"), [("open",)])

    def test_a_helper_that_cannot_be_started_fails_that_todo_and_nothing_else(self):
        setup = only("linuxdo", "v2ex")
        helper = self.directory / "agent"
        helper.write_text("echo no first line says what runs this\n")
        helper.chmod(0o700)
        self.commands.on("--channel", "v2ex")(lambda argv, env: self.commands.read("v2ex", 1))
        with patch.object(daily, "AGENT", helper):
            code, out = self.run_once(setup)
        self.assertIn("V2EX：有新增", out)
        self.assertIn("Linux.do：失败。浏览器 agent 以状态 126 结束。浏览器 agent 程序启动不了", out)
        self.assertEqual(self.book("SELECT state FROM todos"), [("open",)])

    def test_resuming_counts_checks_the_routine_has_not_seen_yet_and_a_lifted_block_is_said_so(self):
        from my_ai_news import news_chrome

        setup = only("news-chrome")
        at = NOW.replace(hour=14)
        sites = list(news_chrome.entries())

        def mark(site, state, cursor, when):
            with database(self.directory) as db:
                gather.prepare(db)
                news_text.prepare(db)
                news_chrome.mark(db, site, "search", state, cursor, None, when)

        # An agent working by hand meets a check and marks it. The person passes it and says so, all
        # before the routine has come by even once.
        mark(sites[0], "blocked", "等待用户验证", at)
        self.assertIn("已恢复 news-chrome", daily.note_todo(self.directory, "news-chrome", now=at + timedelta(minutes=5)))
        self.run_once(setup, at=at + timedelta(minutes=10))
        self.assertEqual(json.loads(self.book("SELECT detail FROM todos")[0][0])["blocked"], [])
        self.assertIn("现在没有在等人工验证", daily.note_todo(self.directory, "news-chrome", now=at + timedelta(minutes=11)))
        # All six stop, then one moves on. The status follows: it is a plain to-do again.
        for site in sites:
            mark(site, "blocked", "又遇到验证", at + timedelta(minutes=20))
        self.run_once(setup, at=at + timedelta(minutes=30))
        self.assertIn("六家媒体 Chrome 补采 | 24 小时 | 12-23 09:35 | — | 待人工验证", self.status(setup, at + timedelta(minutes=31)))
        mark(sites[0], "partial", "读到第 3 页", at + timedelta(minutes=40))
        code, out = self.run_once(setup, at=at + timedelta(minutes=60))
        self.assertIn("六家媒体 Chrome 补采：待人工。", out)
        self.assertIn("| 待人工 |", self.status(setup, at + timedelta(minutes=61)))

    def test_blocking_and_resuming_from_the_command_line(self):
        def call(*args):
            out = StringIO()
            with patch("sys.argv", ["news", "daily", *args, "--data-dir", str(self.directory)]), \
                    redirect_stdout(out), redirect_stderr(out):
                code = main()
            return code, out.getvalue()

        self.assertEqual(call("todo", "--block", "linuxdo", "--note", "验证")[0], 1)
        self.assertEqual(call("todo", "--block", "nothing", "--page", "https://a.example/", "--note", "x")[0], 1)
        code, out = call("todo", "--block", "producthunt", "--page", "https://www.producthunt.com/", "--note", "人机验证")
        self.assertEqual(code, 0)
        self.assertIn("在等人工验证", out)
        self.assertIn("producthunt", json.loads(call("todo", "--json")[1])[0]["key"])
        self.assertIn("已恢复 producthunt", call("todo", "--resume", "producthunt")[1])
        self.assertIn("现在没有在等人工验证", call("todo", "--resume", "producthunt")[1])


class Incremental(RoutineCase):
    part = None

    def setUp(self):
        super().setUp()
        with database(self.directory) as db:
            gather.prepare(db)
        # Start between two scheduled sweeps. No safety pass may hide a missing collection signal.
        with daily.book(self.directory) as db, db:
            db.execute("INSERT INTO meta VALUES ('sweep', ?)", (daily.stamp(NOW),))
            db.execute("INSERT INTO meta VALUES ('events', ?)", (daily.stamp(NOW),))

    def test_a_committed_account_batch_can_start_before_the_list_finishes_and_shares_its_limit(self):
        early = Event()
        setup = only("x", limits={"general": 45})

        @self.commands.on("gather", "--channel", "x")
        def capture(argv, env):
            self.commands.read("x/openai", *range(23))
            self.assertTrue(early.wait(4))
            self.commands.read("x/claudeai", *range(23, 27))

        @self.commands.on("judge", "run", "--channel", "x")
        def screen(argv, env):
            if env.get("MY_AI_NEWS_FULL_BATCHES"):
                Path(env["MY_AI_NEWS_USAGE"]).write_text('{"calls":1,"streamed":20}\n')
                early.set()

        self.assertEqual(self.run_once(setup, scheduled=True)[0], 0)
        passes = self.commands.started("judge")
        self.assertEqual([int(a[a.index("--limit") + 1]) for a in passes], [25, 25])
        self.assertEqual(self.book("SELECT json_extract(detail, '$.streamed') FROM attempts "
                                   "WHERE task='ai:x' ORDER BY id"), [(20,), (None,)])
        self.assertFalse(self.book("SELECT * FROM inbox"))

    def test_automatic_news_includes_listings_while_the_other_channels_use_their_own_materials(self):
        ctx = daily.Context(self.directory, only("techmeme", "models"), NOW)
        self.assertIn("--include-listings", daily_queue.command(ctx, "news", daily.stamp(NOW))[2])
        self.assertNotIn("--include-listings", daily_queue.command(ctx, "models", daily.stamp(NOW))[2])

    def test_scheduled_official_checks_distinguish_first_review_from_revision_and_release(self):
        modes = []

        @self.commands.on("--channel", "official")
        def official(argv, env):
            modes.append(env.get("MY_AI_NEWS_OFFICIAL_PARALLEL"))
            with database(self.directory) as db, db:
                run = db.execute("INSERT INTO runs (source, observed, status) VALUES ('a', ?, 'ok')",
                                 (daily.stamp(NOW),)).lastrowid
                db.execute("INSERT INTO changes VALUES (?, 'a', 'k', 'review', 'l', '{}', NULL)", (run,))
                db.execute("INSERT INTO changes VALUES (?, 'a', 'j', 'review', 'm', '{}', '{}')", (run,))

        setup = only("official")
        self.assertEqual(self.run_once(setup, scheduled=True)[0], 0)
        self.assertEqual(self.book("SELECT new, json_extract(detail, '$.discovered') FROM attempts "
                                   "WHERE task='official'"), [(0, 1)])
        self.assertIn("1 条首次发现、待核对", self.state("official")["note"])
        self.assertIn("官网：有首次发现的待核对条目", daily_report.last(self.directory, 1))
        self.assertIn("有首次发现的待核对条目", daily_report.status(self.directory, setup, NOW))
        self.assertTrue(self.commands.started("official-review", "screen"))
        self.run_once(setup, at=NOW + timedelta(days=1), only="collect")
        self.assertEqual(modes, ["1", None])

    def test_read_ahead_ignores_old_slots_short_tails_outside_search_and_insufficient_allowances(self):
        flow = daily_queue._Accounts()
        self.commands.read("x/openai", *range(30))
        self.commands.read("x/claudeai", *range(19))
        self.commands.read("x/outside-list", *range(40))
        ctx = daily.Context(self.directory, only("x"), NOW)
        with daily.book(self.directory) as db, patch.object(daily_queue, "monotonic", side_effect=range(0, 60, 4)):
            flow.observe(["x-discover"], 0)
            flow.offer(ctx, db, [])
            flow.observe(["x"], 1)
            flow.offer(ctx, db, [])
            self.commands.read("x/claudeai", *range(20))
            flow.offer(replace(ctx, config=only("x", limits={"general": 39})), db, [])
            self.assertFalse(self.book("SELECT * FROM inbox"))
            flow.offer(ctx, db, [])
            self.assertEqual(self.book("SELECT key,generation FROM inbox"), [("x", 1)])
            flow.observe([], 0)  # Finished before a free reader could start. Do the ordinary pass.
            work, early = flow.allocate(ctx, "x")
            self.assertFalse(early)
            self.assertEqual(work.config, ctx.config)

    def test_returned_browser_bodies_arrive_between_sweeps_without_reopening_a_site(self):
        ctx = daily.Context(self.directory, only("producthunt", "reddit", "hn"), NOW)
        with daily.book(self.directory) as db:
            daily_queue.periodic(ctx, db)
            with database(self.directory) as raw, raw:
                raw.execute("CREATE TABLE community_body_attempts (id INTEGER PRIMARY KEY, feed, method, outcome)")
                raw.executemany("INSERT INTO community_body_attempts(feed,method,outcome) VALUES (?,?,?)", [
                    ("producthunt", "浏览器", "成功"), ("producthunt", "浏览器", "成功"),
                    ("reddit/ClaudeAI", "浏览器", "成功"), ("hn", "自动", "成功"),
                    ("hn", "浏览器", "访问受限"), ("v2ex", "浏览器", "成功")])
            daily_queue.periodic(ctx, db)
            daily_queue.periodic(ctx, db)
        self.assertEqual(self.book("SELECT key, generation FROM inbox ORDER BY key"),
                         [("producthunt-review", 1), ("reddit-review", 1)])

    def test_each_collector_has_a_reader_and_the_newest_data_does_not_wait_for_the_slowest(self):
        self.assertEqual(daily_queue.CHANNEL.keys(), daily.KINDS.keys())
        started, other = Event(), Event()
        self.commands.on("gather", "--channel", "models")(lambda a, e: self.commands.read("models", 1))

        @self.commands.on("gather", "--channel", "hf-blog")
        def slow(argv, env):
            self.assertTrue(started.wait(3))
            self.commands.read("hf-blog", 2)

        @self.commands.on("judge", "run", "--channel", "models")
        def first(argv, env):
            started.set()
            self.assertTrue(other.wait(3))
            self.assertEqual(env["MY_AI_NEWS_BATCH_WORKERS"], "2")
            Path(env["MY_AI_NEWS_USAGE"]).write_text('{"calls": 1, "input_tokens": 10, "cached_input_tokens": 8}\n')

        self.commands.on("judge", "run", "--channel", "hf-blog")(lambda a, e: other.set())
        self.assertEqual(self.run_once(only("models", "hf-blog"))[0], 0)
        self.assertEqual(len(self.commands.started("judge")), 2)
        self.assertFalse(self.commands.started("events"))
        self.assertEqual(self.book("SELECT * FROM inbox"), [])
        detail = json.loads(self.book("SELECT detail FROM attempts WHERE task='ai:models'")[0][0])
        self.assertEqual((detail["calls"], detail["input_tokens"], detail["cached_input_tokens"]), (1, 10, 8))

    def test_an_arrival_mid_batch_survives_and_a_restart_finishes_an_abandoned_claim(self):
        with daily.book(self.directory) as db, db:
            daily_queue.enqueue(db, "github", daily.stamp(NOW))
            db.execute("UPDATE inbox SET started=queued")

        @self.commands.on("github-review")
        def arrived(argv, env):
            if len(self.commands.started("github-review")) == 1:
                with daily.book(self.directory) as db, db:
                    for _ in range(3):
                        daily_queue.enqueue(db, "github", daily.stamp(NOW))
        self.run_once(only())
        self.assertEqual(["--readme" in call for call in self.commands.calls], [False, False, True])
        self.assertFalse(self.book("SELECT * FROM inbox"))

    def test_new_collection_timing_uses_the_first_written_batch_and_excludes_catch_up(self):
        with daily.book(self.directory) as db, db:
            daily_queue.enqueue(db, "models", daily.stamp(NOW - timedelta(seconds=9)), priority=0)
            daily_queue.enqueue(db, "hf-blog", daily.stamp(NOW - timedelta(hours=2)), priority=2)

        @self.commands.on("judge")
        def judged(argv, env):
            Path(env["MY_AI_NEWS_USAGE"]).write_text("".join(
                json.dumps(dict(calls=1, applied=1, written_at=int(NOW.timestamp()) + seconds)) + "\n"
                for seconds in (19, 48)))

        self.run_once(only())
        data = daily_report.report(self.directory, only(), NOW)
        self.assertIn("热门模型初筛 | 1 | 9 秒 | 9 秒 | 1 | 28 秒", data)
        self.assertNotIn("7200 秒", data)

    def test_overlap_counts_first_writes_before_the_matching_collection_ends_only_once(self):
        def attempt(seconds, tick=2, **detail):
            return dict(began=daily.stamp(NOW + timedelta(seconds=seconds)), tick=tick, detail=json.dumps(detail))

        combined = attempt(0, finished=daily.stamp(NOW + timedelta(seconds=120)))
        attempts = [attempt(10, trigger="early", streamed=8, first_batch_seconds=35),
                    attempt(70, trigger="early", streamed=7, first_batch_seconds=10),
                    attempt(90, trigger="early", streamed=8, first_batch_seconds=45),
                    attempt(25, trigger="sweep", first_batch_seconds=5),
                    attempt(20, tick=3, trigger="early", streamed=8, first_batch_seconds=5)]
        rows = daily_report._overlap({"wechat": [combined], "wechat-frequent": [combined], "ai:wechat": attempts})
        self.assertIn("公众号 | 3 | 23 | 2 | 75 秒", rows)
        self.assertEqual(daily_report._overlap({"wechat": [combined]}), [])

    def test_entry_latency_only_counts_the_first_judgment_even_after_reviews_and_rereads(self):
        self.commands.clock = NOW - timedelta(seconds=120)
        self.commands.read("github-search", 1, 2, 3, 4, 5)
        self.commands.clock = NOW
        self.commands.read("github-search", 1)
        since = daily.stamp(NOW - timedelta(minutes=10))
        self.assertIn("github-search | 5 | 0 | 0 | — | —", "\n".join(daily_report._selection(self.directory, since)))
        with closing(sqlite3.connect(self.directory / "screened.sqlite3")) as db, db:
            db.execute("CREATE TABLE judgments (id INTEGER PRIMARY KEY, feed, uid, judged_at, label)")
            for uid, label, waited in [(1, "V", 2), (2, "O", 5), (3, "V", 20), (4, "?", 8),
                                        (1, "O", 90), (4, "V", 95), (7, "V", 100)]:
                db.execute("INSERT INTO judgments(feed,uid,judged_at,label) VALUES ('github-search',?,?,?)",
                           (str(uid), daily.stamp(NOW - timedelta(seconds=120 - waited)), label))
        rows = daily_report._selection(self.directory, since)
        self.assertIn("github-search | 5 | 4 | 2 | 11 秒 | 20 秒", rows)
        self.assertFalse(daily_report._selection(self.directory, daily.stamp(NOW - timedelta(seconds=10))))

    def test_selection_joins_each_library_by_its_own_key_and_counts_a_company_link_once(self):
        self.commands.clock = NOW
        self.commands.read("papers", 1)
        at = daily.stamp(NOW)
        later = daily.stamp(NOW + timedelta(seconds=30))
        with database(self.directory) as raw, raw:
            raw.executemany("INSERT INTO entries VALUES (?,1,'https://example.org/a','','{}',?,?)",
                            [(site, at, at) for site in ("one", "two")])
            raw.executescript(news_text.SCHEMA)
            raw.execute("""INSERT INTO news_articles(key,site,url,first_seen,read_at,via,level,title,body)
                           VALUES ('a','bbc','https://example.org/b',?,?,'feed','标题','新闻','')""", (at, at))
        with closing(sqlite3.connect(self.directory / "screened.sqlite3")) as db:
            db.executescript(f"""
                CREATE TABLE judgments AS SELECT 1 id, 'news/bbc' feed, 'a' uid, '{later}' judged_at, 'V' label;
                CREATE TABLE official_screenings AS SELECT 1 id, 'https://example.org/a' link,
                    '{later}' created_at, '普通收录' decision;
                CREATE TABLE paper_screenings AS SELECT 1 id, '1' paper_id, '{later}' created_at, '重点关注' decision;
            """)
        rows = daily_report._selection(self.directory, at)
        for key in ("official", "papers", "news"):
            self.assertIn(key + " | 1 | 1 | 1 | 30 秒 | 30 秒", rows)

    def test_processing_never_runs_during_explicit_collect_and_restarts_in_the_right_lane(self):
        setup = only("trending")
        self.commands.on("gather")(lambda a, e: self.commands.read("trending", 3))
        self.run_once(setup, only="collect")
        self.assertEqual(self.book("SELECT key FROM inbox"), [("github",)])
        self.assertFalse(self.commands.started("github-review"))
        self.run_once(setup)
        self.assertEqual(len(self.commands.started("github-review")), 2)
        self.assertEqual(len(self.commands.started("--readme")), 1)
        self.run_once(setup)
        self.assertEqual(len(self.commands.calls), 3)

    def test_waking_before_the_daily_search_does_not_send_two_rolling_searches(self):
        before = NOW.replace(hour=8)
        setup = only("x-discover")
        self.run_once(setup, at=before, only="collect")
        self.assertEqual(self.commands.calls, [])
        self.assertIn("等今天的搜索时段", self.status(setup, at=before))
        root = self.directory / "x-discover"
        root.mkdir()
        (root / "daily-20261222.job").touch()
        self.run_once(setup, at=before, only="collect")
        self.assertTrue(self.commands.started("--verify", "daily-20261222"))
        self.assertFalse(self.commands.started("--once"))
        self.run_once(setup, at=NOW, only="collect")
        self.assertEqual(self.commands.started("--once"), [["x-discover", "--once", "daily-20261223"]])

    def test_six_hour_slots_are_independent_of_collections_retries_and_sweeps(self):
        with daily.book(self.directory) as db, db:
            db.execute("DELETE FROM meta")
        for minutes in (0, 25, 340, 355, 360, 715, 720, 760):
            self.run_once(only(), at=NOW + timedelta(minutes=minutes))
        self.assertEqual(len(self.commands.started("events", "run")), 3)
        self.assertTrue(all("--late-since" in call and "--offline" not in call
                            for call in self.commands.started("events")))
        info = json.loads(daily_report.status(self.directory, only(), NOW + timedelta(minutes=760), as_json=True))
        self.assertEqual(info["incremental"]["next_event"], "2026-12-24T06:00:00+00:00")

    def test_short_commands_first_in_the_same_frequency_without_splitting_shared_reads(self):
        setup = only("models", "official", "wechat", "wechat-frequent", "trending", "forum-grok", "hf-blog")
        seconds = {"models": 90, "official": 150, "wechat": 220, "github": 4, "forum": 9, "hf-blog": 2}
        order = []

        @self.commands.on("gather")
        def gather_once(argv, env):
            channel = argv[argv.index("--channel") + 1]
            order.append(channel)
            return Ran(0, seconds=seconds[channel])

        self.run_once(setup, only="collect")
        self.assertEqual(order, ["models", "official", "wechat", "github", "forum", "hf-blog"])
        order.clear()
        tomorrow = NOW + timedelta(days=1)
        _, plan = self.run_once(setup, at=tomorrow, scheduled=True, dry_run=True)
        self.assertFalse(order)
        names = ["models", "trending", "forum-grok", "official", "wechat", "hf-blog"]
        places = [plan.index("- " + setup.tasks[name].title + "（") for name in names]
        self.assertEqual(places, sorted(places))
        self.run_once(setup, at=tomorrow, scheduled=True)
        self.assertEqual(order, ["models", "github", "forum", "official", "wechat", "hf-blog"])

    def test_a_slow_collection_returns_to_the_frequent_listing_at_the_next_boundary(self):
        @self.commands.on("gather")
        def gather_once(argv, env):
            name = argv[argv.index("--channel") + 1]
            self.commands.read(name, 3)
            return Ran(0, seconds=1800 if name == "models" else 1)
        self.run_once(only("v2ex", "models", "hf-blog"), scheduled=True)
        self.assertEqual([a[a.index("--channel")+1] for a in self.commands.started("gather")],
                         ["v2ex", "models", "v2ex", "hf-blog"])

    def test_while_reviewing_long_jobs_launchd_can_still_collect_on_time(self):
        self.commands.on("gather")(lambda a, e: self.commands.read("v2ex", 3))

        @self.commands.on("community-review", "--stage", "review")
        def delayed(argv, env):
            return Ran(0, seconds=1800 if len(self.commands.started("--stage", "review")) == 1 else 1)
        self.run_once(only("v2ex"), scheduled=True)
        self.assertEqual(len(self.commands.started("gather")), 2)
        self.assertEqual(len(self.commands.started("community-review", "--stage", "screen")), 2)
        self.assertEqual(len(self.commands.started("community-review", "--stage", "review")), 2)

    def test_client_backoff_and_recovery_do_not_repeat_successful_channels(self):
        with daily.book(self.directory) as db, db:
            for key in ("news", "papers"):
                daily_queue.enqueue(db, key, daily.stamp(NOW))
        self.commands.on("judge")(lambda a, e: Ran(1, err="Claude Code 未完成"))
        self.run_once(only())
        self.run_once(only(), at=NOW + timedelta(minutes=59))
        self.assertEqual(len(self.commands.started("judge")), 1)
        self.assertEqual(self.book("SELECT key, attempts FROM inbox"), [("news", 1)])
        self.commands.on("judge")(lambda a, e: Ran(0))
        self.run_once(only(), at=NOW + timedelta(hours=1))
        self.assertEqual(len(self.commands.started("judge")), 2)
        self.assertEqual(len(self.commands.started("paper-review")), 2)
        self.assertFalse(self.book("SELECT * FROM inbox"))

    def test_new_collections_outrank_the_safety_sweep_without_multiplying_concurrency(self):
        ctx = daily.Context(self.directory, only(), NOW)
        with daily.book(self.directory) as db, db:
            for key in ("x", "hn", "github", "official", "models"):
                daily_queue.enqueue(db, key, daily.stamp(NOW - timedelta(minutes=2)), priority=2)
            for key in ("models", "jike"):
                daily_queue.enqueue(db, key, daily.stamp(NOW), priority=0)
            claimed = [(row["key"], cap) for row, late, cap in daily_queue._ready(ctx, db, [])]
        self.assertEqual(claimed, [("models", 2), ("jike", 1), ("x", 1)])

    def test_an_idle_queue_can_lend_a_third_call_but_keeps_room_for_a_new_channel(self):
        ctx = daily.Context(self.directory, only(), NOW)
        with daily.book(self.directory) as db, db:
            daily_queue.enqueue(db, "x", daily.stamp(NOW), priority=0)
            first, = daily_queue._ready(ctx, db, [])
            self.assertEqual(first[2], 3)
            for key in ("news", "models"):
                daily_queue.enqueue(db, key, daily.stamp(NOW), priority=0)
            daily_queue.enqueue(db, "events", daily.stamp(NOW))
            running = [(r["key"], n) for r, _, n in daily_queue._ready(ctx, db, ["x"], assigned=3)]
            self.assertEqual(running, [("news", 1), ("events", 1)])
            self.assertEqual(list(daily_queue._ready(ctx, db, ["x", "news", "events"], assigned=4)), [])
            next_job, = daily_queue._ready(ctx, db, ["x", "events"], assigned=3)
            self.assertEqual((next_job[0]["key"], next_job[2]), ("models", 1))

    def test_an_active_collector_can_hand_off_its_first_batch_during_a_sweep(self):
        ctx = daily.Context(self.directory, only(), NOW)
        with daily.book(self.directory) as db, db:
            for key in ("news", "wechat", "github"):
                daily_queue.enqueue(db, key, daily.stamp(NOW), priority=2)
            running = [r["key"] for r, _, _ in daily_queue._ready(ctx, db, ["collect"])]
            self.assertEqual(running, ["news", "wechat"])
            daily_queue.enqueue(db, "jike", daily.stamp(NOW), priority=0)
            self.assertEqual([r["key"] for r, _, _ in daily_queue._ready(ctx, db, ["collect", *running])], ["jike"])

    def test_a_local_programs_pause_does_not_hold_the_other_local_programs(self):
        config = only()
        config = replace(config, ai={**config.ai, "community": "local", "news": "local"})
        ctx = daily.Context(self.directory, config, NOW)
        with daily.book(self.directory) as db, db:
            for key in ("news", "jike", "hn"):
                daily_queue.enqueue(db, key, daily.stamp(NOW))
            db.execute("INSERT INTO meta VALUES ('pause:local:community', ?)", (daily.stamp(NOW + timedelta(hours=1)),))
            self.assertEqual([r["key"] for r, _, _ in daily_queue._ready(ctx, db, [])], ["news"])

    def test_when_two_model_calls_overlap_the_fast_batch_is_visible_first(self):
        delivered = Event()
        order = []

        def read(task):
            if task["items"][0]["id"] == "a":
                self.assertTrue(delivered.wait(2))
            return task, "reader", {}

        def save(task, *_):
            order.append(task["items"][0]["id"])
            delivered.set()
            return 1

        with patch.dict(os.environ, MY_AI_NEWS_BATCH_WORKERS="2"):
            tasks = (dict(items=[dict(id=key)]) for key in "ab")
            brief_clients.run_batches(tasks, read, 6, save, lambda *args: None, "试跑")
        self.assertEqual(order, ["b", "a"])

    def test_the_limit_is_not_repeated_until_the_following_pulse(self):
        with daily.book(self.directory) as db, db:
            daily_queue.enqueue(db, "wechat", daily.stamp(NOW))
        with patch.object(daily_process, "run_stage", return_value=(
                daily.Outcome("ok", 2, extra={"held_by_limit": 3}), Ran(0))) as stage:
            self.run_once(only())
            self.run_once(only(), at=NOW + timedelta(minutes=5))
            self.assertEqual(stage.call_count, 1)
            self.run_once(only(), at=NOW + timedelta(minutes=30))
            self.assertEqual(stage.call_count, 2)

    def test_arrival_during_capped_screen_keeps_its_priority_but_waits_for_next_pulse(self):
        with daily.book(self.directory) as db, db:
            daily_queue.enqueue(db, "wechat", daily.stamp(NOW), priority=2)

        def screen(*args, **kwargs):
            if stage.call_count == 1:
                with daily.book(self.directory) as db, db:
                    daily_queue.enqueue(db, "wechat", daily.stamp(NOW), priority=0)
                return daily.Outcome("ok", 2, extra={"held_by_limit": 3}), Ran(0)
            return daily.Outcome("ok", 1), Ran(0)

        with patch.object(daily_process, "run_stage", side_effect=screen) as stage:
            self.run_once(only())
            self.assertEqual(stage.call_count, 1)
            pulse = daily.slot(NOW, daily_queue.PULSE) + daily_queue.PULSE
            self.assertEqual(self.book("SELECT generation, priority, due FROM inbox WHERE key='wechat'"),
                             [(2, 0, daily.stamp(pulse))])
            self.run_once(only(), at=pulse)
            self.assertEqual(stage.call_count, 2)
            self.assertEqual(self.book("SELECT key FROM inbox WHERE key='wechat'"), [])

    def test_shared_reader_lock_is_per_channel_but_blocks_an_overlapping_manual_pass(self):
        with judge.review_lock(self.directory, "judge", ["x"], "busy"):
            with judge.review_lock(self.directory, "judge", ["news"], "busy"):
                for channels in (["x"], ["news"], ["x", "models"], None):
                    with self.assertRaisesRegex(ValueError, "busy"):
                        with judge.review_lock(self.directory, "judge", channels, "busy"):
                            self.fail("overlapping review")

    def test_codex_usage_only_keeps_integer_counters_and_never_saves_session_text(self):
        path = self.directory / "usage.jsonl"
        with patch.dict(os.environ, MY_AI_NEWS_USAGE=str(path)):
            brief_clients._codex_usage('garbage\n{"type":"item.completed","text":"private"}\n'
                                       '{"type":"turn.completed","usage":{"input_tokens":20,"output_tokens":4,'
                                       '"cached_input_tokens":10,"private":"secret"}}\n'
                                       '{"type":"turn.completed","usage":{"input_tokens":-1,"output_tokens":true}}')
        self.assertEqual(json.loads(path.read_text()), dict(input_tokens=20, output_tokens=4, cached_input_tokens=10))


class Reviewing(RoutineCase):
    part = "process"  # The explicit, backwards-compatible manual pass.

    def setUp(self):
        super().setUp()
        self.setup = only()
        self.written = 0

    def stage(self, *prefix, calls=0, wrote=0, result=None):
        def handler(argv, env):
            if calls:
                with open(env["MY_AI_NEWS_USAGE"], "a", encoding="utf-8") as file:
                    file.write(json.dumps(dict(label="x", calls=calls, seconds=calls * 30.0)) + "\n")
            if wrote:
                with judge.screened(self.directory) as db, db:
                    for n in range(wrote):
                        self.written += 1
                        judge._store(db, dict(feed="f", uid=str(self.written), material="m",
                                              level="全文", channel="c", origin="o", title="t", url="u", day="d"),
                                     "3", "model", "m", "t", None,
                                     dict(label="V", role="一手", subjects=[], what="w", facts=[], points_to=[],
                                          need_more=False, reason="r"))
            return result or Ran(0, argv=tuple(argv))
        self.commands.on(*prefix)(handler)

    def test_a_pass_runs_every_stage_in_order_with_its_client_range_and_limit(self):
        self.stage("wechat-review", calls=3, wrote=20)
        self.stage("judge", "run", calls=2, wrote=5)
        code, out = self.run_once(self.setup)
        late = daily.stamp(NOW)  # Enabled just now, so nothing older than this call is owed.
        self.assertEqual(self.commands.calls, [
            ["official-review", "--client", "claude"],
            ["github-review", "--since", "2026-12-17", "--client", "codex"],
            ["github-review", "--readme", "--since", "2026-12-17", "--client", "codex"],
            ["paper-review", "--since", "2026-12-17", "--client", "codex"],
            ["wechat-review", "--client", "claude", "--late-since", late, "--limit", "160"],
            ["community-review", "--client", "claude", "--late-since", late, "--limit", "300"],
            ["judge", "run", "--client", "claude", "--late-since", late, "--limit", "300"],
            ["community-review", "--collect-only", "--offline", "--tasks",
             str(self.directory / ".daily-community-bodies.new.json"), "--late-since", late],
            # No limit on the merge: it starts from the oldest day, so a limit would keep today waiting.
            ["events", "run", "--client", "codex", "--late-since", late]])
        self.assertIn("公众号全文处理：有新增。写入 20 条，调用模型 3 次，等了 90 秒", out)
        self.assertIn("官网初筛：确认无新增。没有要处理的新内容，未调用模型", out)
        self.assertIn("集中处理：有新增。写入 25 条，调用模型 5 次", out)
        self.assertEqual(code, 0)
        state = self.state("process")
        self.assertEqual((state["outcome"], state["done"]), ("ok", daily.stamp(NOW)))
        text = self.status(self.setup, NOW + timedelta(hours=1))
        self.assertIn("12-23 07:00 这一轮：这一轮已做完", text)
        self.assertIn("- 公众号全文处理：有新增。写入 20 条", text)
        # Done for this hour. The next pass belongs to the evening.
        self.commands.calls.clear()
        self.run_once(self.setup, at=NOW + timedelta(hours=3))
        self.assertEqual(self.commands.calls, [])
        self.run_once(self.setup, at=NOW + timedelta(hours=12))
        self.assertEqual(len(self.commands.calls), 9)
        # Weeks on, what is owed reaches back two weeks and no further, and never before the first call.
        self.commands.calls.clear()
        self.run_once(self.setup, at=NOW + timedelta(days=20))
        self.assertIn(daily.stamp(NOW + timedelta(days=6)), self.commands.started("wechat-review")[0])

    def test_event_usage_includes_failed_attempts_without_also_charging_successful_tasks(self):
        self.stage("events", "run", calls=3)
        with patch.object(daily_process, "_event_calls", side_effect=[(7, 7, 80.0), (8, 1, 10.0)]):
            code, out = self.run_once(self.setup)
        self.assertEqual(code, 0)
        self.assertIn("事件合并：有新增。调用模型 3 次，等了 90 秒", out)
        self.assertIn("写入 0 条，调用模型 3 次", out)

    def test_before_the_hour_nothing_is_reviewed_unless_asked(self):
        early = NOW.replace(hour=11, minute=40)  # 06:40 on the wall: the morning hour has not come.
        self.run_once(self.setup, at=early)
        first = len(self.commands.calls)  # The evening pass of the day before was never done, so it is due.
        self.assertEqual(first, 9)
        self.run_once(self.setup, at=early + timedelta(minutes=5))
        self.assertEqual(len(self.commands.calls), first)
        self.run_once(self.setup, at=early + timedelta(minutes=6), only="process", force=True)
        self.assertEqual(len(self.commands.calls), first * 2)
        self.run_once(self.setup, at=early + timedelta(minutes=7), only="collect")
        self.assertEqual(len(self.commands.calls), first * 2)

    def test_a_client_that_gives_out_stops_its_own_stages_and_no_other_stands_in(self):
        self.stage("official-review", calls=1, result=Ran(1, err="Claude Code 未完成，未更新缓存。已写入 0 条，未完成条目下次继续\n"))
        self.stage("paper-review", calls=2, wrote=0)
        self.stage("events", "run", result=Ran(1, err="2026-12-22 有 3 张卡片没有归入：补问一次后仍不符合约定\n"
                                                     "没有归入的条目下次运行会再处理。\n"))
        code, out = self.run_once(self.setup)
        self.assertEqual(code, 1)
        ran = [call[0] for call in self.commands.calls]
        # Everything that is Claude's waits. Codex goes on, and nothing is handed from one to the other.
        self.assertEqual(ran, ["official-review", "github-review", "github-review", "paper-review",
                               "community-review", "events"])
        self.assertTrue(all("claude" not in call for call in self.commands.calls[1:]))
        self.assertIn("公众号全文处理：没有运行。claude 这一轮不可用", out)
        self.assertIn("事件合并：部分完成", out)
        self.assertIn("集中处理：没有做完", out)
        state = self.state("process")
        self.assertEqual((state["outcome"], state["done"]), ("down", ""))
        self.assertEqual(daily.moment(state["wait_until"]) - NOW, timedelta(hours=1))
        # Waiting, then one more try. What was settled is skipped by the commands themselves.
        self.commands.calls.clear()
        self.run_once(self.setup, at=NOW + timedelta(minutes=30))
        self.assertEqual(self.commands.calls, [])
        self.assertIn("没做完，08:05 后再试", self.status(self.setup, NOW + timedelta(minutes=30)))
        self.stage("official-review")
        self.stage("events", "run")
        self.run_once(self.setup, at=NOW + timedelta(minutes=61))
        self.assertEqual(len(self.commands.calls), 9)
        self.assertEqual(self.state("process")["outcome"], "empty")

    def test_a_client_that_is_not_signed_in_is_found_out_before_anything_is_spent(self):
        with patch.object(daily_process, "client_problem",
                          side_effect=lambda client, stage: "未确认 Codex 使用 ChatGPT 订阅" if client == "codex" else ""):
            code, out = self.run_once(self.setup)
        self.assertEqual([call[0] for call in self.commands.calls],
                         ["official-review", "wechat-review", "community-review", "judge", "community-review"])
        self.assertIn("GitHub 初筛和 README 复核：客户端不可用。未确认 Codex 使用 ChatGPT 订阅", out)
        self.assertIn("事件合并：没有运行", out)

    def test_stages_without_a_client_do_not_run_and_one_named_for_the_call_replaces_the_rest(self):
        setup = replace(self.setup, ai={**self.setup.ai, "wechat": "", "events": "", "news": "local"}, limits={})
        code, out = self.run_once(setup, client="codex")
        self.assertIn("公众号全文处理：未启用。配置里没有给这一步指定客户端", out)
        calls = self.commands.calls
        self.assertEqual([call[0] for call in calls], ["official-review", "github-review", "github-review",
                                                       "paper-review", "community-review", "judge", "community-review"])
        self.assertTrue(all(call[call.index("--client") + 1] == "codex" for call in calls[:-1]))
        # News keeps a client of its own only while it differs from the general one.
        self.commands.calls.clear()
        self.run_once(setup, at=NOW + timedelta(hours=12))
        judged = self.commands.started("judge")
        self.assertEqual([call[2:6] for call in judged], [["--channel", "news", "--client", "local"],
                                                          ["--channel", "x", "--channel", "hf-blog"]])
        self.assertEqual(code, 0)

    def test_news_limit_survives_sharing_a_client_without_growing_the_general_budget(self):
        setup = replace(self.setup, limits={"news": 3, "general": 20},
                        ai={**self.setup.ai, "news": "local", "general": "codex"})
        self.run_once(setup, client="codex")
        self.assertEqual(len(self.commands.started("judge")), 1)
        self.assertEqual(self.commands.started("judge")[0][-4:], ["--limit", "20", "--news-limit", "3"])
        self.assertIn("最多 20 条，其中新闻最多 3 条",
                      daily_report.plan(self.directory, setup, NOW + timedelta(hours=12), client="codex"))
        self.commands.calls.clear()
        self.run_once(setup, at=NOW + timedelta(hours=12))
        self.assertEqual([c[-2:] for c in self.commands.started("judge")], [["--limit", "3"], ["--limit", "20"]])

    def test_looking_first_names_each_step_of_a_pass_with_the_client_it_would_use(self):
        setup = replace(self.setup, limits=dict(wechat=160, papers=5),
                        ai=dict(official="claude", github="codex", papers="codex", wechat="claude", community="claude",
                                general="claude", news="", events="codex"))

        def steps(text):
            return [line[4:] for line in text.splitlines() if line.startswith("  - ")]

        text = daily_report.plan(self.directory, setup, NOW, only="process")
        self.assertIn("- 集中处理：12-23 07:00 这一轮到期。依次做这几步", text)
        self.assertEqual(steps(text), [
            "官网初筛：claude", "GitHub 初筛和 README 复核：codex", "GitHub README 复核：codex",
            "论文初筛和解读：codex，每一期最多 5 条", "公众号全文处理：claude，最多 160 条",
            "社区帖初筛、补正文和读正文：claude", "通用筛选：claude", "事件合并：codex", "阅读页译文：没装翻译模型，跳过"])
        # A step left without a client is said to stay off. A client named for the call does not bring it back.
        held = replace(setup, ai={**setup.ai, "events": "", "news": "local"})
        self.assertEqual(steps(daily_report.plan(self.directory, held, NOW, only="process"))[-4:-1],
                         ["新闻初筛：local", "通用筛选：claude", "事件合并：没有指定客户端，不运行"])
        named = steps(daily_report.plan(self.directory, held, NOW, only="process", client="codex"))
        self.assertEqual(named[-3:-1], ["通用筛选：codex", "事件合并：没有指定客户端，不运行"])
        self.assertIn("公众号全文处理：codex，最多 160 条", named)
        # What the options of the call leave out is not listed as if it would run.
        for options in (dict(only="collect"), dict(tasks=("v2ex",))):
            text = daily_report.plan(self.directory, setup, NOW, **options)
            self.assertIn("- 集中处理：这次不做", text)
            self.assertEqual(steps(text), [])
        self.assertIn("- 采集：这次不做，只做集中处理", daily_report.plan(self.directory, setup, NOW, only="process"))
        # The steps listed are the ones a call then starts, in that order.
        self.run_once(held)
        self.assertEqual([call[0] for call in self.commands.calls if "--collect-only" not in call],
                         ["official-review", "github-review", "github-review", "paper-review", "wechat-review",
                          "community-review", "judge", "judge"])
        # A pass that is done is not listed again, unless one is asked for outright.
        later = NOW + timedelta(minutes=5)
        text = daily_report.plan(self.directory, held, later, only="process")
        self.assertIn("- 集中处理：12-23 07:00 这一轮已经做完", text)
        self.assertEqual(steps(text), [])
        text = daily_report.plan(self.directory, held, later, only="process", force=True)
        self.assertIn("- 集中处理：12-23 07:00 这一轮不管到没到期都做。依次做这几步", text)
        self.assertEqual(steps(text)[-2], "事件合并：没有指定客户端，不运行")

    def test_unreadable_readmes_are_partial_even_when_no_model_was_called(self):
        def report(argv, env):
            Path(env["MY_AI_NEWS_USAGE"]).write_text('{"readme_failures":1}\n{"readme_failures":2}\n')
        self.commands.on("github-review", "--readme")(report)
        code, out = self.run_once(self.setup)
        self.assertEqual(code, 0)
        self.assertIn("GitHub README 复核：部分完成。README 补采报错 3 次，保留初筛判断", out)
        self.assertTrue(self.commands.started("events"))
        self.assertEqual(self.state("process")["done"], daily.stamp(NOW))

    def test_held_readmes_are_distinct_from_new_errors(self):
        def report(argv, env):
            Path(env["MY_AI_NEWS_USAGE"]).write_text('{"readme_waiting":4}\n')
        self.commands.on("github-review", "--readme")(report)
        _, out = self.run_once(self.setup)
        self.assertIn("GitHub README 复核：部分完成。4 组暂无可读 README，暂不重复请求", out)
        self.assertNotIn("README 补采报错", out)

    def test_independent_local_programs_do_not_share_a_timeout(self):
        local = {key: "local" for key in ("wechat", "community", "news", "events")}
        setup = replace(self.setup, ai={**self.setup.ai, **local})
        self.stage("wechat-review", result=Ran(1, timed_out=True))
        code, out = self.run_once(setup)
        self.assertEqual(code, 1)
        self.assertIn("没做完的步骤：公众号全文处理。", out)
        self.assertEqual([call[0] for call in self.commands.started("local")],
                         ["wechat-review", "community-review", "judge", "events"])

    def test_malformed_new_list_preserves_old_file_and_does_not_stop_the_merge(self):
        listing = self.directory / "daily-community-bodies.json"
        prior = '[{"id":"previous"}]'
        for day, broken in enumerate(({}, None, [None], [{"id": "a"}], [{"id": 1, "reason": "unknown"}])):
            with self.subTest(broken=broken):
                listing.write_text(prior, encoding="utf-8")
                self.commands.calls.clear()
                self.commands.on("community-review", "--collect-only")(
                    lambda argv, env: Path(argv[argv.index("--tasks") + 1]).write_text(json.dumps(broken)))
                code, out = self.run_once(self.setup, at=NOW + timedelta(days=day))
                self.assertEqual(code, 0)
                self.assertIn("待办 community-bodies：这次没能列出", out)
                self.assertEqual(listing.read_text(encoding="utf-8"), prior)
                self.assertTrue(self.commands.started("events"))

    def test_reading_that_needs_a_browser_is_listed_before_events_are_merged(self):
        def bodies(argv, env):
            # One post only a browser can open, and one the program has simply not read yet.
            Path(argv[argv.index("--tasks") + 1]).write_text(json.dumps([
                dict(id="a", title="Post", url="https://example.org/p", reason="HTTP 403 访问受限，已停止"),
                dict(id="b", title="Other", url="https://example.org/q", reason=daily_process.READABLE)]),
                encoding="utf-8")

        self.commands.on("community-review", "--collect-only")(bodies)
        with patch.object(daily_process, "_news_queue", return_value=(4, dict(count=4, first=[]))):
            code, out = self.run_once(self.setup)
        self.assertIn("待办 news-review：4 条要在浏览器里读", out)
        self.assertIn("待办 community-bodies：1 条要在浏览器里读", out)
        self.assertEqual(self.book("SELECT key, state FROM todos ORDER BY key"),
                         [("community-bodies", "open"), ("news-review", "open")])
        listing = daily_report.todo_list(self.directory)
        self.assertIn("数量：4 条", listing)
        self.assertIn(str(self.directory / "daily-community-bodies.json"), listing)
        # The texts go back in with the same reach as the list was made with, or late posts would be left out.
        self.assertIn(f"读完后导入：./news community-review --bodies 写好的文件 --client claude --late-since {daily.stamp(NOW)}",
                      listing)
        left = json.loads((self.directory / "daily-community-bodies.json").read_text(encoding="utf-8"))
        self.assertEqual([row["id"] for row in left], ["a"])
        from my_ai_news import community_review
        self.assertIn(daily_process.READABLE, Path(community_review.__file__).read_text(encoding="utf-8"))
        with patch.object(daily_process, "_news_queue", return_value=(0, {})):
            self.commands.on("community-review", "--collect-only")(
                lambda argv, env: Path(argv[argv.index("--tasks") + 1]).write_text("[]"))
            self.run_once(self.setup, at=NOW + timedelta(hours=12))
        self.assertEqual(self.book("SELECT count(*) FROM todos WHERE state<>'done'"), [(0,)])
        self.assertFalse((self.directory / "daily-community-bodies.json").exists())

    def test_a_pass_that_runs_late_into_the_next_hour_leaves_that_one_due(self):
        self.stage("wechat-review", result=Ran(0, seconds=12.5 * 3600))
        self.run_once(self.setup)  # Begun at 07:05 on the wall, ended at 19:35.
        self.assertEqual(self.state("process")["done"], daily.stamp(NOW))
        self.commands.calls.clear()
        self.run_once(self.setup, at=NOW + timedelta(hours=12, minutes=40))
        self.assertEqual(len(self.commands.calls), 9)

    def test_the_agent_gets_reading_work_once_for_a_pass_and_an_unknown_list_closes_nothing(self):
        helper = self.directory / "agent"
        helper.write_text("#!/bin/sh\nexit 0\n")
        helper.chmod(0o700)
        handed = []
        self.stage("official-review", result=Ran(1, err="Claude Code 未完成，未更新缓存\n"))
        with patch.object(daily, "AGENT", helper), \
                patch.object(daily_collect, "hand_over",
                             side_effect=lambda ctx, path, key, title, detail: handed.append(key) or Ran(0)), \
                patch.object(daily_process, "_news_queue", return_value=(4, dict(count=4, first=[]))):
            self.run_once(self.setup)
            self.run_once(self.setup, at=NOW + timedelta(minutes=61))  # The same pass, tried again.
            self.assertEqual(len(self.commands.started("official-review")), 2)
            self.assertEqual(handed, ["news-review"])
            self.run_once(self.setup, at=NOW + timedelta(hours=12))  # The evening pass.
            self.assertEqual(handed, ["news-review", "news-review"])
        daily.note_todo(self.directory, "news-review", block=True, page="https://www.wsj.com/articles/x",
                        note="要求手动验证", now=NOW + timedelta(hours=13))
        with patch.object(daily_process, "_news_queue", return_value=(None, {})):
            code, out = self.run_once(self.setup, at=NOW + timedelta(hours=24))
        self.assertIn("待办 news-review：这次没能列出要读的清单，待办保持原样", out)
        self.assertEqual(self.book("SELECT state FROM todos WHERE key='news-review'"), [("blocked",)])

    def test_a_reading_todo_waiting_for_a_person_is_not_closed_by_an_empty_list(self):
        helper = self.directory / "agent"
        helper.write_text("#!/bin/sh\nexit 0\n")
        helper.chmod(0o700)
        handed = []
        with patch.object(daily, "AGENT", helper), \
                patch.object(daily_collect, "hand_over",
                             side_effect=lambda ctx, path, key, title, detail: handed.append(key) or Ran(0)):
            with patch.object(daily_process, "_news_queue", return_value=(3, dict(count=3, first=[]))):
                self.run_once(self.setup)
            daily.note_todo(self.directory, "news-review", block=True, page="https://www.wsj.com/articles/x",
                            note="要求手动验证", now=NOW + timedelta(hours=1))
            with patch.object(daily_process, "_news_queue", return_value=(0, {})):
                self.run_once(self.setup, at=NOW + timedelta(hours=12))
            self.assertEqual(self.book("SELECT state, page FROM todos WHERE key='news-review'"),
                             [("blocked", "https://www.wsj.com/articles/x")])
            with patch.object(daily_process, "_news_queue", return_value=(2, dict(count=2, first=[]))):
                self.run_once(self.setup, at=NOW + timedelta(hours=24))
            # New reports to read, and still nobody has said the check was passed.
            self.assertEqual(handed, ["news-review"])
            self.assertEqual(self.book("SELECT state FROM todos WHERE key='news-review'"), [("blocked",)])
            daily.note_todo(self.directory, "news-review", now=NOW + timedelta(hours=25))
            with patch.object(daily_process, "_news_queue", return_value=(0, {})):
                self.run_once(self.setup, at=NOW + timedelta(hours=36))
            self.assertEqual(self.book("SELECT state FROM todos WHERE key='news-review'"), [("done",)])

    def test_a_stage_already_running_elsewhere_or_broken_leaves_the_pass_undone(self):
        self.stage("community-review", result=Ran(1, err="社区复核正在运行\n"))
        self.stage("judge", "run", result=Ran(1, err="已有通用筛选任务在运行\n"))
        self.stage("github-review", result=Ran(1, err="没有成功的 GitHub 采集记录\n"))
        code, out = self.run_once(self.setup)
        for wanted in ("社区帖初筛、补正文和读正文：库被占用", "通用筛选：库被占用",
                       "GitHub 初筛和 README 复核：失败。命令出错：没有成功的 GitHub 采集记录", "集中处理：没有做完"):
            self.assertIn(wanted, out)
        state = self.state("process")
        self.assertEqual((state["outcome"], state["done"]), ("down", ""))
        # The list a to-do points to is still there when the command that makes it fails.
        listing = self.directory / "daily-community-bodies.json"
        listing.write_text('[{"id": "a"}]', encoding="utf-8")
        self.run_once(self.setup, at=NOW + timedelta(minutes=61))
        self.assertEqual(listing.read_text(encoding="utf-8"), '[{"id": "a"}]')
        self.assertFalse((self.directory / ".daily-community-bodies.new.json").exists())

    def test_work_held_by_limit_is_visible_but_does_not_trigger_retries_or_add_calls(self):
        def limited(argv, env):
            Path(env["MY_AI_NEWS_USAGE"]).write_text(
                '{"held_by_limit":21}\n{"calls":1,"seconds":5}\n{"held_by_limit":4}\n', encoding="utf-8")
            return Ran(0, out="范围外还有 200 条没初筛")

        self.commands.on("community-review", "--client")(limited)
        code, text = self.run_once(self.setup)
        self.assertEqual(code, 0)
        self.assertIn("受条数上限影响，25 项留到下次", text)
        self.assertIn("调用模型 1 次", text)
        self.assertIn("25 项留到下次", daily_report.last(self.directory))
        self.assertIn("有材料因条数上限留到下次的步骤记录：社区帖初筛、补正文和读正文 1 次",
                      daily_report.report(self.directory, self.setup, NOW))
        self.assertEqual(self.state("process")["outcome"], "empty")

    def test_daily_uses_the_review_result_even_if_an_article_title_looks_like_a_client_error(self):
        def result(failure, text):
            def run(argv, env):
                with open(env["MY_AI_NEWS_USAGE"], "a", encoding="utf-8") as file:
                    file.write('{"calls":1}\nnull\n' + json.dumps(dict(review_failure=failure)) + "\n")
                return Ran(1, err=text)
            return run

        self.commands.on("official-review")(result("partial", "一篇文章的标题是 Codex 未完成"))
        self.commands.on("events", "run")(result("error", "无法读取任务。没有归入的条目下次运行会再处理。"))
        code, out = self.run_once(self.setup)
        self.assertEqual(code, 1)
        self.assertIn("官网初筛：部分完成", out)
        self.assertIn("公众号全文处理：确认无新增", out)
        self.assertIn("没做完的步骤：事件合并。", out)

    def test_a_stage_that_stopped_early_is_not_one_that_went_through_with_rows_left(self):
        # One batch came back unusable, and the batches after it were never sent.
        self.stage("judge", "run", calls=1, wrote=4, result=Ran(
            1, err="Claude Code 缺少结构化结果。已写入 4 条，未完成条目下次继续\n"))
        # Every batch was tried. One paper failed its check twice.
        self.stage("paper-review", calls=2, result=Ran(
            1, err="论文解读调用 2 次，用时 70.5 秒。已写入 0 条，补跑后仍有 1 条未通过校验，下次继续处理 2612.25624\n"))
        # A batch was exported by hand and never brought back. The command is polite about it.
        self.stage("wechat-review", result=Ran(0, out="已导出过一批还没导入，这次没有处理。请先用 --import 导入或 --cancel 取消。\n"))
        code, out = self.run_once(self.setup)
        for wanted in ("通用筛选：失败。中途停下，后面的没有处理：Claude Code 缺少结构化结果。已写入 4 条，未完成条目下次继续",
                       "论文初筛和解读：部分完成。有条目没通过校验，下次接着处理",
                       "公众号全文处理：部分完成。有一批手动导出的还没导入，这一步没有处理",
                       "集中处理：没有做完。没做完的步骤：通用筛选"):
            self.assertIn(wanted, out)
        state = self.state("process")
        self.assertEqual((state["outcome"], daily.moment(state["wait_until"]) - NOW), ("down", timedelta(hours=1)))
        self.assertEqual(code, 1)

    def test_only_new_material_wakes_a_scoped_external_reader_twice_in_one_sweep(self):
        config = replace(self.setup, browser_tasks=("community-bodies",))
        ctx = daily.Context(self.directory, config, NOW, run=self.commands)
        detail = {"requests": ["a.real"]}

        def count(_):
            return len(detail["requests"]), detail

        with daily.book(self.directory) as db, patch.object(daily_collect, "hand_over") as hand:
            for requests in (["a.real"], ["a.real"], ["a.real", "b.real"], ["b.real"], ["b.edited"]):
                detail["requests"] = requests
                daily_process._offer(ctx, db, "community-bodies", count, "/private/reader", NOW)
            self.assertEqual(hand.call_count, 3)
            detail["requests"] = ["b.edited", "c.real"]
            daily_process._offer(ctx, db, "community-bodies", count, daily_collect.BUILT_IN, NOW)
            self.assertEqual(hand.call_count, 3)

    def test_a_blocked_list_of_posts_does_not_point_at_a_file_that_is_gone(self):
        def bodies(rows):
            return lambda argv, env: Path(argv[argv.index("--tasks") + 1]).write_text(json.dumps(rows), encoding="utf-8")

        self.commands.on("community-review", "--collect-only")(bodies([dict(id="a", title="Post", url="https://example.org/p",
                                                                         reason="HTTP 403 访问受限，已停止")]))
        with patch.object(daily_process, "_news_queue", return_value=(0, {})):
            self.run_once(self.setup)
            daily.note_todo(self.directory, "community-bodies", block=True, page="https://example.org/p",
                            note="要求手动验证", now=NOW + timedelta(hours=1))
            self.commands.on("community-review", "--collect-only")(bodies([]))
            self.run_once(self.setup, at=NOW + timedelta(hours=12))
        (state, detail), = self.book("SELECT state, detail FROM todos WHERE key='community-bodies'")
        self.assertEqual((state, json.loads(detail)), ("blocked", {"count": 0}))
        self.assertFalse((self.directory / "daily-community-bodies.json").exists())
        self.assertIn("放回处理队列", daily.note_todo(self.directory, "community-bodies", now=NOW + timedelta(hours=13)))
        self.assertEqual(self.book("SELECT key FROM inbox"), [("community-bodies",)])

    def test_the_last_round_tells_a_collecting_task_from_the_stage_of_the_same_name(self):
        setup = only("official", "news")
        self.stage("official-review", calls=1, wrote=1)
        self.run_once(setup, only="collect")
        self.run_once(setup)
        text = daily_report.last(self.directory, 2)
        for wanted in ("- 官网：确认无新增", "- 新闻媒体常规入口：确认无新增", "- 官网初筛：有新增", "- 集中处理：确认无新增"):
            self.assertIn(wanted, text)

    def test_a_week_in_numbers(self):
        setup = only("v2ex", "hn-recheck", "x")
        self.commands.clock = NOW - timedelta(days=3)
        self.commands.read("v2ex", 1, 2, 3, 4)
        self.commands.on("--channel", "v2ex")(lambda argv, env: self.commands.read("v2ex", 3, 4, 5, 6))
        self.commands.on("--channel", "hn")(lambda argv, env: [self.commands.read("hn", n, day=day) for n, day in
                                                              ((1, "2026-12-22"), (2, "2026-12-17"))] and None)
        self.commands.on("--channel", "x")(lambda argv, env: Ran(1, out="请求 150 次，其中重试 3 次\n") if
                                           self.commands.read("x/openai", status="error") is None else None)
        self.stage("wechat-review", calls=4, wrote=30)
        # The day before, one of the two days was read for the first time. Only today's second reading is a recheck.
        self.commands.clock = NOW - timedelta(days=1)
        self.commands.read("hn", 9, day="2026-12-17")
        self.run_once(setup, only="collect")
        self.run_once(setup, only="process")
        text = daily_report.report(self.directory, setup, NOW + timedelta(minutes=1))
        for wanted in ("运行 2 轮", "V2EX | 1 | 1 | 1 | 0 | 0 | 0% | 2 |", "X 固定账号 | 1 | 0 | 0 | 0 | 1 | 100% | 0 |",
                       "X 固定账号共发出 150 次 FxTwitter 请求", "v2ex | 1 | 50% | 50% | 0",
                       "hn | 6 | 1 | 1", "公众号全文处理 | 1 | 1 | 0 | 0 | 30 | 4 次 | 120 秒",
                       "本期没有记录 token 用量"):
            self.assertIn(wanted, text)
        self.assertNotIn("hn | 1 | 1 | 1", text)
        self.assertIn("这段时间没有运行记录", daily_report.report(self.directory, setup, NOW + timedelta(days=30)))


class Usage(TestCase):
    def test_distinguishes_zero_missing_and_invalid_counters(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "usage.jsonl"
            rows = [dict(calls=True, input_tokens=-5, output_tokens=0, seconds=float("nan")),
                    dict(calls=2, input_tokens=0.5, output_tokens=None, seconds=3.5),
                    dict(calls=-1, input_tokens=False, seconds=float("inf"))]
            path.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
            counters, _ = daily_process._used(path)
            self.assertEqual(dict(counters), dict(calls=2, seconds=3.5, output_tokens=0))
            self.assertFalse(path.exists())

    def test_only_reports_the_known_part_of_mixed_usage(self):
        rows = [dict(calls=4), dict(calls=1, input_tokens=1005, output_tokens=0),
                dict(calls=2, input_tokens=6, output_tokens=None), dict(calls=0)]
        text = daily_report._tokens(rows)
        self.assertIn("输入 1,011 token（2/3", text)
        self.assertIn("输出 0 token（1/3", text)
        self.assertIn("没有记录到模型调用", daily_report._tokens([dict(calls=0)]))

    def test_completed_reviews_are_counted_before_a_later_request_can_hang(self):
        from my_ai_news import brief_clients

        with TemporaryDirectory() as folder:
            path = Path(folder) / "usage.jsonl"
            before = []

            def read(task):
                if task["items"][0]["id"] == "b":
                    before.extend(json.loads(line) for line in path.read_text().splitlines() if line)
                return task, "test", dict(input_tokens=3, output_tokens=0)

            tasks = (dict(items=[dict(id=i)]) for i in "abc")
            with patch.dict(os.environ, MY_AI_NEWS_USAGE=str(path)):
                path.touch()
                brief_clients.run_batches(tasks, read, 1, lambda *a: 1, lambda *a: None, "试跑")
            self.assertEqual([(r["calls"], r["applied"], r["input_tokens"]) for r in before], [(1, 1, 3)])
            totals, _ = daily_process._used(path)
            self.assertEqual((totals["calls"], totals["input_tokens"], totals["output_tokens"]), (3, 9, 0))
            self.assertIn("output_tokens", totals)

    def test_reviewers_note_what_they_cost_only_for_whoever_asked(self):
        from my_ai_news import brief_clients

        def read(task):
            return dict(items=[dict(id=item["id"]) for item in task["items"]]), "model", dict(input_tokens=7)

        def go():
            tasks = iter([dict(items=[dict(id="a"), dict(id="b")]), dict(items=[dict(id="c")])])
            return brief_clients.run_batches(tasks, read, 2, lambda task, result, model: len(task["items"]),
                                             lambda task, result: None, "试跑")

        with TemporaryDirectory() as folder:
            path = Path(folder) / "usage.jsonl"
            def down(task):
                raise ValueError("Codex 未完成，退出码 1")

            with patch.dict(os.environ, {"MY_AI_NEWS_USAGE": str(path)}):
                with patch.object(brief_clients, "time") as clock:
                    clock.monotonic.side_effect = [100, 101.04, 101.08, 101.08]
                    summary = go()
                self.assertIn("已报告输入 14 token", summary)
                self.assertNotIn("输出 0", summary)
                with self.assertRaises(ValueError):  # A failed run still says what it spent.
                    brief_clients.run_batches(iter([dict(items=[dict(id="x")])]), down, 1, lambda *a: 0,
                                              lambda *a: None, "失败的")
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([(row["label"], row["calls"], row["applied"]) for row in rows],
                             [("试跑", 1, 2), ("试跑", 1, 1), ("失败的", 1, 0)])
            self.assertEqual([row.get("input_tokens") for row in rows], [7, 7, None])
            self.assertAlmostEqual(sum(row["seconds"] for row in rows[:2]), 1.1)
            path.unlink()
            with patch.dict(os.environ):
                os.environ.pop("MY_AI_NEWS_USAGE", None)
                go()
            self.assertFalse(path.exists())


class CommandLine(RoutineCase):
    def call(self, *args):
        out = StringIO()
        with patch("sys.argv", ["news", "daily", *args, "--data-dir", str(self.directory)]), \
                redirect_stdout(out), redirect_stderr(out):
            code = main()
        return code, out.getvalue()

    def test_looking_never_writes_and_the_timer_files_are_only_generated(self):
        code, out = self.call("run", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("Google AI 开发者论坛（每 24 小时）", out)
        self.assertNotIn("V2EX", out)
        self.assertIn("），要在浏览器里做，", out)  # Who does it depends on what this machine has.
        self.assertIn("X 名单外发现（每 24 小时）", out)
        # A pass writes to the libraries and spends a subscription: its steps are named before it is run.
        self.assertIn("各渠道采完即筛", out)
        self.assertIn("\n  - 事件合并：", out)
        out = self.call("run", "--dry-run", "--only", "collect")[1]
        self.assertIn("- 集中处理：这次不做，只做采集", out)
        self.assertNotIn("事件合并", out)
        out = self.call("run", "--dry-run", "--only", "process", "--client", "codex")[1]
        self.assertIn("- 采集：这次不做，只做集中处理", out)
        self.assertNotIn("：claude", out)
        self.assertIn("还没有运行过", self.call("status")[1])
        self.assertEqual(self.call("todo")[1].strip(), "没有待办。")
        self.assertIn("没有运行记录", self.call("report", "--days", "3")[1])
        self.assertEqual(list(self.directory.iterdir()), [])
        code, out = self.call("schedule")
        self.assertIn("这里只生成定时任务的写法，不安装", out)
        self.assertIn("local.my-ai-news.tasks", out)
        folder = self.directory / "timers"
        self.call("schedule", "--output", str(folder))
        self.assertEqual([p.name for p in folder.iterdir()], ["local.my-ai-news.tasks.plist"])
        collect = plistlib.loads((folder / "local.my-ai-news.tasks.plist").read_bytes())
        self.assertEqual(collect["ProgramArguments"][1:8],
                         ["-m", "my_ai_news", "daily", "run", "--scheduled", "--within", "25m"])
        self.assertEqual([entry["Minute"] for entry in collect["StartCalendarInterval"]], [0, 30])
        self.assertNotIn("--only", collect["ProgramArguments"])
        self.assertTrue(collect["EnvironmentVariables"]["PYTHONPATH"].endswith("/src"))
        # A timer for a few tasks only: what cannot be read again later, while the rest is still run by hand.
        code, out = self.call("schedule", "--task", "trending", "--task", "models", "--task", "trending",
                              "--output", str(folder))
        self.assertEqual(code, 0)
        self.assertIn("只做这几项里到期的：GitHub Trending、Hugging Face 热门模型。", out)
        self.assertIn("以后启用整套定时的时候，先停掉这一个", out)
        self.assertNotIn("local.my-ai-news.process", out)
        some = plistlib.loads((folder / "local.my-ai-news.tasks.plist").read_bytes())
        self.assertEqual(some["Label"], "local.my-ai-news.tasks")
        self.assertEqual(some["ProgramArguments"][3:13], ["daily", "run", "--only", "collect", "--task", "trending",
                                                          "--task", "models", "--within", "25m"])
        self.assertEqual([entry["Minute"] for entry in some["StartCalendarInterval"]], [0, 30])
        self.assertEqual(self.call("schedule", "--task", "nothing")[0], 1)
        # A task that is switched off would never be done, so no timer is made for it.
        with patch.object(daily, "load", return_value=only("trending")):
            with self.assertRaisesRegex(ValueError, "停用了.*models"):
                daily_report.schedule(self.directory, None, ["trending", "models"])
            self.assertIn("local.my-ai-news.tasks", daily_report.schedule(self.directory, None, ["trending"]))
        self.assertEqual(self.call("run", "--task", "nothing")[0], 1)

    def test_a_helper_that_never_reads_its_input_still_times_out(self):
        # More than fits in an OS pipe. Keep the fixture finite even if the timeout regresses.
        task = "待复核的文章\n" * 100_000
        ran = daily._spawn([sys.executable, "-c", "import time; time.sleep(1.5)"],
                           0.4, dict(os.environ), None, given=task)
        self.assertTrue(ran.timed_out)
        self.assertNotEqual(ran.code, 0)

        echo = "import sys; print(len(sys.stdin.read()))"
        done = daily._spawn([sys.executable, "-c", echo], 10, dict(os.environ), None, given=task)
        self.assertEqual((done.timed_out, done.code, done.out.strip()), (False, 0, str(len(task))))

    def test_a_real_command_is_ended_with_everything_it_started(self):
        seen = []
        ran = daily._spawn([sys.executable, "-c", "import subprocess, sys, time; print('up', flush=True); "
                            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); time.sleep(60)"],
                           1.0, dict(os.environ), seen.append)
        self.assertTrue(ran.timed_out)
        self.assertEqual((ran.out.strip(), seen), ("up", ["    up"]))
        self.assertLess(ran.seconds, 20)
        quick = daily.launch(["daily", "todo", "--data-dir", str(self.directory)], timeout=60)
        self.assertEqual((quick.code, quick.out.strip(), quick.timed_out), (0, "没有待办。", False))

    def test_what_a_command_started_is_ended_even_when_it_does_not_listen(self):
        child = ("import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)")
        code = (f"import subprocess, sys, time; child = subprocess.Popen([sys.executable, '-c', {child!r}]); "
                "print(child.pid, flush=True); time.sleep(60)")
        with patch.object(daily, "GRACE", 0.5):
            ran = daily._spawn([sys.executable, "-c", code], 1.0, dict(os.environ), None)
        self.assertTrue(ran.timed_out)
        pid = int(ran.out.split()[0])
        for _ in range(50):  # Ended outright, it is gone as soon as the system has cleared it away.
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            os.kill(pid, signal.SIGKILL)
            self.fail("它启动的进程没有被结束")

    def test_a_command_that_leaves_something_running_does_not_hold_the_routine_up(self):
        code = ("import subprocess, sys; child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
                "print(child.pid, flush=True)")
        with patch.object(daily, "LINGER", 0.5):
            ran = daily._spawn([sys.executable, "-c", code], 30.0, dict(os.environ), None)
        try:
            # It ended by itself. What it left behind still holds its output open, and is not waited for.
            self.assertEqual((ran.code, ran.timed_out), (0, False))
            self.assertLess(ran.seconds, 10)
        finally:
            os.kill(int(ran.out.split()[0]), signal.SIGKILL)
