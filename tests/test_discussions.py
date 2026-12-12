from datetime import date, datetime, timezone
import json
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from my_ai_news.discussions import _params, lookup
from my_ai_news.http import CollectionError, Restricted

DAY = date(2026, 2, 1)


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
