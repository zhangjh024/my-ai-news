from contextlib import redirect_stdout
from datetime import date, datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, call, patch

from my_ai_news import forum
from my_ai_news.__main__ import main
from my_ai_news.discussions import Topic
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
          <description><![CDATA[<p>First post text. <img src="shot.png"><img class="emoji" alt=":tada:"></p>
          <a href="https://github.com/lab/app">Repo</a>
          <a href="https://github.com/lab/app/blob/main/CHANGELOG.md">Log</a>
          <blockquote><a href="https://github.com/another/repo">Quote</a></blockquote>
          <aside class="quote"><blockquote>Another member said</blockquote></aside>
          <a href="https://example.com/">Unrelated</a>
          <p><small>3 posts - 2 participants</small></p>
          <p><a href="{url}">Read full topic</a></p>]]></description></item>"""
    return f"<rss><channel><link>{forum.LATEST}</link>{rows}</channel></rss>".encode()


class ForumTests(TestCase):
    def test_gather_only_matching_visible_topics_with_time_and_direct_repo(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        names = ["[Showcase] App for Antigravity", "Account appeal", "Release notes"]
        responses = [page(*names, "Translated", "Older"), feed(*names, "Original")]
        with patch("sys.argv", ["news", "gather", "--channel", "forum", "--forum", "google",
                                "--data-dir", str(root)]), \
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
            self.assertNotIn("First post text", db.execute("SELECT group_concat(item) FROM channel_entries").fetchone()[0])
            # The first post arrives with the feed, so it is kept without a request of its own.
            # The reply count, another member's words and the emoji are not part of it.
            saved = dict(db.execute("SELECT uid,body FROM channel_bodies WHERE feed='forum/google'"))
            self.assertEqual(saved, dict.fromkeys(("1", "2"), "First post text. [图片]\nRepo\nLog\nQuote\nUnrelated"))

    def test_a_forum_named_twice_is_read_once(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        with patch("sys.argv", ["news", "gather", "--channel", "forum", "--forum", "google", "--forum", "google",
                                "--data-dir", str(root)]), \
                patch("my_ai_news.http.Client") as client, redirect_stdout(StringIO()):
            client.return_value.get.side_effect = [page("A"), feed("A")]
            self.assertEqual(main(), 0)
            self.assertEqual(client.return_value.get.call_count, 2)  # The list and its feed.

    def test_a_topic_refuses_what_cannot_be_checked(self):
        good = dict(id=12, title="A", url=f"{forum.ORIGIN}/t/post/12", created=datetime(2026, 2, 4, tzinfo=timezone.utc),
                    replies=0, node="Tools", references=[])
        self.assertEqual(Topic(**good).id, 12)
        for wrong in (dict(url=f"{forum.ORIGIN}/t/None/12"), dict(url=f"{forum.ORIGIN}/t//12"), dict(url=None),
                      dict(url="/t/post/12"), dict(url="http://discuss.ai.google.dev/t/post/12"), dict(title=" "),
                      dict(node=None), dict(id="12"), dict(id=0), dict(replies=-1), dict(created=datetime(2026, 2, 4))):
            with self.subTest(wrong=wrong), self.assertRaises(CollectionError):
                Topic(**{**good, **wrong})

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


def grok_feed(path, *rows, link=None):
    """rows: (id, title, category, pubDate, posts, description)"""
    page = f"{forum.GROK}/c/{path}"
    items = ""
    for tid, title, category, stamp, posts, body in rows:
        url = f"{forum.GROK}/t/topic-{tid}/{tid}"
        items += f"""<item><title>{title}</title><category>{category}</category>
          <link>{url}</link><source url="{url}.rss">{title}</source>
          <guid>forum.cursor.com-topic-{tid}</guid><pubDate>{stamp}</pubDate>
          <description><![CDATA[{body}<p><small>{posts} post{"s" if posts > 1 else ""} - 1 participant</small></p>
          <p><a href="{url}">Read full topic</a></p>]]></description></item>"""
    return f"<rss><channel><link>{link or page}</link>{items}</channel></rss>".encode()


GROK_FEEDS = [
    grok_feed("announcements/11",
              (1, "Grok 5 is now Live!", "Announcements", "Tue, 03 Feb 2026 18:00:00 +0000", 9, "New model."),
              (2, "Share your thoughts on Grok 5", "Release Discussions", "Tue, 03 Feb 2026 17:00:00 +0000", 40, "")),
    grok_feed("general/4", (3, "How do you review agent diffs?", "Discussions", "Tue, 03 Feb 2026 12:00:00 +0000", 3, "")),
    grok_feed("guides/20"),
    grok_feed("showcase/9",
              (4, "Extension Verification Request: someone.tool", "Extension Verification",
               "Tue, 03 Feb 2026 11:00:00 +0000", 1, ""),
              (5, "Errata: an MCP server that remembers fixes", "Built for Grok", "Tue, 03 Feb 2026 10:00:00 +0000", 2,
               '<a href="https://github.com/lab/errata">Repo</a><blockquote><a href="https://github.com/x/y">Q</a></blockquote>'),
              (6, "Agent Notes 2.0 release notes", "Built for Grok", "Tue, 03 Feb 2026 09:00:00 +0000", 1, "")),
]


class GrokForumTests(TestCase):
    def test_read_four_category_feeds_skip_verification_and_logs(self):
        client = Mock()
        client.get.side_effect = list(GROK_FEEDS)
        topics, counts = forum.grok(client)
        self.assertEqual([c.args[0] for c in client.get.call_args_list],
                         [f"{forum.GROK}/c/{p}.rss" for p in forum.GROK_CATEGORIES])
        self.assertEqual({t.id: t.node for t in topics},
                         {1: "Announcements", 2: "Announcements / Release Discussions", 3: "Discussions",
                          5: "Showcase / Built for Grok"})
        self.assertEqual(counts["Showcase"], (3, 1))
        self.assertEqual(counts["Guides"], (0, 0))
        found = {t.id: t for t in topics}
        self.assertEqual((found[1].replies, found[2].replies), (8, 39))
        self.assertEqual(found[5].references, [dict(repo="lab/errata", kind="项目", url="https://github.com/lab/errata")])
        self.assertEqual(found[1].created.isoformat(), "2026-02-03T18:00:00+00:00")

    def test_refuse_a_feed_that_is_not_the_category_or_lost_its_counts(self):
        good = (7, "Tip", "Discussions", "Tue, 03 Feb 2026 12:00:00 +0000", 3, "")
        bad = [grok_feed("general/4", good, link=f"{forum.GROK}/c/support/21"),
               grok_feed("general/4", good).replace(b"<small>3 posts", b"<small>3 replies"),
               grok_feed("general/4", good).replace(b"forum.cursor.com-topic-7", b"forum.cursor.com-topic-8"),
               grok_feed("general/4", (1, "Old", "Discussions", "Tue, 03 Feb 2026 10:00:00 +0000", 1, ""),
                         (2, "New", "Discussions", "Tue, 03 Feb 2026 11:00:00 +0000", 1, "")),
               grok_feed("general/4", good).replace(b"+0000", b""), b"<html>blocked</html>"]
        for raw in bad:
            with self.subTest(raw=raw[:60]):
                client = Mock()
                client.get.side_effect = [GROK_FEEDS[0], raw]
                with self.assertRaises(CollectionError):
                    forum.grok(client)
        client = Mock()
        client.get.side_effect = [GROK_FEEDS[0], GROK_FEEDS[0].replace(b"/c/announcements/11<", b"/c/general/4<")]
        with self.assertRaisesRegex(CollectionError, "两个栏目"):
            forum.grok(client)

    def test_gather_both_forums_by_default_and_mark_official_announcements(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        with patch("sys.argv", ["news", "gather", "--channel", "forum", "--data-dir", str(root)]), \
                patch("my_ai_news.http.Client") as client, redirect_stdout(StringIO()) as out:
            client.return_value.get.side_effect = [page("[Showcase] App for AI"), feed("[Showcase] App for AI"),
                                                   *GROK_FEEDS]
            self.assertEqual(main(), 0)
        self.assertIn("forum/grok 保留 4", out.getvalue())
        self.assertIn("Showcase 1/3", out.getvalue())
        with patch("sys.argv", ["news", "gather", "--channel", "hn", "--forum", "grok", "--data-dir", str(root)]), \
                redirect_stdout(StringIO()), patch("sys.stderr", StringIO()):
            self.assertEqual(main(), 1)
        with read_database(root) as db:
            result = select(db, [], date(2026, 2, 5), channels=["forum"], level="all")
        found = {i["title"]: i for i in result["items"]}
        self.assertEqual(found["Grok 5 is now Live!"]["level"], "keep")
        self.assertEqual(found["Grok 5 is now Live!"]["sources"][0]["label"], "Grok 社区论坛")
        self.assertEqual(found["Errata: an MCP server that remembers fixes"]["level"], "keep")
        self.assertEqual(found["Share your thoughts on Grok 5"]["level"], "review")
        self.assertEqual(found["Grok 5 is now Live!"]["day"], "2026-02-03")

