from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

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
            self.assertEqual(due(db, sources, before, 8, 6), (sources, False))
            self.assertEqual(due(db, sources, MORNING, 8, 6), (sources, True))
            client = Mock()
            client.get.return_value = feed("demo")
            update(db, SOURCE, client, MORNING.astimezone(timezone.utc).isoformat())
            later = MORNING + timedelta(hours=3)
            self.assertEqual(due(db, sources, later, 8, 6), ([OTHER], True))
            save(db, sources, Path(tmp), later)
            self.assertEqual(due(db, sources, later, 8, 6), ([OTHER], False))
            self.assertEqual(due(db, sources, MORNING + timedelta(hours=6), 8, 6), (sources, False))
            self.assertEqual(due(db, sources, MORNING + timedelta(days=2), 8, 6), (sources, True))

    def test_late_night_slot_begins_previous_day(self):
        midnight = MORNING.replace(hour=0)
        self.assertEqual(slot_start(midnight, 8, 6), midnight - timedelta(hours=4))
