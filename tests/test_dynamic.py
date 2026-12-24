import json
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from my_ai_news.catalog import load
from my_ai_news.discussions import Discussion, render_discussions
from my_ai_news.http import Client, CollectionError, Redirect, Restricted
from my_ai_news.collect import Snapshot
from my_ai_news.items import Item, canonical, select
from my_ai_news.report import published_on, render, save
from my_ai_news.state import database, update
from test_state import NOW

SOURCE = next(s for s in load() if s.id == "google-innovation")


class TestGoogleOriginals(TestCase):
    origin = "https://deepmind.google/blog/test/"
    article = "https://blog.google/demo/test/"
    day = date(2026, 2, 1)

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(database(self.directory))
        sources = {s.id: s for s in load()}
        self.blog, self.dm = sources["google-ai"], sources["deepmind-news"]
        self.sources = [self.blog, self.dm]
        self.card = f"""<main><article><h3>Original</h3><time>February 2026</time>
            <a href="{self.article}?utm_source=demo">Read</a></article></main>"""
        self.detail = f"""<link rel="canonical" href="{self.article}">
            <meta property="article:published_time" content="{self.day}">
            <main><article><h1>Original</h1><p class="uni-article-hero__date">Feb 1, 2026</p></article></main>"""
        self.redirect = Redirect(self.article)
        self.calls = []

    def collect(self, source, *, fresh=True, day=None, description=""):
        url, title = ((self.origin, "Original") if source == self.dm else (self.article, "Featured"))
        posted = (f"<item><title>{title}</title><link>{url}</link><pubDate>{day or self.day}</pubDate>"
                  f"<description>{description}</description></item>")
        old = f"<item><title>Base</title><link>{source.url}old/</link></item>"
        feed = f"<rss><channel>{posted if fresh else ''}{old}</channel></rss>".encode()

        def get(request, **opts):
            self.calls.append(request)
            if request == source.feed:
                return feed
            if request == self.dm.url:
                if isinstance(self.card, CollectionError):
                    raise self.card
                return self.card.encode()
            self.assertIs(opts.get("follow"), False)
            if request == self.origin:
                raise self.redirect
            self.assertEqual(request, self.article)
            return self.detail.encode()

        client = Mock()
        client.get.side_effect = get
        return update(self.db, source, client, NOW)

    def check_join(self, text):
        self.assertEqual(text.count(f"[Original]({self.article})"), 1)
        self.assertNotIn(self.origin, text)
        self.assertNotIn("[Featured]", text)
        for s in self.sources:
            self.assertIn(s.name, text)

    def test_initial_preview_and_published_query_preserve_both_rows(self):
        for s in self.sources:
            self.collect(s)
        self.check_join(render(self.db, self.sources, datetime.fromisoformat(NOW)))
        self.check_join(published_on(self.db, self.sources, self.day))
        raw = {json.loads(row[0])["url"] for row in self.db.execute("SELECT item FROM entries")}
        self.assertTrue({self.origin, self.article} <= raw)
        self.db.execute("DROP TABLE verified_articles")
        original = published_on(self.db, self.sources, self.day)
        self.assertIn(self.origin, original)
        self.assertIn(self.article, original)

    def test_legacy_google_proof_works_before_and_after_first_write(self):
        from my_ai_news.state import read_database

        for source in self.sources:
            self.collect(source)
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with database(directory) as legacy:
                self.db.backup(legacy)
                legacy.execute("ALTER TABLE verified_articles RENAME TO verified_google_articles")
            with read_database(directory) as readonly:
                self.check_join(published_on(readonly, self.sources, self.day))
                original = tuple(readonly.execute("SELECT * FROM verified_google_articles").fetchone())
            with database(directory) as upgraded:
                self.check_join(published_on(upgraded, self.sources, self.day))
                self.assertEqual(tuple(upgraded.execute("SELECT * FROM verified_articles").fetchone()), original)

    def test_discussions_keep_posts_and_use_only_verified_originals(self):
        self.collect(self.blog)
        self.collect(self.dm, day=f"{self.day}T17:06:40Z")
        now = datetime.fromisoformat(NOW)
        first = Discussion(1, now, 51, 3, canonical(self.origin))
        second = Discussion(2, now, 62, 4, canonical(self.article))
        unrelated = Discussion(3, now, 80, 7, canonical(self.article + "#another"), "Original")

        def query(*posts):
            return render_discussions(self.db, self.sources, self.day, list(posts), now)

        changes = self.db.total_changes
        self.check_join(query(second))
        text = query(first, second, unrelated)
        self.check_join(text)
        self.assertIn("2 篇直接链接到本地库里的 1 篇", text)
        self.assertIn(f"原文日期 {self.day}\n", text)
        self.assertNotIn("17:06:40", published_on(self.db, self.sources, self.day))
        self.assertNotIn("讨论 3", text)
        self.assertLess(text.index("讨论 2"), text.index("讨论 1"))
        self.assertIn("62 分 · 4 条评论", text)
        self.assertIn("51 分 · 3 条评论", text)
        self.assertEqual(changes, self.db.total_changes)
        self.redirect = Redirect("https://blog.google/no-longer-the-same/")
        self.collect(self.dm)
        separate = query(first, second)
        self.assertIn("2 篇直接链接到本地库里的 2 篇", separate)
        self.assertIn(self.origin, separate)
        self.assertIn("[Featured]", separate)

    def test_two_new_stories_either_order_only_one_in_saved_digest(self):
        for order in (self.sources, self.sources[::-1]):
            with self.subTest(first=order[0].id), TemporaryDirectory() as tmp:
                with database(Path(tmp)) as self.db:
                    now = datetime.fromisoformat(NOW)
                    for source in order:
                        self.collect(source, fresh=False)
                    save(self.db, self.sources, Path(tmp), now)
                    for source in order:
                        self.collect(source)
                    digest = save(self.db, self.sources, Path(tmp), now + timedelta(days=1))
                    self.check_join(digest.read_text())
                    self.assertIn("新增 **1**", digest.read_text())
                    for source in order:
                        self.assertEqual(self.collect(source).new, 0)
                    self.assertIn("新增 **0**", render(self.db, self.sources, now + timedelta(days=2)))

    def test_reject_foreign_target_and_conflicting_details_without_losing_entries(self):
        self.collect(self.blog)
        self.redirect = Redirect("https://other.example/path/")
        self.assertEqual(self.collect(self.dm).status, "baseline")
        self.assertNotIn(self.article, self.calls)
        self.assertNotIn(self.redirect.target, self.calls)
        self.redirect = Redirect(self.article)
        self.detail = self.detail.replace("Original", "Unrelated")
        self.assertEqual(self.collect(self.dm).new, 0)
        text = published_on(self.db, self.sources, self.day)
        self.assertIn(self.origin, text)
        self.assertIn(self.article, text)
        self.assertIn("**2**", text)

    def test_changed_destination_ends_a_previous_match_and_does_not_edit_a_saved_copy(self):
        for source in self.sources:
            self.collect(source)
        path = save(self.db, self.sources, self.directory, datetime.fromisoformat(NOW))
        original = path.read_bytes()
        self.check_join(original.decode())
        visible = self.card
        self.card = visible.replace("Original", "Unrelated")
        self.collect(self.dm)
        self.check_join(published_on(self.db, self.sources, self.day))
        self.card = visible.replace("/demo/test", "/demo/other")
        self.calls.clear()
        self.collect(self.dm)
        self.assertNotIn(self.origin, self.calls)
        self.assertIn("**2**", published_on(self.db, self.sources, self.day))
        self.assertEqual(original, path.read_bytes())
        self.assertEqual(self.db.execute("SELECT count(*) FROM changes").fetchone()[0], 0)

    def test_unreadable_news_page_withdraws_only_the_proof_being_checked(self):
        from my_ai_news.events import from_archive

        def stories():
            return [e for e in from_archive(self.db, self.sources) if e.url in (self.article, self.origin)]

        for source in self.sources:
            self.collect(source, fresh=False)
        now = datetime.fromisoformat(NOW)
        path = save(self.db, self.sources, self.directory, now)
        original = path.read_bytes()
        for source in self.sources:
            self.collect(source)
        visible = self.card
        self.db.execute("INSERT INTO verified_articles VALUES ('other','target','Other',?,?)",
                        (str(self.day), NOW))
        for failure in (CollectionError("offline"), "<main></main>", Restricted("stop", host="deepmind.google")):
            with self.subTest(failure=failure):
                self.check_join(render(self.db, self.sources, now))
                merged, = stories()
                self.assertEqual((merged.title, len(merged.sources)), ("Original", 2))
                self.card = failure
                self.calls.clear()
                result = self.collect(self.dm)
                self.assertEqual(self.calls, [self.dm.feed, self.dm.url])
                self.assertIn("原文地址", result.note)
                self.assertEqual(result.status, "partial" if isinstance(failure, Restricted) else "ok")
                self.assertIn("新增 **2**", render(self.db, self.sources, now))
                self.assertIn("**2**", published_on(self.db, self.sources, self.day))
                self.assertEqual({e.title for e in stories()}, {"Original", "Featured"})
                self.assertEqual([r[0] for r in self.db.execute("SELECT origin FROM verified_articles")], ["other"])
                self.card = visible
                self.assertEqual(self.collect(self.dm).new, 0)
                self.check_join(render(self.db, self.sources, now))
                self.assertEqual(self.db.execute("SELECT count(*) FROM changes").fetchone()[0], 2)
                self.assertEqual(original, path.read_bytes())

    def test_late_cross_post_is_not_delivered_as_fresh_news(self):
        for source in self.sources:
            self.collect(source, fresh=False)
        self.assertEqual(self.collect(self.dm).new, 1)
        now = datetime.fromisoformat(NOW)
        saved = save(self.db, self.sources, self.directory, now).read_text()
        self.assertIn(self.origin, saved)
        self.assertEqual(self.collect(self.blog).new, 0)
        self.check_join(published_on(self.db, self.sources, self.day))
        self.assertIn("新增 **0**", render(self.db, self.sources, now + timedelta(days=1)))

    def test_late_cross_post_survives_withdrawal_before_next_edition(self):
        now = datetime.fromisoformat(NOW)
        for source in self.sources:
            self.collect(source, fresh=False)
        self.collect(self.dm)
        path = save(self.db, self.sources, self.directory, now)
        first = path.read_bytes()
        self.assertEqual(self.collect(self.blog).new, 0)
        self.assertIn("新增 **0**", render(self.db, self.sources, now))
        self.redirect = Redirect("https://blog.google/unrelated/")
        self.collect(self.dm)
        second = save(self.db, self.sources, self.directory, now + timedelta(days=1))
        self.assertIn("新增 **1**", second.read_text())
        self.assertIn(f"[Featured]({self.article})", second.read_text())
        self.assertNotIn(self.origin, second.read_text())
        self.assertEqual(first, path.read_bytes())
        self.assertIn("新增 **0**", render(self.db, self.sources, now + timedelta(days=2)))

    def test_late_verification_before_delivery_deduplicates_only_the_new_event(self):
        now = datetime.fromisoformat(NOW)
        for first, second in (self.sources, self.sources[::-1]):
            with self.subTest(first=first.id), TemporaryDirectory() as tmp, database(Path(tmp)) as self.db:
                for source in self.sources:
                    self.collect(source, fresh=False)
                self.collect(first)
                previous = save(self.db, self.sources, Path(tmp), now)
                before = previous.read_bytes()
                self.assertIn("新增 **1**", before.decode())
                match = self.card
                self.card = "<main/>"
                self.assertEqual(self.collect(second).new, 1)
                self.assertIn("新增 **1**", render(self.db, self.sources, now))
                self.card = match
                self.collect(self.dm)
                self.assertIn("新增 **0**", render(self.db, self.sources, now))
                self.check_join(published_on(self.db, self.sources, self.day))
                self.assertEqual(self.collect(second, description="New excerpt").revised, 1)
                self.card = match.replace("/demo/test", "/demo/elsewhere")
                self.collect(self.dm, description="New excerpt" if second == self.dm else "")
                self.assertIn("新增 **1**", render(self.db, self.sources, now))
                self.card = match
                self.collect(self.dm, description="New excerpt" if second == self.dm else "")
                next_day = save(self.db, self.sources, Path(tmp), now + timedelta(days=1)).read_text()
                self.assertIn("新增 **0** 条，修订 **1**", next_day)
                self.assertIn("New excerpt", next_day)
                self.assertEqual(self.db.execute("SELECT count(*) FROM changes").fetchone()[0], 3)
                self.assertEqual(previous.read_bytes(), before)

    def test_redirect_change_before_delivery_preserves_both_pending_records(self):
        for source in self.sources:
            self.collect(source, fresh=False)
        now = datetime.fromisoformat(NOW)
        save(self.db, self.sources, self.directory, now)
        for source in self.sources:
            self.collect(source)
        self.check_join(render(self.db, self.sources, now))
        self.redirect = Redirect("https://blog.google/different/")
        self.collect(self.dm)
        digest = render(self.db, self.sources, now)
        self.assertIn("新增 **2**", digest)
        self.assertIn(self.origin, digest)
        self.assertIn(self.article, digest)

    def test_skip_unselected_blog_links_and_stop_at_access_prompt(self):
        self.collect(self.dm)
        self.assertEqual(self.calls, [self.dm.feed])
        self.collect(self.blog, day="2026-02-02")
        self.assertEqual(self.calls, [self.dm.feed, self.blog.feed])
        self.redirect = Restricted("stop", host="deepmind.google")
        result = self.collect(self.blog)
        self.assertEqual(result.status, "partial")
        self.assertNotIn(self.article, self.calls)
        self.assertIn("deepmind.google", [r[0] for r in self.db.execute("SELECT host FROM access_stops")])
        self.assertIn("**2**", published_on(self.db, self.sources, self.day))

    def test_earlier_access_stop_keeps_news_but_marks_the_skipped_check_partial(self):
        self.collect(self.dm)
        client = Client(official=True)
        client.skip_hosts({"deepmind.google"})
        feed = f"""<rss><channel><item><title>Featured</title><link>{self.article}</link>
            <pubDate>{self.day}</pubDate></item></channel></rss>""".encode()
        with patch.object(client, "_fetch", return_value=feed) as fetch:
            result = update(self.db, self.blog, client, NOW)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [self.blog.feed])
        self.assertEqual((result.status, result.count), ("partial", 1))
        self.assertIn("同域名", result.note)
        self.assertIn("**2**", published_on(self.db, self.sources, self.day))
        # A skipped request must not extend the original stop into a new slot.
        self.assertEqual(self.db.execute("SELECT count(*) FROM access_stops").fetchone()[0], 0)


