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
