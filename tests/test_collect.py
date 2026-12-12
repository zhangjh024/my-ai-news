import json
from unittest import TestCase
from unittest.mock import Mock

from my_ai_news.catalog import Source
from my_ai_news.collect import collect
from my_ai_news.http import CollectionError

SOURCE = Source("example", "Lab", "News", "https://example.org/news", rule="anthropic")


def listing(*slugs, nxt="", more=False, omit=False):
    posts = [{"_id": slug, "slug": None if slug == "special" else {"current": slug},
              "title": "Item " + slug, "cardTeams": [{"title": "Science"}],
              "linkedUrl": "/special" if slug == "special" else None,
              "articleType": "news", "publishedOn": "2026-01-01"}
             for slug in slugs]
    value = json.dumps({"initialPage": {"posts": posts, "hasNextPage": more}})
    script = "<script>self.__next_f.push(" + json.dumps([1, value]) + ")</script>"
    links = "".join('<a href="' + (p["linkedUrl"] or "/news/" + p["_id"]) + '">Read</a>'
                    for p in posts)
    return (script + ("" if omit else links) + (f'<a rel="next" href="{nxt}">next</a>' if nxt else "")).encode()


class TestContinuity(TestCase):
    def test_single_page_with_dedicated_link(self):
        client = Mock()
        client.get.return_value = listing("special", "two", more=True)
        result = collect(SOURCE, client)
        self.assertEqual(result.batch.items[0].url, "https://example.org/special")
        self.assertEqual(result.batch.items[0].tags, ("Science",))
        self.assertEqual(result.anchors, ("id:special", "id:two"))
        self.assertIn("首屏", result.batch.note)

    def test_follow_next_until_more_than_a_pin_overlaps(self):
        client = Mock()
        client.get.side_effect = [listing("pin", "new", nxt="?page=2"), listing("pin", "old")]
        result = collect(SOURCE, client, ("id:pin", "id:old"))
        self.assertEqual(result.pages, 2)
        self.assertEqual(result.anchors, ("id:pin", "id:new"))
        self.assertEqual(result.batch.duplicates, 1)
        client.get.assert_called_with("https://example.org/news?page=2")

    def test_do_not_follow_other_hosts_or_loop(self):
        for link in ("https://other.example.org/next", "/news", ""):
            client = Mock()
            client.get.return_value = listing("new", nxt=link)
            with self.assertRaises(CollectionError):
                collect(SOURCE, client, ("id:old",))
            self.assertEqual(client.get.call_count, 1)

    def test_bad_structure_and_unverified_links(self):
        for data in (b"<html>missing</html>", listing(), listing("one", omit=True)):
            client = Mock()
            client.get.return_value = data
            with self.assertRaises(CollectionError):
                collect(SOURCE, client)
