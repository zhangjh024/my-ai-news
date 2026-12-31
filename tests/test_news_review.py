"""News V2 contracts, including private API routing and the reader. No network or real API."""

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import article, brief_clients, judge, news_chrome, news_review, news_text, state, web
from my_ai_news.__main__ import main

NOW = datetime.now(timezone.utc).isoformat(timespec="seconds")
URL = "https://www.reuters.com/technology/ai-report/"
LINK = "https://example.com/research?a=1&b=2;"
LEAD = "AI Agents gained 42%."


def answer(data, decision="普通收录", more=False, **changes):
    row = dict(id=data["id"], quote=data["title"], reason="有具体调查数据", decision=decision,
               title_zh="助手使用情况调查", what="" if decision == "略过" else "调查报告给出了助手的使用数据。",
               role="一手", subjects=["AI Agents"], facts=[dict(fact="增长 42%", quote="gained 42%")],
               source_indices=[], need_more=more, check_points=["涉及多少人？"] if more else [])
    return dict(row, **changes)


class NewsScreening(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(brief_clients.subprocess, "run", side_effect=AssertionError("external client")))
        self.enterContext(patch.object(brief_clients, "local_reader", return_value=Path("dummy")))
        self.local = self.enterContext(patch.object(brief_clients, "local", side_effect=self.reply))
        self.replies = {}
        self.add("Survey", URL, links=[LINK])

    def add(self, title, url, links=(), site="reuters"):
        with state.database(self.directory) as db, db:
            db.executescript(news_text.SCHEMA)
            db.execute("""INSERT OR REPLACE INTO news_articles
                          (key,site,url,first_seen,read_at,via,level,title,dek,links)
                          VALUES(?,?,?,?,?,'feed','只有导语',?,?,?)""",
                       (article.article_key(url), site, url, NOW, NOW, title, LEAD, json.dumps(links)))

    def cli(self, *args, error=False):
        out = StringIO()
        argv = ["news", *args, "--data-dir", str(self.directory)]
        with redirect_stdout(out), redirect_stderr(out), patch("sys.argv", argv):
            self.assertEqual(main(), int(error), out.getvalue())
        return out.getvalue()

    def reply(self, path, task, **kwargs):
        self.assertEqual(task["instructions"], news_review.instructions())
        self.assertNotIn("{{items}}", task["instructions"])
        self.assertEqual(task["schema"], news_review.SCHEMA)
        self.assertEqual(task["kind"], "screen")
        self.assertTrue(all("url" not in d and d["channel"] == "news" for d in task["items"]))
        rows = [self.replies.get(d["title"], answer)(d) for d in task["items"]]
        return {"items": rows}, "gpt-6-luna high", {}

    def show(self):
        return json.loads(self.cli("judge", "show", "--channel", "news", "--json"))["items"]

    def material(self):
        with state.read_database(self.directory) as db:
            return next(judge._news(db, "2000", "2999"))

    def test_invisible_spacing_restores_original_evidence_only(self):
        original = "AI \u200cAgents\u2060 gained \u200b42%"
        item = replace(self.material(), text=original + ".")
        data = news_review.record(item)
        row = answer(data, quote="AI Agents gained 42%")
        result = news_review.check(item, data, row)
        self.assertEqual(result["quote"], original)
        self.assertEqual(result["facts"][0]["quote"], "gained \u200b42%")
        self.assertIn(result["subjects"][0], original)
        self.assertEqual(row, answer(data, quote="AI Agents gained 42%"))
        for text in ("AI Agents gained 43%", "ai Agents gained 42%", "AI gained 42%", "AI Agents gained42%"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                news_review.check(item, data, dict(row, quote=text))
        # A joiner inside a name, unlike a layout mark next to a space, can be meaningful.
        altered = replace(item, text="AI Ag\u200cents gained 42%.")
        with self.assertRaises(ValueError):
            news_review.check(altered, news_review.record(altered), row)

    def test_codex_news_schema_keeps_ordinary_items_with_or_without_followup(self):
        schema = news_review.codex_schema()
        cases = schema["properties"]["items"]["items"]["anyOf"]
        modes = set()
        for case in cases:
            p = case["properties"]
            self.assertEqual(list(p), list(news_review.ROW["properties"]))
            self.assertEqual(case["required"], list(p))
            more, = p["need_more"]["enum"]
            self.assertEqual(p["check_points"]["minItems"], int(more))
            self.assertEqual(p["check_points"]["maxItems"], 3 if more else 0)
            for decision in p["decision"]["enum"]:
                modes.add((decision, more))
                if decision == "略过":
                    self.assertEqual(p["what"]["enum"], [""])
                else:
                    self.assertEqual(p["what"]["minLength"], 1)
        self.assertEqual(modes, {("重点关注", True), ("普通收录", True), ("普通收录", False), ("略过", False)})
        self.assertNotIn("enum", news_review.ROW["properties"]["need_more"])

    def test_source_ownership_and_invalid_outputs(self):
        item = replace(self.material(), links=(URL+"?src=ref", URL+"#hash", LINK, LINK, "https://a:b@x.org",
                                               "javascript:alert(0)", "https:///missing", "https://x.org:bad/"))
        data = news_review.record(item)
        self.assertEqual(data["links"], [LINK])
        for role, indices, urls in [("一手", [], [URL]), ("转述", [1], [LINK]), ("讨论", [], []), ("", [], [])]:
            result = news_review.check(item, data, answer(data, role=role, source_indices=indices))
            self.assertEqual(result["points_to"], urls)
        bad = [dict(source_indices=[1]), dict(role="", source_indices=[1]), dict(points_to=[URL]),
               dict(decision="待核对"), dict(decision="重点关注"), dict(what=""), dict(need_more=1),
               dict(need_more=True), dict(check_points=["问题"]), dict(check_points=["问"]*4, need_more=True),
               dict(decision="略过", more=True), dict(decision="略过", what="不能有介绍"),
               dict(quote="Survey AI Agents"), dict(quote="ai agents"), dict(title_zh=None),
               dict(facts=[dict(fact="数据", quote="gained 43%")]), dict(subjects=["Nonexistent"]),
               dict(id="not-an-id")]
        bad.extend(dict(role="转述", source_indices=v) for v in ([0], [-1], [True], [1.0], [1, 1], [2], [URL], None))
        for changes in bad:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                news_review.check(item, data, answer(data, **changes))
        with self.assertRaisesRegex(ValueError, "原文地址"):
            news_review.check(replace(item, url="javascript:alert(0)"), data, answer(data))

    def test_end_to_end_and_reuse_across_entry_points(self):
        self.add("Update", URL+"update", [LINK])
        self.add("Review", URL+"review")
        self.add("Pass", URL+"pass")
        self.replies.update(Survey=lambda d: answer(d, "重点关注", True),
                            Update=lambda d: answer(d, role="转述", source_indices=[1]),
                            Review=lambda d: answer(d, more=True, role=""),
                            Pass=lambda d: answer(d, "略过", role="", facts=[]))
        self.assertIn("待筛 4", self.cli("news-review", "--status"))
        self.assertFalse((self.directory/"screened.sqlite3").exists())
        self.assertIn("已写入 4 条", self.cli("news-review", "--client", "local"))
        for command in (["judge", "run", "--channel", "news"], ["news-chrome", "screen"], ["news-review"]):
            self.assertIn("未调用模型", self.cli(*command, "--client", "codex"))
        self.assertEqual(self.local.call_count, 1)
        self.assertIn("需补读 2", self.cli("news-review", "--status", "--site", "reuters"))
        results = {x["title"]: x for x in self.show()}
        self.assertEqual(results["Survey"]["points_to"], [URL])
        self.assertEqual(results["Update"]["points_to"], [LINK])
        self.assertEqual(results["Update"]["url"], URL+"update")
        self.assertEqual(results["Pass"]["what"], "")
        self.assertTrue(all(r["standard"] == judge.NEWS_STANDARD for r in results.values()))
        queue = json.loads(self.cli("news-chrome", "queue"))
        self.assertEqual([r["title"] for r in queue], ["Survey", "Review"])
        self.assertEqual(queue[0]["check_points"], ["涉及多少人？"])
        reader = web.Library(self.directory)
        feed = reader.feed(dict(source="@news"))
        self.assertEqual((feed["matched"], feed["total"], feed["labels"]["重点关注"]), (3, 4, 1))
        self.assertEqual(set(feed["tiers"]), {"selected", "重点关注", "普通收录", "略过"})
        regular = reader.feed(dict(source="news/reuters", label="普通收录", tab="screened"))
        self.assertEqual(regular["matched"], 2)
        self.assertTrue(all(x["preview"] == results["Update"]["what"] for x in regular["items"]))
        detail = reader.entries[queue[0]["id"]].detail
        self.assertEqual(detail["review"]["quote"], "Survey")
        self.assertEqual(detail["review"]["points_to"], [detail["url"]])
        self.assertEqual(reader.feed(dict(source="@news", tab="screened", label="略过"))["matched"], 1)
        self.assertEqual(reader.feed(dict(source="@news", tab="raw"))["matched"], 4)
        self.cli("news-chrome", "status")
        with state.database(self.directory) as raw:
            data = dict(id=queue[0]["id"], version=queue[0]["version"], url=URL, access="读到文末",
                        evidence="文末署名", decision="普通收录", summary="核实后的介绍", analysis="")
            news_chrome.review(raw, self.directory, [data], datetime.now(timezone.utc))
        after = web.Library(self.directory).feed(dict(source="@news", tab="screened", label="普通收录"))
        self.assertEqual(after["matched"], 3)
        self.assertIn("核实后的介绍", [it["preview"] for it in after["items"]])

    def test_find_the_news_citing_a_url_after_its_original_without_using_other_links(self):
        related = "https://example.org/recommendation"
        self.add("Survey", URL, links=[related, LINK])
        self.add("Study", LINK)
        self.replies["Survey"] = lambda d: answer(d, role="转述", source_indices=[2])
        self.cli("news-review", "--client", "local")
        reader = web.Library(self.directory)
        query = LINK + "&utm_source=tracker"
        for tab in ("raw", "screened", "events"):
            direct, cited = reader.feed(dict(tab=tab, q=query))["items"]
            if tab == "events":
                source, = reader.event(direct["id"], dict(q=query))["members"]
                self.assertEqual(source["link_match"], dict(kind="url", url=LINK))
                member, = reader.event(cited["id"], dict(q=query))["members"]
                self.assertEqual(member["link_match"], dict(kind="citation", url=LINK))
            else:
                self.assertEqual(direct["title"], "Study")
                self.assertNotIn("cited_url", reader.item(direct["id"], query))
                self.assertEqual(reader.item(cited["id"], query)["cited_url"], LINK)
                self.assertNotIn("cited_url", reader.item(cited["id"]))
            for other in (related, "example.com", LINK + "#new", LINK + " Survey"):
                self.assertEqual(reader.feed(dict(q=other, tab=tab))["matched"], 0)
        self.add("Survey", URL, links=[related])
        reader = web.Library(self.directory)
        self.assertEqual(reader.feed(dict(tab="raw", q=query))["matched"], 1)

    def test_retry_invalid_only_and_invalidate_changed_links(self):
        self.add("Fresh", URL+"fresh")
        self.replies["Survey"] = lambda d: answer(d, role="讨论", source_indices=[2])
        self.assertIn("source_indices", self.cli("judge", "run", "--channel", "news", "--client", "local", error=True))
        self.assertEqual([len(c.args[1]["items"]) for c in self.local.call_args_list], [2, 1])
        self.assertEqual([x["title"] for x in self.show()], ["Fresh"])
        with judge.screened(self.directory, create=False) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT attempt FROM news_validation_errors")], [1, 2])
        self.replies["Survey"] = lambda d: answer(d, role="讨论", source_indices=[1])
        with patch.dict(os.environ, MY_AI_NEWS_REVIEW_WINDOW=NOW):
            self.cli("judge", "run", "--channel", "news", "--client", "local")
            self.assertEqual(self.local.call_count, 2)
        self.cli("news-review", "--client", "local")
        self.add("Survey", URL, links=["https://example.org/new"])
        self.assertIn("待筛 1", self.cli("news-review", "--status"))
        self.assertEqual(web.Library(self.directory).feed(dict(source="@news"))["matched"], 1)
        self.cli("news-review", "--client", "local")
        self.assertEqual(next(x for x in self.show() if x["title"] == "Survey")["points_to"], ["https://example.org/new"])

    def test_old_judgments_human_override_and_client_guards(self):
        item = self.material()
        result = dict(label="O", role="", subjects=[], what="", facts=[], points_to=[], need_more=False, reason="旧判断")
        with judge.screened(self.directory) as db, db:
            judge._store(db, judge._snapshot(item), judge.standard(), "model", "old", NOW, None, result)
        self.assertIn("待筛 1", self.cli("news-review", "--status"))
        with patch.object(brief_clients, "local_reader", return_value=None):
            self.assertIn("未安装", self.cli("news-review", "--client", "local", error=True))
        self.assertIn("单独指定", self.cli("judge", "run", "--client", "local", error=True))
        self.assertIn("未知网站", self.cli("news-review", "--site", "fake", "--client", "local", error=True))
        self.local.assert_not_called()
        self.cli("news-review", "--client", "local")
        self.assertEqual(self.show()[0]["decision"], "普通收录")
        with judge.screened(self.directory) as db, db:
            judge._store(db, judge._snapshot(item), judge.standard(), "human", "用户", NOW, None, result)
        self.assertEqual(self.show()[0]["label"], "O")
        self.assertNotIn("decision", self.show()[0])
        self.assertIn("人工 1", self.cli("news-review", "--status"))
        self.assertIn("未调用模型", self.cli("news-review", "--client", "local"))
        self.assertEqual(self.local.call_count, 1)

    def test_collection_is_opt_in_and_scoped(self):
        self.add("Elsewhere", URL+"other", site="nyt")
        with patch.object(news_text, "collect", return_value=""):
            self.cli("news-text", "--site", "reuters")
            self.local.assert_not_called()
            self.cli("news-text", "--site", "reuters", "--review", "--client", "local")
        self.assertEqual([x["url"] for x in self.show()], [URL])
        self.assertIn("待筛 1", self.cli("news-review", "--status"))

    def test_techmeme_scope_and_subscription_client(self):
        self.add("Elsewhere", URL+"other", site="nyt")
        with state.database(self.directory) as db, db:
            db.execute("""UPDATE news_articles SET related='{"techmeme":{"title":"Survey"}}' WHERE url=?""", (URL,))
        self.assertIn("待筛 1", self.cli("news-review", "--site", "techmeme", "--status"))

        def reply(prompt, model, effort, *, output_schema, timeout):
            self.assertEqual((model, effort, timeout), ("gpt-6-luna", "high", 1200))
            self.assertEqual(output_schema, news_review.codex_schema())
            item, = json.loads(prompt.removeprefix(news_review.instructions()))
            self.assertEqual(item["title"], "Survey")
            return {"items": [answer(item)]}

        with patch.object(brief_clients, "codex", side_effect=reply):
            self.cli("news-review", "--site", "techmeme", "--client", "codex")
        self.local.assert_not_called()
        self.assertEqual([x["url"] for x in self.show()], [URL])
