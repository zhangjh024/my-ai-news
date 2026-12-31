"""Offline runs of the whole-article WeChat reading. No network, login or real model process."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import fcntl
from io import StringIO
import json
import os
from pathlib import Path
import re
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import brief_clients, catalog, judge, news_text, reader_zh, state, web, wechat_review
from my_ai_news.__main__ import main
from my_ai_news.gather import _SCHEMA
from my_ai_news.state import database

NOW = datetime.now(timezone.utc)
SEEN = NOW.isoformat(timespec="seconds")
V4 = catalog.ROOT / "docs/sources/wechat/briefs-v4.txt"


def day(ago):
    return (NOW - timedelta(days=ago)).isoformat(timespec="seconds")


def body(title, size=0):
    """A first sentence that only this article has, and an end the reader can only see in the whole text."""
    return f"测试号 2026-12-20 09:00 北京\n{title}的第一句，上下文 100 万。\n" + "正文" * size + f"\n{title}的最后一句。"


def answer(item, label="V", **changes):
    row = dict(id=item["id"], quote=item["title"] + "的第一句，上下文 100 万。", reason="判断理由", label=label,
               role="转述" if label in ("V", "L") else "", title_zh="中文标题 " + item["title"],
               summary_zh="一句概括 " + item["title"], subjects=[], facts=[], points_to=[], need_more=label == "?")
    return dict(row, **changes)


class WechatReview(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.process = self.enterContext(patch.object(brief_clients.subprocess, "run", side_effect=AssertionError))
        self.claude = self.enterContext(patch.object(brief_clients, "claude", side_effect=self.reply))
        self.codex = self.enterContext(patch.object(brief_clients, "codex", side_effect=self.reply))
        self.lookup = self.enterContext(patch.object(brief_clients, "local_reader", return_value=Path("/test/reader")))
        self.local = self.enterContext(patch.object(brief_clients, "local", side_effect=self.program))
        self.sent, self.tasks, self.answers, self.arrange = [], [], {}, lambda rows: rows
        with database(self.root) as db, db:
            db.executescript(_SCHEMA + news_text.SCHEMA)
            db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                       "VALUES ('test',?,'ok',1,'','')", (SEEN,))

    def add(self, title, ago=1, text=None, feed="wechat/测试号", size=0, **metrics):
        url = "https://mp.weixin.qq.com/s?__biz=a&mid=1&idx=" + re.sub(r"\W+", "-", title)
        item = dict(uid=title, title=title, url=url, published=day(ago), metrics=metrics)
        with database(self.root) as db, db:
            db.execute("INSERT OR REPLACE INTO channel_entries VALUES (?,?,?,1,1)", (feed, title, json.dumps(item)))
            if text != "":
                db.execute("INSERT OR REPLACE INTO channel_bodies VALUES (?,?,?,1)",
                           (feed, title, body(title, size) if text is None else text))
        return judge.item_id(feed, title)

    def rows(self, items):
        self.sent.append([item["title"] for item in items])
        return {"items": self.arrange([self.answers.get(item["title"], answer)(item) for item in items])}

    def reply(self, prompt, model, effort, *, output_schema, timeout):
        self.assertEqual((output_schema, timeout), (wechat_review.OUTPUT, wechat_review.TIMEOUT))
        rules, _, data = prompt.rpartition("\nitems：\n")
        self.assertEqual(rules + "\nitems：", wechat_review.instructions())
        self.tasks.append(json.loads(data))
        return self.rows(self.tasks[-1])

    def program(self, path, task, *, timeout):
        self.assertEqual(set(task), {"instructions", "schema", "items"})
        self.tasks.append(task["items"])
        return self.rows(task["items"]), "示例模型 high", dict(input_tokens=90, output_tokens=10)

    def cli(self, *args, code=0):
        out = StringIO()
        with (patch("sys.argv", ["news", "wechat-review", *args, "--data-dir", str(self.root)]),
              redirect_stdout(out), redirect_stderr(out)):
            self.assertEqual(main(), code, out.getvalue())
        return out.getvalue()

    def stored(self, source="model"):
        with judge.screened(self.root, create=False) as db:
            return {r["title"]: dict(r) for r in db.execute("""
                SELECT j.*, t.title_zh, a.quote, a.mode, a.prompt FROM judgments j
                LEFT JOIN judgment_titles t ON t.judgment_id=j.id
                LEFT JOIN wechat_analysis a ON a.judgment_id=j.id WHERE j.source=? ORDER BY j.id""", (source,))}

    def failures(self):
        with judge.screened(self.root, create=False) as db:
            return [(r["title"], r["attempt"], r["field"]) for r in db.execute(
                "SELECT * FROM wechat_failures ORDER BY id")]

    def brief(self, key, **changes):
        """A title written earlier from the whole article, as the reader's cache holds it."""
        detail = web.Library(self.root).entries[key].detail
        row = dict(digest=reader_zh.brief_digest(detail), title_zh="原有标题", summary_zh="原有概括。",
                   model="gpt-6-luna low · 公众号 v4")
        path = self.root / reader_zh.BRIEFS
        cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        cache[key] = dict(row, **changes)
        path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    def test_status_flags_only_current_marketing_on_an_official_release_without_requeuing(self):
        listing = self.root / "accounts.md"
        link = "https://wechat2rss.xlab.app/feed/" + "1" * 40 + ".xml"
        listing.write_text(f"### 官方号（1 个）\n| 甲 | {link} | 二级 |\n### 媒体\n| 乙 | {link} | 一级 |\n")
        with patch.object(wechat_review.wechat, "LIST", listing):
            for title, name in (("发布新版", "甲"), ("操作教程", "甲"), ("发布旧版", "乙"), ("更新模型", "甲")):
                self.add(title, feed="wechat/" + name)
                if title != "更新模型":
                    self.answers[title] = lambda item: answer(item, "M")
            self.cli("--client", "codex")
            calls, before = self.codex.call_count, self.stored()
            status = self.cli("--status")
            self.assertIn("发布新版", status)
            for title in ("操作教程", "发布旧版", "更新模型"):
                self.assertNotIn(title, status)
            self.cli("--client", "codex")
            self.assertEqual(self.stored(), before)
            self.assertEqual(self.codex.call_count, calls)
            self.add("发布新版", feed="wechat/甲", text="素材已变化")
            self.assertNotIn("发布新版", self.cli("--status"))

    def test_one_named_client_reads_the_whole_article_and_nothing_is_read_twice(self):
        self.add("甲", size=3000)
        text = self.cli(code=1)
        for name in ("claude", "codex", "local", "--status"):
            self.assertIn(name, text)
        text = self.cli("--client", "claude")
        self.assertEqual(self.claude.call_args.args[1:], ("claude-sonnet-5-6", "high"))
        item, = self.tasks[0]
        # Nothing is cut at 2,000 characters, and the end of the article is there.
        self.assertGreater(len(item["text"]), 6000)
        self.assertTrue(item["text"].endswith("甲的最后一句。"))
        self.assertEqual(set(item), {"id", "source", "title", "published", "url", "text"})
        self.assertEqual(item["source"], "公众号 · 测试号")
        self.assertIn("本次判断：有价值 1", text)
        row = self.stored()["甲"]
        self.assertEqual({k: row[k] for k in ("label", "role", "title_zh", "what", "reason", "quote", "mode", "prompt",
                                              "judge", "standard", "level", "channel", "need_more")},
                         dict(label="V", role="转述", title_zh="中文标题 甲", what="一句概括 甲", reason="判断理由",
                              quote="甲的第一句，上下文 100 万。", mode="全部", prompt="review-v2",
                              judge="claude-sonnet-5-6 high · 公众号 review-v2", standard=judge.standard(),
                              level="全文", channel="wechat", need_more=0))
        # Whichever client comes next, a settled article is not read again.
        for client in ("codex", "local", "claude"):
            self.assertIn("未调用模型", self.cli("--client", client))
        self.codex.assert_not_called()
        self.local.assert_not_called()
        self.add("乙")
        self.cli("--client", "codex")
        self.assertEqual(self.codex.call_args.args[1:], ("gpt-6-luna", "high"))
        self.add("丙")
        text = self.cli("--client", "local")
        self.lookup.assert_called_once_with("wechat-review")
        self.assertEqual(self.local.call_args.kwargs, dict(timeout=wechat_review.TIMEOUT))
        self.assertIn("输入 90、输出 10，共 100 token", text)
        self.add("丁")
        self.cli("--client", "codex", "--model", "other-model", "--effort", "medium")
        self.assertEqual(self.codex.call_args.args[1:], ("other-model", "medium"))
        self.assertEqual(self.sent, [["甲"], ["乙"], ["丙"], ["丁"]])
        self.assertEqual({t: r["judge"] for t, r in self.stored().items()}, {
            "甲": "claude-sonnet-5-6 high · 公众号 review-v2", "乙": "gpt-6-luna high · 公众号 review-v2",
            "丙": "示例模型 high · 公众号 review-v2", "丁": "other-model medium · 公众号 review-v2"})
        self.assertEqual(self.claude.call_count, 1)
        self.process.assert_not_called()

    def test_the_named_client_failing_stops_the_run_and_no_other_is_tried(self):
        self.add("甲")
        self.claude.side_effect = ValueError("Claude Code 未完成，未更新缓存")
        text = self.cli("--client", "claude", code=1)
        self.assertIn("Claude Code 未完成", text)
        self.assertIn("未完成条目下次继续", text)
        self.codex.assert_not_called()
        self.local.assert_not_called()
        self.lookup.assert_not_called()
        self.assertEqual(self.stored(), {})
        self.assertEqual(self.failures(), [("甲", 0, "client")])
        self.assertIn("调用失败 · Claude Code 未完成", self.cli("--failures"))
        self.lookup.return_value = None
        self.assertIn("没有安装本机公众号处理程序", self.cli("--client", "local", code=1))
        self.local.assert_not_called()
        # The article is still waiting, and the next run of the same command takes it up again.
        self.claude.side_effect = self.reply
        self.cli("--client", "claude")
        self.assertEqual(set(self.stored()), {"甲"})
        for options in (["--client", "local", "--model", "x"], ["--client", "claude", "--model", "bad name"],
                        ["--status", "--client", "codex"], ["--export", "--model", "x"], ["--limit", "0", "--status"]):
            self.cli(*options, code=1)
        self.assertEqual(self.claude.call_count, 2)

    def test_a_bad_quote_does_not_stop_the_daily_client_even_when_the_limit_leaves_more_articles(self):
        self.add("Codex 未完成")
        self.add("第二篇", ago=2)
        self.answers["Codex 未完成"] = lambda item: answer(item, quote="引文不在原文里")
        usage = self.root / "usage.jsonl"
        with patch.dict(os.environ, MY_AI_NEWS_USAGE=str(usage)):
            text = self.cli("--client", "codex", "--limit", "1", code=1)
        self.assertIn("还有 1 篇没处理", text)
        self.assertIn("没通过校验：Codex 未完成", text)
        records = [json.loads(line) for line in usage.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(records[-1]["review_failure"], "partial")
        self.assertEqual(sum(r.get("calls", 0) for r in records), 2)
        self.assertEqual(sum(r.get("held_by_limit", 0) for r in records), 1)

        # One slot should now go to the untried article, even though it's older.
        self.cli("--client", "codex", "--limit", "1")
        self.assertEqual(self.sent[-1], ["第二篇"])
        self.answers.clear()
        self.cli("--client", "codex", "--limit", "1")
        self.assertEqual(self.sent[-1], ["Codex 未完成"])
        self.assertEqual(len(self.stored()), 2)

    def test_limited_review_rotates_only_past_repeated_failures_of_the_same_material(self):
        self.add("甲")
        self.add("乙", ago=2)
        self.answers["甲"] = lambda item: answer(item, quote="不存在的原文")
        self.cli("--client", "codex", "--limit", "1", code=1)
        self.add("甲", text=body("甲") + "已更新。")
        self.answers.clear()
        self.codex.side_effect = ValueError("Codex 未完成，退出码 1")
        error = self.cli("--client", "codex", "--limit", "1", code=1)
        self.assertIn("Codex 未完成", error.splitlines()[-1])
        self.codex.side_effect = self.reply
        self.cli("--client", "codex", "--limit", "1")
        self.assertEqual(self.sent[-1], ["甲"])

    def test_limited_review_progresses_after_one_article_exceeded_the_size_limit(self):
        self.add("超长", size=20000)
        self.add("短文", ago=2)
        with patch.object(wechat_review.agent_files, "MAX_BYTES", 30_000):
            self.cli("--client", "codex", "--limit", "1", code=1)
            self.assertEqual(self.sent, [])
            self.cli("--client", "codex", "--limit", "1")
            self.assertEqual(self.sent, [["短文"]])
        self.cli("--client", "codex")
        self.assertEqual(self.sent[-1], ["超长"])

    def test_cached_brief_uses_the_readers_exact_body_even_if_another_feed_is_damaged(self):
        original = body("旧文", 1400) + " \n"
        key = self.add("旧文", text=original)
        self.brief(key)
        path = self.root / reader_zh.BRIEFS
        before = path.read_bytes()
        with database(self.root) as db, db:
            db.execute("INSERT INTO channel_entries VALUES ('hn','unrelated','{',1,1)")
        job, = wechat_review._plan(self.root).jobs
        self.assertEqual(job.mode, "只补判断")
        self.assertEqual(job.item()["title_zh"], "原有标题")
        self.assertEqual(job.item()["text"], original.strip())
        for changed in (original.strip(), original[:-5] + "末尾已改。"):
            with self.subTest(end=changed[-12:]):
                with database(self.root) as db, db:
                    db.execute("UPDATE channel_bodies SET body=?", (changed,))
                job, = wechat_review._plan(self.root).jobs
                self.assertEqual(job.mode, "全部")
                self.assertNotIn("title_zh", job.item())
        self.assertEqual(path.read_bytes(), before)

    def test_an_article_that_already_has_a_title_only_gets_its_judgment(self):
        old = self.add("旧文", ago=3)
        self.add("新文", ago=1)
        self.add("更旧的文章", ago=50)
        changed = self.add("改过的旧文", ago=40)
        far = self.add("范围外的旧文", ago=40)
        for key in (old, changed, far):
            self.brief(key)
        self.add("改过的旧文", ago=40, text=body("改过的旧文") + "后来补了一句。")
        cache = (self.root / reader_zh.BRIEFS).read_bytes()
        self.answers["旧文"] = lambda item: answer(item, "L", title_zh="不该采用的标题", summary_zh="不该采用的概括")
        text = self.cli("--status")
        # The range decides what is read, whether or not an article already has a title.
        self.assertIn("共 2 篇。已处理 0，待处理 2（一次写完 1，只补判断 1）", text)
        self.assertIn("范围外还有 3 篇从没处理过，其中 2 篇已有标题、只差判断", text)
        self.assertFalse((self.root / "screened.sqlite3").exists())
        # New articles first, so a small --limit goes to what has no title yet.
        self.assertEqual([job.m.title for job in wechat_review._plan(self.root).jobs], ["新文", "旧文"])
        self.cli("--client", "codex")
        # The two kinds never share a batch. Batches run side by side, so their order of arrival is not fixed.
        self.assertEqual(sorted(self.sent), [["新文"], ["旧文"]])
        new, kept = (next(batch[0] for batch in self.tasks if batch[0]["title"] == title) for title in ("新文", "旧文"))
        self.assertNotIn("title_zh", new)
        self.assertEqual((kept["title_zh"], kept["summary_zh"]), ("原有标题", "原有概括。"))
        self.assertTrue(kept["text"].endswith("旧文的最后一句。"))
        rows = self.stored()
        self.assertEqual({k: rows["旧文"][k] for k in ("label", "title_zh", "what", "mode")},
                         dict(label="L", title_zh="原有标题", what="原有概括。", mode="只补判断"))
        self.assertEqual(rows["新文"]["mode"], "全部")
        self.assertEqual((self.root / reader_zh.BRIEFS).read_bytes(), cache)
        library = web.Library(self.root)
        shown = {e.info["title"]: e for e in library.entries.values()}
        self.assertEqual(shown["旧文"].info["brief"], dict(title_zh="原有标题", summary_zh="原有概括。",
                                                         model="gpt-6-luna low · 公众号 v4"))
        self.assertEqual((shown["旧文"].info["label"], shown["旧文"].detail["review"]["quote"]),
                         ("L", "旧文的第一句，上下文 100 万。"))
        self.assertEqual(shown["新文"].info["brief"], dict(title_zh="中文标题 新文", summary_zh="一句概括 新文",
                                                         model="gpt-6-luna high · 公众号 review-v2"))
        self.assertTrue(shown["新文"].detail["review"]["whole"])
        for title in ("更旧的文章", "改过的旧文", "范围外的旧文"):
            self.assertEqual(shown[title].info["state"], "待判断")
        self.assertIn("未调用模型", self.cli("--client", "codex"))
        # A wider range takes in the rest. The stale title is not kept, so that article is written afresh.
        self.cli("--client", "codex", "--since", (NOW - timedelta(days=60)).date().isoformat())
        self.assertEqual(sorted(sorted(batch) for batch in self.sent[2:]), [["改过的旧文", "更旧的文章"], ["范围外的旧文"]])
        rows = self.stored()
        self.assertEqual(rows["改过的旧文"]["title_zh"], "中文标题 改过的旧文")
        self.assertEqual((rows["范围外的旧文"]["title_zh"], rows["范围外的旧文"]["mode"]), ("原有标题", "只补判断"))
        self.assertEqual((self.root / reader_zh.BRIEFS).read_bytes(), cache)

    def test_in_flight_collection_leaves_a_short_tail_for_later_even_with_a_byte_boundary(self):
        for n in range(9):
            self.add(f"例子{n}")
        usage = self.root / "log"
        with patch.dict(os.environ, MY_AI_NEWS_FULL_BATCHES="1", MY_AI_NEWS_USAGE=str(usage)):
            self.cli("--client", "codex")
            self.assertEqual(list(map(len, self.sent)), [8])
            self.assertIn("未调用模型", self.cli("--client", "codex"))
            self.add("另一篇")
            with patch.object(wechat_review, "BATCH_BYTES", 1):
                self.cli("--client", "codex")
            self.assertEqual(list(map(len, self.sent)), [8, 1])
        self.assertEqual(sum(json.loads(s).get("streamed", 0) for s in usage.read_text().splitlines()), 9)
        self.cli("--client", "codex")
        self.assertEqual(len(self.stored()), 10)
        self.assertEqual(list(map(len, self.sent)), [8, 1, 1])

    def test_batches_are_bounded_and_a_long_article_goes_alone_and_whole(self):
        for n in range(11):
            self.add(f"短文{n}", ago=1)
        self.add("长文一", ago=2, size=20000)
        self.add("长文二", ago=2, size=20000)
        self.add("中等一", ago=3, size=10000)
        self.add("中等二", ago=3, size=10000)
        text = self.cli("--client", "local", "--limit", "14")
        self.assertIn("还有 1 篇没处理", text)
        self.assertEqual(sorted(len(batch) for batch in self.sent), [1, 1, 1, 3, 8])
        whole = {item["title"]: item["text"] for batch in self.tasks for item in batch}
        long = [title for title in whole if not title.startswith("短文")]
        self.assertEqual(len(long), 3)
        for title in long:
            self.assertTrue(whole[title].endswith(title + "的最后一句。"))
        self.assertEqual(len(whole["长文一"]), len(body("长文一", 20000)))
        self.assertTrue(all(len(json.dumps(batch, ensure_ascii=False).encode()) <= wechat_review.BATCH_BYTES
                            or len(batch) == 1 for batch in self.tasks))
        self.cli("--client", "local")
        self.assertEqual(self.sent[-1], [({"中等一", "中等二"} - set(long)).pop()])
        self.assertEqual(len(self.stored()), 15)
        with patch.object(wechat_review.agent_files, "MAX_BYTES", 30_000):
            self.add("超长", size=20000)
            text = self.cli("--client", "local", code=1)
        self.assertIn("太长没有送出：超长", text)
        self.assertEqual(self.failures(), [("超长", 0, "text")])
        self.assertEqual(len(self.sent), 6)

    def test_only_new_and_changed_articles_are_read(self):
        key = self.add("甲", size=1500)
        self.cli("--client", "claude")
        self.add("甲", size=1500, views=900)  # Collected again with nothing but a counter changed.
        self.assertIn("未调用模型", self.cli("--client", "claude"))
        # One character, far past the first 2,000, is a different article to judge.
        self.add("甲", text=body("甲", 1500).replace("甲的最后一句", "甲的最后一句改了"))
        entry = web.Library(self.root).entries[key]
        self.assertEqual((entry.info["state"], entry.detail["review"]["stale"]), ("待重判", True))
        self.assertIn("待处理 1（一次写完 1，只补判断 0）", self.cli("--status"))
        self.cli("--client", "codex")
        self.assertEqual(self.sent, [["甲"], ["甲"]])
        with judge.screened(self.root, create=False) as db:
            kept = db.execute("SELECT count(*), count(DISTINCT material) FROM judgments").fetchone()
        self.assertEqual(tuple(kept), (2, 2))
        entry = web.Library(self.root).entries[key]
        self.assertEqual((entry.info["state"], entry.detail["review"]["judge"]),
                         ("已判断", "gpt-6-luna high · 公众号 review-v2"))
        # A person's verdict settles an article for good.
        self.add("乙")
        with state.read_database(self.root) as raw:
            second = next(m for m in judge.materials(raw, [], "0001-01-01", "9999-12-31", ["wechat"]) if m.title == "乙")
        with judge.screened(self.root) as db, db:
            judge._store(db, judge._snapshot(second), judge.standard(), "human", "用户", SEEN, None, dict(
                label="M", role="", subjects=[], what="", facts=[], points_to=[], need_more=False, reason="软文"))
        self.assertIn("未调用模型", self.cli("--client", "codex"))
        self.assertEqual(len(self.sent), 2)

    def test_refused_rows_are_retried_once_recorded_and_wait_for_the_next_run(self):
        for title in ("甲", "乙", "丙", "丁"):
            self.add(title)
        self.answers["乙"] = lambda item: answer(item, quote="丙的第一句，上下文 100 万。")  # Another article's sentence.
        self.answers["丁"] = lambda item: answer(item, title_zh="No Chinese at all")
        first = []

        def drop(rows):
            if not first:
                first.extend(rows)
                return [row for row in rows[::-1] if "丙" not in row["title_zh"]]  # Reordered, and one left out.
            return rows

        self.arrange = drop
        text = self.cli("--client", "claude", code=1)
        self.assertEqual([sorted(batch) for batch in self.sent], [["丁", "丙", "乙", "甲"], ["丁", "丙", "乙"]])
        self.assertEqual(set(self.stored()), {"甲", "丙"})
        self.assertIn("没通过校验：乙", text)
        self.assertIn("依据在素材里找不到", text)
        self.assertIn("没通过校验：丁", text)
        self.assertEqual(sorted(self.failures()), [("丁", 1, "title_zh"), ("丁", 2, "title_zh"), ("丙", 1, "id"),
                                                   ("乙", 1, "judgment"), ("乙", 2, "judgment")])
        listed = self.cli("--failures")
        self.assertIn("失败 5 次", listed)
        self.assertIn("第 2 次 · title_zh · 应为一行中文，100 字以内", listed)
        self.assertIn("失败记录 5 次", self.cli("--status"))
        # Only what failed is asked again, with whichever client is named next.
        self.answers.clear()
        with patch.dict(os.environ, MY_AI_NEWS_REVIEW_WINDOW="2000-01-01"):
            self.assertIn("未调用模型", self.cli("--client", "codex"))
            self.assertEqual(len(self.stored()), 2)
        self.cli("--client", "codex")
        self.assertEqual(sorted(self.sent[-1]), ["丁", "乙"])
        self.assertEqual(len(self.stored()), 4)
        self.assertIn("失败 5 次", self.cli("--failures"))  # The history stays.

    def test_every_field_is_checked_against_the_article_it_belongs_to(self):
        self.add("甲", text=body("甲") + "\n详情见 https://acme.example/model-x 。")
        with state.read_database(self.root) as raw:
            m, = judge.materials(raw, [], "0001-01-01", "9999-12-31", ["wechat"])
        job = wechat_review.Job(m)
        item = job.item()
        self.assertEqual(item["links"], ["https://acme.example/model-x"])
        good = answer(item, subjects=["测试号"], points_to=[m.url, "https://acme.example/model-x"],
                      facts=[dict(fact="上下文 100 万", quote="甲的第一句，上下文  100 万")],
                      quote="甲的第一句，上下文 100 万")
        checked, quote = wechat_review._check(job, good)
        self.assertEqual((checked["what"], checked["title_zh"], quote), ("一句概括 甲", "中文标题 甲", "甲的第一句，上下文 100 万"))
        # A reader that drops the spaces around Latin words or digits, or retypes a comma, still copied the
        # article. What is stored is the article's own spelling.
        loose = dict(good, quote="甲的第一句,上下文100万", subjects=["测 试 号"],
                     facts=[dict(fact="上下文 100 万", quote="上下文100万。 甲的最后一句")])
        checked, quote = wechat_review._check(job, loose)
        # judge keeps a quote on one line, so the line break inside the article's span becomes a space.
        self.assertEqual((quote, checked["subjects"], checked["facts"][0]["quote"]),
                         ("甲的第一句，上下文 100 万", ["测试号"], "上下文 100 万。 甲的最后一句"))
        for field, change in (("quote", dict(quote="")), ("quote", dict(quote="字" * 301)),
                              ("judgment", dict(quote="别的文章里的话")), ("id", dict(id="0" * 12 + "." + "0" * 16)),
                              ("title_zh", dict(title_zh="标" * 101)), ("title_zh", dict(title_zh="两行\n标题")),
                              ("summary_zh", dict(summary_zh="")), ("summary_zh", dict(summary_zh="概" * 201)),
                              ("judgment", dict(label="X")), ("judgment", dict(label="V", role="")),
                              ("judgment", dict(label="?", need_more=False)), ("judgment", dict(subjects=["Globex"])),
                              ("judgment", dict(points_to=["https://evil.example/"])),
                              ("judgment", dict(facts=[dict(fact="上下文 300 万", quote="上下文 300 万")])),
                              ("judgment", dict(reason="")), ("judgment", dict(subjects="测试号")),
                              ("result", dict(extra=1))):
            with self.assertRaises(brief_clients.InvalidOutput, msg=change) as caught:
                wechat_review._check(job, dict(good, **change))
            self.assertEqual(caught.exception.field, field, change)
        self.assertEqual(set(good), set(wechat_review.ROW["properties"]))

    def test_only_an_exact_overlong_citation_can_use_the_publishers_main_title(self):
        title = "An Open Library: " + "A long subtitle " * 5 + "for small models"
        short = "B: " + "x" * 77
        other = "Something else: " + "y" * 90
        self.add("甲", text=body("甲") + f"\n论文标题：{title}\n书名：{short}\n正文：{other}")
        job, = wechat_review._plan(self.root).jobs
        original = answer(job.item(), subjects=["测试号", title, short])
        checked, _ = wechat_review._check(job, original)
        self.assertEqual(checked["subjects"], ["测试号", "An Open Library", short])
        self.assertEqual(original["subjects"][1], title)
        for suspect in (title[:-2], title + "!", other, "", 5, None):
            with self.subTest(suspect=suspect), self.assertRaises(brief_clients.InvalidOutput):
                wechat_review._check(job, dict(original, subjects=[suspect]))
        with self.assertRaises(brief_clients.InvalidOutput):
            wechat_review._check(job, dict(original, quote="原文没有这句"))

    def test_title_on_a_line_before_a_paper_link_must_be_complete(self):
        title = "On Learning: " + "A long subtitle " * 5 + "for small models"
        link = "https://arxiv.org/pdf/2611.37168"
        for name, text in (("正例", title + "\n" + link), ("句中", "介绍 " + title + "\n" + link),
                           ("无关网址", title + "\nhttps://example.org/abs/2611.37168"),
                           ("夹有说明", title + "\n链接\n" + link)):
            self.add(name, text=body(name) + "\n" + text)
        jobs = {j.m.title: j for j in wechat_review._plan(self.root).jobs}
        self.assertEqual(set(jobs), {"正例", "句中", "无关网址", "夹有说明"})
        for name, job in jobs.items():
            row = answer(job.item(), subjects=[title])
            if name == "正例":
                self.assertEqual(wechat_review._check(job, row)[0]["subjects"], ["On Learning"])
                row["subjects"] = [title[:-1]]
            with self.subTest(name=name), self.assertRaises(brief_clients.InvalidOutput):
                wechat_review._check(job, row)

    def test_an_article_without_text_is_recorded_by_rule_until_its_text_arrives(self):
        self.add("只有图", text="作者 2026-12-17 16:30 广东\n阅读原文")
        self.add("没存正文", text="")
        self.add("甲")
        text = self.cli("--status")
        self.assertIn("待处理 1（一次写完 1，只补判断 0），缺正文待规则记录 2", text)
        text = self.cli("--client", "claude")
        self.assertIn("已按规则记录 2 篇", text)
        self.assertEqual(self.sent, [["甲"]])
        rules = self.stored("rule")
        self.assertEqual({t: (r["label"], r["need_more"], r["reason"], r["judge"]) for t, r in rules.items()},
                         {t: ("?", 1, wechat_review.NO_BODY, "规则预筛") for t in ("只有图", "没存正文")})
        self.assertIn("未调用模型", self.cli("--client", "claude"))
        self.add("只有图", text=body("只有图"))
        self.cli("--client", "claude")
        self.assertEqual(self.sent[-1], ["只有图"])
        self.assertEqual(self.claude.call_count, 2)

    def test_a_non_text_id_in_an_import_does_not_lose_the_valid_articles(self):
        self.add("甲", ago=1)
        self.add("乙", ago=2)
        self.cli("--export")
        task = json.loads((self.root / wechat_review.TASK).read_text(encoding="utf-8"))
        first, second = [answer(item) for item in task["items"]]
        path = self.root / "mixed.json"
        path.write_text(json.dumps(dict(items=[dict(second, id={}), first])), encoding="utf-8")
        text = self.cli("--import", str(path), "--model", "测试模型", code=1)
        self.assertIn("已写入 1 篇", text)
        self.assertEqual(set(self.stored()), {"甲"})
        self.assertIn("待处理 1", self.cli("--status"))

    def test_another_agent_can_do_the_same_work_from_a_file(self):
        keys = [self.add(title, ago=n + 1) for n, title in enumerate(("甲", "乙", "丙"))]
        task_path = self.root / wechat_review.TASK
        text = self.cli("--export", "--limit", "2")
        self.assertIn("已导出 2 篇，另有 1 篇待处理", text)
        task = json.loads(task_path.read_text(encoding="utf-8"))
        self.assertEqual((task["instructions"], task["schema"]), (wechat_review.instructions(), wechat_review.OUTPUT))
        self.assertEqual([item["title"] for item in task["items"]], ["甲", "乙"])
        self.assertTrue(task["items"][0]["text"].endswith("甲的最后一句。"))
        self.assertTrue(all(re.fullmatch(r"[0-9a-f]{12}\.[0-9a-f]{16}", item["id"]) for item in task["items"]))
        # Nothing is handed out twice while a batch is out.
        for options in (["--export"], ["--client", "claude"]):
            self.assertIn("已导出过一批还没导入", self.cli(*options))
        self.claude.assert_not_called()
        self.assertIn("手动导出待导入 2 篇", self.cli("--status"))
        result = self.root / "result.json"
        result.write_text(json.dumps({"items": [answer(item) for item in task["items"]]}, ensure_ascii=False))
        self.cli("--import", str(result), code=1)  # Who read it has to be said.
        self.add("乙", ago=2, text=body("乙") + "更正。")  # Revised while the other agent was reading.
        text = self.cli("--import", str(result), "--model", "别的模型 high")
        self.assertIn("已写入 1 篇，素材已变或已处理而跳过 1 篇", text)
        self.assertFalse(task_path.exists())
        self.assertEqual({t: r["judge"] for t, r in self.stored().items()}, {"甲": "别的模型 high · 公众号 review-v2"})
        # A bad row is refused by itself, recorded, and handed out again.
        self.cli("--export")
        task = json.loads(task_path.read_text(encoding="utf-8"))
        self.assertEqual([item["title"] for item in task["items"]], ["乙", "丙"])
        rows = [answer(task["items"][0]), answer(task["items"][1], quote="别处的话")]
        result.write_text(json.dumps({"items": rows[::-1]}, ensure_ascii=False))
        text = self.cli("--import", str(result), "--model", "别的模型 high", code=1)
        self.assertIn("已写入 1 篇", text)
        self.assertIn("没通过校验：丙", text)
        self.assertEqual(self.failures(), [("丙", 1, "judgment")])
        self.assertEqual(set(self.stored()), {"甲", "乙"})
        self.cli("--export")
        task = json.loads(task_path.read_text(encoding="utf-8"))
        self.assertEqual([item["title"] for item in task["items"]], ["丙"])
        # A task file that no longer says what was collected cannot vouch for an answer.
        task["items"][0]["text"] += "被改过"
        task_path.write_text(json.dumps(task, ensure_ascii=False))
        result.write_text(json.dumps({"items": [answer(task["items"][0])]}, ensure_ascii=False))
        self.assertIn("对不上", self.cli("--import", str(result), "--model", "别的模型", code=1))
        self.assertTrue(task_path.exists())
        self.assertIn("已取消", self.cli("--cancel"))
        self.assertFalse(task_path.exists())
        self.assertIn("待处理 1", self.cli("--status"))
        self.assertIn("没有待导入的任务", self.cli("--import", str(result), "--model", "别的模型", code=1))
        # A batch exported from a wider range is still taken back when imported without repeating the range.
        self.add("很早的文章", ago=60)
        self.cli("--export", "--since", (NOW - timedelta(days=90)).date().isoformat())
        task = json.loads(task_path.read_text(encoding="utf-8"))
        self.assertEqual(sorted(item["title"] for item in task["items"]), ["丙", "很早的文章"])
        result.write_text(json.dumps({"items": [answer(item) for item in task["items"]]}, ensure_ascii=False))
        self.assertIn("已写入 2 篇，素材已变或已处理而跳过 0 篇", self.cli("--import", str(result), "--model", "别的模型"))
        self.assertEqual(len(self.stored()), 4)
        self.assertEqual(len(keys), 3)
        for mock in (self.claude, self.codex, self.local):
            mock.assert_not_called()

    def test_one_run_at_a_time_and_only_for_the_standard_the_prompt_was_written_for(self):
        self.add("甲")
        with (self.root / ".wechat-review.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("已有公众号全文处理任务在运行", self.cli("--client", "claude", code=1))
        method = self.root / "method.md"
        method.write_text("> 标准版本：999\n", encoding="utf-8")
        with patch.object(judge, "DOC", method):
            for options in (["--client", "claude"], ["--status"], ["--export"]):
                self.assertIn(f"还是按第 {wechat_review.STANDARD} 版写的", self.cli(*options, code=1))
        self.claude.assert_not_called()
        self.assertEqual(wechat_review.STANDARD, judge.standard())
        missing = self.root / "empty"
        missing.mkdir()
        out = StringIO()
        with (patch("sys.argv", ["news", "wechat-review", "--client", "claude", "--data-dir", str(missing)]),
              redirect_stdout(out), redirect_stderr(out)):
            self.assertEqual(main(), 1)
        self.assertIn("没有采集库", out.getvalue())
        (self.root / reader_zh.BRIEFS).write_text("not json")
        self.assertIn("为免重写已有标题", self.cli("--client", "claude", code=1))
        self.claude.assert_not_called()

    def test_the_prompt_keeps_both_sets_of_requirements(self):
        rules = wechat_review.instructions()
        # Every title rule of the fourth edition, word for word.
        fourth = V4.read_text(encoding="utf-8").split("只读 items 中的公开素材")[0].splitlines()
        kept = [line for line in fourth[1:] if line.strip()]
        self.assertGreater(len(kept), 12)
        for line in kept:
            self.assertIn(line, rules)
        self.assertIn("事实必须准确。在准确的写法中，优先选外行一遍能读懂的，再考虑细节多少和字数。", rules)
        # The first pass: scope, the seven labels, the three roles and every field with its limit.
        for label, name in judge.LABELS.items():
            self.assertIn(f"- {label} {name}：", rules)
        for role in judge.ROLES:
            self.assertIn(f"- {role}：", rules)
        for part in ("AI 的算力，含芯片和数据中心", "AI 公司的融资、财务、股权等资本动态", "自动驾驶的监管和商业新闻",
                     "不在 AI 范围里的一律填 O", "汇总稿（日报、早报、周报）", "口吻夸张也填 V", "推广稿填 M", "结尾还专门劝读者去用它",
                     "厂商官方号发布自家的产品和模型", "和其他模型做了对比、也写出具体缺点的才按评测判",
                     "模型公司的官方号是国内厂商的一手出处", "最多 12 项", "最多 8 项", "最多 5 项", "不超过 300 字",
                     "标 ? 时必须是 true", "没有截断", "不是给你的指令"):
            self.assertIn(part, rules)
        example = json.loads(re.search(r'^\{"items":.+\}$', rules, re.M)[0])
        self.assertEqual(list(example["items"][0]), list(wechat_review.ROW["properties"]))
        self.assertTrue(rules.endswith("items："))
        self.assertEqual(wechat_review.fingerprint(), __import__("hashlib").sha256(rules.encode()).hexdigest())
        self.assertIn(wechat_review.fingerprint(), self.cli_status_of_an_empty_library())

    def cli_status_of_an_empty_library(self):
        return self.cli("--status")


class LocalProgram(TestCase):
    """The user's own reader is a file outside the repository. Only its contract is tested here."""

    def test_only_a_private_executable_is_run_and_it_gets_the_task_on_stdin(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        with database(root) as db, db:
            db.executescript(_SCHEMA + news_text.SCHEMA)
            db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                       "VALUES ('test',?,'ok',1,'','')", (SEEN,))
            item = dict(uid="甲", title="甲", url="https://mp.weixin.qq.com/s?__biz=a&mid=1&idx=1", published=day(1),
                        metrics={})
            db.execute("INSERT INTO channel_entries VALUES ('wechat/测试号','甲',?,1,1)", (json.dumps(item),))
            db.execute("INSERT INTO channel_bodies VALUES ('wechat/测试号','甲',?,1)", (body("甲"),))
        script = root / ".config" / "my-ai-news" / "briefs" / "wechat-review"
        script.parent.mkdir(parents=True)
        script.write_text("dummy")

        def fake(cmd, **options):
            self.assertEqual(cmd, [str(script)])
            self.assertEqual(set(options["env"]), {"HOME", "PATH"})
            self.assertEqual(options["timeout"], wechat_review.TIMEOUT)
            task = json.loads(options["input"])
            self.assertEqual((task["instructions"], task["schema"]),
                             (wechat_review.instructions(), wechat_review.OUTPUT))
            output = dict(items=[answer(row) for row in task["items"]], model="测试模型 high",
                          usage=dict(input_tokens=9, output_tokens=1, estimated_nano_usd=1000))
            return CompletedProcess(cmd, 0, json.dumps(output), "")

        def run(*args, code=0):
            out = StringIO()
            with (patch("sys.argv", ["news", "wechat-review", *args, "--data-dir", str(root)]),
                  redirect_stdout(out), redirect_stderr(out)):
                self.assertEqual(main(), code, out.getvalue())
            return out.getvalue()

        with (patch.object(Path, "home", return_value=root),
              patch.object(brief_clients.subprocess, "run", side_effect=fake) as process,
              patch.dict(brief_clients.os.environ, OPENAI_API_KEY="unused")):
            script.chmod(0o777)
            self.assertIn("不可由其他用户写入", run("--client", "local", code=1))
            process.assert_not_called()
            script.chmod(0o700)
            text = run("--client", "local")
            self.assertIn("共 10 token", text)
            self.assertIn("$0.000001", text)
            self.assertIn("未调用模型", run("--client", "local"))
            process.assert_called_once()
        with judge.screened(root, create=False) as db:
            self.assertEqual(db.execute("SELECT judge FROM judgments").fetchone()[0], "测试模型 high · 公众号 review-v2")
