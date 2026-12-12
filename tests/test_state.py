from dataclasses import replace
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from my_ai_news.catalog import Selectors, Source
from my_ai_news.http import Restricted
from my_ai_news.state import database, update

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


class TestState(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)

    def test_version_date_corrections_do_not_store_details_or_hide_real_edits(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "muse-code")
        page = b"""<main><article><h2 id="a"><a href="#a">2.0.1</a></h2>
            <p><em>December 8, 2026</em></p><ul><li>First</li><li>Other detail</li></ul>
            </article></main>"""
        with database(self.path) as db:
            result = run(db, page, source)
            self.assertEqual(result.preview[0].version_body, "")
            corrected = page.replace(b"December 8", b"December 9")
            self.assertEqual(run(db, corrected, source).revised, 0)
            item = json.loads(db.execute("SELECT item FROM entries").fetchone()[0])
            self.assertEqual(item["published"], "2026-12-09")
            self.assertEqual(item["summary"], "First")
            self.assertNotIn("version_body", item)
            self.assertEqual(run(db, page.replace(b"Other", b"More"), source).revised, 1)
            for raw in db.execute("SELECT item, previous FROM changes").fetchone():
                self.assertNotIn("detail", raw)
                self.assertNotIn("version_body", raw)

    def test_new_product_tab_keeps_history_without_reporting_a_backlog(self):
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "antigravity-changelog")

        def tab(name, *cards):
            body = ""
            for title, day in cards:
                uid = f'data-release-key="{title}"' if title.startswith("model") else ""
                body += f"""<article class="release-entry" id="{name}-{title}" {uid}>
                    <h3 class="rn-headline">{title}</h3><time>{day}</time>
                    <p>Intro</p><ul><li>Details</li></ul></article>"""
            return f"""<button role="tab" id="tab-{name}" aria-controls="panel-{name}">{name}</button>
                <div role="tabpanel" id="panel-{name}" aria-labelledby="tab-{name}">
                <h2>{name}</h2>{body}</div>""".encode()

        old = ("base", "2025-12-01")
        shared = ("model-shared", "2026-01-01")
        app = tab("app", old, shared)
        cli = tab("cli", shared, ("model-old", "2026-01-15"), old, ("today", "2026-02-01"),
                  ("edge", "2026-01-31"), ("unknown", ""))
        with database(self.path) as db:
            self.assertEqual(run(db, tab("app", old), source).status, "baseline")
            added = run(db, app + cli, source)
            self.assertEqual((added.status, added.count, added.new, added.revised), ("ok", 7, 4, 0))
            titles = {row[0] for row in db.execute("SELECT json_extract(item, '$.title') FROM changes")}
            self.assertEqual(titles, {"model-shared", "today", "edge", "unknown"})
            self.assertIn("2 条", added.note)
            self.assertEqual(run(db, app + cli, source).new, 0)
            edited = cli.replace(b">base<", b">edited<")
            self.assertEqual(run(db, app + edited, source).revised, 1)

    def test_legacy_model_announcement_only_ignores_a_verified_tab_label_change(self):
        from hashlib import sha256
        from my_ai_news.catalog import load
        source = next(s for s in load() if s.id == "antigravity-changelog")
        data = b"""<button role="tab" id="tab" aria-controls="panel-cli">CLI</button>
            <div role="tabpanel" id="panel-cli" aria-labelledby="tab"><h2>CLI</h2>
            <article class="release-entry" id="launch" data-release-key="common">
             <h3 class="rn-headline">Model</h3><p>Intro</p>
            </article>
            <article class="release-entry" id="specific">
             <h3 class="rn-headline">Version</h3><p>Details</p><ul><li>Fix</li></ul>
            </article></div>"""
        with database(self.path) as db:
            self.assertEqual(run(db, data, source).count, 2)
            for old_parts, expected in [(["Intro"], 0), (["Intro", "More"], 1)]:
                with self.subTest(details=old_parts):
                    fields = ["Model", ["App"], "Intro", old_parts]
                    digest = sha256(json.dumps(fields).encode()).hexdigest()
                    db.execute("""UPDATE entries SET fingerprint=?,
                        item=json_set(item,'$.tags',json_array('App'),'$.content_hash',?)
                        WHERE key='id:common'""", (digest, digest))
                    updated = run(db, data, source)
                    self.assertEqual((updated.status, updated.new, updated.revised), ("ok", 0, expected))
            longer = data.replace(b"Intro", b"x" * 300)
            for body, count in [(longer, 1), (longer.replace(b"x</p>", b"y</p>"), 1)]:
                self.assertEqual(run(db, body, source).revised, count)
                self.assertEqual(run(db, body, source).revised, 0)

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
            self.assertNotIn("x" * 310, str(stored))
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

    def test_same_version_with_conflicting_links_does_not_advance_the_checkpoint(self):
        source = replace(SOURCE, identity="version")
        base = feed("1.1.0", "1.0.0")
        good = feed("1.2.0", "1.1.0", "1.0.0")
        duplicate = feed("1.2.0", "1.2.0", "1.1.0", "1.0.0")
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

    def test_folded_changes_upgrade_feed_only_history_and_detect_a_late_edit(self):
        from datetime import datetime
        from my_ai_news.report import render

        old = replace(SOURCE, identity="version", track_details=True)
        source = replace(old, version_archive="mintlify")
        rss = b"""<rss><channel><item><title>1.0.1</title><link>/#1-0-1</link>
            <pubDate>Sun, 01 Feb 2026 00:05:00 +0000</pubDate>
            <description>Added a setting</description></item></channel></rss>"""
        page = b"""<div id="content"><div class="update-container" id="1-0-1">
            <a href="#1-0-1"></a><span data-component-part="update-label">1.0.1</span>
            <div data-component-part="update-description">January 31, 2026</div>
            <div data-component-part="update-content"><ul><li>Added a setting</li></ul>
            <details><summary>Show 1 bug fix</summary><div><ul>
            <li>Fixed one thing<ul><li>Details</li></ul></li></ul></div></details>
            </div></div></div>"""
        changed = page.replace(b"Details", b"Correction")
        client = Mock()
        with database(self.path) as db:
            self.assertEqual(run(db, rss, old).status, "baseline")
            for body, status, revisions in [
                (page, "ok", 0),
                (page.replace(b"Show 1", b"Show 2"), "error", 0),
                (page.replace(b"#1-0-1", b"#1-0-2"), "error", 0),
                (changed, "ok", 1),
                (changed, "ok", 0),
            ]:
                client.get.side_effect = [rss, body]
                result = update(db, source, client, NOW)
                self.assertEqual((result.status, result.new, result.revised), (status, 0, revisions))
            message = render(db, [source], datetime.fromisoformat(NOW))
            self.assertIn("2026-02-01T00:05:00+00:00", message)
            self.assertIn("网页标注 2026-01-31", message)
            self.assertIn("网页共 2 项，折叠区含修复 1 项", message)
            self.assertIn("网页版本说明有修改", message)
            self.assertNotIn("Correction", db.execute("SELECT item FROM entries").fetchone()[0])
            self.assertEqual(db.execute("SELECT count(*) FROM changes").fetchone()[0], 1)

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

    def test_new_feed_channel_only_baselines_unambiguous_history(self):
        app = replace(SOURCE, rule="channels", feed="", channels={"App": "https://example.org/app"})
        both = replace(app, channels={"CLI": "https://example.org/cli", **app.channels})

        def dated(*names):
            data = feed(*names)
            for key in names:
                stamp = {"old": "2025-12-01", "edge": "2026-01-31", "next": "2026-02-01"}.get(key)
                if stamp:
                    data = data.replace(f"<title>{key}</title>".encode(),
                                        f"<title>{key}</title><date>{stamp}T00:00:00Z</date>".encode())
            return data

        cli = dated("next", "edge", "old", "unknown", "shared").replace(
            b"<title>shared</title>", b"<title>shared</title><date>2025-11-01</date><guid>cli</guid>")
        established = dated("shared", "a")
        client = Mock()
        client.get.side_effect = [dated("a"), cli, established, cli, established,
                                  cli.replace(b">old<", b">revised<"), established]
        with database(self.path) as db:
            self.assertEqual(update(db, app, client, NOW).status, "baseline")
            added = update(db, both, client, NOW)
            self.assertEqual((added.status, added.new, added.revised), ("ok", 4, 0))
            titles = {r[0] for r in db.execute("SELECT json_extract(item, '$.title') FROM changes")}
            self.assertEqual(titles, {"next", "edge", "unknown", "shared"})
            self.assertEqual(update(db, both, client, NOW).new, 0)
            self.assertEqual(update(db, both, client, NOW).revised, 1)

    def test_channel_catchup_keeps_history_and_counts_before_deduplication(self):
        source = replace(SOURCE, rule="channels", feed="", channels={
            "App": "https://example.org/app", "CLI": "https://example.org/cli",
        })
        for with_id in (True, False):
            def page(*names):
                data = feed(*names)
                if with_id:
                    for name in names:
                        marker = f"<title>{name}</title>".encode()
                        data = data.replace(marker, marker + f"<guid>{name}</guid>".encode())
                return data

            def more(*names):
                return page(*names).replace(b"<channel>", b'<channel><link rel="next" href="/more"/>')

            second = page("a", "b", "history")
            client = Mock()
            client.get.side_effect = [page("a", "b"), page("cli"), more("new", "a"), second, page("cli"),
                                      more("new"), second.replace(b">history</title>", b">edited</title>"),
                                      page("cli")]
            with self.subTest(with_id=with_id), database(self.path / str(with_id)) as db:
                update(db, source, client, NOW)
                caught_up = update(db, source, client, NOW)
                self.assertEqual((caught_up.count, caught_up.new), (5, 1))
                self.assertEqual(db.execute("SELECT link FROM changes").fetchone()[0], "https://example.org/new")
                totals = db.execute("SELECT scanned, duplicates, accepted FROM runs ORDER BY id DESC LIMIT 1")
                self.assertEqual(tuple(totals.fetchone()), (6, 1, 5))
                again = update(db, source, client, NOW)
                self.assertEqual((again.new, again.revised), (0, 1))

    def test_history_in_one_channel_cannot_hide_a_new_link_in_another(self):
        source = replace(SOURCE, rule="channels", feed="", channels={
            "App": "https://example.org/app", "CLI": "https://example.org/cli",
        })
        first = feed("a").replace(b"<channel>", b'<channel><link rel="next" href="/more"/>')
        client = Mock()
        client.get.side_effect = [feed("a", "b"), feed("cli"),
                                  first, feed("b", "shared"), feed("shared", "cli")]
        with database(self.path) as db:
            update(db, source, client, NOW)
            result = update(db, source, client, NOW)
            self.assertEqual((result.count, result.new), (4, 1))
            self.assertEqual(db.execute("SELECT link FROM changes").fetchone()[0], "https://example.org/shared")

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
            self.assertNotIn("another ending", db.execute("SELECT item FROM entries").fetchone()[0])
            self.assertEqual(run(db, feed("v1"), source).status, "error")
            self.assertEqual(run(db, edited, source).revised, 0)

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

    def test_shared_changelog_url_retains_new_days_and_late_edits(self):
        source = Source("log", "Lab", "Log", "https://example.org/releases", rule="daily",
                        selectors=Selectors(rows="//section", title="h2", date="h1"))

        def day(number, heading, body=""):
            return f"<section><h1>May {number}, 2026</h1><h2>{heading}</h2><p>{body}</p></section>".encode()

        original = day(1, "First", "a" * 600)
        yesterday = day(2, "Yesterday")
        with database(self.path) as db:
            run(db, yesterday + original, source)
            added = day(3, "New") + day(3, "Another")
            result = run(db, added + yesterday + original, source)
            self.assertEqual((result.new, result.revised), (1, 0))
            flip = day(3, "Another") + day(3, "New")
            self.assertEqual(run(db, flip + yesterday + original, source).revised, 0)
            updated = flip + day(3, "Extra") + yesterday + day(1, "First", "a" * 601)
            self.assertEqual(run(db, updated, source).revised, 2)
            retitled = run(db, updated.replace(b"Yesterday", b"Edited heading"), source)
            self.assertEqual((retitled.new, retitled.revised), (0, 1))
            self.assertEqual(db.execute("SELECT count(*) FROM entries").fetchone()[0], 3)
            self.assertEqual(run(db, day(33, "Bad date"), source).status, "error")
