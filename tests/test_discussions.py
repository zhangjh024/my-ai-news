from contextlib import closing
from datetime import date, datetime, timezone
import json
import sqlite3
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from my_ai_news.discussions import (
    _params, _repository, forum_links, lookup, repository_evidence, thread_links, v2ex_links,
)
from my_ai_news.http import CollectionError, Restricted

DAY = date(2026, 2, 1)


def thread_page():
    return b"""<table class="fatitem">
    <tr class="athing submission" id="7"><td><span class="titleline">
    <a href="https://github.com/org/app/releases/tag/v2">[App] &lt;img&gt;</a>
    </span></td></tr>
    <tr><td class="subtext"><span id="score_7">58 points</span>
    <span class="age" title="2026-02-01T02:00:01"></span>
    <a href="item?id=7">1&nbsp;comment</a></td></tr>
    <tr><td class="toptext"><a href="https://github.com/Org/App/">link</a></td></tr>
    </table><table><tr class="athing comtr" id="8"><td>
    <span class="age"><a href="item?id=8">later</a></span>
    <div class="commtext c00">
    <a href="https://github.com/Org/App/">again</a>
    <a href="https://github.com/org/app/issues/5">issue</a>
    <a href="https://github.com/other/thing/pull/2">pull</a>
    <a href="https://github.com.example.com/bad/url">ignore</a>
    <a href="https://[invalid">ignore</a>
    </div></td></tr></table><a href="https://github.com/HackerNews/API">footer</a>"""


class TestThread(TestCase):
    def test_group_explicit_links_keep_separate_events_and_provenance(self):
        client = Mock()
        client.get.return_value = thread_page()
        output = thread_links(client, 7)
        self.assertIn(r"\[App\] &lt;img&gt;", output)
        self.assertEqual(output.count("58 分"), 1)
        self.assertIn("2 个仓库名、4 个", output)
        self.assertEqual(output.count("https://github.com/Org/App/"), 1)
        self.assertIn("主帖正文、[评论 8]", output)
        self.assertIn("[发布](https://github.com/org/app/releases/tag/v2) · 主帖外链", output)
        self.assertIn("[issue](https://github.com/org/app/issues/5)", output)
        self.assertIn("[PR](https://github.com/other/thing/pull/2)", output)
        self.assertNotIn("bad/url", output)
        self.assertNotIn("HackerNews/API", output)
        self.assertNotIn("是否完整", output)

    def test_missing_count_deleted_comments_and_pagination_are_distinct(self):
        client = Mock()
        data = thread_page()
        client.get.return_value = data.replace(b"1&nbsp;comment", b"discuss")
        self.assertIn("评论总数没能核实", thread_links(client, 7))
        client.get.return_value = data.replace(b"commtext c00", b"deleted")
        self.assertIn("本页读到 0 条", thread_links(client, 7))
        self.assertIn("没能核实是否完整", thread_links(client, 7))
        client.get.return_value = data + b'<a class="morelink" href="item?id=7&p=2">more</a>'
        self.assertIn("没能核实是否完整", thread_links(client, 7))
        self.assertEqual(client.get.call_count, 4)

    def test_cross_day_comment_uses_its_own_timestamp_or_marks_it_unknown(self):
        client = Mock()
        token = b'<span class="age"><a href="item?id=8">'
        for stamp, expected in [
            ("2026-02-02T01:05:03", "2026-02-02T01:05:03"),
            ("2026-02-01T01:05:03", "时间没能核实"),
            ("2026-02-32T01:05:03", "时间没能核实"),
            ("2026-02-02", "时间没能核实"),
            ("", "时间没能核实"),
        ]:
            with self.subTest(stamp=stamp):
                client.get.return_value = thread_page().replace(
                    token, token.replace(b'"><a', f'" title="{stamp}"><a'.encode()))
                result = thread_links(client, 7)
                self.assertIn(f"[评论 8](https://news.ycombinator.com/item?id=8) · {expected}", result)
                self.assertIn("网页标注发帖时间 2026-02-01T02:00:01", result)
                self.assertNotIn("item?id=8) · 2026-02-01", result)

    def test_comments_on_a_day_count_the_whole_page_but_only_use_dated_replies(self):
        client = Mock()
        comment = b'<span class="age"><a href="item?id=8">'
        earlier = comment.replace(b'"><a', b'" title="2026-02-01T23:59:59"><a')
        second = b"""<tr class="comtr" id="9"><td>
        <span class="age" title="2026-02-02T00:00:00"><a href="item?id=9">now</a></span>
        <div class="commtext"><a href="https://github.com/Org/App/">repo</a></div></td></tr>"""
        data = thread_page().replace(b"1&nbsp;comment", b"2&nbsp;comments").replace(
            b"</tr></table><a", b"</tr>" + second + b"</table><a")
        client.get.return_value = data.replace(comment, earlier)
        output = thread_links(client, 7, comments_on=date(2026, 2, 2))
        self.assertIn("本页读到 2 条评论正文", output)
        self.assertIn("2026-02-02 UTC 的 1 条评论", output)
        self.assertIn("1 个仓库名、1 个不同", output)
        self.assertIn("评论 9", output)
        for absent in ("评论 8", "主帖外链", "主帖正文", "/issues/", "/pull/", "/releases/", "是否完整"):
            self.assertNotIn(absent, output)
        client.get.return_value = data
        unknown = thread_links(client, 7, comments_on=DAY)
        self.assertIn("1 条评论的时间没能核实", unknown)
        self.assertIn("0 个仓库名", unknown)
        self.assertNotIn("github.com/", unknown)

    def test_reject_changed_identity_and_invalid_time(self):
        client = Mock()
        for old, new in ((b'id="7"', b'id="4"'), (b"item?id=8", b"item?id=9"),
                         (b"2026-02-01", b"2026-02-30"), (b"58 points", b"hidden")):
            client.get.return_value = thread_page().replace(old, new)
            with self.assertRaises(CollectionError):
                thread_links(client, 7)


