from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news.http import Restricted
from my_ai_news.report import render, save, status
from my_ai_news.state import database
from test_state import feed, run, SOURCE, OTHER

TODAY = datetime(2026, 2, 1, 8, tzinfo=timezone.utc)
TOMORROW = TODAY + timedelta(days=1)


class TestDigest(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.db = self.enterContext(database(self.path))
        self.sources = [SOURCE, OTHER]

    def test_review_discovery_time_is_stable_and_never_used_as_publication_time(self):
        from unittest.mock import Mock
        from my_ai_news.catalog import Selectors, Source
        from my_ai_news.report import published_on
        from my_ai_news.state import update

        source = Source("papers", "Lab", "Papers", "https://example.org/pubs/",
                        rule="html", review_only=True,
                        selectors=Selectors(rows="//a", title=".", href="@href"))
        client = Mock()

        def read(when, title=""):
            listing = '<a href="/base">Base</a>'
            if title:
                listing += f'<a href="/paper">{title}</a>'
            client.get.return_value = listing.encode()
            return update(self.db, source, client, when.isoformat())

        read(TODAY)
        save(self.db, [source], self.path, TODAY)
        seen = TODAY.replace(hour=23, minute=59, second=20)
        self.assertEqual(read(seen, "Paper").review, 1)
        self.assertEqual(read(TOMORROW, "Paper").review, 0)
        first = render(self.db, [source], TOMORROW)
        self.assertIn("待核对 **1**", first)
        self.assertIn(f"日期未知 · 本机首次发现 {seen.isoformat()}", first)
        self.assertNotIn("[Paper]", published_on(self.db, [source], seen.date()))
        path = save(self.db, [source], self.path, TOMORROW)
        later = TOMORROW + timedelta(days=1)
        self.assertEqual(read(later, "Corrected").review, 1)
        changed = render(self.db, [source], later)
        self.assertIn("[Corrected]", changed)
        self.assertIn(f"本机首次发现 {seen.isoformat()}", changed)
        self.assertIn("原标题为「Paper」", changed)
        self.assertEqual(path.read_text(), first)

    def test_policy_page_reports_changed_targets_without_downloading_them(self):
        from unittest.mock import Mock
        from my_ai_news.catalog import load
        from my_ai_news.state import update

        source = next(s for s in load() if s.id == "anthropic-rsp")
        page = b"""<main><h2>Older table</h2><a href="/ignored">Report</a>
          <h3 id="jan-1-2026">Jan 1, 2026</h3><p>Summary</p>
          <p>See <a href="/a">here</a> and <a href="/b">here</a>.</p>
          <h3 id="dec-1-2025">Dec 1, 2025</h3><p>Other</p></main>"""
        self.assertEqual(run(self.db, page, source).status, "baseline")
        with self.db:
            self.db.execute("""UPDATE entries SET fingerprint=json_extract(item,'$.content_hash'),
                               item=json_remove(item,'$.reference_hash')""")
        self.assertEqual(run(self.db, page, source).revised, 0)
        cosmetic = page.replace(b'"/ignored"', b'"/elsewhere"').replace(
            b'"/a"', b'"https://www.anthropic.com/a/?utm_source=campaign"')
        self.assertEqual(run(self.db, cosmetic, source).revised, 0)
        changed = page.replace(b'"/a"', b'"/b"').replace(b'"/b">here</a>.', b'"/a">here</a>.')
        client = Mock()
        client.get.return_value = changed
        result = update(self.db, source, client, TODAY.isoformat())
        client.get.assert_called_once_with(source.url)
        self.assertEqual((result.revised, result.new), (1, 0))
        self.assertEqual(run(self.db, changed, source).revised, 0)
        report = render(self.db, [source], TODAY)
        self.assertIn("引用链接有变化", report)
        self.assertNotIn("完整内容有修改", report)
        self.assertEqual(run(self.db, page.replace(b' href="/a"', b''), source).revised, 1)
        self.assertEqual(run(self.db, page, source).revised, 1)
        self.assertNotIn("引用链接有变化", render(self.db, [source], TODAY))

    def test_retired_history_stays_in_original_only_and_cannot_hide_real_news(self):
        from my_ai_news.report import published_on, saved_copy
        from my_ai_news.state import read_database

        def dated(*names):
            return feed(*names).replace(b"</item>", b"<pubDate>2026-02-01</pubDate></item>")

        run(self.db, feed("base"))
        run(self.db, dated("old"), OTHER)
        original = save(self.db, self.sources, self.path, TODAY)
        archived = original.read_text()
        self.assertIn("[old]", archived)
        run(self.db, dated("shared", "pending", "old"), OTHER)
        # Model an older database, including an undelivered change whose URL
        # will later appear in the blog. The current collector rejects this ID.
        with self.db:
            for table in ("entries", "runs", "changes"):
                self.db.execute(f"UPDATE {table} SET source='claude-code' WHERE source=?", (OTHER.id,))
        self.assertEqual(run(self.db, dated("shared", "base")).new, 1)
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM entries WHERE source='claude-code'").fetchone()[0], 3)
        with read_database(self.path) as db:
            current = render(db, [SOURCE], TOMORROW)
            review = published_on(db, [SOURCE], TODAY.date())
            self.assertEqual(saved_copy(db, TODAY.date()), archived)
        self.assertEqual(current, save(self.db, [SOURCE], self.path, TOMORROW).read_text())
        self.assertEqual(archived, original.read_text())
        for body in (current, review):
            self.assertEqual(body.count("[shared]"), 1)
            for hidden in ("[pending]", "[old]", "claude-code"):
                self.assertNotIn(hidden, body)

    def test_old_log_cannot_supply_baseline_date_or_attribution_for_another_source(self):
        from my_ai_news.report import published_on

        run(self.db, feed("shared"))
        run(self.db, feed("shared", "old").replace(
            b"</item>", b"<pubDate>2026-02-01</pubDate></item>"), OTHER)
        with self.db:
            self.db.execute("UPDATE runs SET source='openai-api' WHERE source=?", (OTHER.id,))
            self.db.execute("UPDATE entries SET source='openai-api' WHERE source=?", (OTHER.id,))
        text = render(self.db, [SOURCE], TODAY)
        self.assertIn("[shared]", text)
        self.assertIn("日期未知", text)
        self.assertNotIn("openai-api", text)
        self.assertNotIn("[old]", text)
        self.assertIn("**0** 条", published_on(self.db, [SOURCE], TODAY.date()))

    def test_legacy_mixed_feed_drops_only_log_items_and_edits(self):
        from my_ai_news.report import published_on

        run(self.db, feed("seed"))
        run(self.db, feed("post", "patch", "seed"))
        with self.db:
            for table in ("entries", "changes"):
                self.db.execute(f"""UPDATE {table} SET item=json_set(item,'$.published','2026-02-01',
                    '$.title',CASE WHEN link LIKE '%/post' THEN 'Introducing Tool 2.0'
                                   ELSE 'Tool Release Notes' END)""")
        for body in (render(self.db, self.sources, TODAY),
                     published_on(self.db, self.sources, TODAY.date())):
            self.assertEqual(body.count("[Introducing Tool 2.0]"), 1)
            self.assertNotIn("Release Notes", body)
            self.assertNotIn("/patch", body)
            self.assertNotIn("/seed", body)

    def test_old_article_payload_still_supports_reverted_edit_detection(self):
        run(self.db, feed("post"))
        with self.db:
            self.db.execute("""UPDATE entries SET item=json_set(item,
                '$.other_headings', json('[]'), '$.subsection', '', '$.page_hash', '')""")
        run(self.db, feed("post").replace(b">post<", b">New title<"))
        run(self.db, feed("post"))
        text = render(self.db, self.sources, TODAY)
        self.assertIn("恢复到本期首次修订前", text)
        self.assertIn("[post]", text)

    def test_marks_revision_that_is_not_visible_in_the_excerpt(self):
        from dataclasses import replace

        log = replace(SOURCE, track_details=True)
        data = feed("v1").replace(b"</item>", b"<description>" + b"a" * 300 +
                                  b" ending</description></item>")
        run(self.db, data, log)
        run(self.db, data.replace(b"ending", b"replacement"), log)
        text = render(self.db, [log], TODAY)
        self.assertIn("修订 **1**", text)
        self.assertIn("摘录未变", text)
        self.assertNotIn("replacement", text)

    def test_reverted_edit_is_visible_once_without_hiding_changes_beyond_the_excerpt(self):
        from dataclasses import replace

        log = replace(SOURCE, track_details=True)
        data = feed("v1").replace(b"</item>", b"<description>" + b"a" * 300 +
                                  b" ending</description></item>")
        run(self.db, data, log)
        run(self.db, data.replace(b"ending", b"first edit"), log)
        run(self.db, data.replace(b"ending", b"second edit"), log)
        changed = render(self.db, [log], TODAY)
        self.assertIn("摘录未变", changed)
        self.assertNotIn("已恢复到", changed)

        run(self.db, data, log)
        report = save(self.db, [log], self.path, TODAY).read_text()
        self.assertIn("修订 **1**", report)
        self.assertIn("已恢复到", report)
        self.assertNotIn("摘录未变", report)
        self.assertNotIn("已恢复到", render(self.db, [log], TOMORROW))

    def test_new_item_reverting_to_its_initial_title_stays_new(self):
        run(self.db, feed("base"))
        latest = feed("new", "base")
        run(self.db, latest)
        run(self.db, latest.replace(b">new<", b">edited<"))
        run(self.db, latest)
        report = render(self.db, self.sources, TODAY)
        self.assertIn("新增 **1**", report)
        self.assertIn("修订 **0**", report)
        self.assertNotIn("已恢复到", report)

    def test_report_preview_and_same_day_retry_do_not_lose_news(self):
        run(self.db, feed("base"))
        first = render(self.db, self.sources, TODAY)
        self.assertIn("首次接入预览", first)
        self.assertIn("新增 **0**", first)
        run(self.db, feed("new", "base"))
        path = save(self.db, self.sources, self.path, TODAY)
        self.assertIn("新增 **1**", path.read_text())
        run(self.db, feed("later", "new", "base"))
        self.assertEqual(save(self.db, self.sources, self.path, TODAY), path)
        self.assertNotIn("[later]", path.read_text())
        next_day = save(self.db, self.sources, self.path, TOMORROW).read_text()
        self.assertIn("[later]", next_day)
        self.assertNotIn("[new]", next_day)

    def test_recovery_after_an_earlier_edition_is_reported_once(self):
        run(self.db, feed("base"))
        run(self.db, Restricted("验证页"))
        run(self.db, Restricted("验证页"), OTHER)
        first = save(self.db, self.sources, self.path, TODAY)
        self.assertIn("失败 2 个", first.read_text())
        run(self.db, feed("later", "base"))
        run(self.db, feed("later", "base"))
        second = save(self.db, self.sources, self.path, TOMORROW).read_text()
        self.assertIn("新增 **1**", second)
        self.assertIn("曾失败，已恢复 · Lab · News", second)
        self.assertNotIn("已恢复 · Lab · Blog", second)
        self.assertNotIn("已恢复", first.read_text())
        run(self.db, feed("later", "base"))
        self.assertNotIn("已恢复", render(self.db, self.sources, TOMORROW + timedelta(days=1)))

    def test_same_day_recovery_uses_saved_text_and_keeps_later_news(self):
        run(self.db, feed("base"))
        run(self.db, feed("new", "base"))
        path = save(self.db, self.sources, self.path, TODAY)
        first = path.read_bytes()
        marker = tuple(self.db.execute("SELECT * FROM reports").fetchone())
        run(self.db, feed("later", "new", "base"))
        path.unlink()
        path.parent.rmdir()
        self.assertEqual(save(self.db, [], self.path, TODAY), path)
        self.assertEqual(path.read_bytes(), first)
        self.assertEqual(tuple(self.db.execute("SELECT * FROM reports").fetchone()), marker)
        self.assertIn("[later]", render(self.db, self.sources, TOMORROW))
        path.write_text("local annotation")
        save(self.db, self.sources, self.path, TODAY)
        self.assertEqual(path.read_text(), "local annotation")

    def test_unregistered_file_is_never_overwritten_by_a_different_digest(self):
        run(self.db, feed("base"))
        path = self.path / "reports" / "2026-02-01.md"
        path.parent.mkdir()
        path.write_text("private")
        with self.assertRaisesRegex(OSError, "已有"):
            save(self.db, self.sources, self.path, TODAY)
        self.assertEqual(path.read_text(), "private")
        self.assertEqual(self.db.execute("SELECT count(*) FROM reports").fetchone()[0], 0)
        # After interruption, an identical file can be registered without rewriting it.
        path.write_text(render(self.db, self.sources, TODAY))
        inode = path.stat().st_ino
        self.assertEqual(save(self.db, self.sources, self.path, TODAY).stat().st_ino, inode)

    def test_missing_legacy_digest_cannot_be_reconstructed_from_new_records(self):
        run(self.db, feed("base"))
        with self.db:
            self.db.execute("INSERT INTO reports VALUES (?, ?, ?, ?)",
                            ("2026-02-01", TODAY.isoformat(), 1, "reports/2026-02-01.md"))
        run(self.db, feed("later", "base"))
        with self.assertRaisesRegex(OSError, "没有.*副本"):
            save(self.db, self.sources, self.path, TODAY)
        self.assertFalse((self.path / "reports").exists())
        self.assertIn("[later]", render(self.db, self.sources, TOMORROW))

    def test_original_link_once_and_latest_title(self):
        run(self.db, feed("a"))
        run(self.db, feed("b"), OTHER)
        run(self.db, feed("new", "a"))
        run(self.db, feed("new", "b"), OTHER)
        run(self.db, feed("new", "a").replace(b">new<", b">corrected<"))
        text = render(self.db, self.sources, TODAY)
        self.assertIn("新增 **1**", text)
        self.assertIn("Lab · News · Lab · Blog", text)
        self.assertIn("[corrected]", text)
        self.assertNotIn("[new]", text)
        self.assertEqual(text.count("[corrected]"), 1)

    def test_same_original_once_in_initial_preview_and_revisions(self):
        for source in self.sources:
            run(self.db, feed("common"), source)
        first = render(self.db, self.sources, TODAY)
        self.assertEqual(first.count("[common]"), 1)
        self.assertIn("Lab · News · Lab · Blog", first)
        for source in self.sources:
            run(self.db, feed("common").replace(b">common<", b">revised<"), source)
        text = render(self.db, self.sources, TODAY)
        self.assertEqual(text.count("[revised]"), 1)
        self.assertIn("修订 **1**", text)
        self.assertNotIn("首次接入预览", text)
        self.assertIn("Lab · News · Lab · Blog", text)

    def test_classification_only_revisions_show_the_original_labels(self):
        page = feed("item", "other").replace(
            b"</item>", b"<category>[Old]</category><category>Product</category>"
            b"<description>Excerpt</description></item>", 1)
        run(self.db, page)
        save(self.db, self.sources, self.path, TODAY)
        run(self.db, page.replace(b"[Old]", b"Intermediate"))
        run(self.db, page.replace(b"[Old]", b"New"))
        before = self.db.total_changes
        text = render(self.db, self.sources, TOMORROW)
        self.assertEqual(self.db.total_changes, before)
        self.assertIn("修订 **1**", text)
        self.assertIn("New · Product", text)
        self.assertIn("修订中有 **1** 条只观察到分类变化", text)
        self.assertIn(r"采集到的字段中，只有分类变化。原分类为「\[Old\]、Product」", text)
        self.assertNotIn("Intermediate", text)
        self.assertEqual(text.count("Excerpt"), 1)
        run(self.db, page.replace(b"[Old]", b"New").replace(b"Excerpt", b"Revised"))
        mixed = render(self.db, self.sources, TOMORROW)
        self.assertNotIn("只有分类变化", mixed)
        self.assertNotIn("只观察到分类变化", mixed)
        self.assertIn("Revised", mixed)
        run(self.db, page)
        reverted = render(self.db, self.sources, TOMORROW)
        self.assertNotIn("只有分类变化", reverted)
        self.assertIn("已恢复", reverted)

    def test_added_classification_is_not_an_article_rewrite(self):
        run(self.db, feed("item"))
        save(self.db, self.sources, self.path, TODAY)
        run(self.db, feed("item").replace(b"</item>", b"<category>AI</category></item>"))
        text = render(self.db, self.sources, TOMORROW)
        self.assertIn("只有分类变化。此前未标分类", text)
        self.assertIn("修订 **1**", text)

    def test_same_original_keeps_categories_and_a_single_unambiguous_lead(self):
        from my_ai_news.report import published_on

        listing = feed("item", "base").replace(
            b"</item>", b"<pubDate>2026-02-01T10:00:00Z</pubDate><category>AI</category></item>", 1)
        other = listing.replace(b"Z</pubDate>", b"+00:00</pubDate>").replace(
            b"</category>", b"</category><category>Research</category><description>One lead</description>", 1)
        for s in self.sources:
            run(self.db, feed("base"), s)
        run(self.db, listing)
        run(self.db, other, OTHER)
        before = self.db.total_changes
        for text in (render(self.db, self.sources, TODAY),
                     published_on(self.db, self.sources, TODAY.date())):
            self.assertEqual(text.count("[item]"), 1)
            self.assertIn(" · AI · Research", text)
            self.assertEqual(text.count("One lead"), 1)
        self.assertEqual(self.db.total_changes, before)
        save(self.db, self.sources, self.path, TODAY)
        run(self.db, other.replace(b"One lead", b"Changed lead"), OTHER)
        revision = render(self.db, self.sources, TOMORROW)
        self.assertIn("Changed lead", revision)
        self.assertNotIn("One lead", revision)
        self.assertIn("修订 **1**", revision)

    def test_preview_does_not_borrow_ambiguous_or_unrelated_excerpts(self):
        from dataclasses import replace
        from my_ai_news.report import published_on

        sources = [*self.sources, replace(OTHER, id="c", name="Archive")]
        page = feed("common").replace(b"</item>", b"<pubDate>2026-02-01</pubDate></item>")
        for source, summary in zip(sources, ("", "One", "Another")):
            data = page.replace(b"</item>", f"<description>{summary}</description></item>".encode())
            run(self.db, data, source)
        for text in (render(self.db, sources, TODAY), published_on(self.db, sources, TODAY.date())):
            self.assertNotIn("  - One", text)
            self.assertNotIn("  - Another", text)
        run(self.db, data.replace(b"Another", b"One"), sources[2])
        self.assertIn("  - One", published_on(self.db, sources, TODAY.date()))
        run(self.db, data.replace(b">common<", b">Other<"), sources[2])
        run(self.db, data.replace(b"2026-02-01", b"2026-02-02"), OTHER)
        self.assertNotIn("  - Another", published_on(self.db, sources, TODAY.date()))

    def test_original_title_comes_from_the_listing_with_the_latest_edit(self):
        def listed(title):
            return feed("same").replace(b">same<", f">{title}<".encode()).replace(
                b"</item>", b"<description>Excerpt</description></item>")

        run(self.db, listed("News title"))
        run(self.db, listed("Blog title"), OTHER)
        run(self.db, listed("Changed news"))
        run(self.db, listed("First blog edit"), OTHER)
        run(self.db, listed("Final blog edit"), OTHER)
        report = render(self.db, self.sources, TODAY)
        self.assertIn("修订 **1**", report)
        self.assertIn("[Final blog edit]", report)
        self.assertIn("原标题为「Blog title」", report)
        self.assertIn("Excerpt", report)
        self.assertNotIn("News title", report)
        self.assertNotIn("First blog edit", report)
        self.assertIn("Lab · News · Lab · Blog", report)

    def test_latest_change_can_come_from_another_listing(self):
        for source in self.sources:
            run(self.db, feed("base"), source)
        data = feed("release", "base")
        for source in self.sources:
            run(self.db, data, source)
        run(self.db, data.replace(b">release<", b">correction<"), OTHER)
        report = render(self.db, self.sources, TODAY)
        self.assertIn("新增 **1**", report)
        self.assertIn("修订 **0**", report)
        self.assertIn("[correction]", report)
        self.assertIn("Lab · News · Lab · Blog", report)
        self.assertNotIn("[release]", report)
        self.assertNotIn("原标题", report)
        self.assertEqual(report.count("https://example.org/release"), 1)

        # The first listing changes again after the second one.
        run(self.db, data.replace(b">release<", b">final<"), SOURCE)
        final = render(self.db, self.sources, TODAY)
        self.assertIn("[final]", final)
        self.assertIn("Lab · News · Lab · Blog", final)
        self.assertNotIn("[correction]", final)

    def test_partial_dates_preserve_source_order(self):
        data = feed("top", "next", "old")
        for key, day in [(b"top", b"November 2"), (b"next", b"September 8"), (b"old", b"2025-04-01")]:
            data = data.replace(key + b"</title>", key + b"</title><date>" + day + b"</date>")
        run(self.db, data)
        self.assertIn("[top]", render(self.db, self.sources, TODAY))

    def test_pre_delivery_metadata_updates_do_not_create_a_revision(self):
        run(self.db, feed("base"))
        article = feed("current", "base").replace(
            b"<link>/current", b"<guid>stable</guid><link>/temporary")
        run(self.db, article)
        updated = article.replace(b"/temporary", b"/final").replace(
            b"</item>", b"<date>2026-01-31</date></item>", 1)
        result = run(self.db, updated)
        self.assertEqual((result.new, result.revised), (0, 0))
        text = render(self.db, self.sources, TODAY)
        self.assertIn("[current](https://example.org/final)", text)
        self.assertIn("2026-01-31", text)
        self.assertNotIn("/temporary", text)
        self.assertEqual(text.count("[current]"), 1)
        path = save(self.db, self.sources, self.path, TODAY)
        run(self.db, updated.replace(b"/final", b"/new-url"))
        self.assertEqual(path.read_text(), text)
        self.assertNotIn("[current]", render(self.db, self.sources, TOMORROW))
        self.assertEqual(self.db.execute("SELECT link FROM changes").fetchone()[0],
                         "https://example.org/temporary")

    def test_workspace_links_open_via_https_without_rewriting_the_feed_record(self):
        from my_ai_news.catalog import load
        from my_ai_news.report import published_on

        source = next(s for s in load() if s.id == "google-workspace")
        original = "http://workspaceupdates.googleblog.com/post?id=ab#news"
        secure = original.replace("http:", "https:")
        article = f"""<rss><channel><item><title>News</title><category>Gemini</category>
            <link>{original}</link><date>2026-02-01</date></item></channel></rss>""".encode()
        run(self.db, article, source)
        self.assertIn(secure, render(self.db, [source], TODAY))
        self.assertIn(secure, published_on(self.db, [source], TODAY.date()))
        self.assertEqual(self.db.execute("SELECT link FROM entries").fetchone()[0], original)
        self.assertEqual(run(self.db, article, source).new, 0)
        other = "http://workspaceupdates.googleblog.com.example.org/post"
        self.assertEqual(source.reader_url(other), other)
        self.assertEqual(SOURCE.reader_url("http://example.org/post"), "http://example.org/post")

    def test_month_or_year_can_use_the_day_from_a_matching_listing_for_display_only(self):
        for source in self.sources:
            run(self.db, feed("base"), source)

        def dated(stamp):
            return feed("latest", "base").replace(
                b"</title>", f"</title><date>{stamp}</date>".encode(), 1)

        run(self.db, dated("2026-01"))
        run(self.db, dated("2026-01-30"), OTHER)
        for stamp in ("2026-01", "2026"):
            run(self.db, dated(stamp))
            self.assertIn("Blog · 2026-01-30", render(self.db, self.sources, TODAY))
            raw = self.db.execute("""SELECT json_extract(item, '$.published') FROM entries
                                   WHERE source=? AND link LIKE '%/latest'""", (SOURCE.id,)).fetchone()
            self.assertEqual(raw[0], stamp)
        for stamp in ("2025", "2026-02", "2026-01-29", "January"):
            run(self.db, dated(stamp))
            body = render(self.db, self.sources, TODAY)
            self.assertIn(f"Blog · {stamp}\n", body)
            self.assertNotIn("2026-01-30", body)

    def test_review_dates_and_invalid_days_are_not_evidence(self):
        from my_ai_news.report import _publication_dates

        run(self.db, feed("first", "second"), OTHER)
        with self.db:
            self.db.execute("""UPDATE entries SET item=json_set(item,'$.published','2026-01-30',
                             '$.review',1) WHERE source=? AND link LIKE '%/first'""", (OTHER.id,))
            self.db.execute("""UPDATE entries SET item=json_set(item,'$.published','2026-02-30')
                             WHERE source=? AND link LIKE '%/second'""", (OTHER.id,))
        save(self.db, [OTHER], self.path, TODAY)
        run(self.db, feed("first", "second"))
        self.assertFalse(_publication_dates(self.db))
        body = render(self.db, self.sources, TOMORROW)
        self.assertIn("日期未知", body)
        self.assertNotIn("2026-01-30", body)
        self.assertNotIn("2026-02-30", body)

    def test_borrow_dates_only_for_matching_titles_and_consistent_dates(self):
        from dataclasses import replace
        from my_ai_news.report import _publication_dates
        base = feed("base")
        run(self.db, base)
        run(self.db, base, OTHER)
        run(self.db, feed("latest", "base"))
        dated = feed("latest", "base").replace(b"</title>", b"</title><date>2026-01-30</date>", 1)
        run(self.db, dated, OTHER)
        self.assertIn("Blog · 2026-01-30", render(self.db, self.sources, TODAY))
        # Only the display is enriched.
        stored = self.db.execute("""SELECT json_extract(item, '$.published') FROM entries
                                  WHERE source=? AND link LIKE '%/latest'""", (SOURCE.id,)).fetchone()
        self.assertEqual(stored[0], "")
        run(self.db, dated.replace(b">latest<", b">other<"), OTHER)
        self.assertFalse(_publication_dates(self.db))
        run(self.db, dated, OTHER)
        run(self.db, dated.replace(b"01-30", b"01-29"), replace(OTHER, id="c"))
        self.assertFalse(_publication_dates(self.db))

    def test_never_advance_on_write_error(self):
        run(self.db, feed("a"))
        run(self.db, feed("b", "a"))
        with patch("my_ai_news.report.os.link", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                save(self.db, self.sources, self.path, TODAY)
        self.assertEqual(self.db.execute("SELECT count(*) FROM reports").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM report_copies").fetchone()[0], 0)
        self.assertIn("[b]", render(self.db, self.sources, TOMORROW))
        self.assertFalse(list((self.path / "reports").iterdir()))

    def test_resume_a_published_edition_after_more_collection(self):
        from my_ai_news.report import _publish

        run(self.db, feed("base"))
        run(self.db, feed("early", "base"))

        def interrupted(path, body):
            _publish(path, body)
            raise KeyboardInterrupt

        with patch("my_ai_news.report._publish", side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                save(self.db, self.sources, self.path, TODAY)
        self.assertEqual(self.db.execute("SELECT count(*) FROM reports").fetchone()[0], 0)
        path = self.path / "reports" / "2026-02-01.md"
        first = path.read_bytes()
        run(self.db, feed("later", "early", "base"))
        # No same-day retry. Tomorrow's run must recover before rendering.
        next_day = save(self.db, self.sources, self.path, TOMORROW).read_text()
        self.assertIn("[later]", next_day)
        self.assertNotIn("[early]", next_day)
        self.assertEqual(path.read_bytes(), first)
        self.assertEqual([r[0] for r in self.db.execute("SELECT through_run FROM reports ORDER BY day")],
                         [2, 3])
        path.unlink()
        self.assertEqual(save(self.db, self.sources, self.path, TODAY).read_bytes(), first)

    def test_interrupted_publication_does_not_consume_news_if_file_was_changed(self):
        run(self.db, feed("base"))
        run(self.db, feed("early", "base"))
        with patch("my_ai_news.report.os.link", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                save(self.db, self.sources, self.path, TODAY)
        path = self.path / "reports" / "2026-02-01.md"
        path.write_text("unrelated")
        run(self.db, feed("later", "early", "base"))
        with self.assertRaisesRegex(OSError, "已有"):
            save(self.db, self.sources, self.path, TODAY)
        self.assertEqual(path.read_text(), "unrelated")
        next_day = save(self.db, self.sources, self.path, TOMORROW).read_text()
        self.assertIn("[early]", next_day)
        self.assertIn("[later]", next_day)
        self.assertEqual(self.db.execute("SELECT count(*) FROM reports").fetchone()[0], 1)

    def test_error_and_no_data_are_explicit(self):
        run(self.db, Restricted("未通过验证"))
        text = render(self.db, self.sources, TODAY)
        self.assertIn("无法判断", text)
        self.assertIn("未通过验证", text)
        self.assertIn("本期未查 1 个", text)
        run(self.db, feed("a"))
        self.assertIn("已恢复", render(self.db, self.sources, TODAY))

    def test_filter_counts_remain_visible_when_nothing_passes_or_fetch_fails(self):
        from dataclasses import replace

        src = replace(SOURCE, include=("News",))
        raw = feed("first", "first", "other").replace(b"</title>", b"</title><category>News</category>")
        raw = raw.replace(b"other</title><category>News", b"other</title><category>Other")
        run(self.db, raw, src)
        save(self.db, [src], self.path, TODAY)
        text = status(self.db, [src, OTHER], TODAY)
        self.assertIn("解析 3 条，筛掉 1 条，合并重复 1 条，保留 1 条", text)
        self.assertIn("筛掉 1 条，合并重复 1 条", next(x for x in text.splitlines() if src.label in x))
        self.assertEqual(run(self.db, raw.replace(b">News<", b">Other<"), src).status, "ok")
        body = render(self.db, [src], TOMORROW)
        self.assertIn("3 条全部被筛掉", body)
        self.assertIn("新增 **0**", body)
        run(self.db, Restricted("访问受限"), src)
        failed = status(self.db, [src], TOMORROW)
        self.assertIn("访问受限", failed)
        self.assertIn("解析 3 条，筛掉 3 条，合并重复 0 条，保留 0 条", failed)

    def test_status_does_not_infer_activity_from_uncertain_dates(self):
        from dataclasses import replace

        run(self.db, feed("a", "b", "c", "d", "e"))
        for slug, value in [("a", "2026-06"), ("b", "2026-06-12"), ("c", "2026-02-30"),
                            ("d", "2026-01-09"), ("e", "")]:
            self.db.execute("""
                UPDATE entries SET item=json_set(item,'$.published',?,'$.review',?,'$.updated',?)
                WHERE link=?
            """, (value, slug == "b", "2026-07-01", "https://example.org/" + slug))
        deferred = replace(OTHER, rule="", deferred="等待核实")
        text = status(self.db, [SOURCE, deferred])
        self.assertIn("1/5", text)
        self.assertIn("待核对 1 条", text)
        self.assertIn("发布日期不完整或无法解析 2 条", text)
        self.assertIn("仅有更新时间 1 条", text)
        self.assertIn("2026-01-09", text)
        self.assertNotIn("2026-07-01", text)
        self.assertIn("未接入", text)
        self.assertIn("等待核实", text)

    def test_publication_review_and_status_ignore_unparseable_date_suffixes(self):
        from my_ai_news.report import published_on

        run(self.db, feed("valid", "draft", "broken", "unknown"))
        for slug, ending in [("valid", "T00:30:00+00:00"), ("draft", " planned"), ("broken", "Txx")]:
            self.db.execute("UPDATE entries SET item=json_set(item,'$.published',?) WHERE link=?",
                            (TODAY.date().isoformat() + ending, "https://example.org/" + slug))
        text = status(self.db, self.sources, TODAY)
        self.assertIn("1/4", text)
        self.assertIn("未取得日期 1 条", text)
        self.assertIn("发布日期不完整或无法解析 2 条", text)
        review = published_on(self.db, self.sources, TODAY.date())
        self.assertIn("[valid]", review)
        self.assertNotIn("[draft]", review)
        self.assertNotIn("[broken]", review)

    def test_old_success_does_not_mask_a_missed_day_of_collection(self):
        from dataclasses import replace

        run(self.db, feed("a"))
        run(self.db, feed("b"), OTHER)
        self.db.execute("UPDATE runs SET observed=? WHERE source=?",
                        ("2026-02-01T03:00:00-05:00", OTHER.id))
        pending = replace(SOURCE, id="c", rule="", deferred="等待核实")
        text = status(self.db, [SOURCE, OTHER, pending], TOMORROW)
        self.assertIn("最近一次检查成功 **2 / 2**", text)
        self.assertIn("过去 24 小时内有成功记录 **1 / 2**", text)
        self.assertEqual(text.count("超过 24 小时"), 1)
        self.assertIn("超过 24 小时", next(t for t in text.splitlines() if "Lab · News" in t))
        self.assertNotIn("超过 24 小时", render(self.db, self.sources, TODAY))
        digest = render(self.db, self.sources, TOMORROW)
        self.assertIn("超过 24 小时未成功采集 · Lab · News", digest)
        self.assertNotIn("超过 24 小时未成功采集 · Lab · Blog", digest)
        self.assertIn("过去 24 小时内有成功记录 **0 / 2**",
                      status(self.db, self.sources, TOMORROW + timedelta(seconds=1)))

    def test_changed_catalog_excludes_old_runs_from_coverage_but_keeps_events(self):
        from dataclasses import replace

        run(self.db, feed("base"), OTHER)
        save(self.db, self.sources, self.path, TODAY)
        run(self.db, feed("later", "base"), OTHER)
        run(self.db, feed("here"), SOURCE)
        deferred = replace(OTHER, rule="", deferred="暂缓")
        for sources in ([SOURCE], [SOURCE, deferred]):
            text = render(self.db, sources, TODAY)
            self.assertIn(f"已检查 1 / {len(sources)} 个来源", text)
            self.assertIn(f"尚未接入 {len(sources) - 1} 个", text)
            self.assertIn("不计入本期覆盖", text)
            self.assertIn("新增 **1**", text)
            self.assertIn("[later]", text)
        save(self.db, [SOURCE], self.path, TOMORROW)
        later = render(self.db, [SOURCE], TOMORROW)
        self.assertNotIn("不计入本期覆盖", later)
        self.assertNotIn("[later]", later)

    def test_reconnecting_after_a_gap_warns_once_even_without_errors(self):
        def observe(source, when):
            run(self.db, feed(source.id), source)
            self.db.execute("UPDATE runs SET observed=? WHERE id=(SELECT max(id) FROM runs)",
                            (when.isoformat(),))

        observe(SOURCE, TODAY.astimezone(timezone(timedelta(hours=-5))))
        observe(OTHER, TODAY - timedelta(seconds=1))
        save(self.db, self.sources, self.path, TODAY)
        observe(SOURCE, TOMORROW)
        observe(OTHER, TOMORROW)
        observe(OTHER, TOMORROW + timedelta(hours=1))
        text = save(self.db, self.sources, self.path, TOMORROW + timedelta(hours=1)).read_text()
        self.assertIn("已检查 2 / 2", text)
        warnings = [line for line in text.splitlines() if "间隔超过 24 小时" in line]
        self.assertEqual(len(warnings), 1)
        self.assertIn(OTHER.label, warnings[0])
        self.assertNotIn(SOURCE.label, warnings[0])
        self.assertNotIn("间隔超过 24 小时", render(self.db, self.sources, TOMORROW + timedelta(days=1)))

    def test_recent_success_and_later_error_are_both_visible(self):
        run(self.db, feed("a"))
        run(self.db, Restricted("需要验证"))
        text = status(self.db, self.sources, TODAY)
        self.assertIn("最近一次检查成功 **0 / 2**", text)
        self.assertIn("过去 24 小时内有成功记录 **1 / 2**", text)
        self.assertIn("需要验证", text)
        self.assertIn("未采集", text)
        earlier = TODAY - timedelta(days=1)
        text = status(self.db, self.sources, earlier)
        self.assertIn("核对时钟", text)
        self.assertIn("过去 24 小时内有成功记录 **0 / 2**", text)

    def test_escape_untrusted_markdown(self):
        run(self.db, feed("a"))
        run(self.db, feed("b", "a").replace(b">b<", b">![x](javascript:foo) &lt;img&gt;<"))
        text = render(self.db, self.sources, TODAY)
        self.assertNotIn("![x]", text)
        self.assertNotIn("<img>", text)
