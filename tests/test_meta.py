import json
from unittest import TestCase

from my_ai_news.catalog import Source
from my_ai_news.http import CollectionError
from my_ai_news.items import select
from my_ai_news.readers import read_page


def cards(visible, *groups):
    data = "".join(f"{n}:" + json.dumps({"posts": posts}) + "\n" for n, posts in enumerate(groups))
    script = "<script>self.__next_f.push(" + json.dumps([1, data]) + ")</script>"
    return (visible + script).encode()


class TestMeta(TestCase):
    def test_publication_titles_and_topics_are_separate_from_unreliable_dates(self):
        from my_ai_news.catalog import load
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

    def test_versions_keep_optional_date_and_own_full_section(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "muse-code")
        raw = b"""<main><article>
            <h2 id="a"><a href="#a">2.0.1</a></h2>
            <p><em>Dec 6, 2025</em></p><!--comment-->
            <ul><li>Summary</li><li>More</li></ul>
            <h2 id="b"><a href="#b">1.0.x</a></h2>
            <p>Overview</p><ul><li>Previous</li></ul>
            </article></main>"""
        first, old = read_page(source, raw).items
        self.assertEqual((first.published, old.published), ("2025-12-06", ""))
        self.assertEqual((first.uid, old.uid), ("2.0.1", "1.0.x"))
        changed, same = read_page(source, raw.replace(b"More", b"Update")).items
        self.assertEqual(first.summary, changed.summary)
        self.assertNotEqual(first.fingerprint, changed.fingerprint)
        self.assertEqual(same.fingerprint, old.fingerprint)

    def test_version_date_is_metadata_but_other_emphasized_text_is_content(self):
        from hashlib import sha256
        from my_ai_news.catalog import load

        source = next(s for s in load() if s.id == "muse-code")

        def entry(stamp="", detail="Detail"):
            p = f"<p><em>{stamp}</em></p>" if stamp else ""
            data = f"""<main><article><h2 id="a"><a href="#a">1.2.3</a></h2>
                {p}<ul><li>Fix</li><li>{detail}</li></ul></article></main>"""
            return read_page(source, data.encode()).items[0]

        plain = entry()
        dated = entry("December 8, 2026")
        old = sha256(b"December 8, 2026 Fix Detail").hexdigest()
        self.assertEqual(dated.published, "2026-12-08")
        self.assertEqual(plain.fingerprint, dated.fingerprint)
        legacy = json.dumps({"content_hash": old, "published": "2026-12-08"})
        for new in (plain, dated, entry("December 9, 2026")):
            self.assertEqual(new.fingerprint, dated.fingerprint)
            self.assertTrue(new.matches(old, legacy))
        self.assertFalse(entry("December 9, 2026", "Edited").matches(old, legacy))
        for label in ("Important", "February 30, 2026"):
            self.assertEqual(entry(label).published, "")
            self.assertNotEqual(entry(label).fingerprint, plain.fingerprint)

    def test_version_links_cannot_point_to_a_different_or_ambiguous_section(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "muse-code")
        first = b'<h2 id="a"><a href="#a">2.0.1</a></h2><ul><li>Fix</li></ul>'
        last = b'<h2 id="b"><a href="#b">2.0.0</a></h2><ul><li>Old</li></ul>'
        for row in (first.replace(b' id="a"', b""), first.replace(b"#a", b"#b"),
                    first.replace(b'"a"', b'"b"').replace(b"#a", b"#b"), first + first):
            with self.subTest(row=row), self.assertRaisesRegex(CollectionError, "锚点"):
                read_page(source, b"<main><article>" + row + last + b"</article></main>")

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