def v2_page():
    return b"""<link rel="canonical" href="https://www.v2ex.com/t/7">
    <script type="application/ld+json">
    {"@type":"DiscussionForumPosting","url":"https://www.v2ex.com/t/7",
     "datePublished":"2026-02-01T16:00:00Z","headline":"[tool]","commentCount":2}
    </script>
    <div id="Main"><div class="header"><h1>[tool]</h1>
    <span title="2026-02-02 00:00:00 +08:00"></span></div>
    <div class="cell"><div class="topic_content">
    <a href="https://github.com/org/app">A</a></div></div>
    <div class="subtle"><div class="topic_content">
    <a href="https://github.com/org/app/releases/latest">new</a>
    <a href="https://github.com/org/app">A</a></div></div>
    <a href="https://github.com/org/sidebar">sidebar</a>
    <div id="r_81"><span class="no">1</span><div class="reply_content">
    <a href="https://github.com/org/forum/issues">list</a>
    <a href="https://github.com/org/forum/milestone/9">goal</a>
    <a href="https://github.com/org/forum/issues/2">bug</a>
    <a href="https://github.com/org/forum/issues/2">bug again</a></div></div>
    <div id="r_83"><span class="no">2</span><div class="reply_content">
    <a href="https://github.com/org/forum/issues/2">bug</a>
    <a href="https://github.com.evil/org/fake">no</a></div></div></div>"""


