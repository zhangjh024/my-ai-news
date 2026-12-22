from datetime import date, datetime, timedelta, timezone
from html import escape
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from my_ai_news.github_search import (PER_PAGE, api_url, baseline, batches, capture, highlights, parse_api,
                                      parse_page, render_search, search_url, snapshot)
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


def api(*rows, day=DAY, total=None, incomplete=False, forks=None, created=None):
    """Synthetic API page. A row is (id, name, stars) with an optional description.

    Forks default to a tenth of the stars. `forks` and `created` override them by ID.
    """
    forks, created = forks or {}, created or {}
    usual = f"{day - timedelta(days=1)}T08:00:00Z"
    items = [{"id": row[0], "full_name": row[1], "stargazers_count": row[2], "private": False,
              "forks_count": forks.get(row[0], row[2] // 10),
              "created_at": created.get(row[0], usual),
              "description": row[3] if len(row) > 3 else None} for row in rows]
    return json.dumps({"total_count": total or len(rows), "incomplete_results": incomplete,
                       "items": items}).encode()


class TestSearchApi(TestCase):
    def test_query_and_fields(self):
        self.assertEqual(api_url(DAY, 2),
                         "https://api.github.com/search/repositories?q=created%3A%3E2025-12-27+stars%3A%3E100"
                         "&sort=stars&order=desc&per_page=100&page=2")
        page = parse_api(api((4, "team/one", 1040, " An  AI\ntool "), (6, "org/two", 1035), total=250), DAY)
        self.assertEqual((page.total, page.pages), (250, 3))
        self.assertEqual([(x.repo_id, x.name, x.stars, x.description) for x in page.rows],
                         [(4, "team/one", 1040, "An AI tool"), (6, "org/two", 1035, "")])
        self.assertEqual(page.rows[0].created, "2026-01-02T08:00:00+00:00")

    def test_missing_and_conflicting_evidence(self):
        good = api((4, "team/one", 1040), (6, "org/two", 1035))
        for data in [b"", b"[]", b"{}", api((4, "team/one", 1040), incomplete=True),
                     api((4, "team/one", 100)), api((4, "team/one", 1040), (4, "team/two", 900)),
                     api((4, "team/../one", 1040)), api((4, "team/..", 1040)),
                     good.replace(b'"private": false', b'"private": true'),
                     good.replace(b'"id": 4', b'"id": "4"'),
                     good.replace(b'"total_count": 2', b'"total_count": 1'),
                     good.replace(b"2026-01-02T08", b"2025-12-27T08"),
                     good.replace(b"2026-01-02T08", b"2026-01-04T08"),
                     good.replace(b'"description": null', b'"description": 5'),
                     good.replace(b'"forks_count": 104', b'"forks_count": -1'),
                     good.replace(b'"forks_count": 104', b'"forks_count": null')]:
            with self.subTest(data=data[:100]), self.assertRaises(CollectionError):
                parse_api(data, DAY)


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
                    capture(db, client, 2, api=False)
                self.assertFalse(db.execute("SELECT * FROM github_search").fetchall())
            client.get.side_effect = [first, last]
            stamp = clock.now.return_value
            clock.now.side_effect = [stamp, stamp, stamp + timedelta(days=1)]
            with self.assertRaisesRegex(CollectionError, "午夜"):
                capture(db, client, 2, api=False)
            self.assertFalse(db.execute("SELECT * FROM github_search").fetchall())
            clock.now.side_effect = [stamp, stamp, stamp + timedelta(seconds=4)]
            client.get.side_effect = [first, last]
            self.assertEqual(capture(db, client, 3, api=False), DAY)
            times = db.execute("SELECT count(DISTINCT observed) FROM github_search")
            self.assertEqual(times.fetchone()[0], 2)

    @patch("my_ai_news.github_search.datetime")
    def test_api_reads_every_page_and_keeps_each_repository_once(self, clock):
        clock.now.return_value = datetime.combine(DAY, datetime.min.time(), timezone.utc)
        clock.fromisoformat = datetime.fromisoformat
        full = [(n, f"org/r{n}", 2000 - n) for n in range(1, PER_PAGE + 1)]
        # Between requests one repository slid onto the next page and the total moved.
        tail = [full[-1], (500, "org/late", 150), (501, "ORG/R1", 149)]
        client = Mock()
        client.get.side_effect = [api(*full, total=102), api(*tail, total=103)]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            self.assertEqual(capture(db, client, 2), DAY)
            self.assertEqual([c.args[0] for c in client.get.call_args_list], [api_url(DAY, 1), api_url(DAY, 2)])
            rows = snapshot(db, DAY)
            self.assertEqual(len(rows), PER_PAGE + 1)
            self.assertEqual((rows[-1]["repo"], rows[-1]["position"], rows[-1]["page"], rows[-1]["source"]),
                             ("org/late", PER_PAGE + 1, 2, "api"))
            self.assertIn("分页期间结果有变化，可能不完整", render_search(db, DAY))
            # A second call on the same day does not request anything.
            self.assertEqual(capture(db, client, 2), DAY)
            self.assertEqual(client.get.call_count, 2)

    @patch("my_ai_news.github_search.datetime")
    def test_unusable_api_falls_back_to_the_search_page(self, clock):
        clock.now.return_value = datetime.combine(DAY, datetime.min.time(), timezone.utc)
        clock.fromisoformat = datetime.fromisoformat
        page = search((1, "a/b", 501), pages=3, total=3)
        for broken in [Restricted("HTTP 403"), b"<html>", api((1, "a/b", 501), incomplete=True)]:
            client = Mock()
            client.get.side_effect = [broken, page]
            with self.subTest(broken=broken), TemporaryDirectory() as tmp, database(Path(tmp)) as db:
                self.assertEqual(capture(db, client, 1), DAY)
                self.assertEqual([c.args[0] for c in client.get.call_args_list], [api_url(DAY), search_url(DAY)])
                report = render_search(db, DAY)
                self.assertIn("来源：网页搜索。只读了部分结果，收录候选 1 / 3。", report)
        client = Mock()
        client.get.side_effect = [Restricted("HTTP 403"), Restricted("HTTP 429")]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            with self.assertRaises(Restricted):
                capture(db, client, 1)
            self.assertFalse(db.execute("SELECT * FROM github_search").fetchall())

    @patch("my_ai_news.github_search.datetime")
    def test_first_sightings_and_risers_against_the_day_before(self, clock):
        clock.fromisoformat = datetime.fromisoformat
        stamp = datetime.combine(DAY, datetime.min.time(), timezone.utc)
        days = [
            api((1, "a/old", 900), (2, "a/slow", 300), (3, "a/fast", 200), (4, "a/down", 150)),
            api((1, "a/old", 905), (3, "a/fast", 460), (2, "a/slow", 300), (5, "a/new", 140),
                (4, "a/down", 148), day=DAY + timedelta(days=1)),
            api((5, "a/new", 400), (6, "a/later", 120), day=DAY + timedelta(days=3)),
        ]
        client = Mock()
        client.get.side_effect = days
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            clock.now.return_value = stamp
            capture(db, client, 1)
            fresh, rising = highlights(snapshot(db, DAY))
            self.assertEqual((len(fresh), rising), (4, []))
            self.assertIn("第一份快照", baseline(db, DAY))

            clock.now.return_value = stamp + timedelta(days=1)
            second = capture(db, client, 1)
            fresh, rising = highlights(snapshot(db, second))
            self.assertEqual([r["repo"] for r in fresh], ["a/new"])
            self.assertEqual([(r["repo"], r["growth"]) for r in rising], [("a/fast", 260), ("a/old", 5)])
            self.assertEqual(baseline(db, second), "")
            report = render_search(db, second)
            self.assertIn("来源：搜索接口。已取全，收录候选 5 / 5。", report)
            self.assertIn("## 今天第一次出现（1 个）", report)
            self.assertIn("| [`a/new`](https://github.com/a/new) | 140 |  | 2026-01-03 |", report)
            self.assertIn("| [`a/fast`](https://github.com/a/fast) | 460 | +260 | 2026-01-03 |", report)
            self.assertNotIn("a/down", report)
            self.assertIn("| 148 | -2 |", render_search(db, second, everything=True))

            self.assertEqual(batches(snapshot(db, second)), {})

            # After a missed day nothing is compared, and the gap is stated.
            clock.now.return_value = stamp + timedelta(days=3)
            fourth = capture(db, client, 1)
            fresh, rising = highlights(snapshot(db, fourth))
            self.assertEqual(([r["repo"] for r in fresh], rising), (["a/later"], []))
            self.assertIn("不是前一天", baseline(db, fourth))

    @patch("my_ai_news.github_search.datetime")
    def test_batches_need_one_day_and_matching_stars_and_forks(self, clock):
        clock.fromisoformat = datetime.fromisoformat
        clock.now.return_value = datetime.combine(DAY, datetime.min.time(), timezone.utc)
        other_day = "2025-12-30T08:00:00Z"
        farm = [(n, f"bot{n}/tool", 110 + n) for n in range(1, 7)]            # 111-116 stars, no forks
        rows = [(50, "org/big", 900),
                *farm,
                (20, "real/same-stars", 113),                                 # same day and stars, real forks
                (21, "real/other-day", 112),                                  # same numbers, another day
                (30, "small/a", 300), (31, "small/b", 301), (32, "small/c", 302), (33, "small/d", 303)]
        rows.sort(key=lambda row: -row[2])
        forks = {n: 0 for n, _, _ in farm} | {20: 9, 21: 0, 30: 7, 31: 7, 32: 7, 33: 7, 6: 1}
        client = Mock()
        client.get.side_effect = [api(*rows, forks=forks, created={21: other_day}),
                                  search((1, "bot1/tool", 501), (2, "bot2/tool", 500), (3, "bot3/tool", 499),
                                         (4, "bot4/tool", 498), (5, "bot5/tool", 497),
                                         day=DAY + timedelta(days=1))]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            capture(db, client, 1)
            found = batches(snapshot(db, DAY))
            # Four alike are not a batch. The two real repositories are left out.
            self.assertEqual(sorted(found), [1, 2, 3, 4, 5, 6])
            batch = found[1]
            self.assertEqual((batch.created, batch.size, batch.stars, batch.forks), ("2026-01-02", 6, (111, 116), (0, 1)))
            report = render_search(db, DAY)
            self.assertIn("疑似成批刷量 6 个，分 1 批。", report)
            self.assertIn("今天第一次出现（7 个，另有 6 个疑似成批刷量，列在最后）", report)
            self.assertIn("| 2026-01-02 | 6 | 111 到 116 | 0 到 1 | `bot6/tool`、`bot5/tool`、`bot4/tool` |", report)
            self.assertNotIn("](https://github.com/bot1/tool)", report)
            self.assertIn("| [`bot1/tool`](https://github.com/bot1/tool) | 111 |  | 2026-01-02 | 疑似成批刷量，同批 6 个 |",
                          render_search(db, DAY, everything=True))
            self.assertIn("| [`real/same-stars`](https://github.com/real/same-stars) | 113 |  | 2026-01-02 |  |",
                          report)

            # The search page gives neither creation day nor forks, so nothing is marked.
            clock.now.return_value += timedelta(days=1)
            page_day = capture(db, client, 1, api=False)
            self.assertEqual(batches(snapshot(db, page_day)), {})


def repo(rid, name, stars, created, forks=None, **extra):
    """One API item. `created` is a day; the hour is fixed."""
    item = {"id": rid, "full_name": name, "stargazers_count": stars, "private": False,
            "forks_count": stars // 10 if forks is None else forks,
            "created_at": f"{created}T08:00:00Z", "description": None}
    item.update(extra)
    return item


class FakeApi:
    """Answers search queries the way the API does, including the cap on one query."""

    def __init__(self, items, cap):
        self.items, self.cap, self.urls = items, cap, []

    def get(self, url):
        from urllib.parse import parse_qs, urlsplit
        self.urls.append(url)
        params = parse_qs(urlsplit(url).query)
        created, stars = params["q"][0].split(" ")
        page, size = int(params["page"][0]), int(params["per_page"][0])
        day = created.removeprefix("created:")
        picked = [i for i in self.items
                  if (i["created_at"][:10] > day[1:] if day.startswith(">") else i["created_at"][:10] == day)
                  and self._stars(i["stargazers_count"], stars.removeprefix("stars:"))]
        picked.sort(key=lambda i: (-i["stargazers_count"], i["id"]))
        served = picked[:self.cap][(page - 1) * size:page * size]
        return json.dumps({"total_count": len(picked), "incomplete_results": False, "items": served}).encode()

    @staticmethod
    def _stars(count, rule):
        if rule.startswith(">"):
            return count > int(rule[1:])
        low, high = rule.split("..")
        return int(low) <= count <= int(high)


class TestWholeResultSet(TestCase):
    """Past the cap of one query, ask one creation day at a time and split a busy day by stars."""

    def setUp(self):
        self.enterContext(patch("my_ai_news.github_search.PER_PAGE", 2))
        self.enterContext(patch("my_ai_news.github_search.CAP", 4))
        # A clock that moves only when the pacer sleeps.
        self.now = [0.0]
        self.enterContext(patch("my_ai_news.github_search._clock", lambda: self.now[0]))
        self.sleep = self.enterContext(patch("my_ai_news.github_search._sleep",
                                             side_effect=lambda s: self.now.__setitem__(0, self.now[0] + s)))
        clock = self.enterContext(patch("my_ai_news.github_search.datetime"))
        clock.now.return_value = datetime.combine(DAY, datetime.min.time(), timezone.utc)
        clock.fromisoformat = datetime.fromisoformat
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def day(self, n):
        return (DAY - timedelta(days=n)).isoformat()

    def test_past_the_cap_each_creation_day_is_asked_once(self):
        items = [repo(1, "a/one", 500, self.day(1)), repo(2, "a/two", 400, self.day(1)),
                 repo(3, "a/three", 300, self.day(1)), repo(4, "b/one", 250, self.day(2)),
                 repo(5, "b/two", 120, self.day(2)), repo(6, "c/one", 900, self.day(3))]
        api = FakeApi(items, cap=4)
        with database(self.root) as db:
            self.assertEqual(capture(db, api, 2), DAY)
            queries = [u.split("q=")[1].split("&")[0] for u in api.urls]
            # The seven-day query once, then every creation day from the oldest, one page more for day 1.
            self.assertEqual(len(api.urls), 1 + 7 + 1)
            self.assertIn("created%3A%3E2025-12-27", queries[0])
            self.assertEqual([q for q in queries[1:] if "%3E2025" not in q][0], "created%3A2025-12-28+stars%3A%3E100")
            rows = snapshot(db, DAY)
            self.assertEqual([(r["repo"], r["position"]) for r in rows],
                             [("c/one", 1), ("a/one", 2), ("a/two", 3), ("a/three", 4), ("b/one", 5), ("b/two", 6)])
            self.assertEqual({r["total"] for r in rows}, {6})
            self.assertEqual({(r["repo"], r["query"], r["query_total"]) for r in rows if r["repo"].startswith("b/")},
                             {("b/one", f"created:{self.day(2)} stars:>100", 2),
                              ("b/two", f"created:{self.day(2)} stars:>100", 2)})
            self.assertIn("来源：搜索接口。已取全，收录候选 6 / 6。", render_search(db, DAY))
            self.sleep.assert_not_called()

    def test_a_day_still_past_the_cap_is_split_by_stars(self):
        busy = [repo(n, f"busy/r{n}", 100 + n * 30, self.day(1)) for n in range(1, 7)]   # 130 .. 280
        api = FakeApi(busy, cap=4)
        with patch("my_ai_news.github_search.SPLITS", ((101, 200), (201, None))), database(self.root) as db:
            capture(db, api, 2)
            rows = snapshot(db, DAY)
            self.assertEqual(len(rows), 6)
            self.assertEqual({r["query"] for r in rows},
                             {f"created:{self.day(1)} stars:101..200", f"created:{self.day(1)} stars:>200"})
            self.assertIn("已取全", render_search(db, DAY))
            # Twelve requests: the pacer waits once, before the tenth, until the first has left the minute.
            self.assertEqual(len(api.urls), 12)
            self.sleep.assert_called_once()
            self.assertGreaterEqual(self.sleep.call_args.args[0], 60)

    def test_a_range_still_past_the_cap_is_kept_partly_and_said(self):
        busy = [repo(n, f"busy/r{n}", 150 + n, self.day(1)) for n in range(1, 7)]
        with patch("my_ai_news.github_search.SPLITS", ((101, 200), (201, None))), database(self.root) as db:
            capture(db, FakeApi(busy, cap=4), 2)
            rows = snapshot(db, DAY)
            self.assertEqual(len(rows), 4)
            self.assertIn("有一部分查询超过接口每次 4 个的上限，只取到按总 star 排在前面的部分",
                          render_search(db, DAY))

    def test_every_field_is_kept_and_odd_values_stay_empty(self):
        items = [repo(1, "a/full", 500, self.day(1), language="Python", topics=["ai-agent", "mcp", 7],
                      license={"spdx_id": "MIT", "name": "MIT License"}, owner={"type": "Organization"},
                      homepage="  example.org ", pushed_at="2026-01-02T09:30:00Z", size=11100,
                      open_issues_count=21),
                 repo(2, "a/odd", 400, self.day(1), language=5, topics="ai", license=None, owner=[],
                      pushed_at="soon", size=-1, open_issues_count="3")]
        with database(self.root) as db:
            capture(db, FakeApi(items, cap=4), 2)
            full, odd = snapshot(db, DAY)
            self.assertEqual(
                (full["language"], json.loads(full["topics"]), full["license"], full["owner_type"], full["homepage"],
                 full["pushed"], full["size"], full["open_issues"]),
                ("Python", ["ai-agent", "mcp"], "MIT", "Organization", "example.org", "2026-01-02T09:30:00+00:00",
                 11100, 21))
            self.assertEqual(
                (odd["language"], json.loads(odd["topics"]), odd["license"], odd["owner_type"], odd["pushed"],
                 odd["size"], odd["open_issues"]),
                ("", [], "", "", "", None, None))

    def test_raw_responses_are_kept_two_weeks_beside_the_database(self):
        from my_ai_news import raw_files
        raw = self.root / "raw" / "github"
        for name in (self.day(14), self.day(13), "notes"):
            (raw / name).mkdir(parents=True)
        api = FakeApi([repo(1, "a/one", 500, self.day(1))], cap=4)
        with database(self.root) as db:
            capture(db, api, 2)
        self.assertEqual(sorted(p.name for p in raw.iterdir()), sorted([self.day(13), "notes", DAY.isoformat()]))
        run, = (raw / DAY.isoformat()).iterdir()
        self.assertEqual(run.name, "search-api-000000")
        saved = raw_files.read(run)
        self.assertEqual(len(saved), 1)
        entry, data = saved[0]
        self.assertEqual((entry["url"], entry["page"]), (api.urls[0], 1))
        self.assertEqual(json.loads(data)["items"][0]["full_name"], "a/one")
        (run / "001.gz").write_bytes(__import__("gzip").compress(b"{}"))
        with self.assertRaisesRegex(ValueError, "校验值"):
            raw_files.read(run)

    def test_an_older_snapshot_gains_the_new_fields_empty(self):
        import sqlite3
        path = self.root / "news.sqlite3"
        with sqlite3.connect(path) as old:
            old.execute("""CREATE TABLE github_search (day TEXT NOT NULL, position INTEGER NOT NULL,
                page INTEGER NOT NULL, observed TEXT NOT NULL, total INTEGER NOT NULL, pages INTEGER NOT NULL,
                repo_id INTEGER NOT NULL, repo TEXT NOT NULL COLLATE NOCASE, stars INTEGER NOT NULL,
                description TEXT NOT NULL DEFAULT '', created TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT 'page', forks INTEGER, PRIMARY KEY(day, position))""")
            old.execute("INSERT INTO github_search VALUES (?,1,1,'t',1,1,9,'old/repo',200,'','','api',0)",
                        (self.day(1),))
        old.close()
        with database(self.root) as db:
            row, = snapshot(db, DAY - timedelta(days=1))
            self.assertEqual((row["repo"], row["language"], row["topics"], row["query_total"]), ("old/repo", "", "[]", None))
            self.assertIn("已取全", render_search(db, DAY - timedelta(days=1)))
