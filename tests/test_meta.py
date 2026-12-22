import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, call

from my_ai_news.catalog import Source, load
from my_ai_news.collect import collect
from my_ai_news.http import CollectionError, Restricted
from my_ai_news.items import select
from my_ai_news.readers import read_page
from my_ai_news.state import database, update


def cards(visible, *groups):
    data = "".join(f"{n}:" + json.dumps({"posts": posts}) + "\n" for n, posts in enumerate(groups))
    script = "<script>self.__next_f.push(" + json.dumps([1, data]) + ")</script>"
    return (visible + script).encode()


class TestEngineering(TestCase):
    def setUp(self):
        self.source = next(s for s in load() if s.id == "meta-engineering")
        self.home = self.source.url
        self.second = self.home + "page/2/"
        self.client = Mock()

    def feed(self, *names):
        return ("<rss><channel>" + "".join(
            f"<item><title>{name}</title><link>{self.home}2026/01/15/ml/{name}/</link>"
            f"<category>ML Applications</category><description>Lead for {name}</description>"
            "<pubDate>Thu, 15 Jan 2026 12:00:00 GMT</pubDate></item>"
            for name in names) + "</channel></rss>").encode()

    def archive(self, number, *names):
        url = self.home if number == 1 else self.second
        links = (f'<link rel="next" href="{self.second}">' if number == 1
                 else f'<link rel="prev" href="{self.home}">')
        rows = []
        for index, name in enumerate(names):
            tags = 'category-open-source category-ml-applications'
            if name == "podcast":
                tags += ' tag-meta-tech-podcast'
            if name == "log":
                tags += ' category-release-notes'
            stamp = '<time datetime="JAN 15, 2026">JAN 15, 2026</time>' if index else ''
            rows.append(f'<article class="post {tags}"><a class="category">Open Source</a>{stamp}'
                        f'<div class="entry-title"><a rel="bookmark" href="{self.home}2026/01/15/ml/{name}/">'
                        f'{name}</a></div></article>')
        return (f'<link rel="canonical" href="{url}">{links}<main>' + ''.join(rows) + '</main>').encode()

    def test_gap_only_collects_missing_articles_before_old_window(self):
        newest = self.feed("one", "two")
        self.client.get.side_effect = [
            self.feed("known", "previous"), newest, self.archive(1, "one", "two", "extra", "podcast"),
            self.archive(2, "more", "release-notes", "log", "known", "previous", "ancient"), newest]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            for day, count in ((1, 0), (2, 4), (3, 0)):
                result = update(db, self.source, self.client, f"2026-02-0{day}T08:00:00+00:00")
                self.assertEqual((result.new, result.revised), (count, 0), result.note)
            rows = (json.loads(r[0]) for r in db.execute("SELECT item FROM entries"))
            items = {row["title"]: row for row in rows}
            self.assertEqual(set(items), {"one", "two", "extra", "more", "known", "previous"})
            self.assertEqual(items["known"]["summary"], "Lead for known")
            self.assertEqual(items["extra"]["published"], "2026-01-15")
            self.assertEqual(items["more"]["published"], "")  # Do not date an undated card from its URL.
            self.assertIn("ML Applications", items["extra"]["tags"])
        check = call(self.source.feed)
        self.assertEqual(self.client.get.call_args_list, [check, check, call(self.home), call(self.second), check])

    def test_incomplete_archive_keeps_the_checkpoint_and_old_excerpts(self):
        current = self.feed("one", "two")
        home = self.archive(1, "one", "two", "again")
        self.client.get.side_effect = [
            self.feed("again", "known", "previous"), self.feed("known", "previous"),
            current, home, Restricted("stop", host="engineering.fb.com"),
            current, home, self.archive(2, "known", "previous")]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            for day, status in enumerate(("baseline", "ok", "error", "ok"), 1):
                result = update(db, self.source, self.client, f"2026-02-0{day}T08:00:00+00:00")
                self.assertEqual(result.status, status)
                if status == "error":
                    self.assertEqual(db.execute("SELECT count(*) FROM entries").fetchone()[0], 3)
                    self.assertEqual(db.execute("SELECT host FROM access_stops").fetchone()[0], "engineering.fb.com")
            self.assertEqual((result.new, result.revised), (2, 0))
            self.assertIn("Lead for again", db.execute("SELECT item FROM entries WHERE link LIKE '%/again'").fetchone()[0])

    def test_inconsistent_or_incomplete_archive_fails_closed(self):
        home = self.archive(1, "one", "two")
        end = self.archive(2, "known", "previous")
        self.client.get.return_value = self.feed("known", "previous")
        prior = collect(self.source, self.client).anchors
        for pages in ([home.replace(b"one", b"other")], [home.replace(b"page/2/", b"page/3/")],
                      [home.replace(b"page/2/", b"login/")], [home, home], [home, end.replace(b"known", b"two")],
                      [home, self.archive(2, "known")], [home, self.archive(2, "previous", "known")],
                      [home.replace(b"JAN 15", b"JAN 16")], [home.replace(b"category-ml-applications", b"")]):
            with self.subTest(pages=pages):
                self.client.get.side_effect = [self.feed("one", "two"), *pages]
                with self.assertRaises(CollectionError):
                    collect(self.source, self.client, prior)
        self.client.get.side_effect = [self.feed("one", "two"), home]
        with self.assertRaises(CollectionError):
            collect(self.source, self.client, prior, max_pages=2)


