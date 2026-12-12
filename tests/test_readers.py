from dataclasses import replace
from unittest import TestCase

from my_ai_news.catalog import Source
from my_ai_news.http import CollectionError
from my_ai_news.items import canonical, select
from my_ai_news.readers import read_page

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


class TestFeed(TestCase):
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

    def test_version_not_opaque_guid_and_not_shared_page(self):
        raw = b"""<rss xmlns:c="urn:content"><channel><item><title>3.2.1</title>
        <guid>random</guid><link>/log#3-2-1</link><c:encoded><![CDATA[
        <ul><li>Faster</li><li>Smaller</li></ul>]]></c:encoded></item></channel></rss>"""
        a, = read_page(replace(SOURCE, identity="version"), raw).items
        self.assertEqual((a.uid, a.summary), ("3.2.1", "Faster Smaller"))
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

    def test_release_day_must_match_the_heading_and_link_not_the_atom_update(self):
        from my_ai_news.catalog import load

        source = next(s for s in load() if s.id == "google-enterprise")
        data = f"""<feed><entry><title>January 02, 2026</title>
            <link href="{source.url}#January_02_2026"/>
            <content>New feature</content>
            <updated>2026-01-05T12:00:00Z</updated></entry></feed>""".encode()
        item, = read_page(source, data).items
        self.assertEqual(item.published, "2026-01-02")
        self.assertEqual(item.updated, "2026-01-05T12:00:00+00:00")
        for invalid in (data.replace(b"02_2026", b"03_2026"), data.replace(b"02", b"38"),
                        data.replace(b"#January", b"/other#January"), data.replace(b"January", b"JanXYZ")):
            with self.assertRaises(CollectionError):
                read_page(source, invalid)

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
    def test_cursor_pagination_follows_older_entries_even_with_a_numbered_back_link(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "cursor-changelog")
        newer = b'<a href="/changelog/page/2"><span>Previous</span><span>Newer posts</span></a>'
        older = b'<a href="/changelog/page/4"><span>Next</span><span>Older posts</span></a>'
        for links in (newer + older, older + newer):
            self.assertEqual(read_page(source, b"<nav>" + links + b"</nav>").next_url,
                             "/changelog/page/4")
        self.assertFalse(read_page(source, newer).next_url)

    def test_cursor_release_follows_the_article_body_without_the_date_or_navigation(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "cursor-changelog")
        data = b"""<article><p><a href="/log/a"><time datetime="2026-05-12">Today</time></a></p>
            <h1>Version</h1><div class="prose prose--block"><p>Intro</p><p>Detail</p></div>
            <div class="prose-nav">Other</div></article>"""
        first, = read_page(source, data).items
        edit, = read_page(source, data.replace(b"Detail", b"Correction")).items
        ui, = read_page(source, data.replace(b"Other", b"Older").replace(b"Today", b"Yesterday")).items
        self.assertEqual(first.summary, "Intro")
        self.assertNotEqual(first.fingerprint, edit.fingerprint)
        self.assertEqual(first.fingerprint, ui.fingerprint)
        with self.assertRaises(CollectionError):
            read_page(source, data.replace(b"prose prose--block", b"article-body"))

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

    def test_log_keeps_sibling_bullets_and_stops_at_the_next_date_or_section(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "deepseek-changelog")
        data = b"""<article><h2 id="date-2026-05-12">Date: 2026-05-12</h2>
            <h3 id="a">First<a class="hash-link" href="#a"></a></h3>
            <ul><li>First note</li></ul><p>Extra</p>
            <h3 id="b">Second<a class="hash-link" href="#b"></a></h3>
            <p>Other note</p><h2 id="date-2026-05-11">Earlier</h2><p>Other date</p></article>"""
        first, second = read_page(source, data).items
        self.assertEqual((first.published, second.published), ("2026-05-12", "2026-05-12"))
        self.assertEqual(first.summary, "First note")
        changed, same = read_page(source, data.replace(b"Extra", b"Correction")
                                          .replace(b"Other date", b"Different date")).items
        self.assertNotEqual(first.fingerprint, changed.fingerprint)
        self.assertEqual(second.fingerprint, same.fingerprint)
        for bad in (data.replace(b"id=\"a\"", b""), data.replace(b"#a", b"#c"),
                    data.replace(b"<p>Other note</p>", b"")):
            with self.assertRaises(CollectionError):
                read_page(source, bad)

    def test_grok_anchored_notes_keep_lists_and_stop_before_the_next_heading(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "grok-api")
        data = b"""<h2>December 2025</h2><div><div><div>December 17</div></div><div>
        <span><h3 id="abc"><a href="#abc">First</a></h3></span>
        <ul><li>One</li><li>Two</li></ul><p>Extra detail</p>
        <span><h3 id="def"><a href="#def">Second</a></h3></span>
        <p>Other note</p></div></div>"""
        first, second = read_page(source, data).items
        self.assertEqual(first.summary, "One Two")
        self.assertEqual(second.summary, "Other note")
        self.assertEqual(first.published, "2025-12-17")
        changed, same = read_page(source, data.replace(b"detail", b"information")).items
        self.assertNotEqual(first.fingerprint, changed.fingerprint)
        self.assertEqual(second.fingerprint, same.fingerprint)
        partial = read_page(source, data.replace(b"December 2025", b"December")).items
        self.assertEqual(partial[0].published, "December 17")
        self.assertEqual(first.fingerprint, partial[0].fingerprint)
        for bad in (data.replace(b"#abc", b"#missing"),
                    data.replace(b"<p>Other note</p>", b""), data.replace(b"def", b"abc")):
            with self.subTest(bad=bad), self.assertRaises(CollectionError):
                read_page(source, bad)

    def test_inline_word_break_does_not_split_version(self):
        from my_ai_news.readers import snippet
        self.assertEqual(snippet("<p>demo-<b>1.<wbr>2</b></p><p>Test</p>"), "demo-1.2 Test")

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

    def test_gemini_log_uses_visible_date_and_all_bullets(self):
        source = replace(SOURCE, rule="gemini-log")
        raw = b"""<pre>About this documentation
## January 15, 2025 {% id="01-05-25" %}
* **New [editor](/docs)**: Try beta
* **Release**: fixes

## December 2 2024
* Earlier work
</pre>"""
        first, second = read_page(source, raw).items
        self.assertEqual(first.title, "New editor · Release")
        self.assertEqual(first.published, "2025-01-15")
        self.assertNotEqual(first.story_id, second.story_id)
        self.assertNotIn("documentation", first.summary)
        revised = read_page(source, raw.replace(b"fixes", b"changes")).items[0]
        self.assertEqual(first.key, revised.key)
        self.assertNotEqual(first.fingerprint, revised.fingerprint)
        with self.assertRaises(CollectionError):
            read_page(source, b"<main>Missing listing</main>")
        with self.assertRaises(CollectionError):
            read_page(source, raw.replace(b"**Release**", b"****"))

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

    def test_nested_extension_labels_distinguish_otherwise_identical_releases(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "antigravity-changelog")

        def subpanel(name):
            return f"""<button role="tab" id="{name}" aria-controls="sub-{name}">{name}</button>
                <div role="tabpanel" id="sub-{name}" aria-labelledby="{name}">
                <article class="release-entry" id="release-{name}">
                <h3 class="rn-headline">New version</h3><p>Intro</p><ul><li>Fix</li></ul>
                </article></div>"""

        page = f"""<button role="tab" id="extensions" aria-controls="panel-ext">Extensions</button>
            <div role="tabpanel" id="panel-ext" aria-labelledby="extensions"><h2>Extensions</h2>
            {subpanel("A")}{subpanel("B")}</div>""".encode()
        a, b = read_page(source, page).items
        self.assertEqual((a.subsection, b.subsection), ("A", "B"))
        self.assertNotEqual(a.link, b.link)
        renamed = read_page(source, page.replace(b">A</button>", b">Other</button>")).items[0]
        self.assertEqual(renamed.subsection, "Other")
        self.assertEqual(renamed.fingerprint, a.fingerprint)
        with self.assertRaises(CollectionError):
            read_page(source, page.replace(b">A</button>", b"></button>"))

    def test_repeated_announcement_in_two_product_tabs(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "antigravity-changelog")
        page = read_page(source, b"""
            <button role="tab" id="tab" aria-controls="app">App</button>
            <div role="tabpanel" id="app" aria-labelledby="tab">
            <article class="release-entry" id="tab-a" data-release-key="model/one">
              <p>Model description</p>
              <h3 class="rn-headline model">New model</h3><time>May 4, 2026</time></article>
            <article class="release-entry" id="tab-b" data-release-key="model/one">
              <p>Model description</p>
              <h3 class="rn-headline model">New model</h3><time>May 4, 2026</time></article>
            <article class="release-entry" id="app-v2">
              <p>App changes</p><details><ul><li>Fix</li></ul></details>
              <h3 class="rn-headline">New version</h3><time>May 4, 2026</time></article></div>""")
        batch = select(source, page.items)
        self.assertEqual(len(batch.items), 2)
        self.assertEqual(batch.duplicates, 1)

    def test_release_card_details_are_compared_but_not_stored(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "antigravity-changelog")
        html = b"""<button role="tab" id="tab" aria-controls="app">App</button>
          <div role="tabpanel" id="app" aria-labelledby="tab"><article class="release-entry" id="version">
          <h3 class="rn-headline">Release</h3><time>May 4, 2026</time>
          <p>Short description</p><details><ul><li>One</li><li>Two</li></ul></details>
          </article></div>"""
        first, = read_page(source, html).items
        updated, = read_page(source, html.replace(b"Two", b"Three")).items
        corrected, = read_page(source, html.replace(b"May 4", b"May 5")).items
        self.assertEqual(first.summary, updated.summary)
        self.assertNotIn("Two", repr(first))
        self.assertNotEqual(first.fingerprint, updated.fingerprint)
        self.assertEqual(first.fingerprint, corrected.fingerprint)
        for bad in (html.replace(b"li>", b"em>"), html.replace(b"Two", b""), html.replace(b"p>", b"span>")):
            with self.assertRaises(CollectionError):
                read_page(source, bad)
