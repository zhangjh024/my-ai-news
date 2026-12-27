from dataclasses import replace
from unittest import TestCase

from my_ai_news.catalog import Source
from my_ai_news.http import CollectionError
from my_ai_news.items import canonical, exclusion_reason, select
from my_ai_news.readers import deepmind_cards, google_article_matches, read_page, spacexsi_article_matches

SOURCE = Source("demo", "Lab", "News", "https://example.org/news/",
                rule="feed", feed="https://example.org/feed")
RSS = b"""<rss><channel>
<item><title>Alpha</title><link>https://EXAMPLE.org/post/?utm_source=x</link>
<category>Product</category><pubDate>Fri, 05 Jun 2026 01:00:00 +0200</pubDate>
<description>&lt;b&gt;Headline&lt;/b&gt; &amp;amp; details</description></item>
<item><title>Alpha</title><link>https://example.org/post</link><category>Product</category></item>
<item><title>Promo</title><link>/sale</link><category>Startup</category></item>
<item><title>Untitled tag</title><link>/story</link></item>
</channel></rss>"""


class TestDeepMindCards(TestCase):
    def test_two_links_must_describe_the_same_original(self):
        target = "https://blog.google/products/test"
        card = f"""<article><a href="{target}/?utm_source=x"></a>
            <h3>One</h3><time>June 2026</time><a href="{target}">Read</a></article>"""
        self.assertEqual(deepmind_cards(f"<main>{card}</main>".encode()), {"One": (target, "2026-06")})
        for changed in (card.replace("products", "other", 1), card.replace("June", "July"),
                        card.replace("blog.google", "elsewhere.example"), card.replace("products", "changelog")):
            self.assertEqual(deepmind_cards(f"<main>{card}{changed}</main>".encode()), {"One": None})

    def test_google_detail_checks_the_visible_title_date_and_publisher_metadata(self):
        target = "https://blog.google/models/demo"
        body = f"""<link rel="canonical" href="{target}/">
            <meta property="article:published_time" content="2026-06-10">
            <main><article><h1>News</h1>
            <p class="uni-article-hero__date font">Jun 10, 2026</p></article></main>"""

        def check(page):
            return google_article_matches(page.encode(), target, "News", "2026-06-10")

        self.assertTrue(check(body))
        for old, new in (("demo", "other"), ("News", "Other"), ("Jun 10", "Jun 11"),
                         ("06-10", "06-11"), ("<h1>", "<h1>News</h1><h1>")):
            self.assertFalse(check(body.replace(old, new)))


class TestSpaceXSIArticle(TestCase):
    def test_only_the_article_header_and_matching_metadata_confirm_an_original(self):
        target = "https://spacexsi.com/news/example"
        metadata = """<script type="application/ld+json">{"@type":"NewsArticle",
            "headline":"Original","datePublished":"2026-02-01T10:00:00Z"}</script>"""
        page = f"""<link rel="canonical" href="{target}/">{metadata}
            <header><time datetime="2026-02-01">Feb 1, 2026</time><h1>Original</h1></header>
            <aside><time datetime="2026-02-01">Feb 1, 2026</time></aside>"""

        def check(value):
            return spacexsi_article_matches(value.encode(), target, "Original", "2026-02-01")

        self.assertTrue(check(page))
        for old, new in (("example", "other"), ("<h1>Original", "<h1>Other"),
                         ("Feb 1,", "Feb 2,"), ('datetime="2026-02-01"', 'datetime="2026-02-02"'),
                         ('"Original"', '"Other"'), ("T10:00:00Z", "T00:01:00+08:00"),
                         ('"2026-02-01T10:00:00Z"', "null"), (metadata, ""), (metadata, metadata * 2),
                         ("<h1>", "<h1>Original</h1><h1>")):
            with self.subTest(old=old, new=new):
                self.assertFalse(check(page.replace(old, new, 1)))