class V2ThreadTests(TestCase):
    def test_topic_appendix_and_replies_have_distinct_attribution(self):
        client = Mock()
        client.get.return_value = v2_page()
        result = v2ex_links(client, 7)
        client.get.assert_called_once_with("https://www.v2ex.com/t/7")
        self.assertIn("2026-02-01T16:00:00+00:00", result)
        self.assertIn("2 个仓库名、5 个不同", result)
        self.assertIn("主帖正文、附言 1", result)
        self.assertIn("第 1 楼 · 时间没能核实、第 2 楼 · 时间没能核实", result)
        self.assertEqual(result.count("/issues/2"), 1)
        for label in ("问题列表", "里程碑", "最新版本入口", "issue"):
            self.assertIn(f"[{label}]", result)
        for text in ("[发布]", "sidebar", "evil", "没能核实是否完整"):
            self.assertNotIn(text, result)
        for path in ("issues", "milestone/9", "releases/latest"):
            self.assertIsNone(_repository(f"https://github.com/org/forum/{path}"))

    def test_v2ex_dates_are_per_reply_not_from_the_topic_or_quoted_text(self):
        client = Mock()
        first = b'<span class="ago" title="2026-02-02 00:07:00 +08:00"></span>'
        second = b'<span class="ago" title="2026-02-02 17:05:01 +08:00"></span>'
        data = v2_page().replace(b'<span class="no">1', first + b'<span class="no">1')
        data = data.replace(b'<span class="no">2', second + b'<span class="no">2')
        data = data.replace(b'<div class="reply_content">', b'<div class="reply_content">' + first)
        client.get.return_value = data
        body = v2ex_links(client, 7)
        self.assertIn("第 1 楼 · 2026-02-01T16:07:00+00:00、第 2 楼 · 2026-02-02T09:05:01+00:00", body)
        self.assertEqual(body.count("/issues/2"), 1)
        for bad in (b"", first + second, second.replace(b" +08:00", b""),
                    second.replace(b"02-02", b"01-31"), second.replace(b"17:", b"29:")):
            client.get.return_value = data.replace(second, bad)
            changed = v2ex_links(client, 7)
            self.assertIn("第 1 楼 · 2026-02-01T16:07:00+00:00", changed)
            self.assertIn("第 2 楼 · 时间没能核实", changed)

    def test_partial_page_and_inconsistent_metadata(self):
        client = Mock()
        client.get.return_value = v2_page().replace(b'"commentCount":2', b'"commentCount":12')
        self.assertIn("没能核实是否完整", v2ex_links(client, 7))
        for old, new in ((b'/t/7', b'/t/9'), (b"<h1>[tool]", b"<h1>another"),
                         (b"+08:00", b"+07:00"), (b"16:00:00Z", b"16:00:00"),
                         (b'"commentCount":2', b'"commentCount":true'),
                         (b'r_83', b'r_81'), (b'>2</span>', b'>1</span>'),
                         (b'r_81', b'hidden')):
            with self.subTest(old=old):
                client.get.return_value = v2_page().replace(old, new)
                with self.assertRaises(CollectionError):
                    v2ex_links(client, 7)

    def test_no_request_for_nonpositive_id_or_retry_on_restriction(self):
        client = Mock()
        with self.assertRaises(CollectionError):
            v2ex_links(client, 0)
        client.get.assert_not_called()
        client.get.side_effect = Restricted("stop")
        with self.assertRaises(Restricted):
            v2ex_links(client, 7)
        client.get.assert_called_once()


def forum_page():
    return b"""<link rel="canonical" href="https://community.openai.com/t/tool/7">
      <h1><a href="/t/tool/7">[Tool]</a></h1><div itemprop="mainEntity">
      <meta itemprop="name" content="[Tool]"><meta itemprop="answerCount" content="1">
      <meta itemprop="datePublished" content="2026-02-01T16:00:00Z">
      <meta itemprop="upvoteCount" content="5">
      <div id="post_1" class="topic-body crawler-post">
        <div class="crawler-post-meta"><time datetime="2026-02-01T16:00:00Z"></time></div>
        <div class="post"><a href="https://github.com/org/app">app</a></div>
      </div>
      <div id="post_4" class="topic-body crawler-post" itemprop="suggestedAnswer">
        <div class="crawler-post-meta"><time datetime="2026-02-01T16:01:00Z"></time></div>
        <div class="post"><a href="https://github.com/Org/app/issues/3">bug</a>
          <a href="https://github.com/org/app">also</a>
          <a href="https://github.com.evil/org/fake">ignore</a></div>
        <meta itemprop="upvoteCount" content="2">
        <meta itemprop="url" content="https://community.openai.com/t/tool/7/4">
      </div></div><a href="https://github.com/ignore/footer">outside</a>"""


class OpenAIThreadTests(TestCase):
    def test_number_gaps_keep_actual_post_urls_and_votes(self):
        client = Mock()
        client.get.return_value = forum_page()
        result = forum_links(client, 7, "openai")
        client.get.assert_called_once_with("https://community.openai.com/t/7")
        self.assertIn("2026-02-01T16:00:00+00:00", result)
        self.assertIn("1 个仓库名、2 个不同", result)
        self.assertIn("主帖 5 赞、[回复 4 · 2 赞](https://community.openai.com/t/tool/7/4)", result)
        self.assertIn("[issue](https://github.com/Org/app/issues/3)", result)
        self.assertNotIn("没能核实是否完整", result)
        self.assertNotIn("fake", result)
        self.assertNotIn("footer", result)
        for data in (forum_page() + b'<a href="/t/tool/7?page=2" rel="next">more</a>',
                     forum_page().replace(b'answerCount" content="1', b'answerCount" content="7')):
            client.get.return_value = data
            self.assertIn("没能核实是否完整", forum_links(client, 7, "openai"))

    def test_missing_or_conflicting_identifiers_are_rejected(self):
        client = Mock()
        with self.assertRaises(CollectionError):
            forum_links(client, 0, "openai")
        client.get.assert_not_called()
        for old, new in ((b'/tool/7', b'/tool/8'), (b'/tool/7/4', b'/tool/7/6'),
                         (b'post_4', b'post_1'), (b'post_4', b'hidden'),
                         (b'16:00:00Z', b'16:00:00'), (b'content="[Tool]"', b'content="other"'),
                         (b'content="2"', b'content="-1"'), (b'class="post"', b'class="private"')):
            client.get.return_value = forum_page().replace(old, new)
            with self.subTest(old=old), self.assertRaises(CollectionError):
                forum_links(client, 7, "openai")
        client.get.side_effect = Restricted("stop")
        with self.assertRaises(Restricted):
            forum_links(client, 7, "openai")


