"""Only selected headlines, summaries and article links go into saved reading."""
from types import SimpleNamespace
from unittest import TestCase

from lxml import html

from my_ai_news import web_digest


class DigestTests(TestCase):
    def test_lead_dates_keep_their_meaning_and_do_not_invent_a_launch_date(self):
        date = web_digest.source_date
        self.assertEqual(date("producthunt", "2026-12-25", "2026-12-27"), "上榜 12/25")
        self.assertEqual(date("papers", "2025-02-01", "2026-12-27"), "论文日期 2025/02/01")
        self.assertEqual(date("hn", "2026-12-26", "2026-12-26"), "HN 发帖 12/26")
        self.assertEqual(date("x", "", "2026-12-27"), "")
        self.assertEqual(date("official", "2026-12-32", "2026-12-27"), "")

    def test_source_params_are_opt_in_and_unknown_destinations_remain_text_only(self):
        url = web_digest.article_url
        self.assertEqual(url("https://example.org/post/?utm_source=ad"), "https://example.org/post/")
        wechat = "https://mp.weixin.qq.com/s?__biz=B&mid=7&idx=2&sn=ab"
        self.assertEqual(url(wechat), wechat)
        self.assertEqual(url("https://x.com/example/status/80?s=11"), "https://x.com/example/status/80")
        for link in ("file:///news", "https://user@example.org/a", "https://example.org/p?ticket=private",
                     "https://127.0.0.1/item", "https://reader.local/p", "https://example.org/#key=private",
                     "http://example.org/", "https://example.org:1234/a", "https://[", ""):
            self.assertEqual(url(link), "", link)

    def test_text_stays_text_and_the_same_link_is_listed_only_once(self):
        primary = SimpleNamespace(url="https://example.org/item", origin="A & B", title="原文")
        another = SimpleNamespace(url="https://example.org/b", origin="日报", title="<b>另一个标题</b>")
        duplicate = SimpleNamespace(url=primary.url + "/", origin="同文", title="另一处转发")
        story = SimpleNamespace(cards=[primary, duplicate, another])
        library = SimpleNamespace(told={"test": SimpleNamespace(story=story)})
        row = dict(id="test", title="<i>标题</i>", summary="摘要 & 文字", places=["社区"], pending=True)
        doc = html.fromstring(web_digest.render(library, "2026-12-27", [row]))
        self.assertEqual(doc.xpath("string(//article/h2)"), row["title"])
        self.assertEqual(doc.xpath("string(//article/p)"), row["summary"])
        self.assertIn("待合并", doc.xpath("string(//article/small)"))
        self.assertFalse(doc.xpath("//script | //img | //iframe | //article//i | //article//b"))
        self.assertEqual(doc.xpath("//footer//a/@href"), [primary.url, another.url])
        self.assertEqual(len(doc.xpath("//details//a")), 1)
        self.assertEqual(doc.xpath("//nav//a/@href"), ["#s1"])
        self.assertNotIn("test", doc.text_content())

    def test_week_uses_distinct_indices_and_never_repeats_a_day_to_fill_a_gap(self):
        source = SimpleNamespace(url="https://example.org/article", origin="原站", title="消息")
        library = SimpleNamespace(told={"one": SimpleNamespace(story=SimpleNamespace(cards=[source]))})
        row = dict(id="one", title="<b>一条</b>", summary="甲 & 乙", places=["官网"], pending=False)
        issues = [(f"2026-12-{i}", []) for i in range(26, 32)] + [("2027-01-01", [])]
        with self.assertRaisesRegex(ValueError, "还没有精选"):
            web_digest.render_week(library, issues)
        issues[0][1].append(row)
        issues[-1][1].append(dict(row, title="新年"))
        page = html.fromstring(web_digest.render_week(library, issues))
        self.assertEqual(page.xpath("//article/h2/text()"), ["新年", row["title"]])
        self.assertEqual(page.text_content().count("当日暂无精选"), 5)
        self.assertEqual(page.xpath("//article/a/@href"), ["#d2027-01-01", "#d2026-12-26"])
        ids = page.xpath("//@id")
        self.assertEqual(len(ids), len(set(ids)))
        for link in page.xpath("//a/@href"):
            self.assertTrue(link == source.url or (link.startswith("#") and link[1:] in ids))
        self.assertFalse(page.xpath("//script | //h2/b | //*[@src or @onload]"))

    def test_completed_reading_names_its_source_beside_the_unchanged_joint_summary(self):
        source = SimpleNamespace(url="https://example.org/story", origin="原站", title="文章")
        library = SimpleNamespace(told={"news": SimpleNamespace(story=SimpleNamespace(cards=[source]))})
        row = dict(id="news", title="事件", summary="原概括", places=["新闻"], pending=False,
                   later_review=dict(origin="报社 & <b>记者</b>", summary="后来读到的 <script>文字</script>"))
        doc = html.fromstring(web_digest.render(library, "2026-12-25", [row]))
        self.assertFalse(doc.xpath("//script | //p/b"))
        self.assertEqual(doc.xpath("//article/p[1]/text()"), ["原概括"])
        self.assertIn("概括后复核 · 报社 & <b>记者</b>", doc.text_content())
        self.assertIn("后来读到的 <script>文字</script>", doc.text_content())
