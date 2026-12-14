from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import call, patch

from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError
from my_ai_news.shortlist import render, select
from my_ai_news.state import read_database
from my_ai_news.weekly import INDEX, REPO, current, tools

URL = INDEX + "/blob/master/docs/issue-9.md"
META = '<meta name="octolytics-dimension-repository_id" content="91">'
DIRECTORY = f"""{META}<meta property="og:url" content="{INDEX}">
<meta name="octolytics-dimension-repository_nwo" content="{REPO}">
<meta name="octolytics-dimension-repository_public" content="true">
<meta name="octolytics-dimension-repository_is_fork" content="false">
<article class="markdown-body"><div><h1>科技爱好者周刊</h1></div>
<div><h2>2026</h2></div><p><strong>一月</strong></p>
<ul><li>第 9 期：<a href="/{REPO}/blob/master/docs/issue-9.md">本期</a></li></ul></article>"""
ISSUE = f"""{META}<meta property="og:url" content="{URL}">
<article><h1>科技爱好者周刊（第 9 期）：本期</h1>
<div><h2>工具</h2></div>
<p>1、<a href="https://github.com/Team/App">App</a>（示例）</p>
<p>由<a href="https://github.com/Other/Project">他人</a>推荐</p>
<p>2、<a href="https://example.org/app">Website</a></p>
<p>3、<a href="https://github.com/Team/App/issues/1">Issue</a></p>
<p>4、<a href="https://github.com/lab/sample">Release notes</a></p>
<div><h2>资源</h2></div><p>1、<a href="https://github.com/Team/Resource">Book</a></p></article>"""


class WeeklyTests(TestCase):
    def test_only_direct_tool_targets_and_no_invented_publication_day(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        now = datetime(2026, 1, 4, tzinfo=timezone.utc)
        self.enterContext(patch("my_ai_news.gather.datetime")).now.return_value = now
        with patch("sys.argv", ["news", "gather", "--channel", "weekly", "--data-dir", str(root)]), \
                patch("my_ai_news.http.Client") as client, redirect_stdout(StringIO()):
            client.return_value.get.side_effect = [DIRECTORY.encode(), ISSUE.encode()] * 2
            self.assertEqual(main(), 0)
            self.assertEqual(main(), 0)
            self.assertEqual(client.return_value.get.call_args_list,
                             [call(INDEX, follow=False), call(URL, follow=False)] * 2)
        with read_database(root) as db:
            result = select(db, [], now.date(), channels=["weekly"], level="all")
            item, = result["items"]
            self.assertEqual((item["level"], item["date_basis"]), ("review", "首次发现"))
            self.assertEqual((item["title"], item["url"]), ("App", "https://github.com/Team/App"))
            source, = item["sources"]
            self.assertEqual((source["uid"], source["published"], source["via"]), ("9:team/app", "2026-01", URL))
            self.assertIn("第 9 期工具栏第 1 项", render(result))
            self.assertIn(URL, render(result))

    def test_unrelated_link_or_broken_index_stops_before_another_request(self):
        for old, new in [("issue-9.md", "issue-10.md"), ("一月", "不明"), ("第 9 期", "无期号"),
                         (f"/{REPO}/blob", "https://example.org/blob")]:
            with self.subTest(old=old), self.assertRaises(CollectionError):
                current(DIRECTORY.replace(old, new).encode())

    def test_wrong_issue_or_ambiguous_section_is_not_saved(self):
        issue = current(DIRECTORY.encode())
        for old, new in [("本期", "另一期"), ('content="91"', 'content="42"'),
                         ("资源</h2>", "工具</h2>"), ("3、", "4、"),
                         ("https://example.org/app", "https://github.com/team/app")]:
            with self.subTest(old=old), self.assertRaises(CollectionError):
                tools(ISSUE.replace(old, new).encode(), issue)
