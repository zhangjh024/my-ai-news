from datetime import date, datetime, timedelta, timezone
from html import escape
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from my_ai_news.github_search import capture, parse_page, search_url
from my_ai_news.http import CollectionError, Restricted
from my_ai_news.state import database

DAY = date(2026, 1, 3)


def search(*rows, day=DAY, number=1, pages=1, total=None):
    """Synthetic page. Link counts are precise even when the visible text is rounded."""
    path = search_url(day, number).removeprefix("https://github.com")
    body = [f'<react-app initial-path="{escape(path)}">',
            '<button data-testid="sort-button">Sort by: Most stars</button>']
    entries = []
    for rid, name, stars in rows:
        owner, repo = name.split("/")
        record = {"owner_login": owner, "name": repo, "id": rid}
        entries.append({"id": str(rid), "followers": stars, "public": True,
                        "repo": {"repository": record}})
        body.append(f'<a href="/{name}">{name}</a>'
                    f'<a href="/{name}/stargazers" aria-label="{stars} stars">1k</a>')
    if number < pages:
        body.append(f'<a href="{escape(search_url(day, number + 1))}" rel="next">Next</a>')
    route = {"page": number, "page_count": pages, "result_count": total or len(rows),
             "errors": [], "type": "repositories", "results": entries}
    data = json.dumps({"payload": {"blackbirdSearchRoute": route}})
    body.append(f'<script data-target="react-app.embeddedData">{data}</script></react-app>')
    return "".join(body).encode()


class TestSearchPage(TestCase):
    def test_seven_day_window_and_exact_counts(self):
        self.assertEqual(search_url(DAY, 2),
                         "https://github.com/search?q=created%3A%3E2025-12-27+stars%3A%3E100"
                         "&type=repositories&s=stars&o=desc&p=2")
        data = search((4, "team/one", 1040), (6, "org/two", 1035), pages=2, total=3)
        page = parse_page(data, DAY, 1)
        self.assertEqual((page.total, page.pages), (3, 2))
        self.assertEqual([(x.repo_id, x.name, x.stars) for x in page.rows],
                         [(4, "team/one", 1040), (6, "org/two", 1035)])

    def test_missing_and_conflicting_evidence(self):
        first = search((4, "team/one", 1040), pages=2, total=2)
        for data in [b"", b"<html/>", search(), search((3, "team/a", 100)),
                     first.replace(b"12-27", b"12-28"), first.replace(b"p=2", b"p=4"),
                     first.replace(b"Most stars", b"Best match"),
                     first.replace(b"1040 stars", b"1k stars"),
                     first.replace(b"1040 stars", b"1039 stars"),
                     first.replace(b"one/stargazers", b"two/stargazers"),
                     first.replace(b'"id": "4"', b'"id": "6"'),
                     first.replace(b'"public": true', b'"public": false'),
                     first.replace(b'"errors": []', b'"errors": ["partial"]'),
                     first.replace(b'"page": 1', b'"page": 2'),
                     search((7, "team/a", 500), (8, "team/b", 501))]:
            with self.subTest(data=data[:100]), self.assertRaises(CollectionError):
                parse_page(data, DAY, 1)


class TestSearchCapture(TestCase):
    @patch("my_ai_news.github_search.datetime")
    def test_failed_pagination_never_leaves_a_snapshot(self, clock):
        clock.now.return_value = datetime.combine(DAY, datetime.min.time(), timezone.utc)
        client = Mock()
        first = search((1, "a/b", 501), pages=2, total=2)
        last = search((2, "a/c", 400), number=2, pages=2, total=2)
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            for bad in [Restricted("stop"), first,
                        last.replace(b'"result_count": 2', b'"result_count": 3'),
                        search((1, "a/new", 400), number=2, pages=2, total=2),
                        search((2, "A/B", 401), number=2, pages=2, total=2),
                        search((2, "a/c", 502), number=2, pages=2, total=2)]:
                client.get.side_effect = [first, bad]
                with self.assertRaises(CollectionError):
                    capture(db, client, 2)
                self.assertFalse(db.execute("SELECT * FROM github_search").fetchall())
            client.get.side_effect = [first, last]
            stamp = clock.now.return_value
            clock.now.side_effect = [stamp, stamp, stamp + timedelta(days=1)]
            with self.assertRaisesRegex(CollectionError, "午夜"):
                capture(db, client, 2)
            self.assertFalse(db.execute("SELECT * FROM github_search").fetchall())
            clock.now.side_effect = [stamp, stamp, stamp + timedelta(seconds=4)]
            client.get.side_effect = [first, last]
            self.assertEqual(capture(db, client, 3), DAY)
            times = db.execute("SELECT count(DISTINCT observed) FROM github_search")
            self.assertEqual(times.fetchone()[0], 2)