class TestNewsArchive(TestCase):
    def setUp(self):
        self.source = next(s for s in load() if s.id == "meta-news")
        self.home = self.source.url + "tag/ai/"
        self.client = Mock()
        self.feed = ("<rss><channel>" + "".join(
            f"<item><title>{name}</title><link>{self.source.url}2026/12/{name}/</link>"
            "<pubDate>2026-12-01T04:00:00Z</pubDate><category>AI</category></item>"
            for name in ("one", "two")) + "</channel></rss>").encode()
        self.prior = tuple("url:" + self.source.url + "2026/11/" + name for name in ("a", "b"))
        rows = "".join(
            f'<article class="loop-card tag-ai"><h3 class="entry-title"><a rel="bookmark" '
            f'href="{self.source.url}2026/{path}/">{path[3:]}</a></h3>'
            '<time class="updated" datetime="2026-12-08T10:00:00-08:00"></time>'
            '<time class="entry-date published" datetime="2026-11-30T20:00:00-08:00"></time></article>'
            for path in ("12/one", "12/two", "11/extra", "11/a", "11/b", "11/before"))
        self.archive = (f'<link rel="canonical" href="{self.home}"><body class="archive tag-ai">'
                        f'<div class="posts">{rows}</div></body>').encode()

    def test_only_ai_tag_and_published_time_are_used(self):
        self.client.get.side_effect = [self.feed, self.archive]
        result = collect(self.source, self.client, self.prior)
        self.assertEqual(self.client.get.call_args_list, [call(self.source.feed), call(self.home)])
        self.assertEqual([item.title for item in result.batch.items], ["one", "two", "extra"])
        self.assertEqual(result.batch.items[-1].published, "2026-12-01T04:00:00+00:00")
        self.assertEqual(result.batch.items[-1].tags, ("AI",))

    def test_reject_out_of_order_cards_and_skip_log_tags(self):
        # The third card is the first one beyond the feed.
        card = b'<article class="loop-card tag-ai">'
        *first_two, tail = self.archive.split(card, 3)
        prefix = card.join(first_two)
        self.client.get.side_effect = [self.feed, prefix + card + tail.replace(b"20:00:00", b"21:00:00", 1)]
        with self.assertRaisesRegex(CollectionError, "日期"):
            collect(self.source, self.client, self.prior)
        self.client.get.side_effect = [self.feed, prefix + card.replace(b"tag-ai", b"tag-ai tag-change-log") + tail]
        result = collect(self.source, self.client, self.prior)
        self.assertEqual([item.title for item in result.batch.items], ["one", "two"])

    def test_refuse_unverified_tag_page_or_publication_date(self):
        for before, after in [(b"archive tag-ai", b"archive"), (b"loop-card tag-ai", b"loop-card tag-ai-tools"),
                              (b"published", b"updated"), (b"20:00:00", b"20:01:00"), (b"-08:00", b""),
                              (b"/tag/ai/", b"/"), (b"about.fb.com/news/2026", b"other.example/2026")]:
            with self.subTest(before=before):
                self.client.get.side_effect = [self.feed, self.archive.replace(before, after)]
                with self.assertRaises(CollectionError):
                    collect(self.source, self.client, self.prior)


