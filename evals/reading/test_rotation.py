"""Equal numbers of account checks do not imply equal numbers of API requests."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import sqlite3
from unittest import TestCase

from rotation import intervals, observations, replay


class RotationTest(TestCase):
    split = datetime(2026, 12, 27, tzinfo=timezone.utc)

    def test_constant_budget_even_for_odd_group_sizes_and_ties(self):
        feeds = list("abcde")
        self.assertEqual(intervals(feeds[::-1], Counter(c=2), 1),
                         dict(c=(3, 0), a=(6, 0), b=(6, 0), d=(12, 0), e=(12, 6)))
        for n in (1, 3, 5, 58):
            for k in range(n // 3 + 1):
                plan = intervals(list(range(n)), Counter(), k)
                self.assertEqual(sum(24 // interval for interval, _ in plan.values()), 4 * n)
        for k in (-1, 2):
            with self.assertRaises(ValueError):
                intervals(feeds, Counter(), k)

    def test_no_lookahead_and_no_first_post_from_a_search_or_reply(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE channel_runs(id,feed,observed,note,status)")
        db.execute("CREATE TABLE x_parts(feed,uid,post_id,published,role,run)")
        full = "读 1 页，回读到 12-26 00:00 UTC"
        db.executemany("INSERT INTO channel_runs VALUES(?,?,?,?,?)", [
            (1, "x/a", "2026-12-26T00:00:00Z", full, "ok"),
            (2, "x/b", "2026-12-27T12:00:00Z", full, "ok"),
            (3, "x/a", "2026-12-27T06:00:00Z", "搜索回读", "ok"),
            (4, "x/a", "2026-12-27T07:00:00Z", full, "ok")])
        db.executemany("INSERT INTO x_parts VALUES(?,?,?,?,?,?)", [
            ("x/a", "a", "1", "2026-12-27T05:01:02Z", "post", 3),
            ("x/a", "a", "2", "2026-12-27T06:10:00Z", "post", 4),
            ("x/a", "b", "3", "2026-12-27T06:20:00Z", "post", 4),
            ("x/a", "b", "4", "2026-12-27T06:21:00Z", "post", 4)])
        feeds, rows = observations(db, self.split)
        self.assertEqual(feeds, {"x/a"})
        self.assertEqual([post.minute for _, _, post, _ in rows], [20])

    def test_late_history_cannot_change_intervals_and_cold_accounts_can_be_delayed(self):
        def offset(h):
            return self.split + timedelta(hours=h)

        data = [("history", "b", offset(-2), offset(-1)), ("late", "a", offset(-1), offset(1)),
                ("cold", "c", offset(1), offset(2)), ("top", "b", offset(3), offset(6)),
                ("end", "a", offset(24), offset(25))]
        result = replay("abc", data, {"top"}, offset(-24), self.split, offset(24), 1)
        self.assertEqual((result["history"], result["all"]["threads"]), (1, 2))
        self.assertEqual(result["selected"]["activity"]["minutes"]["p50"], 0)
        self.assertEqual(result["selected"]["uniform"]["minutes"]["p50"], 180)
        self.assertEqual(result["all"]["activity"]["over_six_hours"], 0)
        other = replay("abc", data + [("slow", "a", offset(1), offset(3))], set(),
                       offset(-24), self.split, offset(24), 1)
        self.assertEqual(other["all"]["activity"]["over_six_hours"], 1)
        self.assertIsNone(other["selected"]["activity"]["minutes"])
