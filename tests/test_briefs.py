"""Offline incremental reader tests. No network, login or real model process."""
import argparse
import fcntl
import json
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import brief_clients, briefs, gather, news_text, reader_zh, web, wechat_briefs
from my_ai_news.state import database

WHEN = "2026-01-02T07:00:00+00:00"
URL = "https://example.org/story"


def answer(task, *settings):
    return {"items": [dict(id=row["id"], title_zh="标题" + str(i), summary_zh="新增材料。")
                      for i, row in enumerate(task["items"])]}


class BriefTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.cache = self.root / reader_zh.BRIEFS
        self.baseline = self.root / briefs.BASELINE
        self.task = self.root / briefs.TASK
        self.result = self.root / "output.json"
        self.parser = argparse.ArgumentParser()
        briefs.add_commands(self.parser.add_subparsers())
        self.process = self.enterContext(patch.object(brief_clients.subprocess, "run", side_effect=AssertionError))
        with database(self.root) as db, db:
            db.executescript(gather._SCHEMA + news_text.SCHEMA)
            db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                       "VALUES ('test',?,'ok',1,'','')", (WHEN,))

    def invoke(self, *args):
        return briefs.execute(self.parser.parse_args(["briefs", *args, "--data-dir", str(self.root)]))

    def insert(self, feed, title="A story", **metrics):
        item = dict(uid="one", title=title, url=URL, published=WHEN, metrics=metrics)
        with database(self.root) as db, db:
            db.execute("INSERT INTO channel_entries VALUES (?, 'one', ?, 1, 1) "
                       "ON CONFLICT(feed,uid) DO UPDATE SET item=excluded.item", (feed, json.dumps(item)))

    def news(self, body):
        with database(self.root) as db, db:
            db.execute("INSERT INTO news_articles(key,site,url,first_seen,read_at,via,level,title,body) "
                       "VALUES ('n','bbc',?,?,?,'feed','全文','Old article',?) "
                       "ON CONFLICT(key) DO UPDATE SET body=excluded.body", (URL, WHEN, WHEN, body))

    def load_task(self):
        return json.loads(self.task.read_text())

    def write_result(self, output):
        self.result.write_text(json.dumps(output))

    def apply(self):
        return self.invoke("import", str(self.result), "--model", "测试模型")

    def test_no_agent_for_twelve_identical_collections_or_heat_only(self):
        self.insert("reddit/example", comments=1)
        self.news("Old")
        with self.assertRaisesRegex(ValueError, "init"):
            self.invoke("run")
        self.invoke("init")
        before = self.baseline.read_bytes()
        for n in range(12):
            self.insert("reddit/example", comments=2 + n, rank=n)
            self.assertIn("未调用模型", self.invoke("run"))
        self.assertIn("未调用模型", self.invoke("export"))
        self.assertFalse(self.task.exists())
        self.assertFalse(self.cache.exists())
        self.assertEqual(self.baseline.read_bytes(), before)
        self.process.assert_not_called()

    def test_shared_reader_scope_new_and_revised_including_separate_news(self):
        self.news("Old")
        self.invoke("init")
        self.news("Revised text")
        for feed in ("wechat/测试", "x/test", "jike/测试", "producthunt", "models", "trending", "papers"):
            self.insert(feed, listed="2026-01-02", observed=WHEN)
        for feed in ("arena", "skills", "terminal-bench"):
            self.insert(feed, title="已暂停的榜单", origin="org/tools")
        with database(self.root) as db, db:
            item = dict(title="Research paper", tags=[], url=URL, published="", summary="2026")
            db.execute("INSERT INTO entries VALUES ('google-publications','same',?,'x',?,?,?)",
                       (URL, json.dumps(item), WHEN, WHEN))
            db.execute("INSERT INTO channel_bodies VALUES ('jike/测试','one',?,1)", ("长帖" * 1500,))
        original = (self.root / "news.sqlite3").read_bytes()
        self.assertIn("未覆盖", self.invoke("init"))
        self.assertIn("新增 7 条，素材变化 1 条", self.invoke("status"))
        self.invoke("export")
        task = self.load_task()
        self.assertIn("没有相关专业背景", task["instructions"])
        self.assertNotIn("{{文章内容}}", task["instructions"])
        # General and WeChat tasks must not share an editing prompt.
        self.assertEqual(len(task["items"]), 7)
        self.assertEqual(len({r["id"] for r in task["items"]}), 7)
        self.assertFalse(any("每日论文" in r["source"] for r in task["items"]))
        self.assertNotIn("已暂停的榜单", {r["title"] for r in task["items"]})
        self.assertFalse(any(r["source"].startswith("公众号") for r in task["items"]))
        post, = [r for r in task["items"] if r.get("truncated")]
        self.assertEqual(post["title"], "")
        self.assertEqual(len(post["text"]), 2000)
        self.assertIn("未重复处理", self.invoke("run"))
        self.write_result(answer(task))
        self.assertIn("已写入 7 条", self.apply())
        self.invoke("export")
        task = self.load_task()
        self.assertEqual(len(task["items"]), 1)
        self.assertEqual(task["instructions"], wechat_briefs.PROMPT.read_text().strip())
        self.write_result(answer(task))
        self.assertIn("已写入 1 条", self.apply())
        library = web.Library(self.root)
        self.assertEqual(library.feed({"briefs": "1"})["total"], 8)
        official, = library.feed({"source": "@official"})["items"]
        self.assertEqual(official["brief"]["kind"], "书目信息")
        self.assertIn("未调用模型", self.invoke("run"))
        self.assertEqual((self.root / "news.sqlite3").read_bytes(), original)
        self.assertFalse((self.root / "screened.sqlite3").exists())
        self.process.assert_not_called()

    def test_manual_run_batches_skip_cached_and_ignore_repeat(self):
        self.news("Story")
        item, = web.Library(self.root).entries.values()
        existing = {item.info["id"]: dict(digest=reader_zh.brief_digest(item.detail), title_zh="原有",
                                        summary_zh="原有概括", model="原模型")}
        self.cache.write_text(json.dumps(existing))
        self.invoke("init")
        self.insert("linuxdo")
        self.insert("wechat/test")
        with patch.object(brief_clients, "codex", side_effect=answer) as call:
            self.assertIn("另有 1 条", self.invoke("run", "--limit", "1"))
            self.assertIn("已写入 1 条", self.invoke("run"))
            self.assertIn("未调用模型", self.invoke("run"))
            self.assertEqual(call.call_count, 2)
        self.assertEqual(json.loads(self.cache.read_text())[item.info["id"]], existing[item.info["id"]])
        self.news("Later correction")
        self.assertIn("新增 0 条，素材变化 1 条", self.invoke("status"))
        self.invoke("export")
        row, = self.load_task()["items"]
        self.assertEqual(row["text"], "Later correction")
        self.assertNotIn("原有概括", self.task.read_text())

    def test_changed_during_processing_only_current_item_applied(self):
        self.invoke("init")
        self.news("Version 1")
        self.insert("hn")
        self.invoke("export")
        old = answer(self.load_task())
        self.news("Version 2")
        self.write_result(old)
        self.assertIn("已写入 1 条", self.apply())
        self.invoke("export")
        post, = self.load_task()["items"]
        self.assertEqual(post["text"], "Version 2")
        self.assertNotIn(post["id"], [r["id"] for r in old["items"]])

    def test_preexisting_stale_brief_is_not_a_backfill_but_later_revisions_count(self):
        self.news("Original")
        item, = web.Library(self.root).entries.values()
        old = {item.info["id"]: dict(digest=reader_zh.brief_digest(item.detail), title_zh="原有",
                                    summary_zh="原有概括", model="原模型")}
        self.cache.write_text(json.dumps(old))
        self.news("Already changed before initialization")
        self.invoke("init")
        self.assertIn("未调用模型", self.invoke("run"))
        self.assertEqual(json.loads(self.cache.read_text()), old)
        self.news("New correction")
        with patch.object(brief_clients, "codex", side_effect=answer):
            self.assertIn("已写入 1 条", self.invoke("run"))
        self.news("Already changed before initialization")
        self.assertIn("素材变化 1 条", self.invoke("status"))
        self.process.assert_not_called()

    def test_failure_is_retryable_and_never_erases_previous_title(self):
        self.invoke("init")
        self.news("First")
        with patch.object(brief_clients, "codex", side_effect=answer):
            self.invoke("run")
        previous = self.cache.read_bytes()
        self.news("Second")
        with patch.object(brief_clients, "codex", return_value={"items": []}):
            with self.assertRaisesRegex(ValueError, "数量"):
                self.invoke("run")
        self.assertEqual(previous, self.cache.read_bytes())
        self.assertIn("素材变化 1 条", self.invoke("status"))
        self.assertEqual(web.Library(self.root).feed({"briefs": "1"})["total"], 0)
        self.invoke("export")
        task = self.load_task()
        self.write_result(answer(task))
        task["items"][0]["text"] = "Modified after export"
        self.task.write_text(json.dumps(task))
        with self.assertRaisesRegex(ValueError, "素材"):
            self.apply()
        self.assertEqual(previous, self.cache.read_bytes())

    def test_failed_validation_does_not_mark_work_done_or_lose_export(self):
        self.invoke("init")
        self.insert("hn")
        self.insert("v2ex")
        self.invoke("export")
        a, b = answer(self.load_task())["items"]
        for rows in ([a], [a, a], [b, a], [a, dict(b, title_zh="")], [a, dict(b, extra=True)]):
            self.write_result({"items": rows})
            with self.assertRaises(ValueError):
                self.apply()
            self.assertTrue(self.task.exists())
            self.assertFalse(self.cache.exists())
        self.invoke("cancel")
        self.assertIn("新增 2 条", self.invoke("status"))
        self.process.assert_not_called()

    def test_no_login_fallback_or_parallel_writers(self):
        self.invoke("init")
        self.insert("hn")
        with (self.root / ".reader-briefs.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ValueError, "在运行"):
                self.invoke("run")
        self.process.assert_not_called()
        self.process.side_effect = [CompletedProcess([], 0, "Logged in using an API key", "")]
        with self.assertRaisesRegex(ValueError, "订阅"):
            self.invoke("run")
        self.assertIn("新增 1 条", self.invoke("status"))
        self.assertFalse(self.cache.exists())

    def test_subscription_runner_only_sends_the_selected_batch(self):
        self.news("Not for export")
        self.invoke("init")
        self.insert("wechat/test")

        def fake(cmd, **kwargs):
            if cmd == ["codex", "login", "status"]:
                return CompletedProcess(cmd, 0, "", "Logged in using ChatGPT")
            self.assertEqual(cmd[:2], ["codex", "exec"])
            self.assertIn('forced_login_method="chatgpt"', cmd)
            schema = json.loads(Path(cmd[cmd.index("--output-schema") + 1]).read_text())
            self.assertEqual(schema["properties"]["items"]["items"]["required"], ["id", "title_zh", "summary_zh"])
            self.assertNotIn("OPENAI_API_KEY", kwargs["env"])
            self.assertNotIn("Not for export", kwargs["input"])
            output = answer(json.loads(kwargs["input"]))
            Path(cmd[cmd.index("-o") + 1]).write_text(json.dumps(output))
            return CompletedProcess(cmd, 0, "", "")

        self.process.side_effect = fake
        with patch.dict(briefs.os.environ, OPENAI_API_KEY="unused"):
            self.assertIn("已写入 1 条", self.invoke("run"))
        self.assertIn("未调用模型", self.invoke("run"))
        self.assertEqual(self.process.call_count, 2)

    def wechat(self, body, feed="wechat/示例", title="原标题", **metrics):
        self.insert(feed, title, **metrics)
        with database(self.root) as db, db:
            db.execute("INSERT INTO channel_bodies VALUES (?,'one',?,1) "
                       "ON CONFLICT(feed,uid) DO UPDATE SET body=excluded.body", (feed, body))

    def test_wechat_full_export_does_not_include_other_sources_or_repeat_after_edit(self):
        self.wechat("初始化之前", "wechat/旧闻")
        self.invoke("init")
        self.news("Other article")
        body = "开头" * 2500 + "末尾有资格限制"
        self.wechat(body)
        self.assertIn("新增 1 条", self.invoke("status", "--channel", "wechat"))
        self.invoke("export", "--channel", "wechat")
        task = self.load_task()
        self.assertIn("普通读者", task["instructions"])
        for kind in ("小说和虚构故事", "新闻合集", "活动预告"):
            self.assertIn(kind, task["instructions"])
        item, = task["items"]
        self.assertEqual(item["text"], body)
        self.assertNotIn("truncated", item)
        self.assertNotIn("Other article", self.task.read_text())
        self.write_result(answer(task))
        self.assertIn("已写入 1 条", self.apply())
        before = self.cache.read_bytes()
        self.wechat(body, views=400)
        for opt in ([], ["--client", "codex"], ["--client", "claude"]):
            self.assertIn("未调用模型", self.invoke("run", "--channel", "wechat", *opt))
        self.assertEqual(before, self.cache.read_bytes())
        self.assertIn("新增 1 条", self.invoke("status"))
        self.wechat(body + "已修改")
        self.assertIn("素材变化 1 条", self.invoke("status", "--channel", "wechat"))
        self.invoke("export", "--channel", "wechat")
        task2 = self.load_task()
        self.assertNotEqual(task2["items"][0]["id"], item["id"])
        self.assertEqual(task2["items"][0]["text"], body + "已修改")
        self.wechat(body + "又变了")
        self.write_result(answer(task2))
        self.assertIn("跳过 1 条", self.apply())
        self.assertEqual(before, self.cache.read_bytes())
        self.process.assert_not_called()

    def test_wechat_batches_are_bounded_and_keep_long_article_whole(self):
        self.invoke("init")
        for n in range(23):
            self.wechat("很短的文章", f"wechat/测试{n}")
        with patch.object(brief_clients, "codex", side_effect=answer) as call:
            self.invoke("run", "--channel", "wechat", "--limit", "21")
            self.assertEqual([len(c.args[0]["items"]) for c in call.call_args_list], [20, 1])
            self.assertEqual(call.call_args.args[1:], ("gpt-6-luna", "low"))
            self.assertIn("新增 2 条", self.invoke("status"))
            self.invoke("run", "--channel", "wechat", "--client", "codex",
                        "--model", "test-model", "--effort", "medium")
            self.assertEqual(call.call_args.args[1:], ("test-model", "medium"))
            body = "长" * 60000
            self.wechat(body + "甲", "wechat/长一")
            self.wechat(body + "乙", "wechat/长二")
            call.reset_mock()
            self.invoke("run", "--channel", "wechat")
            self.assertEqual({c.args[0]["items"][0]["text"] for c in call.call_args_list},
                             {body + "甲", body + "乙"})
            self.assertEqual(call.call_count, 2)
            self.assertIn("新增 0 条，素材变化 0 条", self.invoke("status"))

    def test_wechat_only_title_then_body(self):
        self.invoke("init")
        self.wechat("作者 2026-12-17 16:30 广东\n阅读原文")
        with patch.object(brief_clients, "codex", side_effect=answer):
            self.invoke("run", "--channel", "wechat")
        cached, = reader_zh.read_briefs(self.root).values()
        self.assertEqual(cached["title_zh"], "原标题")
        self.assertIn("正文", cached["summary_zh"])
        self.wechat("作者 2026-12-17 16:30 广东\n已经有了正文。\n阅读原文")
        self.assertIn("素材变化 1 条", self.invoke("status", "--channel", "wechat"))

    def test_wechat_retries_only_omissions_and_wrong_ids(self):
        self.invoke("init")
        for n in range(4):
            self.wechat("正文", f"wechat/{n}")
        original = []

        def missing(task, *settings):
            if original:
                self.assertEqual(task["items"], original[1:3])
                return answer(task)
            original.extend(task["items"])
            rows = answer(task)["items"]
            rows[2]["id"] = "wrong"
            del rows[1]
            return {"items": rows}

        with patch.object(brief_clients, "claude", side_effect=missing) as call:
            self.invoke("run", "--channel", "wechat", "--client", "claude")
            self.assertEqual(call.call_count, 2)
        self.assertEqual(len(reader_zh.read_briefs(self.root)), 4)
        self.assertIn("未调用模型", self.invoke("run"))

    def test_wechat_persistent_failure_keeps_good_rows_for_next_run(self):
        self.invoke("init")
        self.wechat("第一篇")
        self.wechat("第二篇", "wechat/第二")
        def broken(task, *settings):
            output = answer(task)
            output["items"][0]["summary_zh"] = ""
            return output
        with patch.object(brief_clients, "codex", side_effect=broken) as call:
            with self.assertRaisesRegex(ValueError, "补跑后"):
                self.invoke("run", "--channel", "wechat")
            self.assertEqual([len(c.args[0]["items"]) for c in call.call_args_list], [2, 1])
        self.assertEqual(len(reader_zh.read_briefs(self.root)), 1)
        self.assertIn("新增 1 条", self.invoke("status"))

    def test_wechat_claude_structured_subscription_and_no_fallback(self):
        self.invoke("init")
        self.wechat("正文")
        self.news("Other article")
        auth = dict(loggedIn=True, authMethod="claude.ai", subscriptionType="pro", apiProvider="firstParty")

        def fake(cmd, **kwargs):
            self.assertNotIn("ANTHROPIC_API_KEY", kwargs["env"])
            self.assertNotIn("ANTHROPIC_BASE_URL", kwargs["env"])
            if "auth" in cmd:
                return CompletedProcess(cmd, 0, json.dumps(auth), "")
            self.assertEqual(cmd[:6], ["claude", "-p", "--model", "sonnet", "--effort", "high"])
            for flag in ("--restricted", "--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands"):
                self.assertIn(flag, cmd)
            self.assertEqual(cmd[cmd.index("--tools") + 1], "")
            self.assertEqual(json.loads(cmd[cmd.index("--json-schema") + 1]), brief_clients.schema())
            self.assertNotIn("Other article", kwargs["input"])
            value = {"structured_output": answer(json.loads(kwargs["input"]))}
            return CompletedProcess(cmd, 0, json.dumps(value), "")

        self.process.side_effect = fake
        with patch.dict(brief_clients.os.environ, ANTHROPIC_API_KEY="unused", ANTHROPIC_BASE_URL="unused"):
            self.invoke("run", "--channel", "wechat", "--client", "claude")
            self.wechat("更新")
            auth["authMethod"] = "apiKey"
            with self.assertRaisesRegex(ValueError, "订阅"):
                self.invoke("run", "--channel", "wechat", "--client", "claude")
        self.assertEqual(self.process.call_count, 3)
        self.assertEqual(len(reader_zh.read_briefs(self.root)), 1)
        self.assertIn("新增 1 条，素材变化 1 条", self.invoke("status"))

    def test_local_reader_opt_in_and_explicit_clients(self):
        self.invoke("init")
        with (patch("my_ai_news.state.DEFAULT_DIR", self.root),
              patch.object(brief_clients, "local_reader", return_value=Path("/test/reader")) as lookup,
              patch.object(brief_clients, "local") as read):
            self.invoke("run", "--channel", "wechat")
            lookup.assert_not_called()
            self.wechat("第一版")
            read.side_effect = lambda path, task: (answer(task), "示例模型", {"input_tokens": 99, "output_tokens": 11})
            self.assertIn("共 110 token", self.invoke("run", "--channel", "wechat"))
            self.assertEqual(read.call_count, 1)
            self.wechat("第二版")
            with patch.object(brief_clients, "claude", side_effect=answer):
                self.invoke("run", "--channel", "wechat", "--client", "claude")
            lookup.assert_called_once()
            self.wechat("第三版")
            read.side_effect = ValueError("调用失败")
            with self.assertRaisesRegex(ValueError, "调用失败"):
                self.invoke("run", "--channel", "wechat")
            self.assertIn("素材变化 1 条", self.invoke("status"))
        self.process.assert_not_called()

    def test_reordered_wechat_results_are_not_attached_to_the_wrong_story(self):
        self.invoke("init")
        self.wechat("甲")
        self.wechat("乙", "wechat/另一个号")

        def reversed_rows(task, *settings):
            return {"items": answer(task)["items"][::-1]}

        with patch.object(brief_clients, "codex", side_effect=reversed_rows):
            with self.assertRaisesRegex(ValueError, "顺序"):
                self.invoke("run", "--channel", "wechat")
        self.assertFalse(self.cache.exists())
        self.assertIn("新增 2 条", self.invoke("status", "--channel", "wechat"))

    def test_wechat_parallel_failure_and_revision_do_not_repeat_successes(self):
        self.invoke("init")
        for suffix in ("甲", "乙", "丙"):
            self.wechat(suffix, "wechat/" + suffix)

        def read(path, task):
            item, = task["items"]
            if item["text"] == "乙":
                raise ValueError("临时失败")
            if item["text"] == "丙":
                self.wechat("丙的更正", "wechat/丙")
            return answer(task), "示例", {}

        with (patch("my_ai_news.state.DEFAULT_DIR", self.root),
              patch.object(wechat_briefs, "MAX_ARTICLES", 1),
              patch.object(brief_clients, "local_reader", return_value=Path("/test/reader")),
              patch.object(brief_clients, "local", side_effect=read)):
            with self.assertRaisesRegex(ValueError, "临时失败"):
                self.invoke("run", "--channel", "wechat")
        self.assertEqual(len(reader_zh.read_briefs(self.root)), 1)
        self.invoke("export", "--channel", "wechat")
        self.assertEqual({r["text"] for r in self.load_task()["items"]}, {"乙", "丙的更正"})

    def test_wechat_executable_and_offline_task_contract(self):
        self.invoke("init")
        self.wechat("测试文章")
        script = self.root / ".config" / "my-ai-news" / "briefs" / "wechat"
        script.parent.mkdir(parents=True)
        script.write_text("dummy")

        def fake(cmd, **kwargs):
            self.assertEqual(cmd, [str(script)])
            self.assertNotIn("OPENAI_API_KEY", kwargs["env"])
            task = json.loads(kwargs["input"])
            self.assertEqual(task["instructions"], wechat_briefs.PROMPT.read_text().strip())
            output = dict(answer(task), model="测试模型",
                          usage=dict(input_tokens=9, output_tokens=1, estimated_nano_usd=1000))
            return CompletedProcess(cmd, 0, json.dumps(output), "")

        with patch("my_ai_news.state.DEFAULT_DIR", self.root), patch.object(Path, "home", return_value=self.root):
            script.chmod(0o777)
            with self.assertRaisesRegex(ValueError, "可执行"):
                self.invoke("run", "--channel", "wechat")
            self.process.assert_not_called()
            script.chmod(0o700)
            self.process.side_effect = fake
            result = self.invoke("run", "--channel", "wechat")
            self.assertIn("共 10 token", result)
            self.assertIn("$0.000001", result)
            self.invoke("run", "--channel", "wechat")
            self.process.assert_called_once()

    def test_other_sources_still_use_the_general_model_and_truncation(self):
        self.invoke("init")
        self.news("甲" * 3500)
        self.wechat("乙" * 3500)
        with patch.object(brief_clients, "codex", side_effect=answer) as call:
            self.invoke("run")
            task, model, effort = call.call_args.args
            self.assertEqual((model, effort), ("gpt-6.3-astra", "medium"))
            self.assertTrue(task["items"][0]["truncated"])
            self.assertEqual(task["items"][0]["text"], "甲" * 2000)
            self.invoke("run")
            task, model, effort = call.call_args.args
            self.assertEqual((model, effort), ("gpt-6-luna", "low"))
            self.assertEqual(task["items"][0]["text"], "乙" * 3500)
            self.assertNotIn("truncated", task["items"][0])
        with self.assertRaisesRegex(ValueError, "--channel"):
            self.invoke("run", "--client", "claude")
