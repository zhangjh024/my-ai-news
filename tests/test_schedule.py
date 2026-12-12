from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest import TestCase
from unittest.mock import Mock, patch

from my_ai_news.report import save
from my_ai_news.schedule import due, slot_start
from my_ai_news.state import database, update
from test_state import SOURCE, OTHER, feed

LOCAL = timezone(timedelta(hours=-5))
MORNING = datetime(2026, 2, 1, 8, 0, tzinfo=LOCAL)


class TestSchedule(TestCase):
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
