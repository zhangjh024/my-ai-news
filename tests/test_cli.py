from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from my_ai_news.__main__ import main
from my_ai_news.http import Client, Restricted
from test_state import SOURCE, OTHER, feed


class TestCLI(TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch("my_ai_news.catalog.load", return_value=[SOURCE, OTHER]))
        self.client = self.enterContext(patch("my_ai_news.http.Client")).return_value

    def call(self, cmd, *args):
        out, err = StringIO(), StringIO()
        target = [] if cmd in ("audit", "thread", "models", "hf-blog", "try") else ["--data-dir", self.directory]
        with patch("sys.argv", ["news", cmd, *target, *args]), \
                redirect_stdout(out), redirect_stderr(err):
            try:
                code = main()
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_try_collects_one_source_into_a_disposable_reader(self):
        from my_ai_news import catalog, web

        catalog.load.return_value = [OTHER, replace(SOURCE, id="pydantic-articles")]
        self.client.get.return_value = feed("first", "second")
        visited = []

        def serve(directory, port, *, translate, start_raw):
            self.assertEqual((port, translate, start_raw), (0, False, True))
            self.assertNotEqual(Path(self.directory), directory)
            self.assertEqual(len(web.Library(directory).entries), 2)
            self.assertFalse((directory / "screened.sqlite3").exists())
            visited.append(directory)
            return 0

        with patch("my_ai_news.web.serve", serve):
            self.assertEqual(self.call("try")[0], 0)
            self.client.get.assert_called_once()
            self.assertEqual(self.client.get.call_args.args[0], SOURCE.feed)
            self.client.get.side_effect = Restricted("HTTP 403")
            status, _, message = self.call("try")
            self.assertEqual(status, 1)
            self.assertIn("403", message)
            self.assertEqual(self.client.get.call_count, 2)
            self.assertEqual(len(visited), 1)
            self.assertFalse(visited[0].exists())
            self.assertEqual(self.call("try", "--data-dir", self.directory)[0], 2)
        self.assertFalse(list(Path(self.directory).iterdir()))

    def test_audit_checks_only_filtered_entries_in_the_current_feed(self):
        source = replace(SOURCE, include=("AI",), exclude=("Promo",), require_tags=True)
        self.client.get.return_value = b"""<feed>
            <link rel="next" href="/page2"/>
            <entry><title>Kept Gemini</title><link href="/ok"/><category term="ai"/></entry>
            <entry><title>Gemini Release Notes</title><link href="/omitted"/></entry>
            <entry><title>Gemini &amp; [News]</title><link href="/a(1)"/>
              <category term="AI"/><category term="promo"/><summary>Gemini</summary></entry>
            <entry><title>Missing</title><link href="/b"/><summary>gemini</summary></entry>
            <entry><title>Other</title><link href="/c"/><category term="Web"/>
              <summary>Short</summary><content>private &lt;b&gt;GEMINI&lt;/b&gt;</content></entry>
            <entry><title>Ignore</title><link href="/d"/>
              <content>&lt;script&gt;Gemini&lt;/script&gt;</content></entry>
            </feed>"""
        with patch("my_ai_news.catalog.load", return_value=[source]), \
                patch("my_ai_news.state.database") as database:
            code, output, error = self.call("audit", "--source", source.id, "--contains", "Gemini")
        self.assertEqual((code, error), (0, ""))
        self.client.get.assert_called_once_with(source.feed)
        database.assert_not_called()
        self.assertIn("共 5 条，按分类筛掉 4 条，其中 3 条", output)
        self.assertIn(r"Gemini &amp; \[News\]](https://example.org/a%281%29)", output)
        self.assertIn("命中排除分类 · AI、promo · 标题", output)
        self.assertIn("缺少分类 · 无分类 · 摘录", output)
        self.assertIn("未命中指定分类 · Web · 订阅其余文字", output)
        for text in ["Kept", "private", "Ignore", "omitted"]:
            self.assertNotIn(text, output)

    def test_news_feed_skips_release_notes_but_keeps_standalone_launch_articles(self):
        self.client.get.return_value = """<feed>
            <entry><title>Introducing Tool 2.0</title><link href="/blog/tool-2"/></entry>
            <entry><title>Tool Release Notes</title><link href="/blog/v2"/></entry>
            <entry><title>Major launch</title><link href="/changelog/launch"/></entry>
            <entry><title>Extra</title><link href="/more"/><category term="Change Log"/></entry>
            <entry><title>更新日志</title><link href="/notice"/></entry>
            <entry><title>Model releases</title><link href="/models/releases/"/></entry>
            </feed>""".encode()
        code, output, error = self.call("collect", "--source", SOURCE.id)
        self.assertEqual((code, error), (0, ""))
        self.assertIn("保留 2", output)
        self.client.get.assert_called_once_with(SOURCE.feed)
        for text in (output, self.call("report")[1]):
            self.assertIn("Introducing Tool 2.0", text)
            for excluded in ("Release Notes", "Major launch", "Extra", "更新日志"):
                self.assertNotIn(excluded, text)
        self.assertIn("Model releases", output)

    def test_filter_thread_comments_by_date_only_on_hn(self):
        from test_discussions import thread_page
        for args in (["--site", "v2ex", "--comments-on", "2026-02-02"],
                     ["--comments-on", "2999-02-02"], ["--comments-on", "2026-02-32"]):
            self.assertEqual(self.call("thread", "--id", "7", *args)[0], 2)
        self.client.get.assert_not_called()
        self.client.get.return_value = thread_page().replace(
            b'class="age"><a', b'class="age" title="2026-02-02T12:00:00"><a')
        code, output, _ = self.call("thread", "--id", "7", "--comments-on", "2026-02-02")
        self.assertEqual(code, 0)
        self.assertIn("评论 8", output)
        self.assertNotIn("主帖外链", output)
        self.client.get.assert_called_once_with("https://news.ycombinator.com/item?id=7")

    def test_thread_reads_a_single_page_without_a_database_or_submitted_urls(self):
        from test_discussions import thread_page
        self.client.get.return_value = thread_page()
        self.assertEqual(self.call("thread", "--id", "-7")[0], 1)
        self.client.get.assert_not_called()
        with patch("my_ai_news.catalog.load", side_effect=AssertionError), \
                patch("my_ai_news.state.database", side_effect=AssertionError), \
                patch("my_ai_news.state.read_database", side_effect=AssertionError):
            code, output, error = self.call("thread", "--id", "7")
        self.assertEqual((code, error), (0, ""))
        self.client.get.assert_called_once_with("https://news.ycombinator.com/item?id=7")
        self.assertIn("本页读到 1 条评论正文", output)

    def test_blog_checks_one_public_page_without_opening_the_database(self):
        from test_hf_blog import listing, article
        self.client.get.return_value = listing([article("story", [True, False])])
        with patch("my_ai_news.state.database") as db, patch("my_ai_news.catalog.load") as load:
            code, body, errors = self.call("hf-blog")
        db.assert_not_called()
        load.assert_not_called()
        self.client.get.assert_called_once_with("https://huggingface.co/blog")
        self.assertEqual((code, errors), (0, ""))
        self.assertIn("1 / 2 · 混合署名", body)

    def test_model_sample_does_not_need_a_catalog_or_database(self):
        from test_models import home, detail
        self.client.get.side_effect = [home(), detail("Lab/App"), detail("Lab/Small", "quantized"),
                                       detail("Lab/Extension", "adapter")]
        with patch("my_ai_news.catalog.load", side_effect=AssertionError), \
                patch("my_ai_news.state.database", side_effect=AssertionError):
            code, output, error = self.call("models")
        self.assertEqual((code, error), (0, ""))
        self.assertIn("抽查 3 项", output)
        self.assertEqual(output.count("## "), 2)
        self.assertEqual(self.client.get.call_count, 4)

    def test_openai_thread_uses_only_the_public_topic_page(self):
        from test_discussions import forum_page
        self.client.get.return_value = forum_page()
        with patch("my_ai_news.catalog.load", side_effect=AssertionError), \
                patch("my_ai_news.state.database", side_effect=AssertionError):
            code, output, error = self.call("thread", "--site", "openai", "--id", "7")
        self.assertEqual((code, error), (0, ""))
        self.assertIn("回复 4 · 2 赞", output)
        self.client.get.assert_called_once_with("https://community.openai.com/t/7")

    def test_audit_by_publication_day_keeps_undated_and_out_of_scope_rows_separate(self):
        source = replace(SOURCE, include=("AI",), require_tags=True)
        self.client.get.return_value = b"""<feed>
            <entry><title>Kept</title><link href="/ok"/><category term="AI"/>
              <published>2026-02-01</published></entry>
            <entry><title>New [tool]</title><link href="/new"/><category term="Web"/>
              <published>2026-02-02T01:00:00+02:00</published><summary>API</summary></entry>
            <entry><title>Missing tag</title><link href="/missing"/>
              <published>2026-02-01</published></entry>
            <entry><title>Yesterday</title><link href="/prior"/>
              <published>2026-02-01T01:00:00+02:00</published></entry>
            <entry><title>Only updated</title><link href="/edit"/><updated>2026-02-01</updated></entry>
            <entry><title>Bad date</title><link href="/bad"/><published>2026-02-30</published></entry>
            <entry><title>Hidden</title><link href="/release-notes/v2"/>
              <published>2026-02-01</published></entry>
            <entry><title>Old Changelog</title><link href="/hidden"/></entry>
        </feed>"""
        base = ("audit", "--source", source.id, "--published-on", "2026-02-01")
        with patch("my_ai_news.catalog.load", return_value=[source]), \
                patch("my_ai_news.state.database", side_effect=AssertionError), \
                patch("my_ai_news.state.read_database", side_effect=AssertionError):
            code, output, error = self.call(*base)
            self.assertEqual((code, error), (0, ""))
            self.client.get.assert_called_once_with(source.feed)
            self.assertIn("2026-02-01", output)
            self.assertIn("共 3 条，按分类筛掉 2 条", output)
            self.assertIn("2 条没能核实发布日期", output)
            self.assertIn(r"New \[tool\]", output)
            self.assertIn("Missing tag", output)
            self.assertIn("23:00:00+00:00", output)
            for text in ("Kept", "Yesterday", "Only updated", "Bad date", "Hidden", "Changelog"):
                self.assertNotIn(text, output)
            subset = self.call(*base, "--contains", "API", "--whole-word")[1]
            self.assertIn("其中 1 条", subset)
            self.assertIn("摘录", subset)
            self.assertNotIn("Missing tag", subset)
            empty = self.call(*base[:-1], "2025-12-01")[1]
            self.assertIn("共 0 条", empty)
            self.assertIn("当前订阅页", empty)

    def test_audit_needs_a_keyword_or_publication_day_before_fetching(self):
        for options in [(), ("--published-on", "2026-02-30"),
                        ("--published-on", "2026-02-01", "--whole-word")]:
            with self.subTest(options=options):
                self.assertEqual(self.call("audit", "--source", SOURCE.id, *options)[0], 2)
        self.client.get.assert_not_called()

    def test_audit_word_boundaries_check_the_first_real_match(self):
        source = replace(SOURCE, include=("Keep",))
        self.client.get.return_value = """<feed>
            <entry><title>Rapid</title><link href="/rapid"/><category term="Web"/>
              <summary>API-based</summary></entry>
            <entry><title>Rapidly</title><link href="/rapidly"/><summary>APIs</summary></entry>
            <entry><title>api2 old_API</title><link href="/internal"/></entry>
            <entry><title>新Api上线</title><link href="/zh"/></entry>
            <entry><title>New [API+]</title><link href="/plus"/></entry>
            <entry><title>API</title><link href="/kept"/><category term="keep"/></entry>
            </feed>""".encode()
        with patch("my_ai_news.catalog.load", return_value=[source]), \
                patch("my_ai_news.state.database", side_effect=AssertionError):
            base = ("audit", "--source", source.id, "--contains")
            self.assertIn("其中 5 条", self.call(*base, "API")[1])
            code, output, error = self.call(*base, "API", "--whole-word")
            self.assertEqual((code, error), (0, ""))
            self.assertIn("其中 3 条", output)
            self.assertIn("Web · 摘录", output)
            self.assertIn("新Api上线", output)
            for url in ("/rapidly", "/internal", "/kept"):
                self.assertNotIn(url, output)
            self.assertIn("其中 1 条", self.call(*base, "[API+]", "--whole-word")[1])

    def test_audit_rejects_bad_scope_and_broken_feeds(self):
        for key, code in [("typo", 2), (SOURCE.id, 1)]:
            self.assertEqual(self.call("audit", "--source", key, "--contains", "term")[0], code)
        source = replace(SOURCE, exclude=("Ad",))
        with patch("my_ai_news.catalog.load", return_value=[source]):
            self.assertEqual(self.call("audit", "--source", source.id, "--contains", "  ")[0], 1)
            self.client.get.assert_not_called()
            self.client.get.return_value = feed("term")
            code, output, error = self.call("audit", "--source", source.id, "--contains", "term")
            self.assertEqual((code, output), (1, ""))
            self.assertIn("全部分类缺失", error)

    def test_typo_cannot_trigger_full_collection(self):
        code, _, error = self.call("collect", "--source", SOURCE.id, "--source", "typo")
        self.assertEqual(code, 2)
        self.assertIn("typo", error)
        self.client.get.assert_not_called()
        self.assertFalse(list(Path(self.directory).iterdir()))

    def test_run_exposes_a_partial_model_check_without_repeating_requests(self):
        from test_prompts import SOURCE as prompts, index, page
        self.client.get.side_effect = [index([1, 2]), b"<article/>", page(1)]
        with patch("my_ai_news.catalog.load", return_value=[prompts]):
            code, _, error = self.call("run", "--hour", "0", "--interval", "24")
            self.assertEqual(code, 1)
            self.assertIn("部分失败", error)
            self.assertIn("Model 1", error)
            self.assertIn("近 24 小时核对模型页 1 / 2", self.call("status")[1])
            code, _, error = self.call("run", "--hour", "0", "--interval", "24")
            self.assertEqual(code, 1)
            self.assertIn("未重试", error)
            self.assertEqual(self.client.get.call_count, 3)

    def test_discussions_match_archive_by_url_without_changing_the_digest(self):
        from test_discussions import DAY, result, story
        self.assertEqual(self.call("discussions", "--date", str(DAY))[0], 1)
        self.client.get.assert_not_called()
        self.client.get.return_value = feed("old").replace(
            b"</title>", b"</title><date>2026-01-03</date>")
        self.assertEqual(self.call("collect")[0], 0)
        before = self.call("report")
        db = Path(self.directory) / "news.sqlite3"
        content = db.read_bytes()
        self.client.get.reset_mock()
        self.client.get.return_value = result(story(1), story(2, link=None),
                                              story(3, "https://example.org/old/?utm_source=hn", points=60),
                                              story(4, "https://example.org/old#other"))
        code, output, _ = self.call("discussions", "--date", str(DAY))
        self.assertEqual(code, 0)
        self.assertIn("2 篇直接链接到本地库里的 1 篇", output)
        self.assertEqual(output.count("[old]"), 1)
        self.assertIn("Lab · News", output)
        self.assertIn("Lab · Blog", output)
        self.assertIn("原文日期 2026-01-03", output)
        self.assertLess(output.index("讨论 3"), output.index("讨论 1"))
        self.assertNotIn("讨论 4", output)
        self.assertEqual(self.client.get.call_count, 1)
        self.assertEqual(self.call("report"), before)
        self.assertEqual(db.read_bytes(), content)

    def test_discussions_ignore_retired_sources_and_mixed_feed_release_notes(self):
        from my_ai_news.state import database
        from test_discussions import DAY, result, story
        args = ("discussions", "--date", str(DAY))
        self.client.get.return_value = feed("old")
        self.assertEqual(self.call("collect")[0], 0)
        with database(Path(self.directory)) as db, db:
            db.execute("UPDATE entries SET source='claude-code' WHERE source=?", (OTHER.id,))
        self.client.get.return_value = result(story(1))
        code, body, _ = self.call(*args)
        self.assertEqual(code, 0)
        self.assertIn("Lab · News", body)
        self.assertNotIn("claude-code", body)
        with database(Path(self.directory)) as db, db:
            db.execute("UPDATE entries SET item=json_set(item, '$.title', 'Release Notes') "
                       "WHERE source=?", (SOURCE.id,))
        self.client.get.reset_mock()
        code, _, error = self.call(*args)
        self.assertEqual(code, 1)
        self.assertIn("没有官网条目", error)
        self.client.get.assert_not_called()

    def test_hn_text_posts_list_only_stories_without_a_url_and_never_read_threads(self):
        from test_discussions import DAY, result, story
        args = ("discussions", "--text-posts", "--date", str(DAY))
        ask = dict(story(1, points=81), title="Ask HN: [Agents] <today>?",
                   story_text='<a href="https://github.com/other/thing">ignored</a>')
        del ask["url"]
        self.client.get.return_value = result(
            story(2, link=None), ask, dict(story(3, points=90), title="A linked article"))
        with patch("my_ai_news.state.read_database", side_effect=AssertionError), \
                patch("my_ai_news.catalog.load", side_effect=AssertionError):
            code, text, _ = self.call(*args)
        self.assertEqual(code, 0)
        self.assertIn("3 篇", text)
        self.assertIn("2 篇", text)
        self.assertIn(r"Ask HN: \[Agents\] &lt;today&gt;?", text)
        self.assertIn("81 分 · 3 条评论", text)
        self.assertIn("./news thread --id 1", text)
        self.assertLess(text.index("id=1)"), text.index("id=2)"))
        self.assertNotIn("github.com", text)
        self.assertNotIn("id=3)", text)
        for mode in ("--github-links", "--repositories"):
            self.assertEqual(self.call(*args, mode)[0], 2)
        self.client.get.assert_called_once()
        self.assertEqual(list(Path(self.directory).iterdir()), [])
        self.client.get.return_value = result(story(1, link=[]))
        self.assertEqual(self.call(*args)[0], 1)

    def test_hn_github_links_keep_distinct_events_without_an_archive(self):
        from test_discussions import DAY, result, story
        args = ("discussions", "--github-links", "--date", str(DAY))
        root = "https://github.com/Lab/Tool"
        self.client.get.return_value = result(
            story(1, root + "/blob/main/a.pdf", points=55),
            dict(story(2, root.lower() + "/blob/main/b.pdf", points=81), title="Two [files]"),
            story(3, root + "/"), story(4, "https://github.com/other/tool/issues/3"),
            story(5, root + "/commits/main"), story(6, "https://example.org/lab/tool"))
        with patch("my_ai_news.state.read_database", side_effect=AssertionError), \
                patch("my_ai_news.catalog.load", side_effect=AssertionError):
            code, text, _ = self.call(*args)
        self.assertEqual(code, 0)
        self.assertIn("4 篇主帖", text)
        self.assertIn("2 个仓库名", text)
        self.assertEqual(text.count("## `lab/tool`"), 1)
        self.assertEqual(text.count("[文件]"), 2)
        self.assertIn(root + "/blob/main/a.pdf", text)
        self.assertIn(r"Two \[files\]", text)
        self.assertLess(text.index("id=2)"), text.index("id=1)"))
        self.assertNotIn("id=5)", text)
        self.assertNotIn("id=6)", text)
        self.assertEqual(self.call(*args, "--repositories")[0], 2)
        self.client.get.assert_called_once()
        self.assertEqual(list(Path(self.directory).iterdir()), [])

    def test_repository_discussions_join_dated_snapshots_without_registering_news(self):
        from my_ai_news.state import database
        from test_discussions import DAY, result, story
        args = ("discussions", "--repositories", "--date", str(DAY))
        with database(Path(self.directory)) as db:
            self.assertEqual(self.call(*args)[0], 1)
            self.client.get.assert_not_called()
            with db:
                db.execute("INSERT INTO github_search(day, position, page, observed, total, pages, repo_id, repo, stars, "
                           "description, created, source, forks) "
                           "VALUES ('2026-02-03',1,1,'test',1,1,10,'Lab/Tool',50,'','','page',NULL)")
                db.execute("INSERT INTO github_trending(day, observed, rank, repo, stars, today, repo_id, description) "
                           "VALUES ('2026-01-31','test',1,'lab/tool',10,2,10,'')")
                db.execute("INSERT INTO paper_editions VALUES (1,'2026-02-02',NULL,'test','test')")
                db.execute("INSERT INTO daily_papers VALUES (1,1,'2601.12345','Paper','2026-01-30',1,"
                           "'lab/tool',NULL)")
        origin = "https://github.com/lab/tool"
        root = dict(story(1, origin, points=70), title="Read [this]")
        self.client.get.return_value = result(
            root, story(2, origin + "/issues/10#issuecomment-1", points=55),
            story(3, origin + "/releases/tag/v1.0.0", points=67),
            story(4, origin + "/pull/9"), story(5, origin + "/blob/main/README.md"),
            story(6, "https://github.com/other/tool"), story(7, "https://other.org/lab/tool"),
            story(8, origin + "/commits/main"), story(9, origin + "/issues"))
        path = Path(self.directory) / "news.sqlite3"
        before = path.read_bytes()
        code, text, _ = self.call(*args)
        self.assertEqual(code, 0)
        self.assertIn("5 篇主帖", text)
        self.assertIn("1 个仓库名", text)
        self.assertIn(r"Read \[this\]", text)
        for marker in ("2026-02-03", "2026-01-31", "2026-02-02", "2601.12345", "2026-01-30",
                       "issue", "PR", "发布", "文件", "项目", "#issuecomment-1"):
            self.assertIn(marker, text)
        self.assertNotIn("id=6)", text)
        self.assertNotIn("id=8)", text)
        self.assertLess(text.index("id=3)"), text.index("id=2)"))
        self.assertEqual(self.client.get.call_count, 1)
        self.assertEqual(path.read_bytes(), before)

    def test_papers_show_replaced_and_missing_repositories_separately(self):
        from test_papers import DAY, page, paper

        first = page(paper(repo="org/old", stars=9),
                     paper("2601.00002", repo="org/unlisted"),
                     paper("2601.00003", repo="org/stable", stars=0),
                     paper("2601.00004", repo="org/added"),
                     paper("2601.00005", repo="org/missing", stars=8))
        next_page = page(paper(repo="org/other", stars=0),
                         paper("2601.00002"),
                         paper("2601.00003", repo="org/stable", stars=12),
                         paper("2601.00004", repo="org/added", stars=0),
                         paper("2601.00005", repo="org/missing"))
        self.client.get.side_effect = [first, next_page]
        self.assertEqual(self.call("papers")[0], 0)
        code, report, _ = self.call("papers")
        self.assertEqual(code, 0)
        self.assertIn("更换仓库 · [2601.12345]", report)
        self.assertIn("`org/old` → `org/other`", report)
        self.assertIn("不再列出仓库 · [2601.00002]", report)
        self.assertIn("仓库星数变化 1 篇", report)
        self.assertIn("补充星数 · [2601.00004]", report)
        self.assertIn("不再列出星数 · [2601.00005]", report)
        self.assertEqual(self.call("papers", "--on", str(DAY))[1], report)
        self.assertEqual(self.client.get.call_count, 2)

    def test_papers_use_the_listed_day_and_compare_reordered_papers_by_id(self):
        from my_ai_news.papers import URL
        from my_ai_news.state import read_database
        from test_papers import DAY, page, paper

        prior = DAY - timedelta(days=3)
        first = page(paper(), paper("2601.00002"), previous=prior)
        revised = page(paper("2601.00002", votes=99, repo="demo/research"),
                       paper(), paper("2601.00003"), previous=prior)
        self.client.get.side_effect = [first, first, revised, page(paper()),
                                       page(paper("2601.00004", day=prior), day=prior)]
        code, report, _ = self.call("papers")
        self.assertEqual(code, 0)
        self.assertIn(str(DAY), report)
        self.assertIn(f"上一期 {prior}", report)
        self.client.get.assert_called_once_with(URL)
        self.assertEqual(self.call("papers", "--date", str(DAY))[1], report)
        self.client.get.assert_called_with(URL + "/date/" + str(DAY))
        code, revised_report, _ = self.call("papers")
        self.assertEqual(code, 0)
        self.assertIn("多出 1 个论文编号，已有论文补充仓库 1 篇", revised_report)
        self.assertIn("补充仓库 · [2601.00002]", revised_report)
        self.assertIn("新增编号 · [2601.00003]", revised_report)
        self.assertIn("位置变化 2 篇，点赞数变化 1 篇", revised_report)
        self.assertIn("点赞合计从 20 变为 109", revised_report)
        self.assertIn("99 | `demo/research` |  |", revised_report)
        self.assertEqual(self.call("papers")[0], 1)
        self.assertEqual(self.call("papers", "--on", str(DAY))[1], revised_report)
        self.assertEqual(self.call("papers", "--on", str(prior))[0], 1)
        self.assertEqual(self.call("papers", "--date", str(prior))[0], 0)
        self.assertNotIn("上一期", self.call("papers", "--on", str(DAY))[1])
        self.assertEqual(self.client.get.call_count, 5)
        self.assertNotIn("demo/research", self.call("report")[1])
        self.assertEqual(self.call("report", "--save")[0], 2)
        with read_database(Path(self.directory)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM paper_editions").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT count(*) FROM daily_papers").fetchone()[0], 6)

    def test_paper_errors_do_not_replace_the_current_list_or_open_links(self):
        from test_papers import DAY, page, paper
        self.client.get.side_effect = [Restricted("stop"), page(), page(paper()), page(paper())]
        self.assertEqual(self.call("papers", "--date", str(DAY), "--on", str(DAY))[0], 2)
        self.assertEqual(self.call("papers", "--on", str(DAY))[0], 1)
        self.client.get.assert_not_called()
        for _ in range(2):
            self.assertEqual(self.call("papers")[0], 1)
        self.assertEqual(self.call("papers", "--date", "2026-02-01")[0], 1)
        self.assertEqual(self.call("papers", "--on", str(DAY))[0], 1)
        self.assertEqual(self.call("papers")[0], 0)
        self.assertEqual(self.client.get.call_count, 4)

    @patch("my_ai_news.__main__.datetime")
    def test_trending_is_daily_and_independent_of_the_official_digest(self, clock):
        from test_trending import daily
        from my_ai_news.trending import URL

        clock.now.return_value = datetime(2026, 12, 1, 23, 50, tzinfo=timezone.utc)
        self.client.get.side_effect = [daily(("team/test", 440, 40)),
                                       daily(("org/new", 600, 70), ("Team/Test", 460, 17))]
        first = self.call("trending")
        self.assertEqual(first[0], 0)
        self.assertIn("2026-12-01", first[1])
        self.assertIn("https://github.com/team/test", first[1])
        self.assertEqual(self.call("trending"), first)
        self.client.get.assert_called_once_with(URL)
        clock.now.return_value += timedelta(minutes=20)
        second = self.call("trending")
        self.assertIn("2026-12-02", second[1])
        self.assertIn("460 | 17 | 2 |", second[1])
        self.assertEqual(self.call("trending", "--on", "2026-12-01"), first)
        self.assertEqual(self.call("trending", "--on", "2026-12-03")[0], 1)
        self.assertEqual(self.client.get.call_count, 2)
        self.assertNotIn("team/test", self.call("report")[1])
        self.assertEqual(self.call("report", "--save")[0], 2)

    def test_failed_trending_reads_do_not_save_a_partial_snapshot(self):
        from test_trending import daily
        self.client.get.side_effect = [Restricted("验证页"), daily(),
                                       daily(("team/demo", 60, 3), ("lab/a", "2k", 17)),
                                       daily(("team/demo", 62, 3))]
        for _ in range(3):
            code, out, error = self.call("trending")
            self.assertEqual((code, out), (1, ""))
            self.assertTrue(error)
        self.assertIn("62 | 3 | 1 |", self.call("trending")[1])

    @patch("my_ai_news.github_search.datetime")
    def test_search_snapshots_compare_only_matching_ids_on_adjacent_days(self, clock):
        from test_github_search import DAY, api

        clock.now.return_value = datetime.combine(DAY, datetime.min.time(), timezone.utc)
        clock.fromisoformat = datetime.fromisoformat
        next_day = DAY + timedelta(days=1)
        self.client.get.side_effect = [
            api((1, "team/a", 501), (2, "org/b", 400)),
            api((3, "team/a", 602), (1, "team/renamed", 520), (2, "org/b", 398), day=next_day),
            api((2, "org/b", 412), day=DAY + timedelta(days=3)),
        ]
        code, first, _ = self.call("github-search")
        self.assertEqual(code, 0)
        self.assertIn("来源：搜索接口。已取全，收录候选 2 / 2。", first)
        self.assertIn("第一份快照", first)
        self.assertIn("| 501 |  |", first)
        self.assertEqual(self.call("github-search")[1], first)
        for flags in (("--pages", "2", "--on", str(DAY)), ("--on", str(DAY), "--pages", "2")):
            with self.subTest(flags=flags):
                self.assertEqual(self.call("github-search", *flags)[:2], (2, ""))
        clock.now.return_value += timedelta(days=1)
        code, second, _ = self.call("github-search")
        self.assertEqual(code, 0)
        # A reused name with a new ID is a first sighting. The renamed one keeps its history.
        self.assertIn("今天第一次出现（1 个）", second)
        self.assertIn("| 602 |  |", second)
        self.assertIn("| 520 | +19 |", second)
        self.assertNotIn("398", second)
        self.assertIn("| 398 | -2 |", self.call("github-search", "--all")[1])
        clock.now.return_value += timedelta(days=2)
        later = self.call("github-search")[1]
        self.assertIn("不是前一天", later)
        self.assertIn("今天第一次出现（0 个）", later)
        self.assertIn("| 412 |  |", self.call("github-search", "--all")[1])
        self.assertEqual(self.call("github-search", "--on", str(DAY))[1], first)
        self.assertEqual(self.call("github-search", "--on", str(next_day))[1], second)
        self.assertEqual(self.client.get.call_count, 3)
        self.assertNotIn("team/renamed", self.call("report")[1])
        self.assertEqual(self.call("report", "--save")[0], 2)

    @patch("my_ai_news.github_search.datetime")
    def test_partial_search_is_labelled_and_bad_page_limits_do_not_fetch(self, clock):
        from test_github_search import DAY, search

        self.enterContext(patch("my_ai_news.catalog.load", side_effect=ValueError("官网清单不可用")))
        clock.now.return_value = datetime.combine(DAY, datetime.min.time(), timezone.utc)
        # The API is refused, so the first page of the public search is read instead.
        self.client.get.side_effect = [Restricted("HTTP 403"), search((1, "team/a", 501), pages=3, total=3)]
        self.assertEqual(self.call("github-search", "--pages", "0")[0], 2)
        self.assertEqual(self.call("github-search", "--on", str(DAY), "--pages", "2")[0], 2)
        self.assertFalse(list(Path(self.directory).iterdir()))
        code, report, _ = self.call("github-search", "--pages", "1")
        self.assertEqual(code, 0)
        self.assertIn("来源：网页搜索。只读了部分结果", report)
        self.assertIn("候选 1 / 3", report)
        self.assertEqual(self.call("github-search", "--pages", "2")[1], report)
        self.assertEqual(self.client.get.call_count, 2)

    def test_status_does_not_initialize_an_empty_or_mistyped_directory(self):
        path = Path(self.directory) / "unknown"
        code, _, err = self.call("status", "--data-dir", str(path))
        self.assertEqual(code, 1)
        self.assertIn("没有采集库", err)
        self.assertFalse(path.exists())
        self.client.get.assert_not_called()

    def test_report_queries_cannot_create_an_empty_archive(self):
        path = Path(self.directory) / "unknown"
        for args in [(), ("--published-on", "2026-01-02"), ("--saved", "2026-01-02")]:
            code, _, err = self.call("report", "--data-dir", str(path), *args)
            self.assertEqual(code, 1)
            self.assertIn("没有采集库", err)
            self.assertFalse(path.exists())
        self.assertEqual(self.call("report", "--data-dir", str(path), "--save")[0], 2)
        self.assertEqual(self.call("report", "--data-dir", str(path), "--restore", "2026-03-01")[0], 2)
        self.assertFalse(path.exists())
        self.client.get.assert_not_called()

    def test_slow_output_does_not_hold_a_reader_lock_against_collection(self):
        from contextlib import closing
        import sqlite3

        self.client.get.return_value = feed("base")
        self.assertEqual(self.call("collect")[0], 0)
        day = Path(self.call("report", "--save")[1].strip()).stem
        real_print = print

        def check_writer(*args, **kwargs):
            with closing(sqlite3.connect(Path(self.directory) / "news.sqlite3", timeout=0)) as writer:
                try:
                    writer.execute("BEGIN EXCLUSIVE")
                except sqlite3.OperationalError as exc:
                    self.fail(f"output kept a read transaction open: {exc}")
                writer.rollback()
            real_print(*args, **kwargs)

        for cmd in (("status",), ("report",), ("report", "--saved", day),
                    ("report", "--published-on", day), ("run", "--dry-run")):
            with self.subTest(cmd=cmd), patch("builtins.print", side_effect=check_writer):
                code, out, _ = self.call(*cmd)
                self.assertEqual(code, 0)
                self.assertTrue(out)

    def test_preview_is_read_only_while_a_collection_is_in_flight(self):
        from my_ai_news.state import database
        from test_state import NOW

        path = Path(self.directory)
        with database(path) as db:
            with db:
                db.execute("INSERT INTO runs(source, observed, status) VALUES (?,?,?)",
                           (SOURCE.id, NOW, "running"))
            archive = path / "news.sqlite3"
            before = archive.read_bytes()
            code, text, _ = self.call("report")
            self.assertEqual(code, 0)
            self.assertIn("尚未完成", text)
            self.assertIn("已检查 0 / 2", text)
            self.assertIn("失败 0 个，尚未完成 1 个，本期未查 1 个，尚未接入 0 个", text)
            self.assertIn("无法判断", text)
            self.assertEqual(self.call("report", "--published-on", "2026-01-02")[0], 0)
            code, plan, _ = self.call("run", "--dry-run")
            self.assertEqual(code, 0)
            self.assertIn("尚未完成 1 个", plan)
            self.assertIn("尚未完成 · a", plan)
            self.assertIn("待采集 · b", plan)
            self.assertEqual(self.call("report", "--save")[0], 1)
        self.assertEqual(self.call("report")[0], 0)
        self.assertEqual(self.call("report", "--published-on", "2026-01-02")[0], 0)
        self.assertEqual(archive.read_bytes(), before)
        self.client.get.assert_not_called()

    def test_status_keeps_last_success_after_report_and_later_failure(self):
        dated = feed("undated", "latest", "old").replace(
            b">latest</title>", b">latest</title><date>2026-01-03T02:00:00+05:00</date>")
        dated = dated.replace(b">old</title>", b">old</title><date>2026-01-01</date>")
        self.client.get.side_effect = [dated, Restricted("需要验证")]
        self.assertEqual(self.call("collect", "--source", SOURCE.id)[0], 0)
        self.assertEqual(self.call("report", "--save")[0], 0)
        code, text, _ = self.call("status")
        self.assertEqual(code, 0)
        self.assertIn("2026-01-02", text)
        self.assertIn("2/3", text)
        self.assertIn("未采集", text)
        self.assertEqual(self.call("collect", "--source", SOURCE.id)[0], 1)
        db = Path(self.directory) / "news.sqlite3"
        before = db.read_bytes()
        code, text, _ = self.call("status")
        self.assertEqual(code, 0)
        self.assertIn("失败", text)
        self.assertIn("需要验证", text)
        self.assertIn("2026-01-02", text)
        self.assertIn("2/3", text)
        self.assertEqual(db.read_bytes(), before)
        self.assertEqual(self.client.get.call_count, 2)

    @patch("my_ai_news.__main__.datetime")
    def test_run_uses_the_offset_at_the_actual_start_of_the_slot(self, clock):
        import os
        import time

        self.addCleanup(time.tzset)
        self.enterContext(patch.dict(os.environ, TZ="America/New_York"))
        time.tzset()
        instant = datetime(2026, 11, 1, 0, 10, tzinfo=timezone.utc)
        clock.now.side_effect = lambda tz=None: datetime.fromtimestamp(instant.timestamp(), tz)
        self.client.get.side_effect = [feed("a"), feed("b")]
        self.assertEqual(self.call("run")[0], 0)
        instant += timedelta(hours=6)  # 01:10 local, after the clock went back.
        self.assertIn("本轮 0 个来源", self.call("run")[1])
        self.assertEqual(self.client.get.call_count, 2)

    @patch("my_ai_news.__main__.datetime")
    def test_late_edition_keeps_earlier_gaps_after_checks_resume(self, clock):
        first = datetime(2026, 12, 12, 8, 1, tzinfo=timezone.utc)
        self.client.get.return_value = feed("same")
        for hours in (0, 16):
            clock.now.return_value = first + timedelta(hours=hours)
            self.assertEqual(self.call("run")[0], 0)
        # The missed 14:00 slot has fallen outside the most recent local day.
        clock.now.return_value = first + timedelta(hours=37)
        plan = self.call("run", "--dry-run")[1]
        self.assertEqual(self.client.get.call_count, 4)
        self.assertEqual(self.call("run")[0], 0)
        report = (Path(self.directory) / "reports/2026-12-13.md").read_text()
        for text in (plan, report):
            self.assertIn("更早有 1 个时段", text)
            self.assertIn("12-12 14:00 起 2 个来源无采集记录", text)
            for hour in ("02", "08", "14"):
                self.assertIn(f"12-13 {hour}:00 起 2 个来源无采集记录", text)
            self.assertNotIn("间隔超过 24 小时", text)
        self.assertNotIn("无采集记录", self.call("run", "--dry-run")[1])

    @patch("my_ai_news.__main__.datetime")
    def test_skipped_slot_survives_recovery_until_the_next_scheduled_edition(self, clock):
        first = datetime(2026, 12, 12, 8, 1, tzinfo=timezone.utc)
        self.client.get.return_value = feed("same")
        for hours in (0, 16, 18):
            clock.now.return_value = first + timedelta(hours=hours)
            self.assertEqual(self.call("run")[0], 0)
        clock.now.return_value = first + timedelta(days=1)
        code, plan, _ = self.call("run", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("12-12 14:00", plan)
        self.assertIn("2 个来源无采集记录", plan)
        self.assertEqual(self.client.get.call_count, 6)
        self.assertEqual(self.call("run")[0], 0)
        report = (Path(self.directory) / "reports/2026-12-13.md").read_text()
        self.assertIn("12-12 14:00", report)
        self.assertIn("2 个来源无采集记录", report)
        self.assertNotIn("间隔超过 24 小时", report)
        self.assertIn("已检查 2 / 2", report)
        self.assertNotIn("无采集记录", self.call("run", "--dry-run")[1])
        self.assertEqual(self.call("run")[0], 0)
        self.assertEqual(self.client.get.call_count, 8)

    @patch("my_ai_news.__main__.datetime")
    def test_dry_run_before_first_collection_does_not_create_anything(self, clock):
        clock.now.return_value = datetime(2026, 3, 1, 7, 50, tzinfo=timezone.utc)
        path = Path(self.directory) / "uninitialized"
        code, plan, _ = self.call("run", "--dry-run", "--browser", "--data-dir", str(path))
        self.assertEqual(code, 0)
        self.assertIn("尚无采集库", plan)
        self.assertIn("待采集 2 个", plan)
        self.assertIn("未到出报时间", plan)
        self.assertIn("02:00", plan)
        self.assertFalse(path.exists())
        self.client.get.assert_not_called()

    @patch("my_ai_news.__main__.datetime")
    def test_dry_run_warns_before_unregistered_file_and_never_creates_a_database(self, clock):
        clock.now.return_value = datetime(2026, 3, 1, 10, 10, tzinfo=timezone.utc)
        path = Path(self.directory)
        target = path / "reports" / "2026-03-01.md"
        target.parent.mkdir()
        target.write_text("private notes")
        code, plan, _ = self.call("run", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("已有同名文件", plan)
        self.assertNotIn("今日已出报", plan)
        self.assertNotIn("private notes", plan)
        self.assertEqual(target.read_text(), "private notes")
        self.assertEqual(list(path.iterdir()), [target.parent])
        self.assertNotEqual(self.call("run", "--dry-run", "--data-dir", str(target))[0], 0)
        self.client.get.assert_not_called()

    @patch("my_ai_news.__main__.datetime")
    def test_readers_recognize_only_complete_unregistered_reports(self, clock):
        clock.now.return_value = datetime(2026, 3, 1, 9).astimezone()
        self.client.get.side_effect = [feed("base"), feed("early", "base"),
                                       feed("later", "early", "base")]
        for _ in range(2):
            self.assertEqual(self.call("collect", "--source", SOURCE.id)[0], 0)
        with patch("my_ai_news.report._register", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.call("report", "--save")
        root = Path(self.directory)
        path = root / "reports" / "2026-03-01.md"
        first = path.read_text()
        self.assertIn("[early]", first)
        self.assertEqual(self.call("collect", "--source", SOURCE.id)[0], 0)
        before = (root / "news.sqlite3").read_bytes()
        code, body, note = self.call("report")
        self.assertEqual(code, 0)
        self.assertIn("待补登记", note)
        self.assertIn("[later]", body)
        self.assertNotIn("[early]", body)
        self.assertIn("待补登记", self.call("run", "--dry-run")[1])
        self.assertEqual(self.call("report", "--saved", "2026-03-01")[1], first)
        path.write_text(first + "notes")
        self.assertIn("[early]", self.call("report")[1])
        self.assertNotIn("待补登记", self.call("run", "--dry-run")[1])
        self.assertEqual(self.call("report", "--saved", "2026-03-01")[0], 1)
        self.assertEqual(path.read_text(), first + "notes")
        path.unlink()
        self.assertIn("[early]", self.call("report")[1])
        self.assertFalse(path.exists())
        self.assertEqual((root / "news.sqlite3").read_bytes(), before)
        path.write_text(first)
        clock.now.return_value += timedelta(days=1)
        preview = self.call("report")[1]
        saved = Path(self.call("report", "--save")[1].strip())
        self.assertEqual(saved.read_text(), preview)
        self.assertNotIn("[early]", preview)
        self.assertNotIn("待补登记", self.call("report")[2])
        self.assertEqual(self.client.get.call_count, 3)

    @patch("my_ai_news.__main__.datetime")
    def test_rollback_rechecks_a_future_success_once_and_keeps_earlier_results(self, clock):
        clock.now.return_value = datetime(2026, 3, 1, 8, 10, tzinfo=timezone.utc)
        self.client.get.return_value = feed("known")
        self.assertEqual(self.call("collect", "--source", OTHER.id)[0], 0)
        clock.now.return_value = datetime(2026, 3, 2, 8, 10, tzinfo=timezone.utc)
        self.assertEqual(self.call("collect")[0], 0)
        clock.now.return_value = datetime(2026, 3, 1, 8, 20, tzinfo=timezone.utc)
        self.assertIn("核对时钟", self.call("report")[1])
        self.assertIn("待采集 1 个", self.call("run", "--dry-run")[1])
        self.assertEqual(self.client.get.call_count, 3)
        self.client.get.return_value = feed("new", "known")
        self.assertIn("本轮 1 个来源", self.call("run")[1])
        self.assertEqual(self.client.get.call_args.args[0], SOURCE.feed)
        self.assertIn("本轮 0 个来源", self.call("run")[1])
        self.assertEqual(self.client.get.call_count, 4)
        saved = self.call("report", "--saved", "2026-03-01")[1]
        self.assertIn("[new]", saved)
        self.assertIn("核对时钟", saved)

    @patch("my_ai_news.__main__.datetime")
    def test_dry_run_predicts_due_sources_failures_and_report_recovery(self, clock):
        clock.now.return_value = datetime(2026, 3, 1, 11, 10, tzinfo=timezone.utc)
        args = ("--hour", "5", "--interval", "6")
        self.client.get.side_effect = [Restricted("验证页"), feed("b")]
        self.assertEqual(self.call("collect", "--source", "a")[0], 1)
        archive = Path(self.directory) / "news.sqlite3"
        before = archive.read_bytes()
        code, plan, _ = self.call("run", "--dry-run", *args)
        self.assertEqual(code, 0)
        self.assertIn("11:00", plan)
        self.assertIn("待采集 1 个", plan)
        self.assertIn("待采集 · b", plan)
        self.assertIn("本时段不重试 · a", plan)
        self.assertIn("验证页", plan)
        self.assertIn("今日待出报", plan)
        self.assertEqual(archive.read_bytes(), before)
        self.assertFalse((archive.parent / "reports").exists())
        code, result, _ = self.call("run", *args)
        self.assertEqual(code, 1)
        self.assertIn("本轮 1 个来源", result)
        target = Path(result.splitlines()[-1])
        self.assertTrue(target.is_file())
        _, plan, _ = self.call("run", "--dry-run", *args)
        self.assertIn("待采集 0 个", plan)
        self.assertIn("今日已出报", plan)
        target.write_text("my notes")
        self.assertIn("与出报副本不一致", self.call("run", "--dry-run", *args)[1])
        self.assertEqual(target.read_text(), "my notes")
        target.unlink()
        self.assertIn("待补回", self.call("run", "--dry-run", *args)[1])
        self.assertFalse(target.exists())
        clock.now.return_value += timedelta(hours=6)
        _, next_slot, _ = self.call("run", "--dry-run", *args)
        self.assertIn("待采集 2 个", next_slot)
        self.assertNotIn("验证页", next_slot)
        self.assertEqual(self.client.get.call_count, 2)

    def test_official_redirect_to_release_notes_is_not_followed_or_saved(self):
        from urllib.error import HTTPError
        from my_ai_news.state import read_database
        source = replace(SOURCE, exclude=("Promo",))
        self.enterContext(patch("my_ai_news.http.time.sleep"))
        calls = []

        def fetch(request, **kwargs):
            calls.append(request.full_url)
            if request.full_url == source.feed:
                raise HTTPError(source.feed, 302, "", {"Location": "/docs/release-notes/feed"}, BytesIO())
            return BytesIO(feed("story").replace(b"</item>", b"<category>AI</category></item>"))

        with patch("my_ai_news.catalog.load", return_value=[source, OTHER]), \
                patch("my_ai_news.http.Client", Client), patch("my_ai_news.http.build_opener") as opener:
            opener.return_value.open.side_effect = fetch
            for args in [("audit", "--source", source.id, "--contains", "story"), ("collect",)]:
                code, _, error = self.call(*args)
                self.assertEqual(code, 1)
                self.assertIn("版本说明", error)
        self.assertEqual(calls, [source.feed, source.feed, OTHER.feed])
        with read_database(Path(self.directory)) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT source FROM entries")], [OTHER.id])

    @patch("my_ai_news.__main__.datetime")
    def test_skip_host_from_a_manual_stop_is_explicit_and_scoped(self, clock):
        from my_ai_news.state import read_database
        clock.now.return_value = datetime(2026, 3, 1, 8, tzinfo=timezone.utc)
        third = replace(OTHER, id="c", feed="https://different.example.org/news")
        root = Path(self.directory)
        with patch("my_ai_news.catalog.load", return_value=[SOURCE, OTHER, third]), \
                patch("my_ai_news.http.Client", Client), patch("my_ai_news.http.build_opener") as opener:
            fetch = opener.return_value.open
            fetch.side_effect = [BytesIO(feed("first")), BytesIO(feed("second", "first"))]
            for name in ("example.ogr", "https://example.org/", ""):
                code, _, err = self.call("collect", "--skip-host", name)
                self.assertEqual(code, 2)
                self.assertIn("未知的域名", err)
            args = ("--skip-host", "EXAMPLE.org")
            code, plan, _ = self.call("run", "--dry-run", *args)
            self.assertEqual(code, 0)
            self.assertIn("本次指定跳过 · example.org", plan)
            self.assertFalse(list(root.iterdir()))
            code, _, err = self.call("collect", "--source", "a", *args)
            self.assertEqual(code, 1)
            self.assertIn("跳过 example.org，未发起请求", err)
            fetch.assert_not_called()
            code, out, err = self.call("run")
            self.assertEqual(code, 1)
            self.assertIn("同域名", err)
            self.assertIn("c 首次建基线", out)
            self.assertIn("跳过 example.org", Path(out.splitlines()[-1]).read_text())
            clock.now.return_value += timedelta(hours=6)
            self.assertEqual(self.call("run", *args)[0], 1)
            self.assertEqual(self.call("run")[0], 1)
            self.assertEqual([c.args[0].full_url for c in fetch.call_args_list], [third.feed] * 2)
            with read_database(root) as db:
                self.assertEqual({r[0] for r in db.execute("SELECT source FROM entries")}, {"c"})
                self.assertEqual(db.execute("SELECT count(*) FROM changes WHERE source='c'").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT count(*) FROM runs WHERE status='error'").fetchone()[0], 4)

    @patch("my_ai_news.__main__.datetime")
    def test_run_resumes_domain_stops_after_a_separate_collection(self, clock):
        from urllib.error import HTTPError
        clock.now.return_value = datetime(2026, 3, 1, 8, tzinfo=timezone.utc)
        third = replace(OTHER, id="c", feed="https://different.example.org/news")
        fetch = Mock(side_effect=[HTTPError(SOURCE.feed, 429, "stop", {}, BytesIO()),
                                  *(BytesIO(feed("a")) for _ in range(4))])

        def reader(**kwargs):
            instance = Client(pause=0, **kwargs)
            instance._open = fetch
            return instance

        with patch("my_ai_news.catalog.load", return_value=[SOURCE, OTHER, third]), \
                patch("my_ai_news.http.Client", side_effect=reader):
            self.assertEqual(self.call("collect", "--source", "a")[0], 1)
            archive = Path(self.directory) / "news.sqlite3"
            before = archive.read_bytes()
            _, plan, _ = self.call("run", "--dry-run")
            self.assertEqual(archive.read_bytes(), before)
            self.assertEqual(fetch.call_count, 1)
            code, output, err = self.call("run")
            self.assertEqual(code, 1)
            self.assertEqual([c.args[0].full_url for c in fetch.call_args_list], [SOURCE.feed, third.feed])
            self.assertIn("example.org", plan)
            self.assertIn("同域名", err)
            self.assertIn("c 首次建基线", output)
            self.assertEqual(self.call("run")[0], 1)
            self.assertEqual(fetch.call_count, 2)
            clock.now.return_value += timedelta(hours=6)
            self.assertNotIn("example.org", self.call("run", "--dry-run")[1])
            self.assertEqual(self.call("run")[0], 0)
            self.assertEqual(fetch.call_count, 5)

    @patch("my_ai_news.__main__.datetime")
    def test_same_slot_keeps_failures_visible_without_retrying(self, clock):
        clock.now.return_value = datetime(2026, 3, 1, 8, tzinfo=timezone.utc)
        self.client.get.side_effect = [Restricted("验证页"), feed("base"), feed("fixed")]
        code, first, _ = self.call("run")
        self.assertEqual(code, 1)
        path = Path(first.splitlines()[-1])
        original = path.read_bytes()
        code, again, err = self.call("run")
        self.assertEqual(code, 1)
        self.assertIn("本轮 0 个来源", again)
        self.assertIn("a 本时段仍有失败", err)
        self.assertIn("验证页", err)
        self.assertEqual(self.client.get.call_count, 2)
        self.assertEqual(self.call("collect", "--source", SOURCE.id)[0], 0)
        code, _, err = self.call("run")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.client.get.call_count, 3)
        self.assertEqual(path.read_bytes(), original)

    @patch("my_ai_news.__main__.datetime")
    def test_collecting_a_missing_source_does_not_hide_an_earlier_failure(self, clock):
        clock.now.return_value = datetime(2026, 3, 1, 4, tzinfo=timezone.utc)
        self.client.get.side_effect = [feed("base"), Restricted("访问受限"), feed("other"),
                                       feed("base"), feed("other")]
        self.assertEqual(self.call("collect", "--source", SOURCE.id)[0], 0)
        self.assertEqual(self.call("collect", "--source", SOURCE.id)[0], 1)
        code, out, err = self.call("run")
        self.assertEqual(code, 1)
        self.assertIn("本轮 1 个来源", out)
        self.assertIn("访问受限", err)
        self.assertEqual(self.client.get.call_count, 3)
        clock.now.return_value += timedelta(hours=6)
        code, out, err = self.call("run")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("本轮 2 个来源", out)
        self.assertEqual(self.client.get.call_count, 5)

    @patch("my_ai_news.__main__.datetime")
    def test_repeating_a_slot_does_not_refetch_or_consume_later_news(self, clock):
        morning = datetime(2026, 3, 1, 8, tzinfo=timezone.utc)
        instant = morning
        clock.now.side_effect = lambda *args: instant
        self.client.get.side_effect = [feed("a"), feed("b"), feed("later", "a"), feed("b"),
                                       feed("later", "a"), feed("b")]

        first = self.call("run")
        self.assertEqual(first[0], 0)
        path = Path(first[1].splitlines()[-1])
        original = path.read_bytes()
        instant += timedelta(minutes=30)
        self.assertIn("本轮 0 个来源", self.call("run")[1])
        self.assertEqual(self.client.get.call_count, 2)
        instant = morning + timedelta(hours=6)
        self.assertIn("新增 1", self.call("run")[1])
        self.assertEqual(path.read_bytes(), original)
        self.assertIn("[later]", self.call("report")[1])
        instant = morning + timedelta(days=1)
        second = self.call("run")
        self.assertEqual(second[0], 0)
        self.assertEqual(Path(second[1].splitlines()[-1]).read_text().count("[later]"), 1)
        self.assertEqual(self.client.get.call_count, 6)
        self.assertNotIn("[later]", self.call("report")[1])

    @patch("my_ai_news.__main__.datetime")
    def test_read_original_digest_without_replacing_edits_or_changing_progress(self, clock):
        clock.now.return_value = datetime(2026, 3, 1, 8, tzinfo=timezone.utc)
        self.client.get.side_effect = [feed("base"), feed("other"), feed("later", "base")]
        _, out, err = self.call("run")
        self.assertEqual(err, "")
        path = Path(out.splitlines()[-1])
        first = path.read_text()
        self.call("collect", "--source", SOURCE.id)
        day = "2026-03-01"
        path.write_text("my notes")
        for cmd in [("run",), ("report", "--save"), ("report", "--restore", day)]:
            code, _, err = self.call(*cmd)
            self.assertEqual(code, 0)
            self.assertIn("--saved " + day, err)
            self.assertEqual(path.read_text(), "my notes")
        db = Path(self.directory) / "news.sqlite3"
        before = db.read_bytes()
        with patch("my_ai_news.catalog.load", side_effect=ValueError("broken config")):
            self.assertEqual(self.call("report", "--saved", day), (0, first, ""))
        self.assertEqual(path.read_text(), "my notes")
        path.unlink()
        self.assertEqual(self.call("report", "--saved", day), (0, first, ""))
        self.assertFalse(path.exists())
        self.assertEqual(self.call("report", "--saved", "2026-02-28")[0], 1)
        self.assertEqual(self.call("report", "--saved", day, "--save")[0], 2)
        self.assertEqual(db.read_bytes(), before)
        self.assertIn("[later]", self.call("report")[1])
        self.assertEqual(self.client.get.call_count, 3)

    @patch("my_ai_news.__main__.datetime")
    def test_restoring_a_missing_digest_never_consumes_later_entries(self, clock):
        clock.now.return_value = datetime(2026, 3, 1, 8, tzinfo=timezone.utc)
        self.client.get.side_effect = [feed("a"), feed("b"), feed("later", "a")]
        code, out, _ = self.call("run")
        path = Path(out.splitlines()[-1])
        first = path.read_bytes()
        self.assertEqual(code, 0)
        self.call("collect", "--source", SOURCE.id)
        path.unlink()
        self.assertEqual(self.call("run")[0], 0)
        self.assertEqual(path.read_bytes(), first)
        clock.now.return_value += timedelta(days=1)
        path.unlink()
        with patch("my_ai_news.catalog.load", side_effect=ValueError("broken config")):
            self.assertEqual(self.call("report", "--restore", "2026-03-01")[0], 0)
        self.assertEqual(path.read_bytes(), first)
        path.write_text("local notes")
        self.assertEqual(self.call("report", "--restore", "2026-03-01")[0], 0)
        self.assertEqual(path.read_text(), "local notes")
        self.assertEqual(self.call("report", "--restore", "2026-03-02")[0], 1)
        self.assertEqual(self.call("report", "--restore", "2026-03-01", "--save")[0], 2)
        self.assertIn("[later]", self.call("report")[1])
        self.assertEqual(self.client.get.call_count, 3)

    @patch("my_ai_news.__main__.datetime")
    def test_late_collection_cannot_consume_next_mornings_report(self, clock):
        start = datetime(2026, 3, 1, 23, 59, tzinfo=timezone.utc)
        end = start + timedelta(minutes=3)
        morning = end.replace(hour=8)
        wall_times = iter([start, end, morning, morning])
        clock.now.side_effect = lambda *args: start if args else next(wall_times)
        self.client.get.side_effect = [feed("a"), feed("b"), feed("next", "a"), feed("b")]
        code, first, _ = self.call("run")
        self.assertEqual(code, 0)
        self.assertIn("2026-03-01.md", first)
        code, second, _ = self.call("run")
        self.assertEqual(code, 0)
        self.assertIn("2026-03-02.md", second)
        contents = (Path(self.directory) / "reports" / "2026-03-02.md").read_text()
        self.assertIn("[next]", contents)
        self.assertIn(end.astimezone().isoformat(timespec="minutes"), contents)

    def test_partial_failure_exit_recovery_and_saved_report(self):
        self.client.get.side_effect = [Restricted("访问受限"), feed("base"),
                                       feed("recovered"), feed("new", "base")]
        code, result, err = self.call("collect")
        self.assertEqual(code, 1)
        self.assertIn("访问受限", err)
        self.assertIn("首次建基线", result)
        self.assertIn("失败 1 个", self.call("report")[1])
        self.assertEqual(self.call("collect", "--source", SOURCE.id)[0], 0)
        self.assertEqual(self.call("collect", "--source", OTHER.id)[0], 0)
        self.assertEqual(self.client.get.call_count, 4)
        code, preview, _ = self.call("report")
        self.assertEqual(code, 0)
        self.assertIn("曾失败，已恢复", preview)
        self.assertIn("新增 **1**", preview)
        code, path, _ = self.call("report", "--save")
        self.assertEqual(code, 0)
        self.assertEqual(Path(path.strip()).read_text(), preview)
        self.assertNotIn("[new]", self.call("report")[1])
        self.assertEqual(self.call("report", "--save")[1], path)
        self.assertEqual(self.client.get.call_count, 4)

    def test_publication_day_is_a_read_only_query(self):
        base = feed("base")
        data = feed("both", "month", "edited", "base")
        for key, when in [(b"both", b"<date>2026-01-03T01:00:00+02:00</date>"),
                          (b"month", b"<date>2026-01</date>"),
                          (b"edited", b"<updated>2026-01-02</updated>")]:
            data = data.replace(key + b"</title>", key + b"</title>" + when)
        self.client.get.side_effect = [base, base, data, data]
        self.call("collect")
        self.call("collect")
        preview = self.call("report")[1]
        code, day, _ = self.call("report", "--published-on", "2026-01-02")
        self.assertEqual(code, 0)
        self.assertEqual(day.count("[both]"), 1)
        self.assertIn("News · Blog", day)
        self.assertNotIn("[month]", day)
        self.assertNotIn("[edited]", day)
        self.assertEqual(self.call("report", "--published-on", "2026-02-30")[0], 2)
        self.assertEqual(self.call("report", "--published-on", "2026-01-02", "--save")[0], 2)
        self.assertEqual(preview, self.call("report")[1])
        self.assertFalse((Path(self.directory) / "reports").exists())
