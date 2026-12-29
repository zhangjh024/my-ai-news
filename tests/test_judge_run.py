"""Offline runs from collected items to judgments, Chinese titles and the reader, for both clients."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import fcntl
from io import StringIO
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import brief_clients, judge, judge_run, news_chrome, news_text, web
from my_ai_news.__main__ import main
from my_ai_news.gather import _SCHEMA
from my_ai_news.state import database

NOW = datetime.now(timezone.utc)
SEEN = NOW.isoformat(timespec="seconds")
BODY = "Acme 今天发布 Model X，上下文 100 万。"


def day(ago):
    return (NOW - timedelta(days=ago)).isoformat(timespec="seconds")


def answer(item, label="V", **changes):
    row = dict(id=item["id"], quote=item["title"], reason="判断理由", label=label,
               role="讨论" if label in ("V", "L") else "", title_zh="中文标题 " + item["title"],
               what="一句概括" if label in ("V", "L") else "", subjects=[], facts=[], points_to=[], need_more=label == "?")
    return dict(row, **changes)


class JudgeRun(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(brief_clients.subprocess, "run", side_effect=AssertionError))
        self.claude = self.enterContext(patch.object(brief_clients, "claude", side_effect=self.reply))
        self.codex = self.enterContext(patch.object(brief_clients, "codex", side_effect=self.reply))
        self.sent, self.answers, self.arrange = [], {}, lambda rows: rows
        with database(self.root) as db, db:
            db.executescript(_SCHEMA + news_text.SCHEMA)
            db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                       "VALUES ('test',?,'ok',1,'','')", (SEEN,))
            db.execute("INSERT INTO news_articles(key,site,url,first_seen,read_at,via,level,title,body) "
                       "VALUES ('n','bbc','https://news.example/n',?,?,'feed','全文','Chip rules','Full report')", (SEEN, SEEN))
        self.add("hf-blog", "Model X is out", ago=1)
        self.add("wechat/测试号", "Acme 发布 Model X", ago=2, body=BODY)
        self.add("github-search", "acme/kit", repo="acme/kit", repo_id=1, observed=SEEN)
        self.add("papers", "A paper", listed=SEEN[:10])

    def add(self, feed, title, ago=0, body="", **metrics):
        url = "https://example.org/" + re.sub(r"\W+", "-", title)
        item = dict(uid=title, title=title, url=url, published=day(ago), metrics=metrics)
        with database(self.root) as db, db:
            db.execute("INSERT OR REPLACE INTO channel_entries VALUES (?,?,?,1,1)", (feed, title, json.dumps(item)))
            if body:
                db.execute("INSERT OR REPLACE INTO channel_bodies VALUES (?,?,?,1)", (feed, title, body))

    def test_codex_requires_chinese_titles_on_all_labels_without_changing_claude(self):
        for client in ("codex", "claude"):
            judge_run._reader(client)({"items": []})
        self.assertEqual(self.codex.call_args.args[0], self.claude.call_args.args[0])
        cases = self.codex.call_args.kwargs["output_schema"]["properties"]["items"]["items"]["anyOf"]
        self.assertEqual({v for c in cases for v in c["properties"]["label"]["enum"]}, set(judge.LABELS))
        for case in cases:
            self.assertEqual(case["required"], judge_run.ROW["required"])
            pattern = case["properties"]["title_zh"]["pattern"]
            self.assertNotRegex("Ranakpur 🙏", pattern)
            self.assertRegex("作者分享 Ranakpur 影像", pattern)
        self.assertEqual(self.claude.call_args.kwargs["output_schema"]["properties"]["items"]["items"],
                         judge_run.ROW)
        self.assertNotIn("pattern", judge_run.ROW["properties"]["title_zh"])

    def reply(self, prompt, model, effort, *, output_schema, timeout):
        news = "待筛选新闻：" in prompt
        items = json.loads(prompt.split("待筛选新闻：" if news else "\nitems：\n")[-1])
        self.sent.append([item["title"] for item in items])
        rows = [self.answers.get(item["title"], answer)(item) for item in items]
        if news:
            self.assertEqual({i["channel"] for i in items}, {"news"})
            for row in rows:
                row.pop("points_to")
                row.update(decision="略过" if row.pop("label") == "O" else "普通收录",
                           source_indices=[], check_points=[])
        return {"items": self.arrange(rows)}

    def cli(self, *args, code=0):
        out = StringIO()
        with patch("sys.argv", ["news", *args, "--data-dir", str(self.root)]), redirect_stdout(out), redirect_stderr(out):
            self.assertEqual(main(), code, out.getvalue())
        return out.getvalue()

    def stored(self):
        with judge.screened(self.root, create=False) as db:
            return {r["title"]: dict(r) for r in db.execute(
                "SELECT j.*, t.title_zh FROM judgments j LEFT JOIN judgment_titles t ON t.judgment_id=j.id ORDER BY j.id")}

    def test_x_can_send_a_whole_batch_without_repeating_it_when_collection_finishes(self):
        for n in range(23):
            self.add("x/openai", f"Post {n}")
        args = ("judge", "run", "--channel", "x", "--client", "codex")
        usage = self.root / "early"
        with patch.dict(os.environ, MY_AI_NEWS_FULL_BATCHES="1", MY_AI_NEWS_USAGE=str(usage)):
            self.cli(*args)
            self.assertEqual(list(map(len, self.sent)), [20])
            self.assertIn("未调用模型", self.cli(*args))
        self.assertEqual(sum(json.loads(s).get("streamed", 0) for s in usage.read_text().splitlines()), 20)
        self.cli(*args)
        self.assertEqual(list(map(len, self.sent)), [20, 3])
        self.assertEqual(len(self.stored()), 23)

    def test_one_command_judges_and_titles_everything_without_its_own_first_pass(self):
        self.answers["Chip rules"] = lambda i: answer(i, "O")
        text = self.cli("judge", "run")
        # The WeChat article is read whole by wechat-review, so it is not handed out here.
        self.assertEqual(self.sent, [["Chip rules"], ["Model X is out"]])
        self.assertEqual(self.claude.call_args.args[1:], ("claude-sonnet-5-6", "high"))
        self.assertIn("待判断 2 条", text)
        self.assertIn("本次判断：略过 1", text)
        self.assertIn("本次判断：有价值 1", text)
        rows = self.stored()
        self.assertEqual({t: (r["label"], r["title_zh"], r["judge"], r["source"], r["standard"]) for t, r in rows.items()}, {
            "Chip rules": ("O", "中文标题 Chip rules", "claude-sonnet-5-6 high", "model", judge.NEWS_STANDARD),
            "Model X is out": ("V", "中文标题 Model X is out", "claude-sonnet-5-6 high", "model", judge.standard())})
        # Nothing is read twice, whichever client comes next.
        self.assertIn("未调用模型", self.cli("judge", "run", "--client", "codex"))
        self.codex.assert_not_called()
        self.add("hf-blog", "Model Y is out")
        self.cli("judge", "run", "--client", "codex")
        self.assertEqual(self.codex.call_args.args[1:], ("gpt-6.3-astra", "medium"))
        self.assertEqual(self.sent[2:], [["Model Y is out"]])
        self.assertIn("标题：中文标题 Model Y is out", self.cli("judge", "show", "--channel", "hf-blog"))

    def test_a_mixed_up_row_is_refused_and_only_that_one_waits_for_the_next_run(self):
        self.add("hf-blog", "Model Z is out")
        self.answers["Model X is out"] = lambda i: answer(i, quote="Full report")  # Another item's text.
        self.arrange = lambda rows: rows[::-1]  # A changed order alone is fine.
        text = self.cli("judge", "run", code=1)
        self.assertEqual([len(titles) for titles in self.sent], [1, 2, 1])
        self.assertIn("没通过校验：Model X is out", text)
        self.assertIn("依据在素材里找不到", text)
        self.assertEqual(set(self.stored()), {"Chip rules", "Model Z is out"})
        del self.answers["Model X is out"]
        self.assertNotIn("没通过校验", self.cli("judge", "run"))
        self.assertEqual(self.sent[-1], ["Model X is out"])
        self.assertEqual(len(self.stored()), 3)

    def test_a_malformed_id_label_or_null_title_only_retries_bad_rows(self):
        for name in ("bad label", "bad title", "good one", "good two"):
            self.add("hf-blog", name)
        self.answers["Model X is out"] = lambda i: dict(answer(i), id=[])
        self.answers["bad label"] = lambda i: dict(answer(i), label={})
        self.answers["bad title"] = lambda i: dict(answer(i), title_zh=None)
        self.arrange = lambda rows: rows[::-1]
        self.cli("judge", "run", "--channel", "hf-blog", "--client", "codex", code=1)
        self.assertEqual(set(self.stored()), {"good one", "good two"})
        self.assertEqual(list(map(len, self.sent)), [5, 3])
        self.assertCountEqual(self.sent[-1], self.answers)
        self.answers.clear()
        self.cli("judge", "run", "--channel", "hf-blog", "--client", "codex")
        self.assertEqual(len(self.stored()), 5)
        self.assertEqual(len(self.sent[-1]), 3)

    def test_a_news_report_that_keeps_failing_its_check_does_not_stop_the_other_channels(self):
        self.answers["Chip rules"] = lambda i: answer(i, quote="原文里没有的一句话")
        path = self.root / "usage.jsonl"
        with patch.dict(os.environ, MY_AI_NEWS_USAGE=str(path)):
            text = self.cli("judge", "run", code=1)
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(rows[-1]["review_failure"], "partial")
            self.assertEqual(sum(row["calls"] for row in rows), 3)
            self.codex.side_effect = ValueError("Codex 未完成")
            self.cli("judge", "run", "--client", "codex", code=1)
            self.assertEqual(json.loads(path.read_text().splitlines()[-1])["review_failure"], "error")
        # The report is asked about twice and set aside. The blog post behind it is read all the same.
        self.assertEqual(self.sent, [["Chip rules"], ["Chip rules"], ["Model X is out"]])
        self.assertIn("没通过校验：Chip rules", text)
        self.assertIn("本次判断：有价值 1", text)
        self.assertEqual(set(self.stored()), {"Model X is out"})

    def test_newest_first_rules_without_a_reader_and_dedicated_channels(self):
        # Community posts have a first pass of their own, rule prescreen included.
        self.add("v2ex", "自建中转站限时优惠")
        self.add("hn", "Show HN: an agent")
        text = self.cli("judge", "run", "--limit", "1", "--channel", "hf-blog", "--channel", "news")
        self.assertIn("还有 1 条没判断", text)
        self.assertEqual(self.sent, [["Chip rules"]])
        self.assertEqual(set(self.stored()), {"Chip rules"})
        text = self.cli("judge", "run", "--channel", "official", "--channel", "github", code=1)
        self.assertIn("./news official-review、./news github-review", text)
        text = self.cli("judge", "run", "--channel", "v2ex", "--channel", "hn", "--channel", "producthunt", code=1)
        self.assertEqual(text.count("./news community-review"), 1)
        self.assertIn("./news wechat-review", self.cli("judge", "run", "--channel", "wechat", code=1))
        self.assertIn("正整数", self.cli("judge", "run", "--limit", "0", code=1))
        with (self.root / ".judge.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("已有通用筛选任务在运行", self.cli("judge", "run", code=1))
        self.assertEqual(len(self.sent), 1)
        self.assertIn("judge run 可以处理其中 1 条", self.cli("judge", "status"))

    def test_status_distinguishes_unread_article_pages_from_what_run_can_judge(self):
        with database(self.root) as db, db:
            for key, tries in (("waiting", 0), ("done", news_text.TRIES)):
                db.execute("INSERT INTO news_articles(key,site,url,first_seen,read_at,via,level,title,tries) "
                           "VALUES (?,'fortune',?,?,?,?, '只有标题',?,?)",
                           (key, "https://fortune.com/" + key, SEEN, SEEN, news_text.LISTED, key, tries))
        status = self.cli("judge", "status", "--channel", "news")
        self.assertIn("news | 3 | 0 | 0 | 3 |", status)
        self.assertIn("judge run 可以处理其中 2 条", status)
        self.assertIn("1 条新闻还在等文章页", status)
        self.assertNotIn("还在等文章页", self.cli("judge", "status", "--channel", "hf-blog"))
        self.cli("judge", "run", "--channel", "news", "--client", "codex")
        self.assertCountEqual(self.sent[0], ["Chip rules", "done"])
        self.assertIn("judge run 可以处理其中 0 条", self.cli("judge", "status", "--channel", "news"))

    def test_a_listed_story_is_visible_before_and_during_enrichment_without_refetching_the_same_verdict(self):
        with database(self.root) as db, db:
            db.execute("""INSERT INTO news_articles(key,site,url,first_seen,read_at,via,level,title,tries)
                          VALUES ('soon','fortune','https://fortune.com/soon',?,?,?,'只有标题','New AI tool',0)""",
                       (SEEN, SEEN, news_text.LISTED))
        args = ("judge", "run", "--channel", "news", "--include-listings", "--client", "codex")
        self.cli(*args)
        self.assertCountEqual(self.sent[0], ["New AI tool", "Chip rules"])
        key = judge.item_id("news/fortune", "soon")

        def seen():
            lib = web.Library(self.root)
            info = lib.entries[key].info
            for source in ("@news", ""):
                visible = lib.feed({"source": source, "tab": "screened"})["items"]
                self.assertEqual(key in {i["id"] for i in visible}, info["label"] == "V")
            return info

        self.assertEqual(seen()["label"], "V")
        self.cli(*args)
        self.assertEqual(len(self.sent), 1)
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET via='文章页', level='全文',body='More details' WHERE key='soon'")
        waiting = seen()
        self.assertEqual((waiting["label"], waiting["state"]), ("V", "待复核"))
        self.assertEqual(waiting["brief"]["title_zh"], "中文标题 New AI tool")
        # A final browser reading of the original selection outranks it during enrichment.
        row = self.stored()["New AI tool"]
        with database(self.root) as db, db:
            db.executescript(news_chrome.SCHEMA)
            db.execute("INSERT INTO news_chrome_reviews VALUES ('soon',?,'读到文末','','略过','已核实','',?)",
                       (f"{row['id']}-{row['material']}", SEEN))
        self.assertEqual(seen()["label"], "L")
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET title='A different headline' WHERE key='soon'")
        self.assertFalse(seen()["label"])
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET title='New AI tool' WHERE key='soon'")
        self.answers["New AI tool"] = lambda item: answer(item, label="O")
        self.cli(*args)
        self.assertEqual(self.sent[1:], [["New AI tool"]])
        self.assertEqual(seen()["label"], "O")

    def test_automatic_news_reads_a_fresh_listing_before_rechecking_a_changed_article(self):
        self.assertIn("只用于", self.cli("judge", "run", "--channel", "hf-blog", "--include-listings", code=1))
        args = ("judge", "run", "--channel", "news", "--include-listings", "--limit", "1")
        self.cli(*args)
        with database(self.root) as db, db:
            db.execute("UPDATE news_articles SET body='Additional material' WHERE key='n'")
            db.execute("""INSERT INTO news_articles(key,site,url,first_seen,read_at,via,level,title)
                          VALUES ('later','fortune','https://fortune.com/new',?,?,?,'只有标题','Fresh story')""",
                       (SEEN, SEEN, news_text.LISTED))
        self.cli(*args)
        self.cli(*args)
        self.assertEqual(self.sent, [["Chip rules"], ["Fresh story"], ["Chip rules"]])

    def test_a_news_limit_is_inside_the_total_and_does_not_crowd_out_older_other_channels(self):
        with database(self.root) as db, db:
            db.execute("INSERT INTO news_articles(key,site,url,first_seen,read_at,via,level,title,body) "
                       "VALUES ('m','bbc','https://news.example/m',?,?,'feed','全文','More news','Full report')",
                       (SEEN, SEEN))
        self.add("hf-blog", "Older one", ago=2)
        self.assertIn("正整数", self.cli("judge", "run", "--news-limit", "0", code=1))
        usage = self.root / "usage.jsonl"
        with patch.dict(os.environ, MY_AI_NEWS_USAGE=str(usage)):
            text = self.cli("judge", "run", "--client", "codex", "--limit", "2", "--news-limit", "1")
        rows = [json.loads(line) for line in usage.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sum(r.get("held_by_limit", 0) for r in rows), 2)
        self.assertEqual(sum(r.get("calls", 0) for r in rows), 2)
        self.assertIn("还有 2 条没判断", text)
        self.assertEqual([len(batch) for batch in self.sent], [1, 1])
        self.assertEqual(self.sent[1], ["Model X is out"])
        self.assertIn(self.sent[0][0], {"Chip rules", "More news"})
        self.cli("judge", "run", "--client", "codex", "--news-limit", "1")
        self.assertEqual(set(self.stored()), {"Chip rules", "More news", "Model X is out", "Older one"})

    def test_the_reader_shows_the_title_until_the_material_changes_and_briefs_skip_it(self):
        self.cli("briefs", "init")
        self.add("hf-blog", "Model Y is out")
        self.add("wechat/测试号", "另一篇", body=BODY)
        # A WeChat article gets its title from wechat-review, so the general briefs never count it.
        self.assertIn("新增 1 条", self.cli("briefs", "status"))
        self.answers["Model Y is out"] = lambda i: answer(i, "M")
        self.cli("judge", "run")
        self.assertIn("新增 0 条", self.cli("briefs", "status"))
        for tab in ("raw", "screened"):
            post, = web.Library(self.root).feed({"source": "hf-blog", "tab": tab, "label": "M", "q": "中文标题 Model Y"})["items"]
            self.assertEqual(post["brief"], dict(title_zh="中文标题 Model Y is out", summary_zh="判断理由",
                                                 model="claude-sonnet-5-6 high"))
        # A corrected label keeps the title.
        with judge.screened(self.root) as db, db:
            old = db.execute("SELECT * FROM judgments WHERE title='Model Y is out'").fetchone()
            judge._store(db, dict(old), old["standard"], "human", "用户", SEEN, None, dict(
                label="V", role="讨论", subjects=[], what="人工概括", facts=[], points_to=[], need_more=False, reason="值得看"))
        post, = web.Library(self.root).feed({"source": "hf-blog", "tab": "screened", "q": "人工概括"})["items"]
        self.assertEqual((post["label"], post["preview"], post["brief"]["title_zh"]),
                         ("V", "人工概括", "中文标题 Model Y is out"))
        with database(self.root) as db, db:
            db.execute("""UPDATE channel_entries SET item=replace(item,'"title": "Model X is out"',
                          '"title": "Model X is delayed"') WHERE feed='hf-blog'""")
        post, = web.Library(self.root).feed({"source": "hf-blog", "q": "delayed"})["items"]
        self.assertNotIn("brief", post)
        self.assertIn("新增 0 条，素材变化 1 条", self.cli("briefs", "status"))

    def test_the_method_document_is_the_prompt_and_lists_every_field(self):
        text = judge_run.instructions()
        for part in ("### 七类标签", "## 各渠道要注意的", "没有相关专业背景的人", "忠实地译成"):
            self.assertIn(part, text)
        for part in ("第二遍：合成事件", "{{文章内容}}", "```"):
            self.assertNotIn(part, text)
        self.assertEqual(set(re.findall(r"^\| `(\w+)` \|", text, re.M)), set(judge_run.ROW["properties"]))
        doc = self.root / "method.md"
        doc.write_text("> 标准版本：3\n", encoding="utf-8")
        with patch.object(judge, "DOC", doc):
            self.assertIn("第一遍：逐条读", self.cli("judge", "run", code=1))
        self.claude.assert_not_called()
