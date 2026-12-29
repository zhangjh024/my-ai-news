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
    def test_interrupted_search_keeps_only_a_verified_superset_of_the_fallback(self, clock):
        clock.now.return_value = datetime.combine(DAY, datetime.min.time(), timezone.utc)
        clock.fromisoformat = datetime.fromisoformat
        full = [(n, f"org/r{n}", 500 - n) for n in range(1, PER_PAGE + 1)]
        for row, total, kept in ((full[0], 105, 100), (full[0], 106, 1), ((1, "org/other", 499), 105, 1),
                                 ((201, "org/r1", 499), 105, 1)):
            client = Mock()
            client.get.side_effect = [api(*full, total=105), CollectionError("第二页超时"),
                                      search(row, pages=11, total=total)]
            with self.subTest(row=row, total=total), TemporaryDirectory() as tmp, database(Path(tmp)) as db:
                capture(db, client, 1)
                rows = snapshot(db, DAY)
                self.assertEqual(len(rows), kept)
                self.assertEqual(rows[0]["source"], "api" if kept == 100 else "page")
                if kept == 100:
                    self.assertIn("搜索中断", render_search(db, DAY))
                capture(db, client, 1)
                self.assertEqual(client.get.call_count, 3)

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

    def test_accounts_that_make_and_push_within_minutes_are_one_person(self):
        def row(ident, repo, made, pushed, stars=200, forks=9):
            return dict(repo_id=ident, repo=repo, stars=stars, forks=forks, position=ident,
                        created=f"2026-01-02T{made}+00:00", pushed=f"2026-01-03T{pushed}+00:00")

        farm = [row(1, "ann/skills", "20:07:10", "22:56:00", 492), row(2, "Bob/orca", "20:07:26", "22:58:30", 512),
                row(3, "cy/t3code", "20:08:20", "23:00:40", 119)]  # Nothing alike in their stars.
        more = [row(4, "bob/other", "03:00:00", "09:00:00", 175),  # Made alone, by one of the same accounts.
                row(5, "cy/dsh", "22:17:21", "22:57:00", 130), row(6, "dee/dsh", "22:17:33", "22:57:20", 131),
                row(7, "eve/dsh", "22:17:43", "22:57:40", 900)]  # A second group, tied to the first by one account.
        real = [row(20, "real/one", "20:07:30", "11:00:00", 210, 40),  # Made in the same minute, pushed at another time.
                row(21, "real/two", "12:00:00", "22:57:00", 340, 12),
                row(30, "org/a", "09:00:00", "10:00:00", 505, 60), row(31, "org/b", "09:00:10", "10:00:10", 620, 71),
                row(32, "org/c", "09:00:20", "10:00:20", 760, 88), row(33, "org2/d", "09:00:30", "10:00:30", 880, 95)]  # Two accounts.
        found = batches([*real, *farm, *more])
        self.assertEqual(sorted(found), [1, 2, 3, 4, 5, 6, 7])
        batch, = set(found.values())
        self.assertEqual((batch.accounts, batch.size, batch.stars), (5, 7, (119, 900)))
        self.assertEqual(batch.why, "5 个账号在几分钟内接连建库和推送，名下共 7 个")
        self.assertEqual(batches([*real, *farm[:2], *more[:1]]), {})  # Two accounts prove nothing.
        slow = [dict(r, created=r["created"].replace("20:08:20", "20:09:30")) for r in farm]
        self.assertEqual(batches(slow), {})
        # A snapshot from before pushes were kept.
        self.assertEqual(batches([dict(r, pushed="") for r in farm]), {})
        self.assertEqual(batches([{k: v for k, v in r.items() if k != "pushed"} for r in farm]), {})
        # Those that are alike in number as well keep that description.
        alike = [row(n, f"bot{n}/tool", f"08:00:0{n}", f"09:00:0{n}", 111, 0) for n in range(1, 7)]
        self.assertEqual({b.why for b in batches(alike).values()}, {"同批 6 个"})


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


class DatedApi(FakeApi):
    """Does not know a repository before the day it was created."""

    today = DAY

    def get(self, url):
        every = self.items
        self.items = [i for i in every if i["created_at"][:10] <= self.today.isoformat()]
        try:
            return super().get(url)
        finally:
            self.items = every


