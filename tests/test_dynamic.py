import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from my_ai_news.catalog import load
from my_ai_news.http import Client, Restricted
from my_ai_news.state import database, update
from test_state import NOW

SOURCE = next(s for s in load() if s.id == "google-innovation")


def sample(*names):
    extra = "".join(f"""<article>
        <a href="/{name}"><h3><!--render marker-->{name}</h3></a>
        <a class="uni-news-topics__link">AI</a></article>""" for name in names)
    return f"""<main><uni-flex-card headline="Pin" cta-url="/pin" category-tag="AI"></uni-flex-card>
        <uni-latest-news-feed>{extra}</uni-latest-news-feed></main>""".encode()


class TestDynamic(TestCase):
    def test_moving_between_featured_and_latest_keeps_detail_without_false_edits(self):
        featured = b"""<uni-flex-card headline="a" cta-url="/a" category-tag="AI"
            data-ga4-analytics-lead-click='{"publish_date":"2026-02-01"}'></uni-flex-card>"""
        full = sample("a", "b").replace(
            b">AI</a></article>", b'>AI</a><a class="uni-news-topics__link">Health</a></article>'
        ).replace(b"<article>", b"""<article data-ga4-analytics-lead-click='{
            "publish_date":"2026-02-01T12:00:00Z"}'>""")
        both = full.replace(b"<uni-latest-news-feed>", featured + b"<uni-latest-news-feed>")
        plain = sample().replace(b"<uni-latest-news-feed>", featured + b"<uni-latest-news-feed>")
        stable = b'<uni-flex-card headline="fixed" cta-url="/fixed" category-tag="AI"></uni-flex-card>'
        client = Mock()
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            def check(data, browser=True):
                client.browser = browser
                client.get.return_value = data.replace(b"<main>", b"<main>" + stable)
                return update(db, SOURCE, client, NOW)

            self.assertEqual(check(plain, False).status, "baseline")
            for page, mode in ((both, True), (full, True), (plain, False), (full, True)):
                result = check(page, mode)
                self.assertEqual((result.status, result.new, result.revised), ("ok", 0, 0), result.note)
                data = json.loads(db.execute(
                    "SELECT item FROM entries WHERE link='https://blog.google/a'"
                ).fetchone()[0])
                self.assertEqual(data["tags"], ["AI", "Health"])
                self.assertEqual(data["published"], "2026-02-01T12:00:00Z")
            edited = full.replace(b"-->a</h3>", b"-->updated</h3>")
            self.assertEqual(check(edited).revised, 1)
            self.assertEqual(check(edited).revised, 0)
            self.assertEqual(check(edited.replace(b"Health", b"Science", 1)).revised, 1)

    def test_optional_card_lead_does_not_hide_an_actual_edit(self):
        client = Mock(browser=False)
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            for lead, expected in (("first", 0), ("", 0), ("changed", 1), ("changed", 0)):
                client.get.return_value = sample().replace(
                    b'headline="Pin"', f'headline="Pin" body-text="{lead}"'.encode()
                )
                result = update(db, SOURCE, client, NOW)
                self.assertIn(result.status, ("baseline", "ok"))
                self.assertEqual(result.revised, expected)

    def test_dynamic_scope_is_taken_from_the_page(self):
        from my_ai_news.readers import read_page
        data = sample("a").replace(b"<uni-latest-news-feed>",
            b"""<uni-latest-news-feed tag-slugs='[{"name":"Single topic"}]'>""")
        self.assertIn("Single topic", read_page(SOURCE, data).note)
        other = data.replace(b'"Single topic"}', b'"First"},{"name":"Second"}')
        self.assertNotIn("仅指定", read_page(SOURCE, other).note)

    def test_switching_modes_does_not_report_backfill_or_lose_progress(self):
        client = Mock()
        def check(db, render, *slugs):
            client.browser = render
            client.get.return_value = sample(*slugs)
            return update(db, SOURCE, client, NOW)

        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            self.assertIn("未覆盖", check(db, False).note)
            expanded = check(db, True, "a", "b", "pin")
            self.assertEqual((expanded.count, expanded.new), (3, 0))
            client.get.assert_called_with(SOURCE.url, section=SOURCE.browser_section)
            self.assertEqual(check(db, False).new, 0)
            self.assertEqual(check(db, True, "fresh", "a", "b").new, 1)
            self.assertEqual(check(db, True, "other", "older").status, "error")
            self.assertEqual(check(db, True).status, "error")
            self.assertEqual(check(db, True, "next", "fresh", "a", "b").new, 1)
            self.assertEqual(db.execute("SELECT count(*) FROM entries").fetchone()[0], 5)

    def test_dynamic_gap_can_reach_beyond_the_checkpoint_size(self):
        from my_ai_news.collect import collect
        client = Mock(browser=True)
        new = [f"item-{n}" for n in range(13)]
        client.get.side_effect = [sample("a", "b"), sample(*new, "a", "b", "older")]
        last = collect(SOURCE, client)
        result = collect(SOURCE, client, last.anchors, max_pages=3)
        client.get.assert_called_with(SOURCE.url, section=SOURCE.browser_section,
                                      until_ids=("https://blog.google/a", "https://blog.google/b"),
                                      max_pages=3)
        self.assertEqual(result.baseline_keys, {"url:https://blog.google/older"})
        self.assertEqual(len(result.anchors), 13)
        self.assertEqual(len(result.batch.items), 17)

    @patch("my_ai_news.http._render", side_effect=Restricted("stop"))
    def test_no_fallback_or_retry_on_browser_gate(self, render):
        client = Client(browser=True)
        client._open = Mock()
        with self.assertRaises(Restricted):
            client.get(SOURCE.url, section=SOURCE.browser_section)
        with self.assertRaises(Restricted):
            client.get(SOURCE.url)
        render.assert_called_once()
        client._open.assert_not_called()
