from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from my_ai_news.gather import Batch, Signal, _paper_repo, _record, _SCHEMA, collect_feed
from my_ai_news.http import CollectionError, Restricted
from my_ai_news.papers import readme_paper
from my_ai_news.shortlist import select
from my_ai_news.state import database

PID = "2602.12345"
NAME = "Org/Tool"
URL = "https://github.com/" + NAME
HREF = "https://arxiv.org/abs/" + PID
NOW = "2026-02-10T09:00:00Z"
PAGE = f"""<meta property="og:url" content="{URL}">
<meta name="octolytics-dimension-repository_id" content="51">
<meta name="octolytics-dimension-repository_nwo" content="{NAME}">
<meta name="octolytics-dimension-repository_is_fork" content="false">
<meta name="octolytics-dimension-repository_public" content="true">
<article class="markdown-body entry-content"><a href="{HREF}">Paper</a></article>"""


class PaperLinkTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(database(root))
        self.db.executescript(_SCHEMA)
        self.client = Mock()
        self.client.get.return_value = PAGE.encode()
        self.repo()
        self.paper()
        self.post()

    def repo(self, rid=51, stamp=NOW):
        record = Signal(str(rid), NAME, URL, metrics=dict(repo=NAME, repo_id=rid, observed=stamp))
        _record(self.db, "github-search", NOW, Batch([record]))

    def paper(self, pid=PID, title="Tool: A Coding Agent", repo=NAME):
        paper = Signal(pid, title, "https://huggingface.co/papers/" + pid,
                       metrics=dict(repo=repo, listed="2026-02-08", votes=10))
        _record(self.db, "papers", NOW, Batch([paper]))

    def post(self, title="Tool"):
        post = Signal("5", title, URL, NOW, metrics=dict(points=55))
        _record(self.db, "hn", NOW, Batch([post]))

    def query(self):
        return select(self.db, [], date(2026, 2, 10), since=date(2026, 1, 1), level="all")

    def check(self):
        with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            return collect_feed(self.db, "papers/" + PID, lambda: _paper_repo(self.db, self.client, PID))

    def test_link_and_public_id_required_and_removed_after_failed_recheck(self):
        self.assertEqual(self.query()["events"], 2)
        self.assertTrue(self.check())
        self.client.get.assert_called_once_with(URL, follow=False)
        event, = self.query()["items"]
        self.assertEqual(event["key"], ("paper", PID))
        self.assertEqual(event["level"], "priority")
        self.assertIn("双向", event["match"])
        self.assertEqual([s["feed"] for s in event["sources"]], ["papers", "github-search", "hn"])
        self.assertEqual(event["sources"][0]["metrics"]["repo_check"]["href"], HREF)
        self.client.get.side_effect = Restricted("无法核实", host="github.com")
        self.assertFalse(self.check())
        result = self.query()
        self.assertEqual((result["observations"], result["events"]), (3, 2))
        self.assertEqual(result["gaps"][0]["feed"], "papers/" + PID)

    def test_do_not_follow_unverified_targets_or_reused_names(self):
        self.assertTrue(self.check())
        self.client.get.reset_mock()
        self.paper(repo="Other/Tool")
        self.assertEqual(self.query()["events"], 2)
        self.assertFalse(self.check())
        self.paper()
        self.repo(52)
        self.assertFalse(self.check())
        self.assertEqual(self.query()["events"], 4)
        self.client.get.assert_not_called()

    def test_paper_title_review_post_old_rank_and_multiple_papers_are_not_proof(self):
        self.assertTrue(self.check())
        self.paper(title="Another paper")
        self.assertEqual(self.query()["events"], 2)
        self.paper()
        self.post("An independent review of Tool")
        self.assertEqual(self.query()["events"], 2)
        self.post()
        self.repo(stamp="2026-01-25")
        self.assertEqual(self.query()["events"], 2)
        self.repo()
        self.paper(pid="2602.54321")
        self.assertEqual(self.query()["events"], 3)
        self.assertFalse(self.check())
        self.assertEqual(self.client.get.call_count, 1)

    def test_public_project_with_one_explicit_link_only(self):
        for bad in (PAGE.replace("51", "61"), PAGE.replace("false", "true"), PAGE.replace("true", "false"),
                    PAGE.replace(NAME, "Lab/Other"), PAGE.replace("Paper", "References"),
                    PAGE.replace("markdown-body", "comment"), PAGE.replace(PID, "2602.00000"),
                    PAGE.replace("arxiv.org", "arxiv.org.example.com"),
                    PAGE.replace("</article>", '<a href="https://arxiv.org/abs/2601.01000">Other</a></article>')):
            with self.subTest(page=bad), self.assertRaises(CollectionError):
                readme_paper(bad.encode(), NAME, 51, PID)
