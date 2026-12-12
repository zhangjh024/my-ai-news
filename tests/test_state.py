from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from my_ai_news.catalog import Source
from my_ai_news.http import Restricted
from my_ai_news.state import database, update

SOURCE = Source("a", "Lab", "News", "https://example.org", feed="https://example.org/feed", rule="feed")
OTHER = Source("b", "Lab", "Blog", "https://example.org", feed="https://example.org/feed2", rule="feed")
NOW = "2026-02-01T00:00:00+00:00"


def feed(*slugs):
    articles = "".join(f"<item><title>{s}</title><link>/{s}</link></item>" for s in slugs)
    return ("<rss><channel>" + articles + "</channel></rss>").encode()


def run(db, data, source=SOURCE):
    client = Mock()
    if isinstance(data, BaseException):
        client.get.side_effect = data
    else:
        client.get.return_value = data
    return update(db, source, client, NOW)


class TestState(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)

    def test_restart_reorder_title_edit_and_one_new_item(self):
        with database(self.path) as db:
            result = run(db, feed("x", "y"))
            self.assertEqual((result.status, result.new, len(result.preview)), ("baseline", 0, 2))
        with database(self.path) as db:
            self.assertEqual(run(db, feed("y", "x")).new, 0)
            data = feed("z", "y", "x").replace(b">y<", b">edited<")
            result = run(db, data)
            self.assertEqual((result.new, result.revised), (1, 1))
            self.assertEqual(run(db, data).new, 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM changes").fetchone()[0], 2)

    def test_partial_failure_keeps_checkpoint_and_other_source(self):
        with database(self.path) as db:
            run(db, feed("x", "y"))
            for data in [feed("z", "w"), feed(), Restricted("stopped")]:
                self.assertEqual(run(db, data).status, "error")
            self.assertEqual(run(db, feed("a"), OTHER).status, "baseline")
            self.assertEqual(run(db, feed("z", "y", "x")).new, 1)

    def test_new_link_seen_on_two_sites_retains_both_attributions(self):
        with database(self.path) as db:
            run(db, feed("a"))
            run(db, feed("b"), OTHER)
            self.assertEqual(run(db, feed("c", "a")).new, 1)
            self.assertEqual(run(db, feed("c", "b"), OTHER).new, 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM entries WHERE link LIKE '%/c'").fetchone()[0], 2)

    def test_interrupted_commit_does_not_advance_history(self):
        with database(self.path) as db:
            run(db, feed("x"))
            db.execute("""CREATE TRIGGER fail BEFORE INSERT ON entries
                        WHEN NEW.link LIKE '%/y' BEGIN SELECT RAISE(ABORT, 'test'); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                run(db, feed("new", "y", "x"))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM changes").fetchone()[0], 0)
            db.execute("DROP TRIGGER fail")
        with database(self.path) as db:
            self.assertEqual(db.execute("SELECT status FROM runs ORDER BY id DESC").fetchone()[0], "error")
            self.assertEqual(run(db, feed("new", "y", "x")).new, 2)

    def test_cannot_race_another_writer(self):
        with database(self.path):
            with self.assertRaises(OSError), database(self.path):
                pass