class ForumThreadTests(TestCase):
    def test_media_only_reply_does_not_hide_unlinked_issue_mention(self):
        image = b"""<div id="post_6" class="topic-body crawler-post">
            <div class="crawler-post-meta"><time datetime="2026-02-02T00:01:00Z"></time></div>
            <div class="post"><p><img src="https://example.org/demo.gif"></p></div></div>"""
        data = (forum_page().replace(b"community.openai.com", b"discuss.ai.google.dev")
                .replace(b'</div><a href="https://github.com/ignore', image + b'</div><a href="https://github.com/ignore')
                .replace(b'>app</a>', b'>app</a><code>github.com/org/other/issues/7</code>'))
        client = Mock()
        client.get.return_value = data
        result = forum_links(client, 7, "google")
        client.get.assert_called_once_with("https://discuss.ai.google.dev/t/7")
        self.assertIn("本页读到 2 条回复", result)
        self.assertIn("1 个仓库名、2 个不同", result)
        self.assertIn("只有图片", result)
        self.assertIn("回复 6", result)
        self.assertIn("没能核实是否完整", result)
        self.assertIn("文字地址", result)
        self.assertNotIn("org/other", result)
        self.assertNotIn("example.org", result)
        self.assertNotIn("回复 6 · 0 赞", result)
        client.get.return_value = data.replace(b'<p><img', b'<p>no metadata<img')
        with self.assertRaises(CollectionError):
            forum_links(client, 7, "google")

    def test_discussion_card_counts_once_and_uses_post_time(self):
        def block(pid, likes):
            return f"""<div id="post_{pid}" class="topic-body crawler-post">
              <div class="crawler-post-meta"><time datetime="2026-02-01T16:00:0{pid}Z"></time></div>
              <div class="post"><aside><a href="https://github.com/org/repo">link</a>
                <a href="https://github.com/org/repo">title</a></aside></div>
              <div itemprop="interactionStatistic">
                <meta itemprop="interactionType" content="http://schema.org/LikeAction">
                <meta itemprop="userInteractionCount" content="{likes}"></div>
              <div><a href="https://github.com/org/irrelevant">linkback</a></div></div>"""

        data = f"""<link rel="canonical" href="https://forum.cursor.com/t/tools/7">
            <h1><a href="/t/tools/7">Guide</a></h1>
            <div itemtype="http://schema.org/DiscussionForumPosting">
            <meta itemprop="headline" content="Guide">
            <meta itemprop="datePublished" content="2026-02-01T16:00:00Z">
            {block(1, 0)}{block(5, 3)}</div>""".encode()
        client = Mock()
        client.get.return_value = data
        result = forum_links(client, 7, "grok")
        client.get.assert_called_once_with("https://forum.cursor.com/t/7")
        self.assertIn("发帖时间 2026-02-01T16:00:01", result)
        self.assertIn("主题创建 2026-02-01T16:00:00", result)
        self.assertIn("1 个仓库名、1 个不同", result)
        self.assertIn("主帖 0 赞、回复 5 · 3 赞", result)
        self.assertIn("没能核实是否完整", result)
        self.assertNotIn("irrelevant", result)
        self.assertNotIn("/7/5", result)
        for website in ("arbitrary.example.org", "openai"):
            with self.assertRaises(CollectionError):
                forum_links(client, 7, website)
        client.get.return_value = data.replace(b'LikeAction', b'ViewAction')
        with self.assertRaises(CollectionError):
            forum_links(client, 7, "grok")


def story(n, link="https://example.org/old", points=50, hour=10):
    posted = datetime(2026, 2, 1, hour, tzinfo=timezone.utc)
    return {"objectID": str(n), "story_id": n, "_tags": ["story", f"story_{n}"],
            "points": points, "num_comments": 3, "created_at": posted.isoformat(),
            "created_at_i": int(posted.timestamp()), "url": link}


