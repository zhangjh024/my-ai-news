from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timezone
from io import StringIO
import json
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


def ranking(likes, **changes):
    """The weekly ranking as the forum gives it, from {topic number: likes}."""
    topics = [dict(id=tid, like_count=count) for tid, count in likes.items()]
    return json.dumps(dict(topic_list=dict(dict(for_period="weekly", topics=topics), **changes))).encode()


def feed(*titles, link=forum.HOT):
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
    return f"<rss><channel><link>{link.replace('&', '&amp;')}</link>{rows}</channel></rss>".encode()


def spoiled(old, new):
    """Two hot topics, the second of which lost something on its way."""
    first, second = feed("Limits cut", "Models gone").split(b"</item>", 1)
    assert old in second, old
    return first + b"</item>" + second.replace(old, new, 1)


class ForumTests(TestCase):
    def gather(self, root, *responses, site="google"):
        """What the command printed, how it ended, and what it asked the forum for."""
        with patch("sys.argv", ["news", "gather", "--channel", "forum", "--forum", site, "--data-dir", str(root)]), \
                patch("my_ai_news.http.Client") as client, \
                redirect_stdout(StringIO()) as out, redirect_stderr(out):
            client.return_value.get.side_effect = responses
            code = main()
            return code, out.getvalue(), client.return_value.get.call_args_list

    def test_gather_keeps_the_topics_over_the_line_with_likes_time_text_and_direct_repo(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        likes = {4: 19, 2: 92, 1: 20, 3: 40}
        responses = [ranking(likes), feed("[Showcase] App for Antigravity", "Account appeal", "Release notes", "Quiet")]
        for _ in range(2):
            code, out, asked = self.gather(root, *responses)
            self.assertEqual(code, 0)
            self.assertEqual(asked, [call(f"{forum.ORIGIN}/top.{kind}?per_page=50&period=weekly", follow=False)
                                     for kind in ("json", "rss")])
            self.assertIn("近 7 天热门榜 4 帖，整个主题至少 20 赞的 3 帖", out)
            self.assertIn("排除更新日志或版本说明 1 条", out)
            self.assertNotIn("没有重合", out)
        with read_database(root) as db:
            result = select(db, [], date(2026, 2, 5), channels=["forum"], level="all")
            self.assertEqual(result["observations"], 2)
            self.assertEqual(result["counts"], dict(priority=0, keep=1, review=0, skip=1))
            item = result["items"][0]
            self.assertEqual((item["day"], item["date_basis"]), ("2026-02-03", "发帖"))
            # Three posts are the first one and two replies.
            self.assertEqual(item["sources"][0]["metrics"], dict(
                likes=20, comments=2, node="Tools",
                references=[dict(repo="lab/app", url="https://github.com/lab/app", kind="项目")]))
            self.assertNotIn("First post text", db.execute("SELECT group_concat(item) FROM channel_entries").fetchone()[0])
            # The first post arrives with the feed, so it is kept without a request of its own.
            # The reply count, another member's words and the emoji are not part of it.
            saved = dict(db.execute("SELECT uid,body FROM channel_bodies WHERE feed='forum/google'"))
            self.assertEqual(saved, dict.fromkeys(("1", "2"), "First post text. [图片]\nRepo\nLog\nQuote\nUnrelated"))
            # Whether the ranking turned over is told from all of it, not from the few topics kept.
            window = json.loads(db.execute("SELECT ids FROM channel_windows").fetchone()[0])
            self.assertEqual(window, [forum.HOT, "4", "2", "1", "3"])

    def test_a_week_without_a_hot_topic_is_a_good_reading_and_asks_for_no_posts(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        code, out, asked = self.gather(root, ranking({1: 19, 2: 0}))
        self.assertEqual((code, len(asked)), (0, 1))
        self.assertIn("保留 0", out)
        self.assertIn("热门榜 2 帖，整个主题至少 20 赞的 0 帖", out)

    def test_a_topic_that_cannot_be_checked_is_named_and_keeps_no_other_out(self):
        lost = [spoiled(b"+0800", b""), spoiled(b"topic-2", b"topic-7"), spoiled(b"/2.rss", b"/9.rss"),
                spoiled(b"/post/2</link>", b"/None/2</link>"), spoiled(b"<category>Tools", b"<category>"),
                spoiled(b"<small>3 posts", b"<small>3 replies"), feed("Limits cut")]
        for raw in lost:
            with self.subTest(raw=raw[-700:]):
                topics, likes, unread = forum.hot(Mock(get=Mock(side_effect=[ranking({1: 50, 2: 30, 3: 1}), raw])))
                self.assertEqual(([t.id for t in topics], likes, unread), ([1], {1: 50, 2: 30, 3: 1}, [2]))
        root = Path(self.enterContext(TemporaryDirectory()))
        code, out, _ = self.gather(root, ranking({1: 50, 2: 30}), lost[0])
        self.assertEqual(code, 1)
        self.assertIn("没有读全。保留 1", out)
        self.assertIn(f"没有收：{forum.ORIGIN}/t/2", out)
        with read_database(root) as db:
            self.assertEqual([row[0] for row in db.execute("SELECT status FROM channel_runs")], ["partial"])
        # What nobody asked for may be as odd as it likes.
        client = Mock(get=Mock(side_effect=[ranking({1: 50, 2: 3}), lost[0]]))
        self.assertEqual(forum.hot(client)[2], [])

    def test_refuse_a_ranking_or_a_feed_that_is_not_the_one_asked_for(self):
        twice = json.dumps(dict(topic_list=dict(for_period="weekly", topics=[dict(id=1, like_count=30)] * 2))).encode()
        for data in (twice, ranking({}), ranking({1: 30}, for_period="monthly"), ranking({1: None}), ranking({1: "30"}),
                     ranking({1: -1}), ranking({"1": 30}), ranking({1: 30}, topics=None), b"[]", b"{}", b"<html>blocked</html>",
                     Restricted("stop")):
            with self.subTest(data=data):
                client = Mock(get=Mock(side_effect=[data]))
                with self.assertRaises(CollectionError):
                    forum.hot(client)
                client.get.assert_called_once_with(f"{forum.ORIGIN}/top.json?per_page=50&period=weekly", follow=False)
        raw = feed("A")
        doubled = raw.replace(b"</channel>", raw[raw.index(b"<item>"):raw.index(b"</channel>")] + b"</channel>")
        for data in (doubled, feed("A", link=forum.ORIGIN + "/latest"), raw.replace(b"<rss>", b"<!DOCTYPE rss><rss>"),
                     b"<html>blocked</html>", b"not a feed", Restricted("stop")):
            with self.subTest(data=data), self.assertRaises(CollectionError):
                forum.hot(Mock(get=Mock(side_effect=[ranking({1: 30}), data])))

    def test_a_forum_named_twice_is_read_once(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        with patch("sys.argv", ["news", "gather", "--channel", "forum", "--forum", "google", "--forum", "google",
                                "--data-dir", str(root)]), \
                patch("my_ai_news.http.Client") as client, redirect_stdout(StringIO()):
            client.return_value.get.side_effect = [ranking({1: 20}), feed("A")]
            self.assertEqual(main(), 0)
            self.assertEqual(client.return_value.get.call_count, 2)  # The ranking and its feed.

    def test_a_topic_refuses_what_cannot_be_checked(self):
        good = dict(id=12, title="A", url=f"{forum.ORIGIN}/t/post/12", created=datetime(2026, 2, 4, tzinfo=timezone.utc),
                    replies=0, node="Tools", references=[])
        self.assertEqual(Topic(**good).id, 12)
        for wrong in (dict(url=f"{forum.ORIGIN}/t/None/12"), dict(url=f"{forum.ORIGIN}/t//12"), dict(url=None),
                      dict(url="/t/post/12"), dict(url="http://discuss.ai.google.dev/t/post/12"), dict(title=" "),
                      dict(node=None), dict(id="12"), dict(id=0), dict(replies=-1), dict(created=datetime(2026, 2, 4))):
            with self.subTest(wrong=wrong), self.assertRaises(CollectionError):
                Topic(**{**good, **wrong})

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
            client.return_value.get.side_effect = [ranking({1: 20}), feed("[Showcase] App for AI"), *GROK_FEEDS]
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