class TestNewsMove(TestCase):
    day = date(2026, 2, 1)
    now = datetime.fromisoformat(NOW)
    origin = "https://x.ai/news/test"
    target = "https://spacexsi.com/news/test"
    detail = b"""<link rel="canonical" href="https://spacexsi.com/news/test/">
        <header><h1>News</h1><time datetime="2026-02-01">Feb 1, 2026</time></header>
        <script type="application/ld+json">{"@type":"NewsArticle","headline":"News",
        "datePublished":"2026-02-01T00:00:00Z"}</script>"""

    def setUp(self):
        sources = {s.id: s for s in load()}
        self.cursor, self.news = sources["cursor-blog"], sources["spacexsi-news"]
        self.sources = [self.cursor, self.news]
        self.client = Mock()

    def check(self, db, source, *, url=None, title="News", day=None, baseline=False):
        items = [Item("Old", source.url + "/old", tags=("Research",))]
        if not baseline:
            link = url or (self.origin if source == self.cursor else self.target)
            category = "Research" if source == self.cursor else "Product"
            items.insert(0, Item(title, link, str(day or self.day), tags=(category,)))
        with patch("my_ai_news.state.collect", return_value=Snapshot(select(source, items), (), 1)):
            return update(db, source, self.client, NOW)

    def test_both_orders_keep_raw_rows_and_display_one_verified_story(self):
        for order in (self.sources, self.sources[::-1]):
            with self.subTest(first=order[0].id), TemporaryDirectory() as tmp, database(Path(tmp)) as db:
                self.client.reset_mock()
                self.client.get.side_effect = [Redirect(self.target), self.detail]
                for s in order:
                    self.check(db, s, baseline=True)
                save(db, order, Path(tmp), self.now)
                for s in order:
                    self.check(db, s)
                self.assertEqual([c.args[0] for c in self.client.get.call_args_list], [self.origin, self.target])
                self.assertTrue(all(c.kwargs == {"follow": False} for c in self.client.get.call_args_list))
                for body in (render(db, order, self.now), published_on(db, order, self.day)):
                    self.assertEqual(body.count(f"[News]({self.target})"), 1)
                    self.assertNotIn(self.origin, body)
                    self.assertIn("Research", body)
                    self.assertIn("Product", body)
                    for s in order:
                        self.assertIn(s.name, body)
                self.assertEqual(db.execute("SELECT count(*) FROM changes").fetchone()[0], 2)
                self.client.get.side_effect = [Redirect("https://other.example/news/test")]
                self.check(db, self.cursor)
                self.assertEqual(self.client.get.call_count, 3)
                self.assertIn("新增 **2**", render(db, order, self.now))

    def test_never_consult_unselected_or_mismatched_news(self):
        for options in ({"url": "https://cursor.com/blog/test"}, {"url": self.origin + "-other"},
                        {"title": "Other"}, {"day": "2026-02-02"}, {"title": "Release Notes"}):
            with self.subTest(options=options), TemporaryDirectory() as tmp, database(Path(tmp)) as db:
                self.check(db, self.news)
                self.check(db, self.cursor, **options)
                self.client.get.assert_not_called()
                self.assertEqual(db.execute("SELECT count(*) FROM verified_articles").fetchone()[0], 0)

    def test_restricted_target_stops_and_keeps_both_sources(self):
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            self.client.get.side_effect = [Redirect(self.target), Restricted("stop", host="spacexsi.com")]
            self.check(db, self.news)
            result = self.check(db, self.cursor)
            self.assertEqual(result.status, "partial")
            self.assertIn("**2**", published_on(db, self.sources, self.day))
            self.assertEqual(db.execute("SELECT host FROM access_stops").fetchone()[0], "spacexsi.com")