class TestCatchUp(TestCase):
    """A repository stays in the results for seven days. After days without a snapshot, the creation
    days that left the window meanwhile are asked for once more."""

    def setUp(self):
        self.enterContext(patch("my_ai_news.github_search.PER_PAGE", 2))
        self.enterContext(patch("my_ai_news.github_search.CAP", 4))
        self.enterContext(patch("my_ai_news.github_search._clock", lambda: 0.0))
        self.enterContext(patch("my_ai_news.github_search._sleep"))
        self.clock = self.enterContext(patch("my_ai_news.github_search.datetime"))
        self.clock.fromisoformat = datetime.fromisoformat
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def at(self, day, api=None):
        self.clock.now.return_value = datetime.combine(day, datetime.min.time(), timezone.utc)
        if api:
            api.today = day

    def test_the_days_that_left_the_window_meanwhile_are_asked_for_once_more(self):
        from my_ai_news.github_search import reach, window
        ago = lambda n: (DAY - timedelta(days=n)).isoformat()  # noqa: E731
        items = [repo(1, "seen/before", 300, ago(6)), repo(2, "left/meanwhile", 250, ago(9)),
                 repo(3, "too/old", 400, ago(11)), repo(4, "new/today", 120, ago(0))]
        api = DatedApi(items, cap=4)
        with database(self.root) as db:
            self.assertEqual(reach(db, DAY), 7)                  # Nothing was ever stored: nothing to catch up on.
            self.at(DAY - timedelta(days=4), api)
            capture(db, api, 2)
            self.assertIn(f"created%3A%3E{ago(11)}", api.urls[0])  # Seven days before the first capture.
            first = snapshot(db, DAY - timedelta(days=4))
            self.assertEqual([r["repo"] for r in first], ["seen/before", "left/meanwhile"])
            self.assertEqual(window(first), 7)

            # Three days went by without a snapshot. The window grows by those three days.
            self.at(DAY, api)
            self.assertEqual(reach(db, DAY), 10)
            del api.urls[:]
            capture(db, api, 2)
            self.assertIn(f"created%3A%3E{ago(10)}", api.urls[0])
            rows = snapshot(db, DAY)
            self.assertEqual([(r["repo"], bool(r["fresh"]), r["growth"]) for r in rows],
                             [("seen/before", False, None), ("left/meanwhile", False, None), ("new/today", True, None)])
            self.assertEqual(window(rows), 10)
            note = baseline(db, DAY)
            self.assertIn("不是前一天，中间缺了 3 天", note)
            self.assertIn("往前多查了 3 天", note)
            self.assertNotIn("补不到", note)
            report = render_search(db, DAY)
            self.assertIn("最近 10 天创建", report)
            self.assertIn(search_url(DAY, span=10), report)

            # The day after, nothing was missed and the usual seven days are asked for.
            self.at(DAY + timedelta(days=1), api)
            del api.urls[:]
            capture(db, api, 2)
            self.assertIn(f"created%3A%3E{ago(6)}", api.urls[0])
            self.assertEqual(window(snapshot(db, DAY + timedelta(days=1))), 7)
            self.assertEqual(baseline(db, DAY + timedelta(days=1)), "")

    def test_a_long_silence_is_read_back_seven_days_at_most_and_says_so(self):
        from my_ai_news.github_search import reach
        ago = lambda n: (DAY - timedelta(days=n)).isoformat()  # noqa: E731
        items = [repo(1, "a/one", 300, ago(13)), repo(2, "a/two", 250, ago(14)), repo(3, "a/three", 200, ago(20))]
        api = DatedApi(items, cap=4)
        with database(self.root) as db:
            self.at(DAY - timedelta(days=15), api)
            capture(db, api, 2)
            self.at(DAY, api)
            self.assertEqual(reach(db, DAY), 14)
            capture(db, api, 2)
            self.assertEqual([r["repo"] for r in snapshot(db, DAY)], ["a/one"])
            note = baseline(db, DAY)
            self.assertIn("中间缺了 14 天", note)
            self.assertIn("往前多查了 7 天", note)
            self.assertIn("缺的天数超过 7 天，更早出了窗口的补不到。", note)

    def test_past_the_cap_every_day_of_the_wider_window_is_asked(self):
        ago = lambda n: (DAY - timedelta(days=n)).isoformat()  # noqa: E731
        items = [repo(n + 1, f"busy/r{n}", 500 - n, ago(n)) for n in range(9)]  # Nine days, one repository each.
        api = DatedApi(items, cap=4)
        with database(self.root) as db:
            self.at(DAY - timedelta(days=3), api)
            capture(db, api, 2)
            self.at(DAY, api)                                                     # Two days missed: nine days asked.
            del api.urls[:]
            capture(db, api, 2)
            queries = [u.split("q=")[1].split("&")[0] for u in api.urls]
            self.assertIn(f"created%3A%3E{ago(9)}", queries[0])
            days = [q for q in queries[1:] if "%3A%3E2" not in q]
            self.assertEqual(len(days), 9)
            self.assertEqual(days[0], f"created%3A{ago(8)}+stars%3A%3E100")
            rows = snapshot(db, DAY)
            self.assertEqual(len(rows), 9)
            self.assertIn("已取全", render_search(db, DAY))
            from my_ai_news.github_search import window
            self.assertEqual(window(rows), 9)

    def test_the_search_page_fallback_never_reaches_further_back(self):
        with database(self.root) as db:
            self.at(DAY - timedelta(days=4))
            client = Mock()
            client.get.side_effect = [api((1, "a/b", 501), day=DAY - timedelta(days=4))]
            capture(db, client, 1)
            self.at(DAY)
            client = Mock()
            client.get.side_effect = [Restricted("HTTP 403"), search((1, "a/b", 600))]
            capture(db, client, 1)
            urls = [c.args[0] for c in client.get.call_args_list]
            self.assertIn("created%3A%3E2025-12-24", urls[0])                    # Ten days back through the API.
            self.assertEqual(urls[1], search_url(DAY))                            # Seven through the page.
            self.assertIn("第一次出现的仓库里可能有前几天就存在的", baseline(db, DAY))

    def test_a_day_read_without_reaching_back_does_not_use_up_the_catching_up(self):
        from my_ai_news.github_search import reach, window
        ago = lambda n: (DAY - timedelta(days=n)).isoformat()  # noqa: E731
        items = [repo(1, "seen/before", 300, ago(11)), repo(2, "left/meanwhile", 90, ago(9)),
                 repo(3, "left/too", 80, ago(8)), repo(4, "still/there", 200, ago(3))]
        api = DatedApi(items, cap=4)
        with database(self.root) as db:
            self.at(DAY - timedelta(days=5), api)
            capture(db, api, 2)
            self.assertEqual([r["repo"] for r in snapshot(db, DAY - timedelta(days=5))], ["seen/before"])
            # Three days went by, and two repositories passed a hundred stars while nobody looked. The day
            # after, a capture that reaches back for nothing, as one made before this was known would.
            items[1]["stargazers_count"], items[2]["stargazers_count"] = 250, 240
            self.at(DAY - timedelta(days=1), api)
            with patch("my_ai_news.github_search.EXTRA", 0):
                capture(db, api, 2)
            self.assertEqual([r["repo"] for r in snapshot(db, DAY - timedelta(days=1))], ["still/there"])
            # Created ten to eight days ago, they were last in the window on the days nobody looked.
            self.at(DAY, api)
            self.assertEqual(reach(db, DAY), 11)
            capture(db, api, 2)
            rows = snapshot(db, DAY)
            self.assertEqual([(r["repo"], bool(r["fresh"])) for r in rows],
                             [("left/meanwhile", True), ("left/too", True), ("still/there", False)])
            self.assertEqual(window(rows), 11)
            note = baseline(db, DAY)
            self.assertIn("前些天有几天没有完整的快照", note)
            self.assertIn("往前多查了 4 天", note)
            self.assertNotIn("较前一日的变化全部留空", note)
            # Once asked for, those days are not asked for again.
            self.at(DAY + timedelta(days=1), api)
            self.assertEqual(reach(db, DAY + timedelta(days=1)), 7)

    def test_short_api_snapshot_cannot_cover_the_last_day_of_a_window(self):
        from my_ai_news.github_search import reach
        with database(self.root) as db:
            self.at(DAY)
            client = Mock()
            # The last repository on page one turned up again on page two.
            client.get.side_effect = [api((1, "a/b", 501), (2, "c/d", 301), total=3),
                                      api((2, "c/d", 301), total=3)]
            capture(db, client, 1)
            self.assertEqual(client.get.call_count, 2)
            self.assertEqual(len(snapshot(db, DAY)), 2)
            self.assertEqual(reach(db, DAY + timedelta(days=1)), 8)
            # A later complete snapshot covers the gap, even when the earlier query was not kept.
            db.execute("UPDATE github_search SET query='', query_total=NULL")
            self.assertEqual(reach(db, DAY + timedelta(days=1)), 8)
            self.at(DAY + timedelta(days=1))
            client.get.side_effect = [api((1, "a/b", 501), (2, "c/d", 301), total=3),
                                      api((3, "e/f", 201), total=3)]
            capture(db, client, 1)
            self.assertEqual(reach(db, DAY + timedelta(days=2)), 7)

    def test_only_an_incomplete_creation_day_needs_catching_up_after_split_queries(self):
        from my_ai_news.github_search import reach
        ago = lambda n: (DAY - timedelta(days=n)).isoformat()  # noqa: E731
        items = [repo(i, f"a/repo{i}", 200, ago(i)) for i in range(1, 7)]
        api = DatedApi(items, cap=4)
        with database(self.root) as db:
            self.at(DAY, api)
            capture(db, api, 1)
            # One more result was reported for a day still inside tomorrow's normal window.
            db.execute("UPDATE github_search SET total=total+1, query_total=query_total+(query LIKE ?)",
                       (f"created:{ago(2)} %",))
            self.assertEqual(reach(db, DAY + timedelta(days=1)), 7)
            # An incomplete query for the creation day leaving the window must be covered.
            db.execute("UPDATE github_search SET total=total+1, query_total=query_total+(query LIKE ?)",
                       (f"created:{ago(6)} %",))
            self.assertEqual(reach(db, DAY + timedelta(days=1)), 8)

    def test_what_the_search_page_showed_counts_for_no_day(self):
        from my_ai_news.github_search import reach
        with database(self.root) as db:
            self.at(DAY - timedelta(days=4))
            client = Mock()
            client.get.side_effect = [api((1, "a/b", 501), day=DAY - timedelta(days=4))]
            capture(db, client, 1)
            self.at(DAY)
            client = Mock()
            client.get.side_effect = [Restricted("HTTP 403"), search((1, "a/b", 600))]
            capture(db, client, 1)
            # The page only showed the top of the list. Tomorrow the API is asked for what those days hid as well.
            self.assertEqual(reach(db, DAY + timedelta(days=1)), 11)

    def test_when_the_wider_window_cannot_be_read_the_usual_one_still_is(self):
        from my_ai_news.github_search import reach, window
        ago = lambda n: (DAY - timedelta(days=n)).isoformat()  # noqa: E731
        items = [repo(1, "seen/before", 300, ago(10)), repo(2, "old/odd", 250, ago(9)),
                 repo(3, "new/today", 120, ago(1))]
        api = DatedApi(items, cap=4)
        with database(self.root) as db:
            self.at(DAY - timedelta(days=4), api)
            capture(db, api, 2)
            # Three days went by, and one old repository now answers in a way that cannot be checked.
            items[1]["private"] = True
            for day in (DAY, DAY + timedelta(days=1)):
                self.at(day, api)
                self.assertGreater(reach(db, day), 7)
                del api.urls[:]
                capture(db, api, 2)  # A request for the search page would not be understood by this API.
                self.assertEqual(len(api.urls), 2)
                self.assertNotIn(f"created%3A%3E{(day - timedelta(days=7)).isoformat()}", api.urls[0])
                self.assertIn(f"created%3A%3E{(day - timedelta(days=7)).isoformat()}", api.urls[1])
                rows = snapshot(db, day)
                self.assertEqual([(r["repo"], r["source"]) for r in rows], [("new/today", "api")])
                self.assertEqual(window(rows), 7)

    def test_a_thin_snapshot_the_day_before_is_still_said_when_the_window_was_widened(self):
        with database(self.root) as db:
            self.at(DAY - timedelta(days=2))
            client = Mock()
            client.get.side_effect = [api((1, "a/b", 501), day=DAY - timedelta(days=2))]
            capture(db, client, 1)
            self.at(DAY - timedelta(days=1))
            client = Mock()
            client.get.side_effect = [Restricted("HTTP 403"),
                                      search((1, "a/b", 600), day=DAY - timedelta(days=1), pages=80, total=800)]
            capture(db, client, 1)
            self.at(DAY)
            client = Mock()
            client.get.side_effect = [api((1, "a/b", 700), (2, "c/d", 150))]
            capture(db, client, 1)
            note = baseline(db, DAY)
            self.assertIn("往前多查了 1 天", note)
            self.assertIn("前一天的快照只有 1 / 800 个。第一次出现的仓库里可能有前一天就存在、只是没读到的。", note)

    def test_a_library_last_written_before_the_query_was_kept_can_still_be_read(self):
        import sqlite3
        old = sqlite3.connect(self.root / "old.sqlite3")
        old.row_factory = sqlite3.Row
        old.execute("""CREATE TABLE github_search (day TEXT NOT NULL, position INTEGER NOT NULL,
            page INTEGER NOT NULL, observed TEXT NOT NULL, total INTEGER NOT NULL, pages INTEGER NOT NULL,
            repo_id INTEGER NOT NULL, repo TEXT NOT NULL COLLATE NOCASE, stars INTEGER NOT NULL,
            description TEXT NOT NULL DEFAULT '', created TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT 'page', forks INTEGER, PRIMARY KEY(day, position))""")
        for day in (DAY - timedelta(days=1), DAY):
            old.execute("INSERT INTO github_search VALUES (?,1,1,'t',1,1,9,'old/repo',200,'','','api',0)",
                        (day.isoformat(),))
        report = render_search(old, DAY)
        old.close()
        self.assertIn("最近 7 天创建", report)
        self.assertIn("已取全", report)
