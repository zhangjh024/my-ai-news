import json
from unittest import TestCase
from unittest.mock import Mock

from my_ai_news.catalog import Source
from my_ai_news.collect import collect
from my_ai_news.http import CollectionError

SOURCE = Source("example", "Lab", "News", "https://example.org/news", rule="anthropic")


def listing(*slugs, nxt="", more=False, omit=False):
    posts = [{"_id": slug, "slug": None if slug == "special" else {"current": slug},
              "title": "Item " + slug, "cardTeams": [{"title": "Science"}],
              "linkedUrl": "/special" if slug == "special" else None,
              "articleType": "news", "publishedOn": "2026-01-01"}
             for slug in slugs]
    value = json.dumps({"initialPage": {"posts": posts, "hasNextPage": more}})
    script = "<script>self.__next_f.push(" + json.dumps([1, value]) + ")</script>"
    links = "".join(f"""<li data-listing-row="{p['_id']}">
                        <a class="post_title-link" href="{p['linkedUrl'] or '/news/' + p['_id']}">{p['title']}</a>
                        <time>Jan 1, 2026</time></li>""" for p in posts)
    return (script + ("" if omit else links) + (f'<a rel="next" href="{nxt}">next</a>' if nxt else "")).encode()


class TestContinuity(TestCase):
    def test_product_tabs_require_independent_version_overlap(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "antigravity-changelog")

        def panel(name, *versions):
            cards = "".join(f"""<article class="release-entry" id="{name}-{v}">
                <h3 class="rn-headline">{v}</h3><p>Intro</p><ul><li>Changes</li></ul></article>"""
                            for v in versions)
            return f"""<button role="tab" id="tab-{name}" aria-controls="panel-{name}">{name}</button>
                <div role="tabpanel" id="panel-{name}" aria-labelledby="tab-{name}"><h2>{name}</h2>
                <article class="release-entry" id="{name}-launch" data-release-key="launch">
                <h3 class="rn-headline">Model</h3><p>Available</p></article>{cards}</div>""".encode()

        one = panel("one", 2, 1)
        two = panel("two", 7, 6)
        client = Mock(browser=False)
        client.get.return_value = one + two
        initial = collect(source, client)
        self.assertEqual(len(initial.batch.items), 5)
        shared, = [i for i in initial.batch.items if i.uid]
        self.assertEqual(shared.subsection, "出现栏目 · one、two")
        self.assertEqual(shared.tags, ())
        legacy = tuple(i.key for i in initial.batch.items)
        self.assertEqual(collect(source, client, legacy).anchors, initial.anchors)
        client.get.return_value = panel("two", 8, 7, 6) + one
        updated = collect(source, client, initial.anchors)
        self.assertEqual(len(updated.batch.items), 6)
        self.assertEqual([i for i in initial.batch.items if i.uid],
                         [i for i in updated.batch.items if i.uid])
        # Moving between tabs changes the representative URL, not the announcement.
        start = one.index(b"<article")
        end = one.index(b"</article>") + len(b"</article>")
        client.get.return_value = one[:start] + one[end:] + two
        result = collect(source, client, initial.anchors)
        current, = [i for i in result.batch.items if i.uid]
        self.assertEqual(current.subsection, "出现栏目 · two")
        self.assertNotEqual(current.link, shared.link)
        self.assertEqual(current.fingerprint, shared.fingerprint)
        for broken in (one, one + panel("two", 8, 7), one + panel("two"), one + panel("two", 9, 8),
                       one + two.replace(b"Available", b"Changed"),
                       one + two.replace(b"<p>Available", b"<time>May 1, 2026</time><p>Available"),
                       one + two.replace(b'id="two-7"', b''), one + two.replace(b'two-6', b'two-7'),
                       one + two.replace(b'aria-labelledby="tab-two"', b'aria-labelledby="wrong"')):
            client.get.return_value = broken
            with self.subTest(broken=broken), self.assertRaises(CollectionError):
                collect(source, client, initial.anchors)

    def test_numbered_event_pages_only_fetch_until_the_previous_listing(self):
        from my_ai_news.catalog import load
        from my_ai_news.readers import read_page
        source = next(s for s in load() if s.id == "google-events")

        def events(number, name, next_number, disabled=False):
            state = 'aria-disabled="true"' if disabled else ""
            return f"""<main><a class="row-card event" href="/conferences-and-events/{name}/">
                <div class="row-card__heading">{name}</div></a>
                <nav aria-label="pagination"><li class="pagination__item--current">
                <a data-page="{number}">{number}</a></li>
                <a class="pagination__next-button" data-page="{next_number}" {state}
                   href="javascript(0):void">Next</a></nav></main>""".encode()

        first = events(1, "one", 2)
        second = events(2, "two", 3)
        last = events(3, "three", 4, disabled=True)
        self.assertFalse(read_page(source, last).next_url)
        client = Mock()
        client.get.side_effect = [first, first, second, last, first]
        initial = collect(source, client)
        self.assertEqual(client.get.call_count, 1)
        prior = ("url:" + source.url.rstrip("/") + "/three",)
        result = collect(source, client, prior)
        self.assertEqual([item.title for item in result.batch.items], ["one", "two", "three"])
        self.assertEqual([call.args[0] for call in client.get.call_args_list[2:]],
                         [source.url + "?page=2", source.url + "?page=3"])
        self.assertEqual(collect(source, client, initial.anchors).pages, 1)
        for bad in [[first.replace(b"--current", b"--missing")], [events(1, "one", 3)],
                    [first, last], [first, first]]:
            client.get.side_effect = bad
            with self.assertRaisesRegex(CollectionError, "页码"):
                collect(source, client, prior)

    def test_cursor_directory_skips_press_and_handles_a_gap_during_upgrade(self):
        from my_ai_news.catalog import load

        source = next(s for s in load() if s.id == "cursor-blog")
        def directory(*names):
            posts = [{"href": f"/blog/{n}", "title": n, "date": "2026-01-02",
                      "categoryValue": "product", "categoryLabel": "product"} for n in names]
            cards = "".join(f'<a class="blog-directory__row" href="/blog/{n}"><p>{n}</p>'
                            '<div><time datetime="2026-01-02"></time><span></span>'
                            '<span>product</span></div></a>' for n in names[:2])
            posts.insert(1, dict(posts[0], categoryValue="news", href="/press"))
            data = json.dumps([1, json.dumps({"posts": posts})])
            return (f'<main>{cards}<button>View more</button></main>'
                    f'<script>self.__next_f.push({data})</script>').encode()

        client = Mock()
        previous = tuple("url:" + source.url + "/" + slug for slug in ["a", "b"])
        full = directory("new", "next", "third", "a", "b", "old")
        client.get.return_value = full
        result = collect(source, client, previous)
        self.assertEqual([i.title for i in result.batch.items], ["new", "next", "third", "a", "b", "old"])
        self.assertEqual(result.baseline_keys, {"url:" + source.url + "/old"})
        self.assertEqual(result.pages, 1)
        client.get.assert_called_once_with(source.url)
        for bad in (directory("a", "b"), directory("a", "b", "b"),
                    full.replace(b">new<", b">mismatch<"), full.replace(b"2026-01-02", b"invalid")):
            with self.subTest(bad=bad[:50]), self.assertRaises(CollectionError):
                client.get.return_value = bad
                collect(source, client)

    def test_short_version_feed_can_bridge_a_gap_with_verified_archive_rows(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "claude-code")

        def releases(*versions):
            rows = "".join(f'<item><title>1.0.{n}</title><link>{source.url}#1-0-{n}</link>'
                           f'<description>Change {n}</description></item>'
                           for n in versions)
            return f"<rss><channel>{rows}</channel></rss>".encode()

        def archive(*versions):
            rows = "".join(f"""<div class="update-container" id="1-0-{n}">
                <a href="#1-0-{n}"></a><button data-component-part="update-label">1.0.{n}</button>
                <div data-component-part="update-description">January {n}, 2026</div>
                <div data-component-part="update-content"><li>Change {n}</li></div></div>"""
                           for n in versions)
            return f'<main><div id="content">{rows}</div></main>'.encode()

        prior = ("id:1.0.3", "id:1.0.2")
        feed = releases(8, 7)
        page = archive(8, 7, 5, 4, 3, 2, 1)
        client = Mock()
        client.get.side_effect = [feed, page, feed, page]
        recovered = collect(source, client, prior)
        self.assertEqual(recovered.pages, 2)
        self.assertEqual([i.uid for i in recovered.batch.items], ["1.0.8", "1.0.7", "1.0.5", "1.0.4"])
        item = recovered.batch.items[2]
        self.assertEqual((item.published, item.summary), ("2026-01-05", "Change 5"))
        self.assertEqual(item.url, source.url + "#1-0-5")
        self.assertEqual(recovered.anchors, ("id:1.0.8", "id:1.0.7"))
        client.get.assert_called_with(source.url)
        self.assertEqual(collect(source, client, recovered.anchors).pages, 2)
        self.assertEqual(client.get.call_count, 4)
        client.get.side_effect = [feed, page]
        between = collect(source, client, ("id:1.0.5", "id:1.0.3"))
        self.assertEqual([i.uid for i in between.batch.items], ["1.0.8", "1.0.7", "1.0.4"])
        for bad in (archive(8, 5, 4, 3, 2), archive(8, 7, 5, 3), archive(8, 7, 5, 5, 3, 2),
                    page.replace(b'href="#1-0-5"', b'href="#wrong"'), page.replace(b"January 5", b"?")):
            with self.subTest(invalid=bad[:20]):
                client.get.side_effect = [feed, bad]
                with self.assertRaises(CollectionError):
                    collect(source, client, prior)

    def test_embedded_archive_backfill_and_burst_beyond_visible_cards(self):
        from dataclasses import replace
        source = replace(SOURCE, rule="openai-library")
        def library(*slugs):
            data = {"filters": [{"field": "topic", "options": [{"value": "t", "label": "Test"}]}],
                    "items": [{"title": n, "href": "/" + n + "/", "date": "2025-01-01",
                               "filters": {"topic": ["t"]}} for n in slugs]}
            cards = "".join(f'<a href="/{s}"><time></time></a>' for s in slugs[:2])
            script = "<script>self.__next_f.push(" + json.dumps([1, json.dumps(data)]) + ")</script>"
            return (f"<main>{cards}<button>Load more</button></main>" + script).encode()

        client = Mock()
        client.get.return_value = library("one", "two", "old")
        previous = ("url:https://example.org/one", "url:https://example.org/two")
        first = collect(source, client, previous)
        self.assertEqual(first.baseline_keys, {"url:https://example.org/old"})
        self.assertEqual(first.batch.items[0].tags, ("Test",))
        client.get.return_value = library("c", "b", "a", "one", "two", "old")
        burst = collect(source, client, first.anchors)
        self.assertEqual(len(burst.batch.items), 6)
        self.assertFalse(burst.baseline_keys)
        client.get.return_value = library("a", "b")
        with self.assertRaises(CollectionError):
            collect(source, client)

    def test_dated_listing_url_and_text_category(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "google-developers")
        def page(n):
            return f"""<div><p class="search-result__eyebrow">DEC. {n}, 2025 / AI</p>
                <h3 class="search-result__title"><a href="/item/{n}">Title</a></h3>
                <p class="search-result__summary">Abstract</p></div>
                <a aria-label="Next" href="?page=2">More</a>""".encode()

        client = Mock()
        client.get.side_effect = [page(1), page(2), page(1)]
        first = collect(source, client)
        result = collect(source, client, first.anchors)
        self.assertEqual(result.pages, 2)
        client.get.assert_called_with(source.listing_url + "?page=2")
        item = result.batch.items[0]
        self.assertEqual((item.tags, item.published), (("AI",), "2025-12-02"))
        self.assertEqual(item.summary, "Abstract")

    def test_single_page_with_dedicated_link(self):
        client = Mock()
        client.get.return_value = listing("special", "two", more=True)
        result = collect(SOURCE, client)
        self.assertEqual(result.batch.items[0].url, "https://example.org/special")
        self.assertEqual(result.batch.items[0].tags, ("Science",))
        self.assertEqual(result.anchors, ("id:special", "id:two"))
        self.assertIn("首屏", result.batch.note)

    def test_follow_next_until_more_than_a_pin_overlaps(self):
        client = Mock()
        client.get.side_effect = [listing("pin", "new", nxt="?page=2"), listing("pin", "old")]
        result = collect(SOURCE, client, ("id:pin", "id:old"))
        self.assertEqual(result.pages, 2)
        self.assertEqual(result.anchors, ("id:pin", "id:new"))
        self.assertEqual(result.batch.duplicates, 1)
        client.get.assert_called_with("https://example.org/news?page=2")

    def test_article_rows_and_embedded_posts_must_agree_both_ways(self):
        client = Mock()
        raw = listing("a", "b")
        row = raw[raw.index(b"<li"):raw.index(b"</li>") + 5]
        extra = row.replace(b'row="a"', b'row="c"').replace(b'href="/news/a"', b'href="/news/c"')
        for broken in (raw + extra, raw + row, raw.replace(row, b'<nav><a href="/news/a">A</a></nav>'),
                       raw.replace(b'row="a"', b'row="c"'), raw.replace(b'>Item a<', b'>Stale<'),
                       raw.replace(b'Jan 1, 2026', b'Jan 2, 2026'),
                       raw.replace(b'href="/news/a"', b'href="/news/b"') + b'<a href="/news/a">Old</a>'):
            client.get.return_value = broken
            with self.assertRaisesRegex(CollectionError, "首屏文章"):
                collect(SOURCE, client, ("id:a", "id:b"))
        # Reordering visible cards does not change their identity.
        client.get.return_value = raw.replace(row, b"") + row
        self.assertEqual(collect(SOURCE, client).anchors, ("id:a", "id:b"))

    def test_expand_only_when_public_first_page_cannot_reach_checkpoint(self):
        def article(key):
            return f"""<li data-listing-row="{key}"><a class="example_title-link"
                       href="/news/{key}">Article {key}</a><time>Jan 2, 2026</time></li>"""

        client = Mock(browser=True)
        initial = listing("pin", "new", more=True)
        html = "".join(article(i) for i in ["pin", "new", "old", "older"])
        client.get.side_effect = [initial, html.encode()]
        result = collect(SOURCE, client, ("id:pin", "id:old"), max_pages=2)
        self.assertEqual((result.pages, result.anchors), (2, ("id:pin", "id:new")))
        self.assertEqual([i.uid for i in result.batch.items], ["pin", "new", "old", "older"])
        self.assertEqual(result.baseline_keys, {"id:older"})
        client.get.assert_called_with(SOURCE.url, until_ids=("pin", "old"), max_pages=2)
        client.get.side_effect = [initial]
        self.assertEqual(collect(SOURCE, client, result.anchors).pages, 1)
        for broken in (html.replace("/news/pin", "/news/wrong"), article("pin") + article("new")):
            client.get.side_effect = [initial, broken.encode()]
            with self.assertRaises(CollectionError):
                collect(SOURCE, client, ("id:old", "id:older"))

    def test_do_not_follow_other_hosts_or_loop(self):
        for link in ("https://other.example.org/next", "/news", ""):
            client = Mock()
            client.get.return_value = listing("new", nxt=link)
            with self.assertRaises(CollectionError):
                collect(SOURCE, client, ("id:old",))
            self.assertEqual(client.get.call_count, 1)

    def test_bad_structure_and_unverified_links(self):
        for data in (b"<html>missing</html>", listing(), listing("one", omit=True)):
            client = Mock()
            client.get.return_value = data
            with self.assertRaises(CollectionError):
                collect(SOURCE, client)

    def test_one_product_cannot_mask_a_gap_in_another(self):
        from dataclasses import replace
        from test_state import feed
        source = replace(SOURCE, rule="channels", channels={
            "App": "https://example.org/a", "CLI": "https://example.org/b"
        })
        client = Mock()
        client.get.side_effect = [feed("a"), feed("b"), feed("a"), feed("c")]
        first = collect(source, client)
        self.assertEqual([item.tags for item in first.batch.items], [("App",), ("CLI",)])
        with self.assertRaisesRegex(CollectionError, "CLI 分栏失败"):
            collect(source, client, first.anchors)