def sample(*names):
    extra = "".join(f"""<article>
        <a href="/{name}"><h3><!--render marker-->{name}</h3></a>
        <a class="uni-news-topics__link">AI</a></article>""" for name in names)
    return f"""<main><uni-flex-card headline="Pin" cta-url="/pin" category-tag="AI"></uni-flex-card>
        <uni-latest-news-feed>{extra}</uni-latest-news-feed></main>""".encode()


class TestDynamic(TestCase):
    def test_supplementary_feed_can_only_supply_a_verified_lead_for_a_listed_article(self):
        from datetime import datetime, timezone
        from my_ai_news.report import render

        def cards(*slugs):
            blocks = "".join(f"""<uni-flex-card headline="{slug}" cta-url="/innovation-and-ai/lab/{slug}/"
                data-ga4-analytics-lead-click='{{"publish_date":"2026-02-01"}}'
                category-tag="AI"></uni-flex-card>""" for slug in slugs)
            return sample().replace(b"<main>", b"<main>" + blocks.encode())

        def article(slug, title=None, day=1, summary=None):
            return f"""<item><title>{title or slug}</title><link>/innovation-and-ai/lab/{slug}</link>
                <description>{summary or 'Lead for ' + slug}</description>
                <pubDate>2026-02-{day:02}</pubDate></item>"""

        feed = ("<rss><channel>" + article("first") + article("extra") + article("wrong", "Other title")
                + article("stale", day=2) + article("duplicate") + article("duplicate", summary="Other lead")
                + article("second") + article("log", "Release Notes") + "</channel></rss>").encode()
        fresh = cards("first", "wrong", "stale", "duplicate", "second", "log")
        client = Mock(browser=False)
        client.get.side_effect = [sample(), fresh, feed, fresh]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            self.assertEqual(update(db, SOURCE, client, NOW).status, "baseline")
            result = update(db, SOURCE, client, NOW)
            self.assertEqual((result.status, result.new, result.review, result.revised), ("ok", 6, 0, 0))
            again = update(db, SOURCE, client, NOW)
            self.assertEqual((again.status, again.new, again.revised), ("ok", 0, 0))
            self.assertEqual([c.args[0] for c in client.get.call_args_list],
                             [SOURCE.url, SOURCE.url, SOURCE.lead_feed, SOURCE.url])
            self.assertEqual(db.execute("SELECT count(*) FROM entries").fetchone()[0], 7)
            body = render(db, [SOURCE], datetime(2026, 2, 1, 1, tzinfo=timezone.utc))
            for name in ("first", "second"):
                self.assertIn("Lead for " + name, body)
            for value in ("extra", "Lead for wrong", "Lead for stale", "Lead for duplicate",
                          "Other lead", "Lead for log"):
                self.assertNotIn(value, body)

    def test_access_stop_at_lead_feed_preserves_the_page_and_does_not_repeat(self):
        item = b"""<uni-flex-card headline="new" cta-url="/innovation-and-ai/new/"
                   data-ga4-analytics-lead-click='{"publish_date":"2026-02-01"}'></uni-flex-card>"""
        fresh = sample().replace(b"<main>", b"<main>" + item + item.replace(b"new", b"other"))
        client = Mock(browser=False)
        client.get.side_effect = [sample(), fresh, Restricted("stop", host="blog.google"), fresh]
        with TemporaryDirectory() as tmp, database(Path(tmp)) as db:
            update(db, SOURCE, client, NOW)
            result = update(db, SOURCE, client, NOW)
            self.assertEqual((result.status, result.new, client.get.call_count), ("partial", 2, 3))
            self.assertEqual(db.execute("SELECT host FROM access_stops").fetchone()[0], "blog.google")
            self.assertEqual(update(db, SOURCE, client, NOW).new, 0)
            self.assertEqual(client.get.call_count, 4)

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