def result(*rows, number=0, total=None, **fields):
    params = _params(DAY, number)
    n = len(rows) if total is None else total
    size = int(params["hitsPerPage"])
    return json.dumps({"hits": rows, "params": urlencode(params), "nbHits": n,
                       "nbPages": (n + size - 1) // size, "page": number, "hitsPerPage": size,
                       "exhaustiveNbHits": True, **fields}).encode()


class TestDiscussions(TestCase):
    def test_repository_links_require_a_recognized_github_target(self):
        root = "https://github.com/Lab-1/X.Y_2"
        self.assertEqual(_repository(root + "?tab=readme"), ("lab-1/x.y_2", "项目"))
        for url in (root + "/issues/0", root + "/pull/5/other", root + "/blob/x/%2e%2e/b",
                    root + "/tags", root.replace("github.com", "github.com.example.org")):
            self.assertIsNone(_repository(url))

    def test_archive_reads_legacy_rows_and_flags_reused_names(self):
        db = self.enterContext(closing(sqlite3.connect(":memory:")))
        db.executescript("""
            CREATE TABLE github_trending(day, repo);
            INSERT INTO github_trending VALUES ('2026-01-30', 'Org/Repo');
        """)
        self.assertEqual(repository_evidence(db), {"org/repo": ["日榜首次记录 2026-01-30"]})
        db.executescript("""
            CREATE TABLE github_search(day, repo, repo_id);
            INSERT INTO github_search VALUES ('2026-02-01', 'org/repo', 10),
                ('2026-02-02', 'org/REPO', 11);
        """)
        self.assertIn("没能核实", repository_evidence(db)["org/repo"][0])

    def test_replaced_paper_links_are_ignored_only_for_the_corrected_day(self):
        db = self.enterContext(closing(sqlite3.connect(":memory:")))
        db.executescript("""
            CREATE TABLE paper_editions(id, day);
            CREATE TABLE daily_papers(edition, position, paper_id, published, repo);
            INSERT INTO paper_editions VALUES (1,'2026-02-01'), (2,'2026-02-01'), (3,'2026-02-02');
            INSERT INTO daily_papers VALUES (1,1,'2601.00001','2026-01-30','org/wrong'),
                (2,1,'2601.00001','2026-01-30','org/right'), (3,1,'2601.00002','2026-01-31','org/next');
        """)
        self.assertEqual(set(repository_evidence(db)), {"org/right", "org/next"})

    def test_search_matches_one_utc_day_and_only_gets_search_pages(self):
        client = Mock()
        client.get.return_value = result(story(1, "https://example.org/list/?utm_medium=x#v2"),
                                         story(2, None))
        first, second = lookup(client, DAY)
        self.assertEqual(first.link, "https://example.org/list#v2")
        self.assertEqual(second.link, "")
        self.assertEqual(client.get.call_count, 1)
        self.assertEqual(client.get.call_args.args[0],
                         "https://hn.algolia.com/api/v1/search_by_date?tags=story&numericFilters="
                         "created_at_i%3E%3D1769904000%2Ccreated_at_i%3C1769990400%2Cpoints%3E%3D50&hitsPerPage=60")

    @patch("my_ai_news.discussions._SIZE", 2)
    def test_reject_shifting_page_boundaries(self):
        client = Mock()
        first = result(story(1), story(2), total=3)
        last = result(story(3), total=3, number=1)
        client.get.side_effect = [first, last]
        self.assertEqual([p.id for p in lookup(client, DAY)], [1, 2, 3])
        for bad in (result(story(2), number=1, total=3),
                    result(story(3), story(4), number=1, total=4),
                    result(story(3, hour=12), number=1, total=3), first, b"{}"):
            client.get.side_effect = [first, bad]
            with self.assertRaises(CollectionError):
                lookup(client, DAY)
        client.get.side_effect = [first, Restricted("stop")]
        with self.assertRaises(Restricted):
            lookup(client, DAY)

    def test_reject_invalid_search_and_nonstories(self):
        client = Mock()
        entry = story(1)
        for invalid in (result(), b"not JSON", result(entry, total=2),
                        result(entry, params="tags=comment"), result(entry, exhaustiveNbHits=False),
                        result(story(1, points=49)), result(entry, entry),
                        result(dict(entry, objectID="11")), result(dict(entry, _tags=["comment"])),
                        result(dict(entry, points=True)), result(dict(entry, num_comments=-1)),
                        result(dict(entry, created_at_i=0)), result(story(1, "javascript:void(0)"))):
            client.get.return_value = invalid
            with self.subTest(invalid=invalid[:60]), self.assertRaises(CollectionError):
                lookup(client, DAY)
