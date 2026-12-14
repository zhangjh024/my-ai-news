from contextlib import redirect_stdout
from datetime import date
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, call, patch

from my_ai_news import forum
from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError, Restricted
from my_ai_news.shortlist import select
from my_ai_news.state import database, read_database


def page(*titles):
    rows = "".join(f"""
      <tr class="topic-list-item"><td><meta itemprop="position" content="{n}">
      <a itemprop="url" href="{forum.ORIGIN}/t/post/{n}">{title}</a>
      <span class="category-name">Tools</span></td>
      <td class="replies"><span>0</span></td><td>Feb 5</td></tr>"""
                   for n, title in enumerate(titles, 1))
    return f"""<link rel="canonical" href="{forum.LATEST}">
      <link rel="alternate" type="application/rss+xml" href="{forum.LATEST}.rss">
      <table>{rows}</table>""".encode()


def feed(*titles):
    rows = ""
    for n, title in enumerate(titles, 1):
        url = f"{forum.ORIGIN}/t/post/{n}"
        rows += f"""<item><title>{title}</title><category>Tools</category>
          <link>{url}</link><source url="{url}.rss">{title}</source>
          <guid>discuss.ai.google.dev-topic-{n}</guid>
          <pubDate>Wed, 04 Feb 2026 01:00:00 +0800</pubDate>
          <description><![CDATA[Not for storage.
          <a href="https://github.com/lab/app">Repo</a>
          <a href="https://github.com/lab/app/blob/main/CHANGELOG.md">Log</a>
          <blockquote><a href="https://github.com/another/repo">Quote</a></blockquote>
          <a href="https://example.com/">Unrelated</a>]]></description></item>"""
    return f"<rss><channel><link>{forum.LATEST}</link>{rows}</channel></rss>".encode()


class ForumTests(TestCase):
    def test_gather_only_matching_visible_topics_with_time_and_direct_repo(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        names = ["[Showcase] App for Antigravity", "Account appeal", "Release notes"]
        responses = [page(*names, "Translated", "Older"), feed(*names, "Original")]
        with patch("sys.argv", ["news", "gather", "--channel", "forum", "--data-dir", str(root)]), \
                patch("my_ai_news.http.Client") as client, redirect_stdout(StringIO()):
            client.return_value.get.side_effect = responses * 2
            self.assertEqual(main(), 0)
            self.assertEqual(main(), 0)
            self.assertEqual(client.return_value.get.call_args_list,
                             [call(forum.LATEST, follow=False), call(forum.LATEST + ".rss", follow=False)] * 2)
        with read_database(root) as db:
            result = select(db, [], date(2026, 2, 5), channels=["forum"], level="all")
            self.assertEqual(result["observations"], 2)
            self.assertEqual(result["counts"], dict(priority=0, keep=1, review=0, skip=1))
            item = result["items"][0]
            self.assertEqual((item["day"], item["date_basis"]), ("2026-02-03", "发帖"))
            self.assertEqual(item["sources"][0]["metrics"]["references"],
                             [dict(repo="lab/app", url="https://github.com/lab/app", kind="项目")])
            self.assertNotIn("Not for storage", db.execute("SELECT group_concat(item) FROM channel_entries").fetchone()[0])

    def test_bad_page_or_access_stop_does_not_request_feed(self):
        for listing in (page(), page("Post").replace(b"latest.rss", b"elsewhere.rss"),
                        page("Post").replace(b"/post/1", b"/post/missing"), Restricted("stop")):
            with self.subTest(listing=listing):
                client = Mock()
                client.get.side_effect = [listing]
                with self.assertRaises(CollectionError):
                    forum.latest(client)
                client.get.assert_called_once_with(forum.LATEST, follow=False)

    def test_only_a_named_showcase_with_one_verified_project_merges(self):
        from my_ai_news.gather import Batch, Signal, _community_project, _record, _SCHEMA
        from test_paper_links import PAGE, NAME, URL, NOW

        root = Path(self.enterContext(TemporaryDirectory()))
        db = self.enterContext(database(root))
        db.executescript(_SCHEMA)
        link = dict(kind="项目", repo=NAME.lower(), url=URL)
        title = "[Showcase] Tool: an AI assistant"
        post = forum.ORIGIN + "/t/demo/7"
        day = date.fromisoformat(NOW[:10])

        def record(name, links):
            item = Signal("7", name, post, NOW, metrics=dict(references=links, comments=0))
            _record(db, "forum/google", NOW, Batch([item]))

        client = Mock()
        record(title, [dict(link, kind="issue", url=URL + "/issues/1")])
        with self.assertRaises(CollectionError):
            _community_project(db, client, NAME)
        client.get.assert_not_called()
        record(title, [link])
        client.get.return_value = ('<meta property="og:description" content="AI demo - Org/Tool">'
                                   '<h2>About</h2><p>AI demo</p>' + PAGE).encode()
        later = "2026-02-10T10:00:00Z"
        _record(db, "github/org/tool", later, _community_project(db, client, NAME))
        result, = select(db, [], day, channels=["forum"], cross_platform=True)["items"]
        self.assertEqual(result["level"], "keep")
        self.assertEqual([s["url"] for s in result["sources"]], [URL, post])
        self.assertEqual(select(db, [], day, new_since=later)["events"], 0)
        for name, links in (("Tool: help?", [link]), ("[Showcase] Other: built with Tool", [link]),
                            ("[Showcase] Tool: review", [link]), (title, [link, link])):
            record(name, links)
            self.assertEqual(select(db, [], day, cross_platform=True)["events"], 0)

    def test_reject_inconsistent_id_source_dates_and_unrelated_feed(self):
        raw = feed("A")
        for bad in (feed("Other"), raw.replace(b"topic-1", b"topic-2"), raw.replace(b"+0800", b""),
                    raw.replace(b"/1.rss", b"/2.rss"), raw.replace(b"<rss>", b"<!DOCTYPE rss><rss>")):
            with self.subTest(bad=bad):
                client = Mock()
                client.get.side_effect = [page("A"), bad]
                with self.assertRaises(CollectionError):
                    forum.latest(client)
