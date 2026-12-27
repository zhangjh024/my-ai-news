from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock

from my_ai_news.catalog import Selectors, Source
from my_ai_news.http import CollectionError, Restricted
from my_ai_news.state import database, evidence, update

SOURCE = Source("a", "Lab", "News", "https://example.org", feed="https://example.org/feed", rule="feed")
OTHER = Source("b", "Lab", "Blog", "https://example.org", feed="https://example.org/feed2", rule="feed")
NOW = "2026-02-01T00:00:00+00:00"


def feed(*slugs):
    articles = "".join(f"<item><title>{s}</title><link>/{s}</link></item>" for s in slugs)
    return ("<rss><channel>" + articles + "</channel></rss>").encode()


def run(db, data, source=SOURCE):
    client = Mock()
    if isinstance(data, BaseException):
        client.get.side_effect = data
    else:
        client.get.return_value = data
    return update(db, source, client, NOW)


class TestResearchLead(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.db = self.enterContext(database(Path(directory)))
        self.source = replace(SOURCE, url="https://example.org/blog/", article_lead="google-research")
        self.client = Mock()

    def articles(self, *slugs):
        items = "".join(f"""<item><title>{s}</title><link>/blog/{s}/</link>
            <pubDate>2026-02-01</pubDate><description>Science</description>
            <category>Science</category></item>""" for s in (*slugs, "base"))
        return f"<rss><channel>{items}</channel></rss>".encode()

    def page(self, slug):
        return f"""<link rel="canonical" href="https://example.org/blog/{slug}/">
            <main><h1>{slug}</h1><div class="basic-hero--blog-detail__description">
            <p>February 1, 2026</p><p>Writer</p></div>
            <div class="blog-summary__summary"><p>Lead for <em>{slug}</em>.</p></div>
            <p>Not part of the excerpt</p></main>""".encode()

    def read(self, *responses):
        self.client.get.reset_mock()
        self.client.get.side_effect = responses
        return update(self.db, self.source, self.client, NOW)

    def test_new_only_same_article_and_no_reload_or_false_revision(self):
        from datetime import date
        from my_ai_news.report import published_on

        self.assertEqual(self.read(self.articles()).status, "baseline")
        self.client.get.assert_called_once_with(self.source.feed)
        fresh = self.articles("new")
        self.assertEqual(self.read(fresh, self.page("new")).new, 1)
        self.assertEqual(self.client.get.call_args.args[0], "https://example.org/blog/new/")
        again = self.read(fresh)
        self.assertEqual((again.new, again.revised, again.note), (0, 0, ""))
        self.client.get.assert_called_once_with(self.source.feed)
        text = published_on(self.db, [self.source], date(2026, 2, 1))
        self.assertIn("Lead for new.", text)
        self.assertEqual(text.count("Science"), 2)
        self.assertNotIn("Not part", text)
        self.assertNotIn("Writer", text)
        changed = self.read(fresh.replace(b">new<", b">New title<"))
        self.assertEqual(changed.revised, 1)
        self.assertNotIn("Lead for new.", published_on(self.db, [self.source], date(2026, 2, 1)))

    def test_missing_lead_does_not_drop_news_or_request_other_hosts(self):
        self.read(self.articles())
        fresh = self.articles("summary", "external", "one", "two", "three", "four")
        fresh = fresh.replace(b"/blog/external/", b"https://other.org/blog/external/")
        fresh = fresh.replace(b"<description>Science", b"<description>Useful", 1)
        result = self.read(fresh, self.page("other"), self.page("two").replace(b"February", b"May"),
                           CollectionError("timeout"))
        self.assertEqual((result.status, result.new), ("ok", 6))
        self.assertIn("5 篇", result.note)
        self.assertEqual([c.args[0] for c in self.client.get.call_args_list],
                         [self.source.feed, *(self.source.url + slug + "/" for slug in ("one", "two", "three"))])
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM entries WHERE json_extract(item,'$.article_lead')!=''").fetchone()[0], 0)

    def test_restriction_stops_immediately_records_host_and_keeps_public_feed(self):
        self.read(self.articles())
        rss = self.articles("one", "two")
        result = self.read(rss, Restricted("受限", host="example.org"))
        self.assertEqual((result.status, result.new, self.client.get.call_count), ("partial", 2, 2))
        self.assertIn("受限", result.note)
        self.assertEqual(self.db.execute("SELECT host FROM access_stops").fetchone()[0], "example.org")
        resumed = self.read(rss)
        self.assertEqual((resumed.status, resumed.new, resumed.revised), ("ok", 0, 0))
        self.client.get.assert_called_once_with(self.source.feed)

    def test_claude_matches_new_articles_against_one_index_without_opening_details(self):
        from datetime import date
        from my_ai_news.report import published_on

        def card(slug, lead, title=None, day="1"):
            return f"""<a href="/blog/{slug}"><span class="resource__meta">Feb {day}, 2026</span>
                <h3>{title or slug}</h3><p class="card__excerpt body">{lead}</p></a>"""

        self.source = replace(self.source, article_lead="claude-articles")
        self.read(self.articles())
        self.client.get.assert_called_once_with(self.source.feed)
        data = self.articles("one", "two", "other", "date", "ambiguous", "unsafe", "absent")
        html = ("<main>" + card("two", "Second") + card("one", "First <em>lead</em>") * 2
                + card("base", "Old") + card("other", "Wrong title", "renamed")
                + card("date", "Wrong day", day="2") + card("ambiguous", "Conflicting")
                + card("ambiguous", "Different") + card("unsafe", "Hidden<script>code</script>")
                + card("elsewhere", "Wrong link", "absent") + "</main>").encode()
        result = self.read(data, html)
        self.assertEqual((result.new, result.status), (7, "ok"))
        self.assertIn("5 篇", result.note)
        self.assertEqual([c.args[0] for c in self.client.get.call_args_list], [self.source.feed, self.source.url])
        again = self.read(data)
        self.client.get.assert_called_once_with(self.source.feed)
        self.assertEqual((again.new, again.revised), (0, 0))
        report = published_on(self.db, [self.source], date(2026, 2, 1))
        self.assertEqual(report.count("First lead"), 1)
        self.assertIn("Second", report)
        for text in ("Wrong", "Hidden", "Conflicting", "Different", "Old"):
            self.assertNotIn(text, report)

    def test_claude_missing_or_restricted_index_keeps_the_feed_and_does_not_retry(self):
        self.source = replace(self.source, article_lead="claude-articles")
        self.read(self.articles("previous"))
        for number, (response, expected) in enumerate([
            (CollectionError("timeout"), "ok"), (b"<main/>", "ok"),
            (Restricted("blocked", host="example.org"), "partial"),
        ]):
            with self.subTest(expected=expected):
                result = self.read(self.articles(f"one-{number}", f"two-{number}", "previous"), response)
                self.assertEqual((result.status, result.new, self.client.get.call_count), (expected, 2, 2))
                self.assertIn("2 篇", result.note)
        self.assertEqual(self.db.execute("SELECT host FROM access_stops").fetchone()[0], "example.org")


class TestState(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)

    def test_article_catchup_preserves_full_labels_and_compares_the_same_lead(self):
        from test_collect import SOURCE as news, listing

        def page(*keys):
            # The visible label is less specific than the embedded category.
            lead = b'<a class="news_above-link"><span><span><p>' + b"x" * 310 + b'</p></span></span></a>'
            label = b'<a class="category_link">science</a>'
            return listing(*keys, more=True).replace(b"</li>", lead + label + b"</li>")

        client = Mock(browser=True)
        with database(self.path) as db:
            first = page("a", "b")
            client.get.side_effect = [first]
            baseline = update(db, news, client, NOW)
            self.assertEqual(baseline.preview[0].summary, "x" * 280 + "…")
            second = page("e", "f")
            client.get.side_effect = [second, second + page("c", "d") + first]
            result = update(db, news, client, NOW)
            self.assertEqual((result.new, result.revised), (4, 0))
            stored = {k: json.loads(v) for k, v in db.execute("SELECT key, item FROM entries")}
            self.assertEqual(stored["id:a"]["tags"], ["Science"])
            self.assertEqual(stored["id:c"]["summary"], baseline.preview[0].summary)
            self.assertEqual(stored["id:c"]["full_lead"], "x" * 310)
            third = page("g", "h")
            corrected = first.replace(b"x</p>", b"y</p>", 1)
            client.get.side_effect = [third, third + second + corrected]
            result = update(db, news, client, NOW)
            self.assertEqual((result.new, result.revised), (2, 1))
            self.assertEqual(db.execute("SELECT key FROM changes WHERE kind='revised'").fetchone()[0], "id:a")

    def test_restart_reorder_title_edit_and_one_new_item(self):
        with database(self.path) as db:
            result = run(db, feed("x", "y"))
            self.assertEqual((result.status, result.new, len(result.preview)), ("baseline", 0, 2))
        with database(self.path) as db:
            self.assertEqual(run(db, feed("y", "x")).new, 0)
            data = feed("z", "y", "x").replace(b">y<", b">edited<")
            result = run(db, data)
            self.assertEqual((result.new, result.revised), (1, 1))
            self.assertEqual(run(db, data).new, 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM changes").fetchone()[0], 2)

    def test_same_guid_with_conflicting_links_does_not_advance_the_checkpoint(self):
        source = SOURCE
        base = feed("1.1.0", "1.0.0")
        title, stable = b"<title>1.2.0", b"<guid>article</guid><title>1.2.0"
        good = feed("1.2.0", "1.1.0", "1.0.0").replace(title, stable)
        duplicate = feed("1.2.0", "1.2.0", "1.1.0", "1.0.0").replace(title, stable)
        with database(self.path) as db:
            run(db, base, source)
            broken = duplicate.replace(b"/1.2.0<", b"/1.2.0#other<", 1)
            result = run(db, broken, source)
            self.assertEqual(result.status, "error")
            self.assertIn("多个原文地址", result.note)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM entries").fetchone()[0], 2)
            self.assertEqual(run(db, good, source).new, 1)
            tracked = duplicate.replace(b"/1.2.0<", b"/1.2.0?utm_source=copy<", 1)
            result = run(db, tracked, source)
            self.assertEqual((result.status, result.new, result.revised), ("ok", 0, 0))

    def test_partial_failure_keeps_checkpoint_and_other_source(self):
        with database(self.path) as db:
            run(db, feed("x", "y"))
            for data in [feed("z", "w"), feed(), Restricted("stopped")]:
                self.assertEqual(run(db, data).status, "error")
            self.assertEqual(run(db, feed("a"), OTHER).status, "baseline")
            self.assertEqual(run(db, feed("z", "y", "x")).new, 1)

    def test_pagination_does_not_announce_extra_history_past_the_old_page(self):
        client = Mock()
        first = feed("new", "a").replace(b"<channel>", b'<channel><link rel="next" href="/page2"/>')
        client.get.side_effect = [first, feed("b", "archive")]
        with database(self.path) as db:
            run(db, feed("a", "b"))
            caught_up = update(db, SOURCE, client, NOW)
            self.assertEqual((caught_up.count, caught_up.new), (4, 1))
            self.assertEqual(db.execute("SELECT link FROM changes").fetchone()[0], "https://example.org/new")
            self.assertEqual(run(db, feed("new", "a")).new, 0)

    def test_pagination_still_reports_edits_to_already_known_history(self):
        client = Mock()
        first = feed("new", "a").replace(b"<channel>", b'<channel><link rel="next" href="/page2"/>')
        client.get.side_effect = [first, feed("b", "archive").replace(b">archive<", b">changed<")]
        with database(self.path) as db:
            run(db, feed("a", "b", "archive"))
            run(db, feed("a", "b"))
            caught_up = update(db, SOURCE, client, NOW)
            self.assertEqual((caught_up.new, caught_up.revised), (1, 1))

    def test_migrating_an_image_caption_is_quiet_but_article_edits_still_count(self):
        from my_ai_news.items import Item
        data = b"""<rss xmlns:m="http://search.yahoo.com/mrss/"><channel><item>
            <title>News</title><link>/one</link><m:description>Photo</m:description>
            <description>New product</description></item></channel></rss>"""
        old = Item("News", "https://example.org/one", summary="Photo")
        with database(self.path) as db:
            run(db, data)
            db.execute("UPDATE entries SET item=json_remove(json_set(item,'$.summary','Photo'),"
                       "'$.legacy_caption_hash'), fingerprint=?", (old.fingerprint,))
            result = run(db, data)
            self.assertEqual((result.status, result.new, result.revised), ("ok", 0, 0))
            current = db.execute("SELECT item FROM entries").fetchone()[0]
            self.assertIn("New product", current)
            self.assertNotIn("Photo", current)
            self.assertEqual(run(db, data.replace(b"Photo", b"Other image")).revised, 0)
            self.assertEqual(run(db, data.replace(b"New product", b"Other product")).revised, 1)
            self.assertEqual(run(db, data.replace(b"New product", b"Photo")).revised, 1)
            self.assertEqual(run(db, data).revised, 1)

    def test_improved_excerpts_do_not_report_an_old_version_as_edited(self):
        base = b"""<rss xmlns:c="urn:test"><channel><item>
            <title>Release 1.2.3</title><link>/version</link><description>1.2.3</description>
            </item></channel></rss>"""
        details = base.replace(b"</item>", b"<c:encoded>New features</c:encoded></item>")
        with database(self.path) as db:
            run(db, base)
            db.execute("UPDATE entries SET item=json_remove(item, '$.short_summary')")
            self.assertEqual(run(db, details).revised, 0)
            self.assertEqual(run(db, details.replace(b"features", b"changes")).revised, 1)
            run(db, base, OTHER)
            self.assertEqual(run(db, details, OTHER).revised, 1)

    def test_long_release_notes_migrate_then_detect_changes_beyond_the_excerpt(self):
        source = replace(SOURCE, track_details=True)
        data = feed("v1").replace(b"</item>", b"<description>" + b"a" * 350 +
                                  b" tail</description></item>")
        with database(self.path) as db:
            run(db, data)
            self.assertEqual(run(db, data, source).revised, 0)
            self.assertEqual(run(db, data.replace(b" tail", b"  tail"), source).revised, 0)
            edited = data.replace(b"tail", b"another ending")
            change = run(db, edited, source)
            self.assertEqual((change.status, change.new, change.revised), ("ok", 0, 1))
            self.assertEqual(run(db, edited, source).revised, 0)
            item = json.loads(db.execute("SELECT item FROM entries").fetchone()[0])
            self.assertNotIn("another ending", item["summary"])
            self.assertTrue(item["full_lead"].endswith("another ending"))
            self.assertEqual(run(db, feed("v1"), source).status, "error")
            self.assertEqual(run(db, edited, source).revised, 0)

    def test_full_lead_fills_old_entries_without_a_revision(self):
        def body(text):
            return feed("a", "b").replace(b"</item>", f"<description>{text}</description></item>".encode())

        def stored(db):
            return json.loads(db.execute("SELECT item FROM entries WHERE key LIKE '%/a'").fetchone()[0])

        with database(self.path) as db:
            run(db, body("a" * 300 + " first"))
            db.execute("UPDATE entries SET item=json_remove(item, '$.full_lead')")
            self.assertEqual(run(db, body("a" * 300 + " first")).revised, 0)
            self.assertTrue(stored(db)["full_lead"].endswith(" first"))
            # The screening sees the new ending. The report has nothing visible to show for it.
            self.assertEqual(run(db, body("a" * 300 + " second")).revised, 0)
            self.assertTrue(stored(db)["full_lead"].endswith(" second"))
            self.assertEqual(run(db, body("b" * 300)).revised, 2)

    def test_relaxed_rules_do_not_report_old_articles(self):
        strict = replace(SOURCE, exclude=("Customers",))

        def page(*rows):
            return ("<rss><channel>" + "".join(
                f"<item><title>{s}</title><link>/{s}</link><pubDate>{day}</pubDate><category>{tag}</category></item>"
                for s, day, tag in rows) + "</channel></rss>").encode()

        old = [("c", "2026-01-31", "News"), ("story", "2026-01-30", "Customers"), ("b", "2026-01-29", "News"),
               ("ancient", "2025-05-01", "Customers"), ("a", "2025-04-01", "News")]
        recent = [("late", "2026-02-02", "Customers"), *old]
        for upgraded in (True, False):
            with self.subTest(upgraded=upgraded), TemporaryDirectory() as folder, database(Path(folder)) as db:
                def check(rows, source, now):
                    client = Mock()
                    client.get.return_value = page(*rows)
                    return update(db, source, client, now)

                self.assertEqual(check(old, strict, NOW).count, 3)
                self.assertEqual(check(recent, strict, "2026-02-03T00:00:00+00:00").new, 0)
                if upgraded:  # Checks made by earlier versions did not record their rules.
                    db.execute("UPDATE runs SET filters=NULL")
                later = "2026-02-04T00:00:00+00:00"
                result = check([("fresh", "2026-02-04", "Customers"), *recent], SOURCE, later)
                self.assertEqual((result.status, result.count, result.new, result.revised), ("ok", 7, 1, 0))
                seen = {k.rpartition("/")[2]: v for k, v in db.execute("SELECT key,first_seen FROM entries")}
                # Articles older than the first import join it. The others were first accepted just now.
                self.assertEqual({k for k, v in seen.items() if v == NOW}, {"a", "b", "c", "story", "ancient"})
                self.assertEqual({k for k, v in seen.items() if v == later}, {"late", "fresh"})
                # With unchanged rules, an article added further down the list is still news.
                again = [("fresh", "2026-02-04", "Customers"), *recent[:-1], ("backdated", "2025-04-02", "News"), recent[-1]]
                self.assertEqual(check(again, SOURCE, "2026-02-05T00:00:00+00:00").new, 1)

    def test_enabling_detail_tracking_does_not_hide_visible_edits(self):
        source = replace(SOURCE, track_details=True)
        data = feed("v1").replace(b"</item>", b"<description>First</description></item>")
        with database(self.path) as db:
            run(db, data)
            self.assertEqual(run(db, data.replace(b"First", b"Changed"), source).revised, 1)

    def test_new_link_seen_on_two_sites_retains_both_attributions(self):
        with database(self.path) as db:
            run(db, feed("a"))
            run(db, feed("b"), OTHER)
            self.assertEqual(run(db, feed("c", "a")).new, 1)
            self.assertEqual(run(db, feed("c", "b"), OTHER).new, 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM entries WHERE link LIKE '%/c'").fetchone()[0], 2)

    def test_later_baseline_does_not_swallow_a_fresh_article(self):
        from datetime import datetime
        from my_ai_news.report import render, save

        def response(stamp):
            return feed("shared", "base").replace(
                b"</title>", f"</title><pubDate>{stamp}</pubDate>".encode(), 1
            )

        published = "2026-02-01T01:00:00Z"
        second = "2026-02-01T02:00:00+00:00"
        for left, right, reported, count in [
            (published, "2026-02-01", False, 1), ("", published, False, 1),
            (published, "2026-01-31T20:00:00-05:00", False, 1),
            (published, "2026-02-01T01:30:00Z", False, 0), ("", "2026-02-01", False, 0),
            (published, "2026-01-01", False, 0), (published, "2026-01", False, 0),
            (NOW, "", False, 0), ("2026-02-01T03:00:00Z", "", False, 0),
            (published, published, True, 0),
        ]:
            with self.subTest(left=left, right=right, reported=reported), TemporaryDirectory() as path, \
                    database(Path(path)) as db:
                client = Mock()
                client.get.return_value = feed("base")
                update(db, SOURCE, client, NOW)
                client.get.return_value = response(right)
                self.assertEqual(update(db, OTHER, client, second).new, 0)
                if reported:
                    save(db, [SOURCE, OTHER], Path(path), datetime.fromisoformat(second))
                client.get.return_value = response(left)
                self.assertEqual(update(db, SOURCE, client, second).new, count)
                self.assertEqual(update(db, SOURCE, client, second).new, 0)
                self.assertEqual(db.execute("SELECT count(*) FROM changes").fetchone()[0], count)
                if count:
                    text = render(db, [SOURCE, OTHER], datetime.fromisoformat(second))
                    self.assertEqual(text.count("[shared]"), 1)
                    self.assertIn("[shared]", text.split("## 首次接入预览")[0])
                    self.assertIn(SOURCE.label, text)
                    self.assertIn(OTHER.label, text)

    def test_reordered_papers_are_only_reviewed_the_first_time_they_surface(self):
        source = Source("papers", "Lab", "Papers", "https://example.org/pubs/",
                        rule="html", review_only=True,
                        selectors=Selectors(rows="//a", title=".", href="@href"))

        def papers(*labels):
            return "".join(f'<a href="/{key}">{key}</a>' for key in labels).encode()

        with database(self.path) as db:
            first = papers("a", "b", "c", "d")
            second = papers("b", "a", "e", "f")
            self.assertEqual(run(db, first, source).review, 0)
            changed = run(db, second, source)
            self.assertEqual((changed.new, changed.review), (0, 2))
            self.assertEqual(run(db, first, source).review, 0)
            self.assertEqual(run(db, second, source).review, 0)

    def test_interrupted_commit_does_not_advance_history(self):
        with database(self.path) as db:
            run(db, feed("x"))
            db.execute("""CREATE TRIGGER fail BEFORE INSERT ON entries
                        WHEN NEW.link LIKE '%/y' BEGIN SELECT RAISE(ABORT, 'test'); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                run(db, feed("new", "y", "x"))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM changes").fetchone()[0], 0)
            db.execute("DROP TRIGGER fail")
        with database(self.path) as db:
            self.assertEqual(db.execute("SELECT status FROM runs ORDER BY id DESC").fetchone()[0], "error")
            self.assertEqual(run(db, feed("new", "y", "x")).new, 2)

    def test_cannot_race_another_writer(self):
        with database(self.path):
            with self.assertRaises(OSError), database(self.path):
                pass

    def test_body_during_fetch_leaves_the_collector_and_checkpoint_alone(self):
        with self.assertRaises(sqlite3.OperationalError), evidence(self.path):
            pass
        self.assertFalse((self.path / "news.sqlite3").exists())
        with database(self.path) as db:
            with db:
                db.execute("INSERT INTO runs(source,observed,status) VALUES ('a',?,'running')", (NOW,))
            with evidence(self.path, "CREATE TABLE proof (material TEXT)") as other:
                self.assertTrue(other.in_transaction)
                other.execute("INSERT INTO proof VALUES ('digest')")
            self.assertEqual(db.execute("SELECT * FROM proof").fetchone()[0], "digest")
            self.assertEqual(db.execute("SELECT status FROM runs").fetchone()[0], "running")
            with self.assertRaises(OSError), database(self.path):
                pass

    def test_saving_evidence_waits_for_a_real_transaction_and_rolls_back_bad_foreign_keys(self):
        started = Event()

        def write():
            started.set()
            with evidence(self.path, "CREATE TABLE proof (run INTEGER REFERENCES runs(id))") as other:
                other.execute("INSERT INTO proof VALUES (1)")

        with ThreadPoolExecutor(1) as pool, database(self.path) as db:
            with db:
                db.execute("INSERT INTO runs(source,observed,status) VALUES ('a',?,'ok')", (NOW,))
                job = pool.submit(write)
                self.assertTrue(started.wait(2))
                self.assertFalse(job.done())
            job.result(timeout=3)
            with self.assertRaises(sqlite3.IntegrityError), evidence(self.path) as other:
                other.executemany("INSERT INTO proof VALUES (?)", [(1,), (2,)])
            self.assertEqual(db.execute("SELECT count(*) FROM proof").fetchone()[0], 1)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
