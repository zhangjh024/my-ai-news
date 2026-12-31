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
    def test_full_check_reads_every_model_and_preserves_the_next_scheduled_page(self):
        urls = {BASE + f"claude-{i}": page(2, 1) for i in range(9)}
        urls[SOURCE.url] = index(range(9))
        client = Mock()
        client.get.side_effect = urls.__getitem__
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            update(db, SOURCE, client, NOW)
            self.assertEqual(client.get.call_count, 7)
            client.get.reset_mock()
            self.assertEqual(update(db, SOURCE, client, NOW, all_prompts=True).new, 0)
            self.assertCountEqual([call.args[0] for call in client.get.call_args_list], urls)
            client.get.reset_mock()
            update(db, SOURCE, client, NOW)
            self.assertEqual(client.get.call_count, 7)
            self.assertEqual(client.get.call_args_list[1].args[0], BASE + "claude-6")

    def test_bad_detail_does_not_stall_other_models_or_fake_a_recovery(self):
        from datetime import datetime, timedelta
        from my_ai_news.report import render, save, status
        from my_ai_news.schedule import due

        start = datetime.fromisoformat(NOW)
        urls = {BASE + f"claude-{i}": page(2, 1) for i in range(13)}
        urls[SOURCE.url] = index(range(13))
        broken = BASE + "claude-0"
        urls[broken] = b"<article>Broken</article>"
        client = Mock()
        client.get.side_effect = urls.__getitem__
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            first = update(db, SOURCE, client, NOW)
            self.assertEqual((first.status, first.count, first.new), ("partial", 10, 0))
            self.assertIn("Model 0", first.note)
            self.assertIn("Model 0", render(db, [SOURCE], start))
            self.assertIn("5 / 13", status(db, [SOURCE], start))
            self.assertEqual(due(db, [SOURCE], start, 8, 6), ([], False, {SOURCE.id: first.note}))
            save(db, [SOURCE], Path(tmp), start)
            for i in (1, 2):
                stamp = start + timedelta(hours=6 * i)
                partial = update(db, SOURCE, client, stamp.isoformat())
                self.assertEqual((partial.status, partial.new), ("partial", 0))
                self.assertIn("Model 0", partial.note)
                self.assertNotIn("曾失败，已恢复", render(db, [SOURCE], stamp))
            self.assertIn("12 / 13", status(db, [SOURCE], stamp))
            urls[broken] = page(3, 2, 1)
            urls[BASE + "claude-6"] = page(3, 2, 1)
            for i in (3, 4):
                stamp = start + timedelta(hours=6 * i)
                update(db, SOURCE, client, stamp.isoformat())
            self.assertIn("曾失败，已恢复", render(db, [SOURCE], stamp))
            self.assertIn("13 / 13", status(db, [SOURCE], stamp))
            links = [r[0] for r in db.execute("SELECT link FROM changes")]
            self.assertEqual(links, [BASE + "claude-6#day-3"])

    def test_bad_new_model_remains_new_when_a_later_read_succeeds(self):
        client = Mock()
        client.get.side_effect = [index([1]), page(1), index([1, 2]), b"<article/>", page(1),
                                  index([1, 2]), page(3, 2), page(1)]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            update(db, SOURCE, client, NOW)
            self.assertEqual(update(db, SOURCE, client, NOW).status, "partial")
            caught_up = update(db, SOURCE, client, NOW)
            self.assertEqual((caught_up.status, caught_up.new), ("ok", 1))
            self.assertEqual(db.execute("SELECT link FROM changes").fetchone()[0], BASE + "claude-2#day-3")

    def test_gate_after_an_invalid_detail_still_stops_the_entire_batch(self):
        client = Mock()
        client.get.side_effect = [index(range(5)), b"<article/>", page(1), Restricted("stop"), page(2)]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            self.assertEqual(update(db, SOURCE, client, NOW).status, "error")
            self.assertEqual(client.get.call_count, 4)
            self.assertIsNone(db.execute("SELECT anchors FROM runs").fetchone()[0])
            self.assertEqual(db.execute("SELECT count(*) FROM entries").fetchone()[0], 0)

    def test_malformed_first_batch_cannot_block_later_models(self):
        client = Mock()
        client.get.side_effect = [index(range(7)), *([b"<article/>"] * 6),
                                  index(range(7)), page(1), *([b"<article/>"] * 5)]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            self.assertEqual(update(db, SOURCE, client, NOW).status, "partial")
            second = update(db, SOURCE, client, NOW)
            self.assertEqual((second.status, second.count, second.new), ("partial", 1, 0))
            self.assertEqual(db.execute("SELECT link FROM entries").fetchone()[0], BASE + "claude-6#day-1")

    def test_recent_model_page_coverage_is_separate_from_a_complete_baseline(self):
        from datetime import datetime, timedelta
        from my_ai_news.report import render, save, status

        client = Mock()
        urls = {BASE + f"claude-{i}": page(2, 1) for i in range(8)}
        urls[SOURCE.url] = index(range(8))
        client.get.side_effect = urls.__getitem__
        start = datetime.fromisoformat(NOW)
        later = start + timedelta(hours=6)
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            update(db, SOURCE, client, NOW)
            self.assertIn("近 24 小时核对模型页 6 / 8", status(db, [SOURCE], start))
            update(db, SOURCE, client, later.isoformat())
            limit = start + timedelta(days=1)
            self.assertIn("近 24 小时核对模型页 8 / 8", status(db, [SOURCE], limit))
            self.assertNotIn("近 24 小时核对模型页", render(db, [SOURCE], limit))
            late = limit + timedelta(seconds=1)
            note = "近 24 小时核对模型页 6 / 8"
            self.assertIn(note, status(db, [SOURCE], late))
            self.assertIn(note, render(db, [SOURCE], late))
            # A directory change must not leave removed models in the denominator.
            urls[SOURCE.url] = index(range(4))
            update(db, SOURCE, client, late.isoformat())
            self.assertIn("近 24 小时核对模型页 4 / 4", status(db, [SOURCE], late))
            report = save(db, [SOURCE], Path(tmp), late, scheduled=limit).read_text()
            self.assertNotIn("近 24 小时核对模型页", report)

    def test_failed_model_batch_does_not_refresh_page_coverage(self):
        from datetime import datetime, timedelta
        from my_ai_news.report import status
        client = Mock()
        listing = index(range(2))
        client.get.side_effect = [listing, page(1), page(1), listing, Restricted("stop")]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            update(db, SOURCE, client, NOW)
            later = datetime.fromisoformat(NOW) + timedelta(hours=25)
            update(db, SOURCE, client, later.isoformat())
            info = status(db, [SOURCE], later)
            self.assertIn("stop", info)
            self.assertIn("近 24 小时核对模型页 0 / 2", info)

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