class TestMeta(TestCase):
    def test_publication_titles_and_topics_are_separate_from_unreliable_dates(self):
        source = next(s for s in load() if s.id == "meta-publications")
        raw = b"""<main><div><div><h4>NLP</h4><h4>Paper title</h4></div>
            <p>December 1, 2025</p><a href="/research/publications/abc/">Read</a></div>
            <div><h4>Another</h4><a href="/research/publications/def/">Read</a></div>
            <a href="?page=2">Next</a></main>"""
        page = read_page(source, raw)
        paper, other = page.items
        self.assertEqual((paper.title, paper.tags, paper.published), ("Paper title", ("NLP",), ""))
        self.assertEqual(other.tags, ())
        self.assertTrue(paper.review and other.review)
        self.assertEqual(page.next_url, "?page=2")

    def test_blog_uses_public_article_url_and_never_guesses_from_slug(self):
        source = Source("b", "Lab", "Blog", "https://example.org/", rule="meta-blog")
        article = {"collection": "blog", "cms_id": "post:a", "title": "New",
                   "portal_href": "/resources/blog/a", "creation_time": 86400, "categories": ["Tools"]}
        older = {"collection": "blog", "title": "Archive", "slug": "no-verified-link"}
        visible = '<main><a href="/resources/blog/a">New</a></main>'
        page = read_page(source, cards(visible, [article, older]))
        item, = page.items
        self.assertEqual((item.published, item.tags), ("1970-01-02", ("Tools",)))
        self.assertIn("1 条", page.note)
        self.assertIn("1 条目录创建日没能核实", page.note)
        with self.assertRaises(CollectionError):
            read_page(source, cards(visible, [older]))

    def test_unlinked_blog_posts_expose_age_without_creating_articles(self):
        source = Source("b", "Lab", "Blog", "https://example.org/", rule="meta-blog")
        known = {"collection": "blog", "cms_id": "1", "title": "News",
                 "portal_href": "/resources/blog/a", "creation_time": 172800, "categories": []}
        visible = '<main><a href="/resources/blog/a">News</a></main>'
        for stamp, expected, warn in [(86400, "1970-01-02", False), (172800, "1970-01-03", True),
                                      (259200, "1970-01-04", True)]:
            posts = [known, {"creation_time": stamp}, {"creation_time": 1},
                     {"creation_time": True}, {"creation_time": 10**30}]
            page = read_page(source, cards(visible, posts))
            self.assertEqual([i.title for i in page.items], ["News"])
            self.assertIn("另有 4 条", page.note)
            self.assertIn(f"目录创建日最晚为 {expected}（UTC）", page.note)
            self.assertIn("2 条目录创建日没能核实", page.note)
            self.assertEqual("请核对是否漏收" in page.note, warn)
        with self.assertRaisesRegex(CollectionError, "有效创建日"):
            read_page(source, cards(visible, [dict(known, creation_time=False)]))

    def test_blog_accepts_archive_links_only_when_visible_and_matching(self):
        source = Source("b", "Lab", "Blog", "https://example.org/", rule="meta-blog")
        article = {"collection": "blog", "cms_id": "a", "title": "Older note",
                   "slug": "old", "categories": ["Tools"], "creation_time": 86400}
        url = "https://ai.meta.com/blog/old/"
        visible = f'<main><a data-post-card-slot href="{url}"><span>Older note</span></a></main>'
        page = read_page(source, cards(visible, [article]))
        item, = page.items
        self.assertEqual((item.url, item.title), (url, "Older note"))
        self.assertTrue(item.review)
        self.assertEqual(item.published, "")
        self.assertIn("待核对", page.note)
        for bad in (visible.replace("old/", "wrong/"), visible.replace("Older note", "Other"),
                    visible.replace("ai.meta.com", "other.example"), visible.replace(url, "")):
            with self.subTest(bad=bad), self.assertRaises(CollectionError):
                read_page(source, cards(bad, [article]))

    def test_blog_reads_the_pinned_post_and_the_list_that_refers_to_it(self):
        source = Source("b", "Lab", "Blog", "https://example.org/", rule="meta-blog")

        def post(name, day, **more):
            return {"collection": "blog", "cms_id": name, "title": name.title(), "categories": [],
                    "portal_href": f"/resources/blog/{name}", "creation_time": day * 86400, **more}

        def element(**props):
            return ["$", "div", None, props]

        def page(listed, pinned=post("pinned", 3)):
            rows = {"1f": [element(children=[None, element(posts=[pinned])])],
                    "a0": element(posts=listed), "b1": element(posts=["unrelated"])}
            data = "".join(f"{row}:{json.dumps(value)}\n" for row, value in rows.items())
            return (visible + "<script>self.__next_f.push(" + json.dumps([1, data]) + ")</script>").encode()

        visible = ('<main><a href="/resources/blog/pinned">Read more</a>'
                   '<a data-post-card-slot href="/resources/blog/pinned"><span>Pinned</span></a>'
                   '<a data-post-card-slot href="/resources/blog/older"><span>Older</span></a></main>')
        reference = "$1f:0:props:children:1:props:posts:0"
        older, unlinked = post("older", 1), post("gone", 1, portal_href="")
        for listed in ([reference, older, unlinked], [post("pinned", 3), older, unlinked], [older, unlinked]):
            with self.subTest(listed=listed):
                result = read_page(source, page(listed))
                self.assertEqual([(i.title, i.published) for i in result.items],
                                 [("Pinned", "1970-01-04"), ("Older", "1970-01-02")])
                self.assertIn("另有 1 条", result.note)
        # A visible card missing from every list still stops the source.
        with self.assertRaisesRegex(CollectionError, "页面卡片与文章列表链接不一致"):
            read_page(source, page([reference, unlinked]))
        for broken in (reference[:-1] + "1", reference.replace("1f", "2f"), "$1f:0:key", "$1f", "pinned"):
            with self.subTest(broken=broken), self.assertRaisesRegex(CollectionError, "无法核对的文章引用"):
                read_page(source, page([broken, older]))
        moved = read_page(source, page([post("pinned", 3, portal_href="/resources/blog/moved"), older]))
        with self.assertRaisesRegex(CollectionError, "多个原文地址"):
            select(source, moved.items)

    def test_pins_and_topics_can_be_reused_in_expanded_listing(self):
        source = Source("a", "Lab", "News", "https://example.org/", rule="meta-research")
        first = {"id": "one", "title": "Pinned", "cardHref": "/one", "publishedAt": "2026-01-01",
                 "topics": [{"label": "Topic"}], "status": "published"}
        second = dict(first, id="two", title="Fresh", publishedAt="2026-01-03",
                      cardHref="/two", topics=["$0:props:posts:0:topics:0"])
        visible = '<article><a href="/one"><time></time></a></article>'
        raw = cards(visible, [first], [second, "$0:props:posts:0"])
        batch = select(source, read_page(source, raw).items)
        self.assertEqual((batch.scanned, batch.duplicates), (3, 1))
        self.assertEqual([item.title for item in batch.items], ["Fresh", "Pinned"])
        self.assertEqual(batch.items[0].tags, ("Topic",))
        with self.assertRaises(CollectionError):
            read_page(source, cards(visible, [first], ["invalid"]))
        with self.assertRaises(CollectionError):
            read_page(source, cards(visible, [dict(first, cardHref="/other")]))
