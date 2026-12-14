from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest import TestCase
from unittest.mock import Mock, patch

from my_ai_news.report import save
from my_ai_news.schedule import due, missed_checks, preview, slot_start
from my_ai_news.state import database, update
from test_state import SOURCE, OTHER, feed

LOCAL = timezone(timedelta(hours=-5))
MORNING = datetime(2026, 2, 1, 8, 0, tzinfo=LOCAL)


class TestSchedule(TestCase):
    def test_older_missed_slots_are_counted_once_and_summarized(self):
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            client = Mock()
            client.get.return_value = feed("same")
            update(db, SOURCE, client, MORNING.isoformat())
            save(db, [SOURCE], Path(tmp), MORNING)
            now = MORNING + timedelta(days=8)
            # A different source joins at the start of a complete recent day.
            for hours in (24, 18, 12, 6):
                for source in (SOURCE, OTHER):
                    update(db, source, client, (now - timedelta(hours=hours)).isoformat())
            note = missed_checks(db, Path(tmp), [SOURCE, OTHER], now, 8, 6)
            self.assertIn("更早有 27 个时段", note)
            self.assertIn("02-01 14:00 起 1 个来源无采集记录（a）", note)
            self.assertEqual(note.count("无采集记录"), 1)
            self.assertFalse(missed_checks(db, Path(tmp), [OTHER], now, 8, 6))

    def test_count_only_previously_seen_sources_in_closed_slots(self):
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            client = Mock()
            client.get.return_value = feed("same")
            update(db, SOURCE, client, MORNING.isoformat())
            # A failed attempt has its own warning. The other source is new.
            db.execute("INSERT INTO runs(source,observed,status) VALUES (?,?, 'error')",
                       (SOURCE.id, (MORNING + timedelta(hours=6)).isoformat()))
            now = MORNING + timedelta(hours=12)
            update(db, OTHER, client, now.isoformat())
            self.assertFalse(missed_checks(db, Path(tmp), [SOURCE, OTHER], now, 8, 6))
            later = now + timedelta(hours=6)
            note = missed_checks(db, Path(tmp), [SOURCE, OTHER], later, 8, 6)
            self.assertIn("02-01 20:00 起 1 个来源无采集记录（a）", note)
            self.assertFalse(missed_checks(db, Path(tmp), [OTHER], later, 8, 6))
            self.assertFalse(missed_checks(db, Path(tmp), [SOURCE, OTHER], later, 8, 12))

    def test_skipped_checks_follow_local_slots_across_dst(self):
        self.addCleanup(time.tzset)
        self.enterContext(patch.dict(os.environ, TZ="America/New_York"))
        time.tzset()
        for now, observed in (
                (datetime(2026, 3, 8, 4, 1), ["06:30", "07:00"]),  # 01:30, 03:00
                (datetime(2026, 11, 1, 2, 1), ["04:30", "06:30"])):  # 00:30, second 01:30
            with self.subTest(now=now), TemporaryDirectory() as tmp, database(Path(tmp)) as db:
                for stamp in observed:
                    db.execute("INSERT INTO runs(source, observed, status) VALUES ('a', ?, 'ok')",
                               (f"{now.date()}T{stamp}:00+00:00",))
                self.assertFalse(missed_checks(db, Path(tmp), [SOURCE], now, 8, 1))
                note = missed_checks(db, Path(tmp), [SOURCE], now + timedelta(hours=1), 8, 1)
                self.assertEqual(note.count("无采集记录"), 1)
                self.assertIn(f"{now:%m-%d %H}:00", note)

    def test_slots_and_delayed_report(self):
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            sources = [SOURCE, OTHER]
            before = MORNING - timedelta(minutes=1)
            self.assertEqual(due(db, sources, before, 8, 6), (sources, False, {}))
            self.assertEqual(due(db, sources, MORNING, 8, 6), (sources, True, {}))
            client = Mock()
            client.get.return_value = feed("demo")
            update(db, SOURCE, client, MORNING.astimezone(timezone.utc).isoformat())
            later = MORNING + timedelta(hours=3)
            self.assertEqual(due(db, sources, later, 8, 6), ([OTHER], True, {}))
            save(db, sources, Path(tmp), later)
            self.assertEqual(due(db, sources, later, 8, 6), ([OTHER], False, {}))
            self.assertEqual(due(db, sources, MORNING + timedelta(hours=6), 8, 6), (sources, False, {}))
            self.assertEqual(due(db, sources, MORNING + timedelta(days=2), 8, 6), (sources, True, {}))

    def test_late_night_slot_begins_previous_day(self):
        midnight = MORNING.replace(hour=0)
        self.assertEqual(slot_start(midnight, 8, 6), midnight - timedelta(hours=4))

    def test_future_success_is_not_proof_of_a_check_but_an_earlier_one_still_counts(self):
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            sources = [SOURCE, OTHER]
            client = Mock()
            client.get.return_value = feed("same")
            future = (MORNING + timedelta(seconds=1)).astimezone(timezone.utc)
            update(db, OTHER, client, MORNING.isoformat())
            for s in sources:
                update(db, s, client, future.isoformat())
            self.assertEqual(due(db, sources, MORNING, 8, 6), ([SOURCE], True, {}))
            plan = preview(db, Path(tmp), sources, MORNING, 8, 6)
            self.assertIn("本时段成功 1 个", plan)
            self.assertIn("核对时钟", plan)
            self.assertEqual(due(db, sources, MORNING + timedelta(seconds=1), 8, 6), ([], True, {}))
            self.assertNotIn("核对时钟", preview(db, Path(tmp), sources, future, 8, 6))

    def test_rolling_clock_back_does_not_retry_a_restricted_source(self):
        from my_ai_news.http import Restricted
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            later = MORNING + timedelta(minutes=1)
            client = Mock()
            client.get.side_effect = Restricted("需要验证")
            update(db, SOURCE, client, later.isoformat())
            self.assertEqual(due(db, [SOURCE], MORNING, 8, 6), ([], True, {SOURCE.id: "需要验证"}))

    def test_latest_interruption_supersedes_an_earlier_completed_check(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            with database(path) as db:
                client = Mock()
                client.get.return_value = feed("base")
                update(db, SOURCE, client, MORNING.isoformat())
                with db:
                    db.execute("INSERT INTO runs(source, observed, status) VALUES (?, ?, 'running')",
                               (SOURCE.id, MORNING.isoformat()))
            with database(path) as db:
                self.assertEqual(due(db, [SOURCE], MORNING, 8, 6), ([SOURCE], True, {}))

    def test_local_spring_gap_and_repeated_autumn_hour(self):
        self.addCleanup(time.tzset)
        self.enterContext(patch.dict(os.environ, TZ="America/New_York"))
        time.tzset()
        spring = datetime(2026, 3, 8, 3, 5)
        fall = datetime(2026, 11, 1, 1, 5, fold=1)
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            client = Mock()
            client.get.return_value = feed("latest")
            update(db, SOURCE, client, "2026-03-08T06:30:00+00:00")
            self.assertEqual(due(db, [SOURCE], spring, 8, 6), ([SOURCE], False, {}))
            update(db, SOURCE, client, "2026-03-08T07:00:00+00:00")
            self.assertEqual(due(db, [SOURCE], spring, 8, 6), ([], False, {}))
            update(db, SOURCE, client, "2026-11-01T00:10:00+00:00")
            self.assertEqual(due(db, [SOURCE], fall, 8, 6), ([], False, {}))
            self.assertEqual(due(db, [SOURCE], fall.replace(hour=2), 8, 6), ([SOURCE], False, {}))
            update(db, SOURCE, client, "2026-11-01T05:05:00+00:00")
            self.assertEqual(due(db, [SOURCE], fall, 1, 1), ([], True, {}))
