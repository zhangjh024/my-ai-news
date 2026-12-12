from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from my_ai_news.catalog import Source
from my_ai_news.http import Restricted
from my_ai_news.state import database, update
from test_state import NOW

BASE = "https://example.org/prompts/"
SOURCE = Source("prompts", "Lab", "Prompts", BASE + "overview", rule="prompts")


def index(models):
    links = "".join(f'<a href="claude-{n}">Model {n}</a>' for n in models)
    other = '<a href="https://other.org/prompts/claude-b">Elsewhere</a><a href="../login">Log in</a>'
    return f"<article>{links}{other}</article>".encode()


def page(*days, variant="hello"):
    sections = "".join(
        f'<h2 id="day-{n}">May {n}, 2026</h2><div><pre>raw text</pre></div>'
        f'<div><pre>{variant}</pre></div>' for n in days
    )
    return f"<article>{sections}</article>".encode()


class TestPrompts(TestCase):
    def test_new_models_across_batches_only_announce_each_latest_section(self):
        client = Mock()
        urls = {BASE + f"claude-{n}": page(1, 3, 2) for n in range(15)}
        urls[SOURCE.url] = index([0])
        client.get.side_effect = urls.__getitem__
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            self.assertEqual(update(db, SOURCE, client, NOW).status, "baseline")
            urls[SOURCE.url] = index(range(15))
            batches = [update(db, SOURCE, client, NOW) for _ in range(4)]
            self.assertEqual([r.new for r in batches], [6, 6, 2, 0])
            for result, count in zip(batches, (7, 13, 15, 15)):
                self.assertIn(f"已建基线 {count} / 15", result.note)
            self.assertEqual(db.execute("SELECT count(*) FROM entries").fetchone()[0], 45)
            rows = db.execute("SELECT link FROM changes").fetchall()
            self.assertEqual({r[0] for r in rows},
                             {BASE + f"claude-{n}#day-3" for n in range(1, 15)})

    def test_pending_initial_models_stay_quiet_when_new_models_take_priority(self):
        client = Mock()
        urls = {BASE + f"claude-{n}": page(2, 1) for n in range(14)}
        urls[SOURCE.url] = index(range(7))
        client.get.side_effect = urls.__getitem__
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            self.assertEqual(update(db, SOURCE, client, NOW).new, 0)
            urls[SOURCE.url] = index(range(14))
            self.assertEqual(update(db, SOURCE, client, NOW).new, 6)
            self.assertEqual(update(db, SOURCE, client, NOW).new, 1)
            self.assertEqual(db.execute("SELECT count(*) FROM entries").fetchone()[0], 28)
            self.assertFalse(db.execute("SELECT 1 FROM changes WHERE link LIKE '%claude-6#%'").fetchone())

    def test_rotate_without_reporting_backfill_or_persisting_prompts(self):
        client = Mock()
        urls = {BASE + f"claude-{i}": page(1) for i in range(7)}
        urls[SOURCE.url] = index(range(7))
        client.get.side_effect = urls.__getitem__
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            first = update(db, SOURCE, client, NOW)
            self.assertEqual((first.count, first.new, client.get.call_count), (6, 0, 7))
            urls[BASE + "claude-0"] = page(2, 1)
            urls[BASE + "claude-1"] = page(1, variant="updated")
            second = update(db, SOURCE, client, NOW)
            self.assertEqual((second.count, second.new, second.revised), (7, 1, 1))
            rows = db.execute("SELECT item FROM entries").fetchall()
            self.assertEqual(len(rows), 8)
            self.assertTrue(all("raw text" not in r[0] and "hello" not in r[0] for r in rows))
            urls[SOURCE.url] = index(range(8))
            urls[BASE + "claude-7"] = page(4, 3, 2)
            third = update(db, SOURCE, client, NOW)
            self.assertEqual((third.new, third.revised), (1, 0))

    def test_stops_on_gate_and_keeps_place_in_queue(self):
        client = Mock()
        listing = index(range(2))
        client.get.side_effect = [listing, page(1), page(1), listing, Restricted("stop"),
                                  listing, page(2, 1), page(1)]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            self.assertEqual(update(db, SOURCE, client, NOW).status, "baseline")
            self.assertEqual(update(db, SOURCE, client, NOW).status, "error")
            self.assertEqual(client.get.call_count, 5)
            self.assertEqual(update(db, SOURCE, client, NOW).new, 1)

    def test_missing_prompt_sections_are_not_success(self):
        client = Mock()
        client.get.side_effect = [index([1]), b'<article><h2 id="x">May 1, 2026</h2></article>']
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            self.assertEqual(update(db, SOURCE, client, NOW).status, "error")
