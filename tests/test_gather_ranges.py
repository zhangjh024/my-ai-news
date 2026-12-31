"""How far each reading reaches back, and what is put on record when it cannot vouch for a stretch of time."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from my_ai_news import discussions, gather, judge, news_text, reddit
from my_ai_news.__main__ import main
from my_ai_news.gather import Batch, Signal, _record
from my_ai_news.http import CollectionError
from my_ai_news.state import database, read_database
from test_papers import page, paper


def post(n, at, score=80):
    return reddit.Post(f"p{n}", f"Post {n}", at, score, 3, f"https://www.reddit.com/r/x/comments/p{n}/", "")


class RangeCase(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("my_ai_news.catalog.load", return_value=[]))
        self.client = self.enterContext(patch("my_ai_news.http.Client")).return_value
        self.today = datetime.now(timezone.utc).date()

    def call(self, *args):
        out, err = StringIO(), StringIO()
        with patch("sys.argv", ["news", "gather", "--data-dir", str(self.directory), *args]), \
                redirect_stdout(out), redirect_stderr(err):
            code = main()
        return code, out.getvalue(), err.getvalue()

    def rows(self, query, *args):
        with read_database(self.directory) as db:
            return [tuple(row) for row in db.execute(query, args)]

    def gaps(self):
        return self.rows("SELECT feed, kind, since, until, note FROM channel_gaps ORDER BY id")


class GitHubParts(RangeCase):
    def test_the_board_and_the_search_can_be_read_apart(self):
        with patch("my_ai_news.gather.collect_feed", return_value=True) as collect:
            self.assertEqual(self.call("--channel", "github", "--github", "trending")[0], 0)
            self.assertEqual(self.call("--channel", "github", "--github", "search")[0], 0)
            self.assertEqual(self.call("--channel", "github")[0], 0)
            self.assertEqual(self.call("--channel", "hn", "--github", "search")[0], 1)
        self.assertEqual([c.args[1] for c in collect.call_args_list],
                         ["trending", "github-search", "trending", "github-search"])


class HackerNewsDays(RangeCase):
    def test_several_days_in_one_call_and_a_day_still_running_may_have_nothing_yet(self):
        yesterday = self.today - timedelta(days=1)
        story = discussions.Discussion(7, datetime.now(timezone.utc), 60, 2, "", "Ask HN: agents?")
        with patch("my_ai_news.discussions.lookup", side_effect=[[], [story]]) as lookup:
            code, out, err = self.call("--channel", "hn", "--hn-date", str(self.today), "--hn-date", str(yesterday),
                                       "--hn-date", str(self.today))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([(c.args[1], c.kwargs) for c in lookup.call_args_list],
                         [(self.today, dict(unfinished=True)), (yesterday, dict(unfinished=False))])
        self.assertEqual(self.rows("SELECT query_day, status, accepted FROM channel_runs ORDER BY id"),
                         [(str(self.today), "ok", 0), (str(yesterday), "ok", 1)])
        self.assertEqual(self.call("--channel", "hn", "--hn-date", str(self.today + timedelta(days=1)))[0], 1)

    def test_a_day_read_only_while_it_was_going_on_is_read_again(self):
        back = lambda n: self.today - timedelta(days=n)
        with database(self.directory) as db:
            gather.prepare(db)
            with db:
                # Each of these was read the day after. The one four days back was read at noon of that very day.
                for day, read_on in ((back(7), back(6)), (back(6), back(5)), (back(5), back(4)), (back(4), back(4)),
                                     (back(3), back(2))):
                    db.execute("INSERT INTO channel_runs(feed, observed, status, accepted, note, stopped_host, query_day) "
                               "VALUES ('hn', ?, 'ok', 3, '', '', ?)", (f"{read_on}T12:00:00+00:00", str(day)))
            self.assertEqual(gather._missed(db, "hn", self.today, 2), [back(4)])

    def test_no_posts_is_an_answer_only_while_the_day_is_not_over(self):
        from test_discussions import DAY, result
        client = Mock()
        client.get.return_value = result()
        self.assertEqual(discussions.lookup(client, DAY, unfinished=True), [])
        with self.assertRaises(CollectionError):
            discussions.lookup(client, DAY)
        client.get.return_value = result(exhaustiveNbHits=False)
        with self.assertRaises(CollectionError):
            discussions.lookup(client, DAY, unfinished=True)


class RedditDays(RangeCase):
    def read(self, answer, *args):
        with patch("my_ai_news.reddit.posts", side_effect=answer) as posts, \
                patch("my_ai_news.redlisten._key", side_effect=AssertionError("归档测试不应使用 Redlisten")):
            code, out, err = self.call("--channel", "reddit", "--subreddit", "alpha", "--subreddit", "beta", *args)
        return code, err, [(c.args[1], (self.today - c.args[2]).days) for c in posts.call_args_list]

    def at(self, days, hour):
        day = self.today - timedelta(days=days)
        return datetime(day.year, day.month, day.day, hour, 30, tzinfo=timezone.utc)

    def test_an_archive_that_asks_to_be_left_alone_is_a_refusal_not_an_outage(self):
        from my_ai_news.http import Restricted
        client = Mock()
        client.get.side_effect = Restricted("HTTP 503 访问受限，已停止", host="archive.example")
        with self.assertRaises(Restricted) as raised:
            reddit._read(client, "https://archive.example/api")
        # No outage to try again in ten minutes: the site that said so is left alone like any other.
        self.assertNotIsInstance(raised.exception, reddit.Outage)
        self.assertEqual((raised.exception.host, client.get.call_count), ("archive.example", 1))
        client.get.side_effect = CollectionError("HTTP 500")
        with self.assertRaises(reddit.Outage):
            reddit._read(client, "https://archive.example/api")

    def test_four_days_back_when_asked_and_three_for_an_explicit_archive(self):
        full = lambda client, name, day: [post(1, datetime(day.year, day.month, day.day, 23, 30, tzinfo=timezone.utc))]
        code, err, calls = self.read(full, "--reddit-back", "4")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(calls, [(name, n) for name in ("alpha", "beta") for n in (1, 2, 3, 4)])
        self.assertEqual(self.gaps(), [])
        self.assertEqual(self.read(full, "--reddit-source", "arctic-shift")[2],
                         [(name, n) for name in ("alpha", "beta") for n in (1, 2, 3)])
        self.assertEqual(self.read(full, "--reddit-back", "2", "--reddit-date", str(self.today - timedelta(days=2)))[0], 1)

    def test_an_archive_that_stops_early_is_put_on_record(self):
        early = lambda client, name, day: [post(1, datetime(day.year, day.month, day.day, 9, 30, tzinfo=timezone.utc))]
        code, err, _ = self.read(early, "--reddit-back", "2")
        self.assertEqual(code, 0)
        self.assertIn("归档可能滞后或停更", err)
        (feed, kind, since, until, note), = self.gaps()
        self.assertEqual((feed, kind), ("reddit", "归档滞后"))
        self.assertEqual((since, until), (self.at(1, 9).isoformat(), self.at(0, 0).replace(minute=0).isoformat()))
        self.assertIn("09:30 UTC", note)

    def test_an_empty_newest_day_is_a_lag_but_a_failed_request_is_not(self):
        def empty(client, name, day):
            if day == self.today - timedelta(days=1):
                return []
            return [post(1, datetime(day.year, day.month, day.day, 23, tzinfo=timezone.utc))]

        code, err, _ = self.read(empty, "--reddit-back", "2")
        self.assertEqual(code, 1)
        self.assertEqual([(g[1], g[4][:14]) for g in self.gaps()],
                         [("归档滞后", f"归档里还没有 {self.today - timedelta(days=1)}"[:14])])
        with TemporaryDirectory() as other:
            self.directory = Path(other)
            self.assertEqual(self.read(CollectionError("请求失败：超时"), "--reddit-back", "2")[0], 1)
            self.assertEqual(self.gaps(), [])
            # The service itself failing is reported as such, once, and says nothing about a delay.
            code, err, calls = self.read(reddit.Outage("Arctic Shift 服务出错（HTTP 503）"), "--reddit-back", "2")
            self.assertEqual((len(calls), self.gaps()), (1, []))


class PaperEditions(RangeCase):
    D = [datetime(2026, 2, n).date() for n in (10, 9, 6, 5, 4, 3)]  # Days without an edition are not in the chain.

    def test_the_two_editions_before_are_read_again_and_papers_added_since_count_as_new(self):
        self.client.get.side_effect = [page(paper(day=d), day=d, previous=p) for d, p in zip(self.D[:3], self.D[1:4])]
        code, out, err = self.call("--channel", "papers", "--papers-back", "2")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([c.args[0].rsplit("/", 1)[-1] for c in self.client.get.call_args_list],
                         ["papers", str(self.D[1]), str(self.D[2])])
        # The next run finds one more paper in an older edition. Only that one is new.
        self.client.get.reset_mock()
        self.client.get.side_effect = [
            page(paper(day=self.D[0]), day=self.D[0], previous=self.D[1]),
            page(paper(day=self.D[1]), paper("2601.99999", title="Added later", day=self.D[1]),
                 day=self.D[1], previous=self.D[2]),
            page(paper(day=self.D[2]), day=self.D[2], previous=self.D[3])]
        code, out, err = self.call("--channel", "papers", "--papers-back", "2")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.count("首次入库 0"), 2)
        self.assertEqual(out.count("首次入库 1"), 1)
        self.assertEqual(self.rows("SELECT query_day FROM channel_runs ORDER BY id")[-2:],
                         [(str(self.D[1]),), (str(self.D[2]),)])
        self.assertEqual(self.gaps(), [])

    def test_a_hole_left_by_a_stopped_machine_is_filled_but_history_is_not_fetched(self):
        def edition(n, more=()):
            return page(paper(f"2601.1000{n}", day=self.D[n]), *more, day=self.D[n],
                        previous=self.D[n + 1] if n + 1 < len(self.D) else None)

        # Only the oldest edition is stored. Four newer ones were missed.
        self.client.get.side_effect = [edition(4)]
        self.assertEqual(self.call("--channel", "papers", "--papers-date", str(self.D[4]))[0], 0)
        self.client.get.reset_mock()
        self.client.get.side_effect = [edition(0), edition(1), edition(2), edition(3)]
        code, out, err = self.call("--channel", "papers", "--papers-back", "2")
        self.assertEqual((code, err), (0, ""))
        # Two are always read again, the third is the hole, and the stored one ends the walk.
        self.assertEqual(self.client.get.call_count, 4)
        self.assertEqual({row[0] for row in self.rows("SELECT day FROM paper_editions")}, set(map(str, self.D[:5])))

    def test_a_hole_further_back_is_found_through_what_is_stored_without_asking_for_it(self):
        def edition(n):
            return page(paper(f"2601.1000{n}", day=self.D[n]), day=self.D[n],
                        previous=self.D[n + 1] if n + 1 < len(self.D) else None)

        # Everything is stored but the fifth edition, which a page that failed once left out.
        for n in (5, 3, 2, 1):
            self.client.get.side_effect = [edition(n)]
            self.assertEqual(self.call("--channel", "papers", "--papers-date", str(self.D[n]))[0], 0)
        self.client.get.reset_mock()
        self.client.get.side_effect = [edition(0), edition(1), edition(2), edition(4)]
        code, out, err = self.call("--channel", "papers", "--papers-back", "2")
        self.assertEqual((code, err), (0, ""))
        # Two are always read again. The stored one behind them costs no request, and leads to the hole.
        self.assertEqual([c.args[0].rsplit("/", 1)[-1] for c in self.client.get.call_args_list],
                         ["papers", str(self.D[1]), str(self.D[2]), str(self.D[4])])
        self.assertEqual({row[0] for row in self.rows("SELECT day FROM paper_editions")}, set(map(str, self.D)))
        self.assertEqual(self.gaps(), [])

    def test_an_edition_that_stays_unreadable_does_not_hide_the_holes_behind_it(self):
        def edition(n):
            return page(paper(f"2601.1000{n}", day=self.D[n]), day=self.D[n],
                        previous=self.D[n + 1] if n + 1 < len(self.D) else None)

        # The second edition cannot be read. The third is stored and points to the fourth, which is missing.
        for n in (4, 2):
            self.client.get.side_effect = [edition(n)]
            self.assertEqual(self.call("--channel", "papers", "--papers-date", str(self.D[n]))[0], 0)
        self.client.get.reset_mock()
        self.client.get.side_effect = [edition(0), CollectionError("HTTP 500"), edition(2), edition(3)]
        code, out, err = self.call("--channel", "papers", "--papers-back", "2")
        self.assertEqual(code, 1)
        # The walk goes on from the newest stored edition behind the one that failed, and reaches the hole.
        self.assertEqual([c.args[0].rsplit("/", 1)[-1] for c in self.client.get.call_args_list],
                         ["papers", str(self.D[1]), str(self.D[2]), str(self.D[3])])
        self.assertIn(str(self.D[3]), {row[0] for row in self.rows("SELECT day FROM paper_editions")})
        self.assertEqual([(g[0], g[1], g[2]) for g in self.gaps()], [("papers", "论文缺期", str(self.D[1]))])

    def test_an_edition_that_cannot_be_read_is_put_on_record(self):
        self.client.get.side_effect = [page(paper(day=self.D[0]), day=self.D[0], previous=self.D[1]),
                                       CollectionError("HTTP 500")]
        code, out, err = self.call("--channel", "papers", "--papers-back", "2")
        self.assertEqual(code, 1)
        self.assertEqual([(g[0], g[1], g[2]) for g in self.gaps()], [("papers", "论文缺期", str(self.D[1]))])
        self.assertEqual(self.call("--channel", "papers", "--papers-back", "2", "--papers-date", str(self.D[0]))[0], 1)


class Turnover(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))

    def record(self, feed, at, *items):
        with database(self.directory) as db:
            gather.prepare(db)
            return _record(db, feed, at, Batch(list(items)))

    def gaps(self):
        with read_database(self.directory) as db:
            return [tuple(row) for row in db.execute("SELECT feed, kind, since, until, note FROM channel_gaps")]

    def topic(self, n, node=""):
        return Signal(str(n), f"Topic {n}", f"https://example.org/t/{n}", metrics=dict(node=node))

    def test_two_readings_of_a_list_that_share_nothing_leave_a_stretch_on_record(self):
        self.assertNotIn("没有重合", self.record("v2ex", "2026-12-23T00:00:00+00:00", self.topic(1), self.topic(2)))
        self.assertNotIn("没有重合", self.record("v2ex", "2026-12-23T00:30:00+00:00", self.topic(2), self.topic(3)))
        self.assertEqual(self.gaps(), [])
        self.assertIn("和上次读到的列表没有重合", self.record("v2ex", "2026-12-23T04:00:00+00:00", self.topic(8)))
        (feed, kind, since, until, note), = self.gaps()
        self.assertEqual((feed, kind, since, until),
                         ("v2ex", "列表断档", "2026-12-23T00:30:00+00:00", "2026-12-23T04:00:00+00:00"))

    def test_each_category_of_a_forum_is_compared_with_itself(self):
        self.record("forum/grok", "t1", self.topic(1, "Announcements"), self.topic(2, "Discussions / Help"))
        note = self.record("forum/grok", "t2", self.topic(1, "Announcements"), self.topic(9, "Discussions"),
                           self.topic(5, "Showcase"))
        self.assertIn("Discussions 栏目和上次读到的列表没有重合", note)
        self.assertEqual([(g[0], g[1]) for g in self.gaps()], [("forum/grok", "列表断档")])
        self.assertIn("Discussions 栏目", self.gaps()[0][4])

    def test_a_reading_that_keeps_part_of_a_list_is_compared_by_all_the_list_showed(self):
        def read(at, kept, shown, address="https://example.org/top"):
            with database(self.directory) as db:
                gather.prepare(db)
                return _record(db, "forum/google", at, Batch([self.topic(n) for n in kept],
                                                             window=(address, *map(str, shown))))

        self.record("forum/google", "t0", self.topic(50))
        # The reading before did not say what its list showed, so there is nothing sound to compare with.
        self.assertNotIn("没有重合", read("t1", [1, 2], range(1, 31)))
        # Nothing that is kept now was kept the time before, yet most of the list is the same. Nothing was missed.
        self.assertNotIn("没有重合", read("t2", [7, 8], range(3, 33)))
        self.assertEqual(self.gaps(), [])
        self.assertIn("和上次读到的列表没有重合", read("t3", [101], range(100, 130)))
        # A source that is now read from another list shares nothing with the old one, and nothing follows from that.
        self.assertNotIn("没有重合", read("t4", [1], range(1, 31), "https://example.org/hot"))
        self.assertEqual([(g[0], g[1], g[2]) for g in self.gaps()], [("forum/google", "列表断档", "t2")])
        with read_database(self.directory) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM channel_windows").fetchone()[0], 1)

    def test_a_reading_of_one_named_day_or_a_ranking_is_no_list(self):
        for feed in ("hn", "trending", "papers", "models", "x/openai"):
            self.record(feed, "t1", self.topic(1))
            self.record(feed, "t2", self.topic(2))
        with database(self.directory) as db:
            for at, uid in (("t1", "a"), ("t2", "b")):
                run = gather._begin(db, "jike/x", at, "2026-12-01")
                _record(db, "jike/x", at, Batch([self.topic(uid)]), run=run)
        self.assertEqual(self.gaps(), [])


class LateItems(TestCase):
    """What a range of days would pass over although it only came in now."""

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        with database(self.directory) as db:
            gather.prepare(db)
            news_text.prepare(db)
            # The first reading of a feed brings its back catalogue. That is not late, however old.
            _record(db, "hn", "2026-12-10T00:00:00+00:00", Batch([self.story(1, "2026-11-20")]))
            _record(db, "hn", "2026-12-22T00:00:00+00:00", Batch(
                [self.story(2, "2026-12-12"), self.story(3, "2026-12-21")], bodies={"2": "Late text"}))
            _record(db, "wechat/New", "2026-12-22T01:00:00+00:00", Batch([self.story(4, "2026-12-01")]))
            # A text that arrives after its title is a change to an entry stored long ago.
            _record(db, "jike/a", "2026-12-01T00:00:00+00:00", Batch([self.story(5, "2026-12-01")]))
            _record(db, "jike/a", "2026-12-22T02:00:00+00:00", Batch([self.story(5, "2026-12-01")], bodies={"5": "Now whole"}))
            for key, seen, published, read, via in (
                    ("https://n.example/old", "2026-12-10T00:00:00+00:00", "2026-12-01", "2026-12-10T00:00:00+00:00", "订阅摘要"),
                    ("https://n.example/late", "2026-12-22T03:00:00+00:00", "2026-12-11", "2026-12-22T03:00:00+00:00", "本机 Chrome"),
                    ("https://n.example/new", "2026-12-22T03:00:00+00:00", "2026-12-22", "2026-12-22T03:00:00+00:00", "订阅摘要"),
                    ("https://n.example/page", "2026-12-12T00:00:00+00:00", "2026-12-12", "2026-12-22T04:00:00+00:00", "文章页")):
                with db:
                    db.execute("INSERT INTO news_articles (key, site, url, first_seen, read_at, via, level, title, "
                               "published) VALUES (?, 'n', ?, ?, ?, ?, '只有标题', 'T', ?)",
                               (key, key, seen, read, via, published))

    def story(self, n, day):
        return Signal(str(n), f"Story {n}", f"https://example.org/{n}", f"{day}T10:00:00+00:00")

    def test_updated_browser_articles_outside_the_window_include_earlier_aggregator_links(self):
        since, start = "2026-12-22T05:00:00+00:00", "2026-12-17"
        later = "2026-12-23T08:00:00+00:00"
        with database(self.directory) as db, db:
            db.execute("UPDATE news_articles SET read_at=?, via='本机 Chrome' WHERE key LIKE '%/late'", (later,))
            expected = {judge.item_id("news/n", "https://n.example/late")}
            self.assertEqual(judge.late(db, since, start, ["news"]), expected)
            db.execute("CREATE TABLE news_chrome (key TEXT PRIMARY KEY, seen TEXT)")
            db.execute("UPDATE news_articles SET via='Techmeme',read_at=? WHERE key LIKE '%/old'", (later,))
            db.execute("UPDATE news_articles SET via='Techmeme' WHERE key LIKE '%/page'")
            db.execute("INSERT INTO news_chrome SELECT key,? FROM news_articles", (later,))
            self.assertEqual(judge.late(db, since, start, ["news"]), expected)  # No material update to /page.
            db.execute("UPDATE news_articles SET read_at=? WHERE key LIKE '%/page'", (later,))
            expected.add(judge.item_id("news/n", "https://n.example/page"))
            self.assertEqual(judge.late(db, since, start, ["news"]), expected)
            self.assertEqual(judge.late(db, since, start, skip={"news"}), set())
            self.assertEqual(judge.late(db, "2026-12-24", start), set())

    def test_late_bodies_and_first_sightings_obey_the_same_channel_filter(self):
        since, start = "2026-12-21T00:00:00+00:00", "2026-12-17"
        with database(self.directory) as db, db:
            all_ids = judge.late(db, since, start)
            news = {judge.item_id("news/n", "https://n.example/" + slug) for slug in ("late", "page")}
            self.assertEqual(judge.late(db, since, start, skip=judge.DEDICATED), news)
            self.assertEqual(judge.late(db, since, start, skip={"news"}), all_ids - news)
            self.assertEqual(judge.late(db, since, start, {"jike"}), {judge.item_id("jike/a", "5")})
            db.execute("UPDATE channel_entries SET item='invalid' WHERE feed='hn'")
            self.assertEqual(judge.late(db, since, start, {"news"}), news)
            self.assertEqual(judge.late(db, since, start, {"wechat"}), set())

    def test_only_what_came_in_since_and_lies_before_the_range(self):
        with read_database(self.directory) as db:
            found = judge.late(db, "2026-12-21T00:00:00+00:00", "2026-12-17")
            self.assertEqual(found, {judge.item_id("hn", "2"), judge.item_id("jike/a", "5"),
                                     judge.item_id("news/n", "https://n.example/late"),
                                     judge.item_id("news/n", "https://n.example/page")})
            self.assertEqual(judge.late(db, "2026-12-23T00:00:00+00:00", "2026-12-17"), set())
            # A wider range needs nothing extra.
            self.assertEqual(judge.late(db, "2026-12-21T00:00:00+00:00", "2026-11-01"), set())
            ids = {m.id for m in judge.materials(db, [], "2026-12-17", "2026-12-23", also=found)}
        self.assertEqual(ids, found | {judge.item_id("hn", "3"), judge.item_id("news/n", "https://n.example/new")})

    def test_a_library_without_these_tables_has_nothing_late(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.assertEqual(judge.late(db, "2026-12-21T00:00:00+00:00", "2026-12-17"), set())
