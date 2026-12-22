"""Offline runs from collected items to judgments, Chinese titles and the reader, for both clients."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import fcntl
from io import StringIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import brief_clients, briefs, judge, judge_run, news_text, web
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
        self.add("hn", "Model X is out", ago=1)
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

    def reply(self, prompt, model, effort, *, output_schema, timeout):
        items = json.loads(prompt.split("\nitems：\n")[-1])
        self.sent.append([item["title"] for item in items])
        return {"items": self.arrange([self.answers.get(item["title"], answer)(item) for item in items])}

    def cli(self, *args, code=0):
        out = StringIO()
        with patch("sys.argv", ["news", *args, "--data-dir", str(self.root)]), redirect_stdout(out), redirect_stderr(out):
            self.assertEqual(main(), code, out.getvalue())
        return out.getvalue()

    def stored(self):
        with judge.screened(self.root, create=False) as db:
            return {r["title"]: dict(r) for r in db.execute(
                "SELECT j.*, t.title_zh FROM judgments j LEFT JOIN judgment_titles t ON t.judgment_id=j.id ORDER BY j.id")}

    def test_one_command_judges_and_titles_everything_without_its_own_first_pass(self):
        self.answers["Chip rules"] = lambda i: answer(i, "O")
        text = self.cli("judge", "run")
        self.assertEqual(self.sent, [["Chip rules", "Model X is out", "Acme 发布 Model X"]])
        self.assertEqual(self.claude.call_args.args[1:], ("claude-sonnet-5-6", "high"))
        self.assertIn("待判断 3 条", text)
        self.assertIn("本次判断：有价值 2，无关 1", text)
        rows = self.stored()
        self.assertEqual({t: (r["label"], r["title_zh"], r["judge"], r["source"], r["standard"]) for t, r in rows.items()}, {
            "Chip rules": ("O", "中文标题 Chip rules", "claude-sonnet-5-6 high", "model", judge.standard()),
            "Model X is out": ("V", "中文标题 Model X is out", "claude-sonnet-5-6 high", "model", judge.standard()),
            "Acme 发布 Model X": ("V", "中文标题 Acme 发布 Model X", "claude-sonnet-5-6 high", "model", judge.standard())})
        # Nothing is read twice, whichever client comes next.
        self.assertIn("未调用模型", self.cli("judge", "run", "--client", "codex"))
        self.codex.assert_not_called()
        self.add("hn", "Model Y is out")
        self.cli("judge", "run", "--client", "codex")
        self.assertEqual(self.codex.call_args.args[1:], ("gpt-6.3-astra", "medium"))
        self.assertEqual(self.sent[1:], [["Model Y is out"]])
        self.assertIn("标题：中文标题 Model Y is out", self.cli("judge", "show", "--channel", "hn"))

    def test_a_mixed_up_row_is_refused_and_only_that_one_waits_for_the_next_run(self):
        self.answers["Model X is out"] = lambda i: answer(i, quote="Full report")  # Another item's text.
        self.arrange = lambda rows: rows[::-1]  # A changed order alone is fine.
        text = self.cli("judge", "run", code=1)
        self.assertEqual([len(titles) for titles in self.sent], [3, 1])
        self.assertIn("没通过校验：Model X is out", text)
        self.assertIn("依据在素材里找不到", text)
        self.assertEqual(set(self.stored()), {"Chip rules", "Acme 发布 Model X"})
        del self.answers["Model X is out"]
        self.assertNotIn("没通过校验", self.cli("judge", "run"))
        self.assertEqual(self.sent[-1], ["Model X is out"])
        self.assertEqual(len(self.stored()), 3)

    def test_newest_first_rules_without_a_reader_and_dedicated_channels(self):
        self.add("v2ex", "自建中转站限时优惠")
        text = self.cli("judge", "run", "--limit", "1", "--channel", "hn", "--channel", "wechat", "--channel", "v2ex")
        self.assertIn("还有 1 条没判断", text)
        self.assertEqual(self.sent, [["Model X is out"]])
        rule = self.stored()["自建中转站限时优惠"]
        self.assertEqual((rule["label"], rule["source"], rule["title_zh"]), ("M", "rule", None))
        text = self.cli("judge", "run", "--channel", "official", "--channel", "github", code=1)
        self.assertIn("./news official-review、./news github-review", text)
        self.assertIn("正整数", self.cli("judge", "run", "--limit", "0", code=1))
        with (self.root / ".judge.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("已有通用筛选任务在运行", self.cli("judge", "run", code=1))
        self.assertEqual(len(self.sent), 1)
        self.assertIn("judge run 可以处理其中 2 条", self.cli("judge", "status"))

    def test_the_reader_shows_the_title_until_the_material_changes_and_briefs_skip_it(self):
        self.cli("briefs", "init")
        self.add("hn", "Model Y is out")
        self.add("wechat/测试号", "另一篇", body=BODY)
        self.assertIn("新增 2 条", self.cli("briefs", "status"))
        self.answers["Model Y is out"] = lambda i: answer(i, "M")
        self.cli("judge", "run")
        # WeChat titles are written from the whole article, so that step still runs.
        self.assertIn("新增 1 条", self.cli("briefs", "status"))
        for tab in ("raw", "screened"):
            post, = web.Library(self.root).feed({"source": "hn", "tab": tab, "label": "M", "q": "中文标题 Model Y"})["items"]
            self.assertEqual(post["brief"], dict(title_zh="中文标题 Model Y is out", summary_zh="判断理由",
                                                 model="claude-sonnet-5-6 high"))
        # A corrected label keeps the title.
        with judge.screened(self.root) as db, db:
            old = db.execute("SELECT * FROM judgments WHERE title='Model Y is out'").fetchone()
            judge._store(db, dict(old), old["standard"], "human", "用户", SEEN, None, dict(
                label="V", role="讨论", subjects=[], what="人工概括", facts=[], points_to=[], need_more=False, reason="值得看"))
        post, = web.Library(self.root).feed({"source": "hn", "tab": "screened", "q": "人工概括"})["items"]
        self.assertEqual((post["label"], post["preview"], post["brief"]["title_zh"]),
                         ("V", "人工概括", "中文标题 Model Y is out"))
        with database(self.root) as db, db:
            db.execute("""UPDATE channel_entries SET item=replace(item,'"title": "Model X is out"',
                          '"title": "Model X is delayed"') WHERE feed='hn'""")
        post, = web.Library(self.root).feed({"source": "hn", "q": "delayed"})["items"]
        self.assertNotIn("brief", post)
        self.assertIn("新增 1 条，素材变化 1 条", self.cli("briefs", "status"))

    def test_a_wechat_brief_from_the_whole_article_outranks_the_judged_title(self):
        self.cli("judge", "run")
        library = web.Library(self.root)
        entry, = [e for e in library.entries.values() if e.info["channel"] == "wechat"]
        self.assertEqual(entry.info["brief"]["title_zh"], "中文标题 Acme 发布 Model X")
        with patch.object(brief_clients, "codex", side_effect=lambda task, *_: {"items": [
                dict(id=task["items"][0]["id"], title_zh="读完全文写的标题", summary_zh="全文概括")]}):
            (self.root / briefs.BASELINE).write_text('{"materials":{},"stale":{}}')
            self.cli("briefs", "run", "--channel", "wechat")
        article, = web.Library(self.root).feed({"source": "@wechat", "tab": "screened"})["items"]
        self.assertEqual((article["brief"]["title_zh"], article["preview"]), ("读完全文写的标题", "一句概括"))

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
