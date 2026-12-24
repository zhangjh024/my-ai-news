"""Offline incremental reader tests. No network, login or real model process."""
import argparse
import fcntl
import json
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import brief_clients, briefs, gather, news_text, reader_zh, web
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
        # The WeChat article waits for wechat-review, which reads it whole.
        self.assertIn("新增 6 条，素材变化 1 条", self.invoke("status"))
        self.invoke("export")
        task = self.load_task()
        self.assertIn("没有相关专业背景", task["instructions"])
        self.assertNotIn("{{文章内容}}", task["instructions"])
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
        self.assertIn("未调用模型", self.invoke("export"))
        self.assertFalse(self.task.exists())
        library = web.Library(self.root)
        self.assertEqual(library.feed({"briefs": "1"})["total"], 7)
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
        self.insert("v2ex")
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
        self.insert("hn")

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

    def test_wechat_is_left_to_wechat_review_and_others_keep_the_general_model_and_truncation(self):
        self.invoke("init")
        self.news("甲" * 3500)
        self.wechat("乙" * 3500)
        with patch.object(brief_clients, "codex", side_effect=answer) as call:
            self.invoke("run")
            task, model, effort = call.call_args.args
            self.assertEqual((model, effort), ("gpt-6.3-astra", "medium"))
            self.assertEqual(len(task["items"]), 1)
            self.assertTrue(task["items"][0]["truncated"])
            self.assertEqual(task["items"][0]["text"], "甲" * 2000)
            self.assertIn("未调用模型", self.invoke("run"))
            self.assertEqual(call.call_count, 1)
        self.assertIn("新增 0 条，素材变化 0 条", self.invoke("status"))
        self.assertEqual(len(reader_zh.read_briefs(self.root)), 1)
        for action in ("status", "run", "export"):
            with self.assertRaisesRegex(ValueError, "wechat-review"):
                self.invoke(action, "--channel", "wechat")
        self.process.assert_not_called()
