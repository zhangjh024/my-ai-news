from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from my_ai_news import catalog


class TestCatalog(unittest.TestCase):
    def test_catalog_check_runs_without_collection_dependencies(self):
        result = subprocess.run(
            [sys.executable, "-S", "-m", "my_ai_news", "sources", "--check"],
            cwd=catalog.ROOT / "src", capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("清单与配置一致", result.stdout)

    def test_removed_logs_are_unavailable_but_related_publications_remain(self):
        sources = {s.id: s for s in catalog.load()}
        self.assertTrue(catalog.RETIRED_LOGS.isdisjoint(sources))
        for sid in ("claude-prompts", "gemma-releases", "anthropic-rsp", "deepseek-news",
                    "antigravity-blog", "cursor-blog", "grok-news", "meta-developers",
                    "openai-news", "anthropic-news", "google-workspace"):
            with self.subTest(sid=sid):
                self.assertTrue(sources[sid].rule)

    def test_reject_log_names_routes_and_retired_ids_even_on_renamed_sources(self):
        entry = ('[[source]]\nid="a"\ncompany="Lab"\nname="Blog"\n'
                 'url="https://example.org/blog"\nrule="feed"\nfeed="https://example.org/feed"\n')
        with TemporaryDirectory() as d:
            path = Path(d) / "sites.toml"
            for key, value in (("Blog", "API Changelog"), ("Blog", "Change Log"),
                               ("Blog", "Product RELEASE NOTES"), ("Blog", "工具版本说明"),
                               ("Blog", "开发者更新日志"), ("/blog", "/docs/change-log/"),
                               ("/feed", "/release-notes/rss"), ('id="a"', 'id="claude-code"')):
                with self.subTest(value=value):
                    path.write_text(entry.replace(key, value), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "更新日志"):
                        catalog.load(path)

    def test_current_list_is_reproducible(self):
        sources = catalog.load()
        self.assertEqual(catalog.LIST.read_text(encoding="utf-8"), catalog.markdown(sources))

    def test_supplementary_feed_is_same_site_and_never_a_collection_channel(self):
        source = next(s for s in catalog.load() if s.id == "google-innovation")
        self.assertEqual(source.rule, "html")
        self.assertFalse(source.feed)
        self.assertNotIn(source.lead_feed, catalog.markdown([source]))
        config = catalog.CONFIG.read_text()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "sources.toml"
            for address in ("https://other.example/rss", "http://blog.google/rss/",
                            "https://blog.google/release-notes/feed/"):
                with self.subTest(address=address), self.assertRaises(ValueError):
                    path.write_text(config.replace(source.lead_feed, address))
                    catalog.load(path)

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
                         entry + 'keep_feed_body = true',
                         entry + 'keep_feed_body=true\nrule="feed"\nfeed="https://other.org/rss"',
                         entry + 'article_lead="google-research"\nrule="feed"\nfeed="https://other.org/rss"',
                         entry + 'article_lead="unknown"\nrule="feed"\nfeed="https://example.org/rss"',
                         entry + 'rule="daily"',
                         entry + 'rule="gemini-log"',
                         entry + 'rule="channels"\nchannels={A="https://example.org/rss"}',
                         entry + 'rule="feed"\nidentity="version"\nfeed="https://example.org/rss"',
                         entry + 'typo = "rss"', entry.replace("Blog", "")):
                with self.subTest(text=text):
                    path.write_text(text, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        catalog.load(path)