class TestFeed(TestCase):
    def test_an_opted_in_blog_keeps_its_visible_prose_tables_and_code_off_the_lead(self):
        prose = "The <b>Py</b>dantic example. " * 15
        data = f"""<rss xmlns:c="http://purl.org/rss/1.0/modules/content/"><channel>
          <item><title>Guide</title><link>/news/how</link><description>Short</description>
            <c:encoded><![CDATA[<p>{prose}</p><aside><p>Omit</p></aside><p hidden>Hidden</p>
              <p style="display: none">Hide</p><script>unused</script><button>Copy</button>
              <details><summary>Prices</summary><table><tr><th>Name</th><th>Cost</th></tr>
                <tr><td>CLI</td><td>1.23</td></tr></table></details>
              <pre><code>if a &lt; b:\n    <span>show</span>("&amp;amp;")\n</code></pre>
              <p>See <a href="/more">instructions</a>.</p>]]></c:encoded></item></channel></rss>""".encode()
        plain, = read_page(SOURCE, data).items
        source = replace(SOURCE, keep_feed_body=True)
        rich, = read_page(source, data).items
        self.assertEqual(plain.feed_blocks, ())
        self.assertEqual(replace(rich, feed_blocks=()), plain)
        self.assertEqual(plain.fingerprint, rich.fingerprint)
        self.assertEqual((rich.summary, rich.full_lead), ("Short", ""))
        self.assertEqual(rich.feed_blocks, (
            ("text", ("The Pydantic example. " * 15).strip()), ("table", "Name\tCost\nCLI\t1.23"),
            ("code", 'if a < b:\n    show("&amp;")'), ("text", "See instructions.")))
        for variant in (data.replace(b"/news/how", b"https://example.org.other/news/how"),
                        data.replace(b"/news/how", b"/outside/how"), data.replace(b"rss/1.0/", b"unknown/"),
                        data.replace(prose.encode(), b"Snippet"), data.replace(prose.encode(), b"x" * 270000)):
            record, = read_page(source, variant).items
            self.assertEqual((record.summary, record.feed_blocks), ("Short", ()))
        skipped, = read_page(replace(source, include=("other",)), data).items
        self.assertEqual(skipped.feed_blocks, ())

    def test_media_metadata_is_neither_a_story_nor_its_lead(self):
        data = b"""<rss xmlns:photo="http://search.yahoo.com/mrss/"><channel>
          <item><photo:title>Photo</photo:title><title>News</title><link>/one</link>
            <photo:description>Image caption</photo:description><photo:category>AI</photo:category>
            <description>&lt;img src="pic"&gt;Story summary</description><category>Tools</category></item>
          <item><title>Other</title><link>/two</link>
            <photo:description>Image only</photo:description><photo:content>Clip</photo:content></item>
        </channel></rss>"""
        lead, empty = read_page(SOURCE, data).items
        self.assertEqual((lead.title, lead.summary, lead.tags), ("News", "Story summary", ("Tools",)))
        self.assertEqual(empty.summary, "")
        self.assertNotIn("Image caption", repr(lead))
        self.assertNotIn("Image only", repr(empty))

    def test_atom_content_after_media_is_used_without_losing_the_native_namespace(self):
        data = b"""<feed xmlns="http://www.w3.org/2005/Atom" xmlns:m="http://search.yahoo.com/mrss/">
            <entry><title>New</title><link href="/story"/><m:content url="/image"/>
            <m:description>Banner</m:description><content>Article text</content></entry></feed>"""
        item, = read_page(SOURCE, data).items
        self.assertEqual(item.summary, "Article text")

    def test_release_edits_behind_a_fixed_summary(self):
        data = b"""<feed><entry><title>Log</title><link href="/v1"/>
            <summary>Preview</summary><content>&lt;p&gt;First&lt;/p&gt;</content>
            </entry></feed>"""
        source = replace(SOURCE, track_details=True)
        first, = read_page(source, data).items
        second, = read_page(source, data.replace(b"First", b"Second")).items
        self.assertEqual(first.summary, second.summary)
        self.assertNotEqual(first.fingerprint, second.fingerprint)
        styled = data.replace(b"First", b"&lt;b&gt;First&lt;/b&gt;")
        self.assertEqual(first.fingerprint, read_page(source, styled).items[0].fingerprint)
        self.assertEqual(read_page(SOURCE, data).items[0].fingerprint,
                         read_page(SOURCE, data.replace(b"First", b"Second")).items[0].fingerprint)

    def test_excerpt_replaces_repeated_title_without_storing_full_body(self):
        data = b"""<rss xmlns:c="urn:test"><channel><item><title>Desktop</title>
            <link>/post</link><description>Desktop</description><c:encoded># Desktop

### New features

- Try **shortcuts** for [editing](/help)
</c:encoded></item></channel></rss>"""
        item, = read_page(SOURCE, data).items
        self.assertEqual(item.summary, "New features - Try shortcuts for editing")
        self.assertEqual(item.short_summary, "Desktop")
        short = data.replace(b">Desktop</description>", b">A short summary</description>")
        self.assertEqual(read_page(SOURCE, short).items[0].summary, "A short summary")

    def test_filter_deduplicate_and_keep_original(self):
        src = replace(SOURCE, require_tags=True, exclude=("startup",))
        batch = select(src, read_page(src, RSS).items)
        self.assertEqual((batch.scanned, batch.filtered, batch.duplicates), (4, 2, 1))
        item, = batch.items
        self.assertEqual(item.link, "https://example.org/post")
        self.assertIn("?utm_source=x", item.url)
        self.assertEqual(item.published, "2026-06-04T23:00:00+00:00")
        self.assertEqual(item.summary, "Headline & details")

    def test_opaque_guid_and_distinct_section_urls(self):
        raw = b"""<rss xmlns:c="urn:content"><channel><item><title>3.2.1</title>
        <guid>random</guid><link>/log#3-2-1</link><c:encoded><![CDATA[
        <ul><li>Faster</li><li>Smaller</li></ul>]]></c:encoded></item></channel></rss>"""
        a, = read_page(SOURCE, raw).items
        self.assertEqual((a.uid, a.summary), ("random", "Faster Smaller"))
        self.assertNotEqual(a.link, canonical("https://example.org/log#3-2-2"))
        self.assertEqual(a.published, "")

    def test_atom_and_semantic_query_parameters(self):
        data = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
        <title>Example</title><id>uuid:demo</id><link rel="self" href="entry"/>
        <link href="/story?id=7&amp;utm_medium=rss&amp;idx=2"/>
        <updated>2026-11-01</updated><category term="AI"/></entry></feed>"""
        item, = read_page(SOURCE, data).items
        self.assertEqual(item.link, "https://example.org/story?id=7&idx=2")
        self.assertEqual(item.tags, ("AI",))
        self.assertEqual(item.published, "")  # An edit is not a publication.
        self.assertEqual(item.date_label, "更新于 2026-11-01")
        self.assertEqual(item.key, "id:uuid:demo")

    def test_malformed_empty_and_incomplete_fail(self):
        for data in (b"oops", b"<html/>", b"<rss/>", b'<!DOCTYPE rss><rss/>',
                     b"<rss><channel><item><title>X</title></item></channel></rss>",
                     RSS.replace(b"/story", b"javascript:alert(1)")):
            with self.subTest(data=data[:20]), self.assertRaises(CollectionError):
                select(SOURCE, read_page(SOURCE, data).items)

    def test_filtering_everything_is_distinct_from_losing_tags(self):
        src = replace(SOURCE, include=("Safety",))
        self.assertFalse(select(src, read_page(src, RSS).items).items)
        missing = read_page(src, RSS.replace(b"category", b"other")).items
        for rule in [src, replace(SOURCE, require_tags=True), replace(SOURCE, exclude=("Startup",))]:
            with self.subTest(rule=rule), self.assertRaisesRegex(CollectionError, "分类"):
                select(rule, missing)
        self.assertEqual(len(select(SOURCE, missing).items), 3)

    def test_exclusions_do_not_drop_individual_untagged_articles(self):
        source = replace(SOURCE, exclude=("Startup",))
        items = select(source, read_page(source, RSS).items).items
        self.assertEqual([i.title for i in items], ["Alpha", "Untitled tag"])


class TestPublicLists(TestCase):
    def test_gemma_compares_model_card_targets_and_requires_the_date_anchor(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "gemma-releases")
        page = b"""<article>
            <h2 id="one">May 2, 2026<a class="headerlink" href="#one">#</a></h2>
            <ul><li>Release of <a href="../model/card/">Gemma</a></li></ul>
            <h2 id="two">May 1, 2026<a class="headerlink" href="#two">#</a></h2>
            <ul><li>Previous release</li></ul></article>"""
        first, second = read_page(source, page).items
        self.assertEqual(first.published, "2026-05-02")
        self.assertEqual(first.summary, "Release of Gemma")
        changed, same = read_page(source, page.replace(b"model/card", b"model/new")).items
        self.assertNotEqual(first.fingerprint, changed.fingerprint)
        self.assertEqual(first.key, changed.key)
        self.assertEqual(second.fingerprint, same.fingerprint)
        for invalid in (page.replace(b'id="one"', b""), page.replace(b"#one", b"#two"),
                        page.replace(b"<ul>", b"<div>", 1).replace(b"</ul>", b"</div>", 1)):
            with self.subTest(invalid=invalid), self.assertRaises(CollectionError):
                read_page(source, invalid)

    def test_policy_revision_includes_nested_subheadings_only_until_next_update(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "anthropic-rsp")
        data = b"""<div><h3 id="versions">Versions</h3><p>Effective date</p>
            <h3 id="may-1-2026">May 1, 2026</h3><h4>Overview</h4><p>Intro</p>
            <h4>Changes</h4><ul><li>Prior wording</li></ul>
            <h3 id="april-1-2026">April 1, 2026</h3><p>Earlier</p></div>"""
        first, second = read_page(source, data).items
        self.assertEqual((first.published, first.summary), ("2026-05-01", "Intro"))
        changed, same = read_page(source, data.replace(b"Prior", b"Updated")).items
        self.assertEqual(first.summary, changed.summary)
        self.assertNotEqual(first.fingerprint, changed.fingerprint)
        self.assertEqual(second.fingerprint, same.fingerprint)
        with self.assertRaises(CollectionError):
            read_page(source, data.replace(b'id="may-1-2026"', b''))

    def test_full_lead_is_kept_beside_the_excerpt(self):
        def item(text):
            body = f"""<rss><channel><item><title>T</title><link>/t</link>
                <description><![CDATA[<p>{text}</p>]]></description></item></channel></rss>"""
            return read_page(SOURCE, body.encode()).items[0]

        short, long, article = item("Short."), item("a" * 300 + " ending"), item("b" * 5000)
        self.assertEqual((short.summary, short.full_lead), ("Short.", ""))
        self.assertEqual((long.summary, long.full_lead), ("a" * 280 + "…", "a" * 300 + " ending"))
        self.assertEqual(article.full_lead, "b" * 2000 + "…")
        # Old entries have no full lead. Only the excerpt can count as a revision.
        self.assertEqual(long.fingerprint, replace(long, full_lead="").fingerprint)
        # A reply must not look like a changed announcement.
        first, later = (item("c" * 300 + f"</p><p><small>{n}</small></p><p><a href='/t'>Read full topic</a>")
                        for n in ("1 post - 1 participant", "23 posts - 20 participants"))
        self.assertEqual({first.full_lead, later.full_lead}, {"c" * 300})

    def test_keywords_only_add_to_an_included_tag(self):
        source = replace(SOURCE, include=("Gemini",), include_words=("MCP", "agents"))

        def kept(title, tag="Sheets", body=""):
            data = f"""<rss><channel><item><title>{title}</title><link>/t</link><category>{tag}</category>
                <description>{body}</description></item></channel></rss>"""
            return not exclusion_reason(source, read_page(source, data.encode()).items[0])

        self.assertTrue(kept("Plain", tag="Gemini"))
        self.assertTrue(kept("新增MCP支持"))
        self.assertTrue(kept("Plain", body="Now with Agents."))
        self.assertFalse(kept("Reagents and mcpx"))
        # Availability notes at the end of a long post do not make it relevant.
        self.assertFalse(kept("Plain", body="x" * 300 + " agents"))

    def test_inline_word_break_does_not_split_version(self):
        from my_ai_news.readers import _lead_fields
        self.assertEqual(_lead_fields("<p>demo-<b>1.<wbr>2</b></p><p>Test</p>"),
                         dict(summary="demo-1.2 Test", full_lead=""))

    def test_html_rules_and_month_precision(self):
        from my_ai_news.catalog import Selectors
        rules = Selectors(rows="//article", title="h2", href="a/@href", date="time",
                          summary="p", tags="span", next="//a[@rel='next']/@href")
        src = replace(SOURCE, rule="html", selectors=rules)
        html = b"""<article><h2>Feature <i>beta</i></h2>
        <span>Tools</span><time>Dec 5, 2026</time>
        <a href="/news/feature">More</a><p>Example</p></article>
        <a href="?page=2" rel="next">Next</a>"""
        page = read_page(src, html)
        self.assertEqual(page.next_url, "?page=2")
        item, = page.items
        self.assertEqual((item.title, item.tags), ("Feature beta", ("Tools",)))
        self.assertEqual(item.published, "2026-12-05")
        self.assertEqual(item.url, "https://example.org/news/feature")
        month = read_page(src, html.replace(b"Dec 5,", b"December")).items[0]
        self.assertEqual(month.published, "2026-12")
        self.assertEqual(read_page(src, html.replace(b"Dec 5,", b"5 December")).items[0].published,
                         "2026-12-05")
        one_page = html.split(b'<a href="?page')[0]
        more = b"<main>" + one_page + b"<button>Load more</button></main>"
        self.assertIn("首屏", read_page(src, more).note)
        self.assertIn("首屏", read_page(src, more.replace(b"Load more", "View more ↓".encode())).note)
        uncertain = read_page(replace(src, review_only=True), more)
        self.assertTrue(uncertain.items[0].review)
        self.assertIn("待核对", uncertain.note)
        with self.assertRaises(CollectionError):
            read_page(src, html.replace(b"<h2>", b"<aside>"))

    def test_signals_visible_and_expanded_reports_use_the_same_original(self):
        import json
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "openai-signals")
        posts = [{"__typename": "listItem", "title": name, "url": "/" + name + "/",
                  "description": "May 2025 | Text"} for name in ("first", "more")]
        card = '<main><a href="/first"><h3>first</h3></a><button>Load more</button></main>'
        payload = json.dumps([1, json.dumps({"items": posts})])
        data = (card + "<script>self.__next_f.push(" + payload + ")</script>").encode()
        page = read_page(source, data)
        self.assertEqual(len(page.items), 1)
        self.assertEqual([e.title for e in page.extra], ["more"])
        self.assertEqual(page.extra[0].published, "2025-05")
        with self.assertRaises(CollectionError):
            read_page(source, data.replace(b"/first/", b"/not-the-card/"))

    def test_configured_selectors_are_valid_xpath(self):
        from my_ai_news.catalog import load
        from lxml import etree
        for s in load():
            if s.selectors:
                for key, expr in vars(s.selectors).items():
                    if key != "prefix" and expr:
                        with self.subTest(source=s.id, key=key):
                            etree.XPath(expr)

    def test_cards_do_not_imply_a_dynamic_listing_was_read(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "google-innovation")
        page = read_page(source, b"""<main><uni-flex-card headline="Test" cta-url="/story"
                    data-ga4-analytics-lead-click='{"publish_date":"2026-01-02|12:00"}'>
                    </uni-flex-card><uni-latest-news-feed></uni-latest-news-feed></main>""")
        self.assertIn("动态加载", page.note)
        self.assertEqual(page.items[0].published, "2026-01-02")
