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
        with self.assertRaises(CollectionError):
            read_page(source, cards(visible, [older]))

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
