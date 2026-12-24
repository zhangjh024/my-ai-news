from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from unittest import TestCase
from unittest.mock import Mock, patch
from xml.sax.saxutils import escape

from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError, Restricted
from my_ai_news.wechat import default_subscriptions, inspect, parse_index, subscription

FEED = "https://wechat2rss.xlab.app/feed/" + "a" * 40 + ".xml"
SOURCE = f"| Sample | {FEED} | Demo | |\n"
STAMP = "Fri, 02 Jan 2026 19:30:00 +0000"


def entry(mid, idx, *, title="Title", account="abc", when=STAMP, query="", body=None):
    url = f"https://mp.weixin.qq.com/s?__biz={account}&mid={mid}&idx={idx}&sn=demo{query}"
    content = "" if body is None else f"<content:encoded>{escape(body)}</content:encoded>"
    return f"""<item><title>{escape(title)}</title><link>{escape(url)}</link>
        <description>Not for storage</description>{content}<pubDate>{when}</pubDate></item>"""


def xml(*rows):
    return ('<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><title>Sample</title>'
            + "".join(rows) + "</channel></rss>").encode()


def feed_url(char):
    return "https://wechat2rss.xlab.app/feed/" + char * 40 + ".xml"


class TestWechat(TestCase):
    def test_exact_names_and_only_public_subscriptions_from_the_list(self):
        self.assertEqual(subscription("Sample", SOURCE), FEED)
        for name, catalog in [("Sam", SOURCE), ("Sample", SOURCE + SOURCE),
                              ("Sample", SOURCE.replace("xlab.app", "example.org")),
                              ("Sample", SOURCE.replace(".xml", ".xml?other=1"))]:
            with self.assertRaises(CollectionError):
                subscription(name, catalog)

    def test_default_collection_follows_the_tier_column(self):
        rows = [("A", "a", "一级"), ("B", "b", "按篇过滤"), ("C", "c", "二级"), ("A 旧名", "a", "二级")]
        catalog = "| 名称 | 订阅地址 | 分级 | 来源 | 备注 |\n|---|---|---|---|---|\n" + "".join(
            f"| {name} | {feed_url(c)} | {tier} | Wechat2RSS | |\n" for name, c, tier in rows)
        with patch("my_ai_news.wechat.LIST") as source:
            source.read_text.return_value = catalog
            self.assertEqual(default_subscriptions(), {feed_url("a"): "A", feed_url("c"): "C"})
            for broken in (f"| D | {feed_url('d')} | 三级 | | |", f"| D | {feed_url('d')} | | |",
                           f"| C | {feed_url('d')} | 二级 | | |", "| D | https://example.org/a.xml | 一级 | | |"):
                with self.subTest(row=broken):
                    source.read_text.return_value = catalog + broken + "\n"
                    with self.assertRaisesRegex(CollectionError, "第 7 行"):
                        default_subscriptions()
            source.read_text.return_value = catalog.replace("一级", "按篇过滤").replace("二级", "按篇过滤")
            with self.assertRaisesRegex(CollectionError, "没有分级为一级或二级"):
                default_subscriptions()

    def test_the_real_list_has_valid_tiers(self):
        self.assertTrue(default_subscriptions())

    def test_full_text_from_the_feed_without_the_service_link(self):
        html = ('<p>原创 <span>作者</span> <span>2026-01-03 03:30</span></p><p>第一段<b>加粗</b>。</p>'
                '<script>alert(1)</script><section><p>第二段</p></section>'
                '<p><a href="https://example.org/link">跳转微信打开</a></p>')
        posts = parse_index(xml(entry(9, 3), entry(9, 2, body=""), entry(9, 1, body=html))).batches["9"]
        self.assertEqual(posts[1].body, "原创 作者 2026-01-03 03:30\n第一段加粗。\n第二段")
        self.assertEqual((posts[2].body, posts[3].body), ("", ""))

    def test_reverse_order_repeated_titles_and_truncated_tail(self):
        raw = xml(entry(34, 2), entry(34, 1, title="New [title]"), entry(33, 1), entry(30, 4))
        text = inspect("Sample", raw)
        self.assertIn("4 篇", text)
        self.assertIn("3 批", text)
        self.assertIn("2026-01-03 03:30", text)
        self.assertLess(text.index("mid=34&idx=1"), text.index("mid=34&idx=2"))
        self.assertIn(r"New \[title\]", text)
        self.assertEqual(text.count("[Title]"), 3)
        self.assertEqual(text.count("3 篇的标题和订阅说明相同"), 3)
        # The last listed push lost its leading articles to the feed's limit.
        self.assertNotIn("缺号", text)
        self.assertIn("只剩第 4 篇", text)
        self.assertNotIn("Not for storage", text)
        self.assertIn("没能核实", text)

    def test_holes_are_gaps_even_in_the_last_push(self):
        middle = inspect("Sample", xml(entry(34, 1), entry(33, 3), entry(33, 1), entry(30, 4), entry(30, 3)))
        self.assertEqual(middle.count("缺号"), 1)
        self.assertIn("只剩第 3、4 篇", middle)
        last = inspect("Sample", xml(entry(34, 1), entry(30, 4), entry(30, 2)))
        self.assertEqual(last.count("缺号"), 1)
        self.assertNotIn("只剩", last)
        # Listed last but not the oldest push: the feed's limit cannot explain it.
        later = "Sat, 03 Jan 2026 19:30:00 +0000"
        unordered = inspect("Sample", xml(entry(30, 1), entry(34, 3, when=later), entry(34, 2, when=later)))
        self.assertEqual(unordered.count("缺号"), 1)
        self.assertNotIn("只剩", unordered)

    def test_repeated_titles_do_not_establish_identical_descriptions(self):
        for second in ("", "Title", "Another intro"):
            with self.subTest(second=second):
                raw = xml(entry(3, 1), entry(2, 1).replace("Not for storage", second),
                          entry(1, 1).replace("Not for storage", second if second != "Another intro" else ""))
                result = inspect("Sample", raw)
                self.assertIn("1 个不同标题", result)
                self.assertEqual(result.count("3 篇同标题"), 3)
                self.assertEqual(result.count("https://mp.weixin.qq.com/s?"), 3)
                self.assertNotIn("标题和订阅说明相同", result)
                self.assertNotIn("Another intro", result)

    def test_rejects_unverifiable_articles_and_mixed_accounts(self):
        good = entry(12, 1)
        for invalid in [xml(), b"<rss>", b"<!DOCTYPE rss>" + xml(good), xml(good, good),
                        xml(good, entry(12, 2, account="other")), xml(entry(10, 0)),
                        xml(entry(12, 1, when="Fri, 02 Jan 2026 04:00:00")),
                        xml(entry(10, 3, query="&idx=2")), xml(entry(1, 1, title=" ")),
                        xml(good).replace(b"mp.weixin.qq.com", b"example.org")]:
            with self.assertRaises(CollectionError):
                inspect("Sample", invalid)

    def test_cli_reads_one_feed_without_opening_articles_or_writing_state(self):
        client = Mock()
        client.get.side_effect = [xml(entry(10, 1)), Restricted("验证页")]
        out, err = StringIO(), StringIO()
        with patch("sys.argv", ["news", "wechat", "--account", "Sample"]), \
                patch("my_ai_news.http.Client", return_value=client), \
                patch("pathlib.Path.read_text", return_value=SOURCE), \
                patch("my_ai_news.state.database") as database, redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(main(), 0)
            client.get.assert_called_once_with(FEED)
            self.assertEqual(main(), 1)
            self.assertIn("验证页", err.getvalue())
            self.assertEqual(client.get.call_count, 2)
            database.assert_not_called()
