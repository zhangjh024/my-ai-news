from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from my_ai_news import catalog


class TestCatalog(unittest.TestCase):
    def test_current_list_is_reproducible(self):
        sources = catalog.load()
        self.assertEqual(catalog.LIST.read_text(encoding="utf-8"), catalog.markdown(sources))

    def test_deferred_site_is_not_advertised_as_ready_for_direct_collection(self):
        source = catalog.Source("a", "Lab", "News", "https://example.org/news",
                                feed="https://example.org/feed", deferred="验证受限，没能核实")
        row = catalog.markdown([source]).splitlines()[-1]
        self.assertIn(source.deferred, row)
        self.assertIn(source.feed, row)
        self.assertIn(source.url, row)
        self.assertNotIn("直接请求", row)

    def test_reject_bad_config(self):
        entry = '[[source]]\nid="a"\ncompany="Lab"\nname="Blog"\nurl="https://example.org"\n'
        with TemporaryDirectory() as d:
            path = Path(d) / "sites.toml"
            for text in ("", entry * 2, entry.replace("https", "file"),
                         entry + 'prefer_https = "yes"',
                         entry + 'track_details = true',
                         entry + 'version_archive = "mintlify"',
                         entry + 'rule="feed"\nidentity="version"\nfeed="https://other.org/rss"\n'
                                 'version_archive="mintlify"',
                         entry + 'typo = "rss"', entry.replace("Blog", "")):
                with self.subTest(text=text):
                    path.write_text(text, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        catalog.load(path)
