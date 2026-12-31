"""Offline integration tests for GitHub observation day -> judgments -> reader."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timedelta, timezone
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import brief_clients, briefs, gather, github_review, judge, state, web
from my_ai_news.__main__ import main

SEEN = "2026-12-20T05:22:26+00:00"
BEFORE = "2026-12-15T13:02:28+00:00"


def repo(n, description="A tool for coding agents", observed=SEEN, **metrics):
    name = f"Example/tool{n}"
    return gather.Signal(f"id:{n}", name, "https://github.com/" + name, summary=description,
                         metrics=dict(repo=name, repo_id=n, observed=observed, **metrics))


def answer(task, *args, **kwargs):
    return {"items": [dict(id=r["id"], label="V", category="编程 agent / harness",
                           title_zh="编程助手的新工具", what="为编程助手提供工具。",
                           reason="简介中给出了用途。", need_more=not r["material"], quote=r["material"][:20])
                      for r in task["items"]]}


class GitHubReviewCase(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.sdb = self.root / "screened.sqlite3"
        self.process = self.enterContext(patch.object(brief_clients.subprocess, "run", side_effect=AssertionError))

    def record(self, *items, feed="github-search", seen=SEEN):
        with state.database(self.root) as db:
            db.executescript(gather._SCHEMA)
            gather._record(db, feed, seen, gather.Batch(list(items)))

    def cli(self, cmd, *args):
        log = StringIO()
        with patch("sys.argv", ["news", cmd, *args, "--data-dir", str(self.root)]), \
                redirect_stdout(log), redirect_stderr(log):
            code = main()
        return code, log.getvalue()

    def run_review(self, **kw):
        return github_review.execute(self.root, **kw)

    def results(self):
        return web.Library(self.root).feed({"source": "@github", "tab": "screened"})


class GitHubReviewTests(GitHubReviewCase):
    def test_only_scheduled_descriptions_can_use_more_assigned_readers(self):
        self.record(*(repo(n) for n in range(1, 22)))
        ready = Barrier(2, timeout=3)

        def read(task, *args, **kwargs):
            ready.wait()
            return answer(task)

        self.assertEqual(github_review._reader(self.root, "codex")[1], 1)
        with patch.dict(os.environ, MY_AI_NEWS_BATCH_WORKERS="1"):
            self.assertEqual(github_review._reader(self.root, "codex")[1], 1)
        with patch.dict(os.environ, MY_AI_NEWS_BATCH_WORKERS="3"):
            self.assertEqual(github_review._reader(self.root, "codex")[1], 3)
            self.assertEqual(github_review._reader(self.root, "codex", readme=True)[1], 1)
        with patch.dict(os.environ, MY_AI_NEWS_BATCH_WORKERS="2"):
            self.assertEqual(github_review._reader(self.root, "codex", readme=True)[1], 1)
            self.assertEqual(github_review._reader(self.root, "codex")[1], 2)
            with patch.object(brief_clients, "codex", side_effect=read) as call:
                self.assertIn("已写入 21 条", self.run_review(client="codex"))
                self.assertIn("未调用模型", self.run_review(client="codex"))
                self.assertCountEqual([len(c.args[0]["items"]) for c in call.call_args_list], [20, 1])

    def test_automatic_screening_starts_with_the_new_day_and_also_drains_the_backlog(self):
        today = datetime.now(timezone.utc)
        since = (today - timedelta(days=1)).date()
        for n in (1, 2):
            seen = (today - timedelta(days=2 - n)).isoformat(timespec="seconds")
            self.record(repo(n, observed=seen), seen=seen)
        with patch.dict(os.environ, MY_AI_NEWS_BATCH_WORKERS="1"), \
                patch.object(brief_clients, "codex", side_effect=answer) as call:
            self.run_review(client="codex", since=since)
            self.assertEqual([c.args[0]["items"][0]["repo"] for c in call.call_args_list],
                             ["Example/tool2", "Example/tool1"])

    def test_status_then_only_latest_github_day_and_no_cache_backfill(self):
        self.record(repo(9, observed=BEFORE), seen=BEFORE)
        self.record(gather.Signal("1", "Other", "https://other.example.org"), feed="hn")
        self.cli("briefs", "init")
        self.record(repo(1, batch={"size": 17}), repo(2))
        self.record(repo(3), feed="trending")
        raw = (self.root / "news.sqlite3").read_bytes()
        self.assertIn("待规则预筛 1 条，待模型判断 2", self.run_review(status=True))
        self.assertFalse(self.sdb.exists())
        self.assertFalse((self.root / ".github-review.lock").exists())
        with patch.object(brief_clients, "codex", side_effect=answer) as call:
            self.assertIn("已写入 2 条", self.run_review())
            self.assertEqual([r["repo"] for r in call.call_args.args[0]["items"]], ["Example/tool2", "Example/tool3"])
            self.assertEqual(call.call_args.kwargs["output_schema"], github_review.schema())
            self.assertIn("未调用模型", self.run_review())
            self.assertEqual(call.call_count, 1)
        self.assertEqual((self.root / "news.sqlite3").read_bytes(), raw)
        self.assertFalse((self.root / "reader-briefs.json").exists())
        self.assertFalse(briefs._pending(self.root)[0])
        lib = web.Library(self.root)
        self.assertEqual(lib.feed({"source": "@github", "briefs": "1"})["matched"], 2)
        self.assertEqual(lib.feed({"source": "@code"})["matched"], 4)
        self.assertEqual(lib.feed({"source": "@github", "q": "编程助手的新工具"})["matched"], 2)
        self.assertEqual(lib.feed({"source": "@github", "q": "harness"})["matched"], 2)
        rule, = lib.feed({"source": "@github", "tab": "screened", "label": "?"})["items"]
        self.assertNotIn("brief", rule)
        self.assertIn("同批 17 个", rule["preview"])
        self.assertEqual(self.results()["labels"], {"V": 2, "?": 1})
        entry = self.results()["items"][0]
        detail = lib.entries[entry["id"]].detail
        self.assertEqual(detail["category"], "编程 agent / harness")
        self.assertEqual(detail["brief"]["summary_zh"], detail["review"]["what"])
        self.assertEqual(detail["review"]["points_to"], [detail["url"]])
        self.assertIn(detail["review"]["facts"][0]["quote"], detail["body"])

    def test_project_names_are_not_lost_when_two_purpose_titles_are_identical(self):
        self.record(repo(1))
        self.record(repo(2), feed="trending")
        with patch.object(brief_clients, "codex", side_effect=answer):
            self.run_review()
        lib = web.Library(self.root)
        rows = lib.feed({"tab": "events", "source": "@github"})["items"]
        self.assertEqual({r["title"] for r in rows}, {"编程助手的新工具"})
        self.assertCountEqual([r["repository"] for r in rows], ["Example/tool1", "Example/tool2"])
        for row in rows:
            event = lib.event(row["id"])
            self.assertEqual(row["repository"], event["members"][0]["original"])
            self.assertEqual(event["title"], row["title"])

    def test_shared_repo_id_same_material_one_call_different_text_two_observations(self):
        self.record(repo(1), repo(2))
        self.record(repo(1), repo(2, "Different"), feed="trending")
        with patch.object(brief_clients, "claude", side_effect=answer) as read:
            self.assertIn("已写入 3 条，跳过 0 条", self.run_review(client="claude"))
            self.assertEqual(read.call_count, 1)
            self.assertEqual(read.call_args.args[1:], ("sonnet", "high"))
            items = read.call_args.args[0]["items"]
            self.assertEqual(len(items), 3)
            self.assertEqual(items[0]["sources"], ["github-search", "trending"])
        self.assertEqual(self.results()["matched"], 4)

    def test_human_wins_and_heat_or_repeated_gather_does_not_rejudge(self):
        self.record(repo(1), repo(2))
        with patch.object(brief_clients, "codex", side_effect=answer) as read:
            self.run_review()
            self.record(repo(1, stars=99), repo(2, rank=1, homepage="https://example.org"))
            self.assertIn("未调用模型", self.run_review())
            self.assertEqual(read.call_count, 1)
            with judge.screened(self.root) as db, db:
                db.execute("UPDATE judgments SET source='human', label='L' WHERE uid='id:1'")
            self.record(repo(1, "Changed"), repo(2, "Changed"))
            self.assertEqual(self.results()["labels"], {"L": 1})
            self.assertEqual(self.results()["matched"], 0)
            human, = web.Library(self.root).feed({"tab": "screened", "label": "L"})["items"]
            self.assertNotIn("brief", human)
            self.run_review()
            self.assertEqual([i["repo"] for i in read.call_args.args[0]["items"]], ["Example/tool2"])
            self.assertEqual(self.results()["labels"], {"L": 1, "V": 1})

    def test_batch_flag_change_invalidates_old_verdict(self):
        self.record(repo(1, batch={"size": 9}))
        self.assertIn("未调用模型", self.run_review())
        self.assertIn("规则标记疑似刷量 1 条", self.run_review(status=True))
        self.assertEqual(self.results()["labels"], {"?": 1})
        self.record(repo(1))
        self.assertEqual(self.results()["matched"], 0)
        with patch.object(brief_clients, "codex", side_effect=answer):
            self.run_review()
        self.assertEqual(self.results()["labels"], {"V": 1})
        self.record(repo(1, batch={"size": 9}))
        self.assertEqual(self.results()["labels"], {"?": 1})

    def test_targeted_recheck_keeps_first_judgment_and_respects_manual_and_rule_rows(self):
        self.record(repo(1), repo(2), repo(3, batch={"size": 9}))
        with patch.object(brief_clients, "codex", side_effect=answer):
            self.run_review()
        with judge.screened(self.root) as db, db:
            db.execute("UPDATE judgments SET source='human' WHERE uid='id:2'")
        self.record(repo(4))

        def corrected(task, *args, **kwargs):
            output = answer(task)
            output["items"][0].update(label="O", category="", title_zh="修订标题")
            return output

        with patch.object(brief_clients, "codex", side_effect=corrected) as read:
            for name in ("Example/tool2", "Example/tool3", "Example/tool4", "unknown/tool"):
                with self.assertRaises(ValueError):
                    self.run_review(recheck=["Example/tool1", name])
            read.assert_not_called()
            code, output = self.cli("github-review", "--recheck", "example/Tool1")
            self.assertEqual(code, 0, output)
            self.assertIn("指定复核 1 个", output)
            self.assertEqual([i["repo"] for i in read.call_args.args[0]["items"]], ["Example/tool1"])
            self.run_review()
            self.assertEqual([i["repo"] for i in read.call_args.args[0]["items"]], ["Example/tool4"])
        with judge.screened(self.root, create=False) as db:
            old = db.execute("SELECT count(*) FROM judgments WHERE uid='id:1'").fetchone()[0]
            self.assertEqual(old, 2)
        entry, = web.Library(self.root).feed({"q": "Example/tool1", "tab": "screened", "label": "O"})["items"]
        self.assertEqual((entry["label"], entry["brief"]["title_zh"]), ("O", "修订标题"))

    def test_no_rule_or_ai_output_from_status_and_bad_labels_titles_and_quotes(self):
        self.record(repo(1))
        day, earlier, rows = github_review._snapshot(self.root, None)
        task = next(github_review._tasks([rows], earlier))
        good, = answer(task)["items"]
        for changes in ({"id": "wrong"}, {"category": ""}, {"category": "异常类别"}, {"quote": ""},
                        {"need_more": 1}, {"label": "?"}, {"label": "!"}, {"title_zh": "one\ntwo"},
                        {"reason": ""}, {"what": ""}, {"quote": "另一个项目"}, {"unexpected": 0}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                github_review._check(rows[0], dict(good, **changes))
        self.assertIn(day, self.run_review(status=True))
        self.assertFalse(self.sdb.exists())

    def test_partial_run_resumes_only_remaining_projects_and_leaves_old_day_alone(self):
        self.record(repo(9, observed=BEFORE), seen=BEFORE)
        self.record(*(repo(n) for n in range(1, 5)), repo(5, batch={"size": 20}))
        with patch.object(brief_clients, "codex", side_effect=answer) as read:
            self.run_review(limit=2)
            self.assertEqual(self.results()["labels"], {"V": 2, "?": 1})
            self.run_review()
            self.assertEqual(self.results()["labels"], {"V": 4, "?": 1})
            self.assertIn("未调用模型", self.run_review())
            self.assertEqual(read.call_count, 2)
            self.assertEqual([i["repo"] for i in read.call_args.args[0]["items"]],
                             ["Example/tool3", "Example/tool4"])
            self.run_review(on=date(2026, 12, 15))
            self.assertEqual([i["repo"] for i in read.call_args.args[0]["items"]], ["Example/tool9"])

    def test_same_repository_reseen_with_homepage_url_uses_observation_not_first_day(self):
        self.record(repo(1, observed=BEFORE), seen=BEFORE)
        self.record(repo(1, homepage="https://example.org"))
        self.assertIn("共 0 条", self.run_review(on=date(2026, 12, 15), status=True))
        with patch.object(brief_clients, "codex", side_effect=answer) as read:
            self.run_review()
            self.assertTrue(read.call_args.args[0]["items"][0]["previously_seen"])
        item, = self.results()["items"]
        self.assertEqual((item["day"], item["collected_day"]), ("2026-12-20", web._collection_day(BEFORE)))

    def test_bad_evidence_or_missing_result_is_retried_alone_with_no_partial_title(self):
        self.record(repo(1), repo(2), repo(3))

        def broken(task, *args, **kwargs):
            result = answer(task)
            if len(task["items"]) == 3:
                result["items"].pop()
            result["items"][0]["quote"] = "invented"
            return result

        with patch.object(brief_clients, "codex", side_effect=broken) as read:
            with self.assertRaisesRegex(ValueError, "补跑后"):
                self.run_review()
            self.assertEqual([r["repo"] for r in read.call_args.args[0]["items"]], ["Example/tool1", "Example/tool3"])
            self.assertEqual(self.results()["matched"], 2)
        with patch.object(brief_clients, "codex", side_effect=answer) as read:
            self.run_review()
            self.assertEqual([r["repo"] for r in read.call_args.args[0]["items"]], ["Example/tool1"])
        self.assertEqual(self.results()["matched"], 3)

    def test_stale_in_flight_not_saved_and_reordered_results_refused(self):
        self.record(repo(1), repo(2))

        def changed(task, *args, **kwargs):
            self.record(repo(1, "New text"))
            return answer(task)

        def reversed_rows(task, *args, **kwargs):
            return {"items": answer(task)["items"][::-1]}

        with patch.object(brief_clients, "codex", side_effect=reversed_rows):
            with self.assertRaisesRegex(ValueError, "顺序"):
                self.run_review()
            self.assertEqual(self.results()["matched"], 0)
        with patch.object(brief_clients, "codex", side_effect=changed):
            self.assertIn("跳过 1 条", self.run_review())
        self.assertEqual(self.results()["matched"], 1)
        self.assertIn("待模型判断 1", self.run_review(status=True))

    def test_local_only_when_default_and_no_client_no_fallback(self):
        self.record(repo(1), repo(2), repo(3))
        with (patch.object(brief_clients, "local_reader", return_value=Path("/test/github")) as lookup,
              patch.object(brief_clients, "local", side_effect=ValueError("调用失败")) as reader,
              patch.object(brief_clients, "codex", side_effect=answer) as codex):
            self.run_review(limit=1)
            lookup.assert_not_called()
            with patch.object(state, "DEFAULT_DIR", self.root):
                self.run_review(limit=1, client="codex")
                lookup.assert_not_called()
                with self.assertRaisesRegex(ValueError, "调用失败"):
                    self.run_review()
                lookup.assert_called_once_with("github")
                self.assertEqual(codex.call_count, 2)
                reader.side_effect = lambda path, task: (answer(task), "local", {"input_tokens": 8, "output_tokens": 2})
                self.assertIn("共 10 token", self.run_review())
                self.assertIn("未调用模型", self.run_review())
                self.assertEqual(reader.call_count, 2)

    def test_since_goes_through_every_observation_day_and_not_only_the_latest(self):
        today = datetime.now(timezone.utc)
        days = [(today - timedelta(days=n)).isoformat(timespec="seconds") for n in (2, 1, 0)]
        for n, seen in enumerate(days, 1):
            self.record(repo(n, observed=seen), seen=seen)
        since = (today - timedelta(days=2)).date()
        self.assertEqual(self.run_review(status=True, since=since).count("待模型判断 1 个项目"), 3)
        with patch.object(brief_clients, "codex", side_effect=answer) as call:
            # Without it only the newest day is looked at, and the two before would never be.
            self.assertIn("已写入 1 条", self.run_review())
            text = self.run_review(since=since)
            self.assertEqual(text.count("已写入 1 条"), 2)
            self.assertEqual(text.count("未调用模型"), 1)
            self.assertEqual(call.call_count, 3)
            self.assertEqual(self.run_review(since=since).count("未调用模型"), 3)
            self.assertEqual(call.call_count, 3)
        self.assertIn("没有 GitHub 观察日", self.run_review(since=today.date() + timedelta(days=1)))
        with self.assertRaises(ValueError):
            self.run_review(since=since, on=today.date())
        code, log = self.cli("github-review", "--status", "--since", str(since))
        self.assertEqual((code, log.count("观察日")), (0, 3))

    def test_a_repository_that_keeps_failing_its_check_does_not_hold_back_the_days_after_it(self):
        today = datetime.now(timezone.utc)
        days = [(today - timedelta(days=n)).isoformat(timespec="seconds") for n in (2, 1, 0)]
        for n, seen in enumerate(days, 1):
            self.record(repo(n, observed=seen), seen=seen)
        since = (today - timedelta(days=2)).date()

        def stubborn(task, *args, **kwargs):
            result = answer(task)
            for row, item in zip(result["items"], task["items"]):
                if item["repo"] == "Example/tool1":
                    row["quote"] = "invented"
            return result

        with patch.object(brief_clients, "codex", side_effect=stubborn) as call:
            with self.assertRaisesRegex(ValueError, "补跑后仍有 1 条未通过校验") as raised:
                self.run_review(since=since)
            # The oldest day is asked about twice and set aside. The two days after it are read all the same.
            self.assertEqual(str(raised.exception).count("已写入 1 条"), 2)
            self.assertEqual(call.call_count, 4)
        self.assertEqual(self.results()["matched"], 2)

    def test_combined_command_opt_in_success_and_failure(self):
        from test_github_search import api
        from test_trending import with_id
        today = datetime.now(timezone.utc).date()
        with (patch("my_ai_news.http.Client") as net,
              patch.object(brief_clients, "codex", side_effect=answer) as read):
            self.assertEqual(self.cli("gather", "--review")[0], 1)
            self.assertEqual(self.cli("gather", "--channel", "github", "--client", "codex")[0], 1)
            net.assert_not_called()
            net.return_value.get.side_effect = [with_id("Example/tool1", 1),
                                                api((2, "Example/tool2", 120, "AI tool"), day=today),
                                                with_id("Example/tool1", 1)]
            self.assertEqual(self.cli("gather", "--channel", "github")[0], 0)
            read.assert_not_called()
            with patch.object(gather, "gather", return_value=1):
                self.assertEqual(self.cli("gather", "--channel", "github", "--review")[0], 1)
                read.assert_not_called()
            code, log = self.cli("gather", "--channel", "github", "--review", "--client", "codex")
            self.assertEqual(code, 0, log)
            self.assertEqual(self.results()["matched"], 2)
            # Collecting again reads the board once more. The search of the day is kept.
            self.assertEqual(net.return_value.get.call_count, 3)
            self.assertEqual(read.call_count, 1)
            self.assertIn("未调用模型", self.cli("github-review", "--on", str(today))[1])


def readme_page(n, body="New evidence for open-source coding agents", rid=None):
    name = f"Example/tool{n}"
    return f"""<meta property="og:url" content="https://github.com/{name}">
    <meta name="octolytics-dimension-repository_id" content="{rid or n}">
    <meta name="octolytics-dimension-repository_nwo" content="{name}">
    <meta name="octolytics-dimension-repository_is_fork" content="false">
    <meta name="octolytics-dimension-repository_public" content="true">
    <article class="markdown-body">{body}</article>""".encode()


class ReadmeTests(GitHubReviewCase):
    def initial(self, *items):
        self.record(*items)
        with patch.object(brief_clients, "codex", side_effect=answer):
            self.run_review()

    def test_automatic_readme_review_puts_the_latest_day_before_unreadable_old_pages(self):
        today = datetime.now(timezone.utc)
        since = (today - timedelta(days=1)).date()
        yesterday = (today - timedelta(days=1)).isoformat(timespec="seconds")
        self.record(*(repo(n, observed=yesterday) for n in (1, 2, 3)), seen=yesterday)
        self.record(repo(4, observed=today.isoformat()), seen=today.isoformat())
        pages = {1: readme_page(1).split(b"<article")[0],
                 2: readme_page(2) + b'<article class="markdown-body">another</article>',
                 3: readme_page(3, "<img>"), 4: readme_page(4)}
        with patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex", side_effect=answer) as ai:
            self.run_review(since=since)
            ai.reset_mock()
            net.return_value.get.side_effect = lambda url, **kw: pages[int(url[-1])]
            with patch.dict(os.environ, MY_AI_NEWS_BATCH_WORKERS="1"):
                msg = self.run_review(since=since, readme=True)
            self.assertEqual([c.args[0][-1] for c in net.return_value.get.call_args_list], list("4123"))
            self.assertIn("未显示 README 正文", msg)
            self.assertIn("有多个正文区", msg)
            self.assertIn("README 没有可读文字", msg)
            ai.assert_called_once()
            self.assertEqual(ai.call_args.args[0]["items"][0]["repo"], "Example/tool4")
            self.assertEqual(self.results()["labels"], {"V": 4})

    def test_readmes_of_several_days_share_one_reader_so_a_refusal_holds_for_the_days_after(self):
        from my_ai_news.http import Restricted
        today = datetime.now(timezone.utc)
        days = [(today - timedelta(days=n)).isoformat(timespec="seconds") for n in (1, 0)]
        for n, seen in enumerate(days, 1):
            self.record(repo(n, observed=seen), seen=seen)
        since = (today - timedelta(days=1)).date()
        with patch.object(brief_clients, "codex", side_effect=answer):
            self.run_review(since=since)
        with (patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex", side_effect=answer)):
            net.return_value.get.side_effect = Restricted("HTTP 429 访问受限，已停止", host="github.com")
            text = self.run_review(readme=True, since=since)
            # One reader for both days. A real one remembers the refusal and sends nothing for the second day.
            self.assertEqual(net.call_count, 1)
            self.assertEqual(text.count("本轮停止访问 GitHub"), 2)

    def test_inspect_one_omitted_description_preserves_history_and_does_not_widen_daily_work(self):
        self.initial(repo(1, "A fast transcriber"), repo(2), repo(3, batch={"size": 9}), repo(4))
        with judge.screened(self.root) as db, db:
            db.execute("UPDATE judgments SET label='O' WHERE uid IN ('id:1','id:2')")
            db.execute("UPDATE judgments SET source='human' WHERE uid='id:2'")
        with patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex", side_effect=answer) as reader:
            status = self.run_review(readme=True, status=True)
            self.assertIn("--inspect-readme Example/tool1 --on 2026-12-20", status)
            for n in (2, 3, 4, 9):
                with self.assertRaises(ValueError):
                    self.run_review(inspect_readme=f"Example/tool{n}")
            for opts in (dict(recheck=["Example/tool1"]), dict(status=True), dict(readme=True),
                         dict(limit=1), dict(since=date(2026, 12, 20))):
                with self.assertRaises(ValueError):
                    self.run_review(inspect_readme="Example/tool1", **opts)
            net.return_value.get.assert_not_called()
            reader.assert_not_called()
            net.return_value.get.return_value = readme_page(1)
            code, log = self.cli("github-review", "--inspect-readme", "Example/tool1", "--client", "codex")
            self.assertEqual(code, 0, log)
            self.assertIn("初筛无关 → 有价值 1", log)
            self.assertIn("未调用模型", self.run_review(inspect_readme="Example/tool1"))
            self.assertNotIn("--inspect-readme", self.run_review(readme=True, status=True))
            net.return_value.get.assert_called_once_with("https://github.com/Example/tool1", follow=False)
            reader.assert_called_once()
            self.assertEqual(self.run_review(readme=True, status=True).count("待补采 1 组"), 1)
        lib = web.Library(self.root)
        item, = lib.feed(dict(tab="screened", source="@github", readme="added"))["items"]
        self.assertEqual((item["initial_label"], item["label"], item["title"]), ("O", "V", "Example/tool1"))
        self.assertEqual(lib.entries[item["id"]].detail["initial_review"]["label"], "O")

    def test_an_interrupted_inspection_only_resumes_explicitly(self):
        self.initial(repo(1, "Audio transcription"))
        with judge.screened(self.root) as db, db:
            db.execute("UPDATE judgments SET label='O'")
        with patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex") as reader:
            net.return_value.get.side_effect = [readme_page(1, rid=28), readme_page(1)]
            self.assertIn("仓库编号", self.run_review(inspect_readme="Example/tool1"))
            reader.assert_not_called()
            reader.side_effect = ValueError("stopped")
            with self.assertRaisesRegex(ValueError, "stopped"):
                self.run_review(inspect_readme="Example/tool1")
            self.assertIn("未调用模型", self.run_review(readme=True))
            self.assertEqual(self.results()["labels"], {"O": 1})
            reader.side_effect = answer
            self.assertIn("初筛无关 → 有价值", self.run_review(inspect_readme="Example/tool1"))
            self.assertEqual(net.return_value.get.call_count, 2)
            self.assertEqual(reader.call_count, 2)

    def test_only_initial_model_v_and_unknown_are_reviewed_and_history_is_kept(self):
        self.initial(repo(1), repo(2, ""), repo(3), repo(4), repo(5, batch={"size": 9}), repo(6))
        with judge.screened(self.root) as db, db:
            db.execute("UPDATE judgments SET source='human' WHERE uid='id:3'")
            db.execute("UPDATE judgments SET label='O',need_more=1 WHERE uid='id:4'")
            db.execute("UPDATE judgments SET label='?' WHERE uid='id:2'")
        self.record(repo(7))
        self.assertIn("规则标记疑似刷量 1 条，模型看不出 1 条", self.run_review(status=True))
        raw = (self.root / "news.sqlite3").read_bytes()

        def revised(task, *args, **kw):
            out = answer(task)
            out["items"][0].update(category="", label="O", title_zh="普通开发工具")
            out["items"][2].update(category="skill 与插件")
            return out

        with (patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex", side_effect=revised) as ai):
            status = self.cli("github-review", "--status", "--readme")[1]
            self.assertIn("初筛入选 2 条，模型看不出 1 条，待补采 3 组", status)
            net.assert_not_called()
            ai.assert_not_called()
            self.assertEqual((self.root / "news.sqlite3").read_bytes(), raw)
            net.return_value.get.side_effect = [readme_page(n) for n in (1, 2, 6)]
            code, msg = self.cli("github-review", "--readme", "--on", "2026-12-20")
            self.assertEqual(code, 0, msg)
            self.assertIn("已按 README 复核 3 条，未完成 0 条", msg)
            self.assertIn("初筛看不出 → 有价值 1", msg)
            self.assertIn("未调用模型", self.run_review(readme=True))
            self.assertEqual(net.return_value.get.call_count, 3)
            self.assertEqual(ai.call_count, 1)
            q = ai.call_args.args[0]["items"]
            self.assertEqual([m["repo"] for m in q], ["Example/tool1", "Example/tool2", "Example/tool6"])
            self.assertEqual({m["level"] for m in q}, {"README"})
            self.assertEqual(q[1]["description"], "")
            self.assertEqual(ai.call_args.kwargs["output_schema"], github_review.schema(readme=True))
            self.assertNotIn("label", q[0])
            for title in ["Example/tool3", "Example/tool4", "Example/tool5", "Example/tool7"]:
                with self.assertRaises(ValueError):
                    self.run_review(readme=True, recheck=[title])
        with judge.screened(self.root, create=False) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM judgments").fetchone()[0], 9)
        lib = web.Library(self.root)
        for key, names in {"all": [1, 2, 6], "added": [2], "removed": [1],
                           "changed": [1, 2], "category": [6], "pending": []}.items():
            data = lib.feed(dict(tab="screened", source="@github", readme=key))
            self.assertEqual(sorted(r["title"] for r in data["items"]), [f"Example/tool{n}" for n in names])
            self.assertEqual(data["screened_count"], len(names))
            self.assertEqual(data["total"], 7)
            raw = lib.feed(dict(tab="raw", source="@github", readme=key, label=data["label"]))
            self.assertEqual(raw, lib.feed(dict(tab="raw", source="@github")))
        self.assertEqual(lib.feed(dict(tab="screened", readme="all", label="V"))["matched"], 2)
        item, = lib.feed(dict(tab="screened", readme="removed"))["items"]
        detail = lib.entries[item["id"]].detail
        self.assertEqual((detail["level"], detail["review"]["label"], detail["initial_review"]["label"]),
                         ("全文", "O", "V"))
        self.assertEqual(detail["description"], "A tool for coding agents")
        self.assertIn(detail["review"]["facts"][0]["quote"], detail["body"])
        self.assertEqual(detail["brief"]["title_zh"], "普通开发工具")
        self.assertTrue(detail["readme_at"])
        self.assertEqual(lib.feed(dict(q="open-source"))["matched"], 3)

    def test_full_text_and_original_quotes_are_preserved_on_resume(self):
        self.initial(repo(1))
        html = ('<script>secret</script><style>css</style><p aria-hidden="true">invisible</p>'
                '<p>' + "x" * 2400 + '</p><p>Actual <b>AI</b>\nagent evidence</p><a href="https://fake/">here</a>')

        def broken(task, *args, **kw):
            output = answer(task)
            output["items"][0]["quote"] = "A tool for coding agents"
            return output

        def fixed(task, *args, **kw):
            output = answer(task)
            output["items"][0]["quote"] = "Actual AI agent evidence"
            return output

        with (patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex", side_effect=broken) as read):
            net.return_value.get.return_value = readme_page(1, html)
            with self.assertRaisesRegex(ValueError, "补跑后"):
                self.run_review(readme=True)
            self.assertEqual(read.call_count, 2)
            self.assertIn("待补采 0 组，已有正文待分析 1 组", self.run_review(readme=True, status=True))
            self.assertEqual(self.results()["labels"], {"V": 1})
            self.assertIn("未调用模型", self.run_review())
            pending, = web.Library(self.root).feed(dict(tab="screened", readme="pending"))["items"]
            self.assertFalse(pending["readme_reviewed"])
            read.side_effect = fixed
            self.run_review(readme=True)
            self.assertIn("未调用模型", self.run_review(readme=True))
            self.assertIn("未调用模型", self.run_review())
            net.return_value.get.assert_called_once_with("https://github.com/Example/tool1", follow=False)
            self.assertEqual(read.call_count, 3)
            text = read.call_args.args[0]["items"][0]["material"]
            self.assertGreater(len(text), 2400)
            self.assertIn("Actual AI\nagent evidence", text)
            self.assertFalse(any(x in text for x in ("secret", "css", "fake", "invisible")))
            detail = web.Library(self.root).entries[pending["id"]].detail
            self.assertEqual(detail["review"]["facts"][0]["quote"], "Actual AI\nagent evidence")
            with self.assertRaisesRegex(ValueError, "--readme"):
                self.run_review(recheck=["Example/tool1"])
            self.run_review(readme=True, recheck=["Example/tool1"])
            self.assertEqual(net.return_value.get.call_count, 1)
            self.assertEqual(read.call_count, 4)
            with judge.screened(self.root, create=False) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM judgments").fetchone()[0], 3)

    def test_a_missing_readme_does_not_take_the_only_slot_every_time(self):
        self.initial(repo(1), repo(2), repo(3))
        calls = []
        ledger = self.root / "usage.jsonl"
        self.enterContext(patch.dict(os.environ, {"MY_AI_NEWS_USAGE": str(ledger)}))

        def page(url, **options):
            n = int(url[-1])
            calls.append(n)
            return readme_page(n, "<img>") if n == 1 and len(calls) < 4 else readme_page(n)

        with (patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex", side_effect=answer) as ai):
            net.return_value.get.side_effect = page
            for i in range(4):
                self.run_review(readme=True, limit=1)
                self.assertEqual(len(calls), i + 1)
            self.assertEqual(calls, [1, 2, 3, 1])
            usage = [json.loads(line) for line in ledger.read_text().splitlines()]
            self.assertEqual(sum(row.get("readme_failures", 0) for row in usage), 1)
            self.assertEqual(sum(row.get("calls", 0) for row in usage), 3)
            with state.read_database(self.root) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM github_readme_failures").fetchone()[0], 0)
            self.assertEqual(ai.call_count, 3)
            self.assertIn("未完成 0 条", self.run_review(readme=True, status=True))
            self.assertEqual(web.Library(self.root).feed(dict(level="全文"))["matched"], 3)

    def test_automatic_readme_waits_only_for_verified_empty_pages_and_releases_the_limit(self):
        self.initial(repo(1), repo(2))
        missing = readme_page(1).split(b"<article")[0]
        ledger = self.root / "usage"
        now = datetime.now(timezone.utc)
        with (patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex", side_effect=answer) as ai,
              patch.dict(os.environ, MY_AI_NEWS_REVIEW_WINDOW=(now - timedelta(hours=1)).isoformat(),
                         MY_AI_NEWS_USAGE=str(ledger))):
            net.return_value.get.side_effect = [missing, readme_page(2, "<img>")] * 2 + [readme_page(3),
                                                readme_page(1), readme_page(2)]
            for _ in range(2):
                self.assertIn("未完成 2 条", self.run_review(readme=True))
            self.assertEqual(net.return_value.get.call_count, 4)
            ai.assert_not_called()
            self.initial(repo(3))
            out = self.run_review(readme=True, limit=1)
            self.assertIn("2 组已核实页面没有可读 README", out)
            self.assertIn("已按 README 复核 1 条，未完成 2 条", out)
            self.assertIn("tool3", net.return_value.get.call_args.args[0])
            self.assertEqual(sum(json.loads(s).get("readme_waiting", 0) for s in ledger.read_text().splitlines()), 2)
            with patch.dict(os.environ, MY_AI_NEWS_REVIEW_WINDOW=""):
                self.assertIn("未完成 1 条", self.run_review(readme=True, limit=1))
            with patch.dict(os.environ, MY_AI_NEWS_REVIEW_WINDOW=(now + timedelta(minutes=1)).isoformat()):
                self.assertIn("未完成 0 条", self.run_review(readme=True))
        with state.read_database(self.root) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM github_readme_empty").fetchone()[0], 0)

    def test_changed_material_timeouts_and_old_empty_readmes_are_still_due(self):
        from my_ai_news.http import CollectionError
        self.initial(repo(1), repo(2), repo(3), repo(4))
        missing = readme_page(4, rid=9).split(b"<article")[0]
        with (patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex", side_effect=answer),
              patch.dict(os.environ, MY_AI_NEWS_REVIEW_WINDOW="2020-01-01T00:00:00+00:00")):
            net.return_value.get.side_effect = [readme_page(1, "<img>"), readme_page(2, "<img>"),
                                                CollectionError("连接超时"), missing] * 2
            for _ in range(2):
                self.run_review(readme=True)
            with state.database(self.root, supplement=True) as db, db:
                self.assertEqual(db.execute("SELECT count(*) FROM github_readme_empty").fetchone()[0], 2)
                now = datetime.now(timezone.utc) - timedelta(hours=7)
                db.execute("UPDATE github_readme_empty SET checked=? WHERE uid='id:1'", (now.isoformat(),))
            self.record(repo(2, "Changed description"))
            self.run_review()
            net.return_value.get.side_effect = lambda url, **kw: readme_page(int(url[-1]))
            self.assertIn("未完成 0 条", self.run_review(readme=True))
            self.assertEqual(net.return_value.get.call_count, 12)

    def test_missing_readme_priority_is_only_for_the_same_listing_and_never_for_a_host_refusal(self):
        from my_ai_news.http import Restricted
        self.initial(repo(1), repo(2))
        with (patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex", side_effect=answer)):
            net.return_value.get.side_effect = [readme_page(1, "<img>"), Restricted("HTTP 403"), readme_page(1)]
            self.run_review(readme=True, limit=1)
            self.record(repo(1, "Changed description"))
            self.run_review()
            self.assertIn("停止访问 GitHub", self.run_review(readme=True, limit=1))
            self.run_review(readme=True, limit=1)
            self.assertEqual([call.args[0][-1] for call in net.return_value.get.call_args_list], ["1"] * 3)

    def test_missing_redirect_changed_id_non_public_fork_and_access_stop_preserve_initial(self):
        from my_ai_news.http import Redirect, Restricted
        self.initial(*(repo(n) for n in range(1, 8)))
        with (patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex") as ai):
            net.return_value.get.side_effect = [
                readme_page(1, "<img>"), Redirect("https://other.example.org/"), readme_page(3, rid=9),
                readme_page(4).replace(b'public" content="true', b'public" content="false'),
                readme_page(5).replace(b'is_fork" content="false', b'is_fork" content="true'),
                Restricted("HTTP 403"), readme_page(7)]
            msg = self.run_review(readme=True)
            self.assertIn("仓库编号与采集时不一致", msg)
            self.assertIn("跳转", msg)
            self.assertIn("停止访问 GitHub", msg)
            self.assertIn("未完成 7 条", msg)
            self.assertEqual(net.return_value.get.call_count, 6)
            ai.assert_not_called()
        self.assertEqual(self.results()["labels"], {"V": 7})

    def test_indicator_change_and_manual_correction_in_flight(self):
        self.initial(repo(1), repo(2))
        def changed(task, *args, **kwargs):
            self.record(repo(1, "New description"))
            with judge.screened(self.root) as db, db:
                db.execute("UPDATE judgments SET source='human',label='L' WHERE uid='id:2'")
            return answer(task)
        with (patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex", side_effect=changed)):
            net.return_value.get.side_effect = [readme_page(1), readme_page(2)]
            self.assertIn("跳过 2 条", self.run_review(readme=True))
        self.assertEqual(self.results()["labels"], {"L": 1})
        self.assertIn("待模型判断 1 个", self.run_review(status=True))
        self.assertIn("未调用模型", self.run_review(readme=True))
        item, = web.Library(self.root).feed({"q": "New description"})["items"]
        self.assertEqual(item["level"], "导语")

    def test_batching_limits_and_duplicate_feeds_share_a_read(self):
        self.record(repo(1), repo(2), repo(3))
        self.record(repo(1), feed="trending")
        with (patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex", side_effect=answer) as ai):
            self.run_review()
            net.return_value.get.side_effect = [readme_page(1), readme_page(2, "大" * 40000), readme_page(3)]
            ai.reset_mock()
            self.run_review(readme=True, limit=1)
            self.assertEqual(net.return_value.get.call_count, 1)
            self.assertEqual(ai.call_count, 1)
            self.assertEqual(ai.call_args.args[0]["items"][0]["sources"], ["github-search", "trending"])
            self.run_review(readme=True)
            self.assertEqual(net.return_value.get.call_count, 3)
            self.assertEqual(ai.call_count, 3)
            self.assertEqual(web.Library(self.root).feed(dict(level="全文"))["matched"], 4)
            self.record(repo(3, stars=9000))
            self.assertIn("未调用模型", self.run_review(readme=True))

    def test_an_oversize_readme_does_not_block_neighbours_or_discard_its_first_pass(self):
        self.record(repo(1), repo(2), repo(3))
        with (patch("my_ai_news.http.Client") as net, patch.object(brief_clients, "codex", side_effect=answer) as ai):
            self.run_review()
            ai.reset_mock()
            net.return_value.get.side_effect = [readme_page(1), readme_page(2, "大" * 40000), readme_page(3)]
            with patch.object(github_review.agent_files, "MAX_BYTES", 25000), \
                    self.assertRaisesRegex(brief_clients.InvalidItems, "README 超过单次任务上限"):
                self.run_review(readme=True)
            self.assertEqual(sum(len(call.args[0]["items"]) for call in ai.call_args_list), 2)
            self.assertIn("已按 README 复核 2 条，未完成 1 条", self.run_review(readme=True, status=True))
            self.record(repo(4))
            self.run_review()
            net.return_value.get.side_effect = [readme_page(4)]
            with patch.object(github_review.agent_files, "MAX_BYTES", 25000), \
                    self.assertRaisesRegex(brief_clients.InvalidItems, "README 超过单次任务上限"):
                self.run_review(readme=True, limit=1)
            self.assertIn("已按 README 复核 3 条，未完成 1 条", self.run_review(readme=True, status=True))
            self.assertIn("已按 README 复核 4 条", self.run_review(readme=True))
            self.assertEqual(net.return_value.get.call_count, 4)

    def test_opt_in_cli_and_private_reader_selection(self):
        self.record(repo(1))
        with (patch("my_ai_news.http.Client") as net, patch.object(gather, "gather", return_value=0) as collect,
              patch.object(brief_clients, "codex", side_effect=answer) as read):
            self.assertEqual(self.cli("gather", "--channel", "github", "--readme")[0], 1)
            collect.assert_not_called()
            net.return_value.get.return_value = readme_page(1)
            code, log = self.cli("gather", "--channel", "github", "--review", "--readme", "--client", "codex")
            self.assertEqual(code, 0, log)
            self.assertIn("已按 README 复核 1 条", log)
            self.assertEqual(read.call_count, 2)
            self.assertEqual(net.return_value.get.call_count, 1)
            with (patch.object(state, "DEFAULT_DIR", self.root),
                  patch.object(brief_clients, "local_reader", return_value=Path("/test/reader")) as lookup,
                  patch.object(brief_clients, "local", side_effect=ValueError("读取失败"))):
                with self.assertRaisesRegex(ValueError, "读取失败"):
                    self.run_review(readme=True, recheck=["Example/tool1"])
                lookup.assert_called_once_with("github-readme")
                self.assertEqual(read.call_count, 2)
