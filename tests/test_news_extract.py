"""Offline checks for the news-page comparison. No browser, model calls or site requests."""

from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from my_ai_news import article, daily_report, news_extract, news_text
from my_ai_news.__main__ import main
from my_ai_news.state import database, read_database

SITE = news_text.Site("bi", "Example", ("example.org",), "page",
                      extract=("//article",), withheld=("//*[@data-paid]",))
URL = "https://example.org/story"
HEAD = "A closer look at a new release"
TEXT = " ".join(f"word{i}" for i in range(160))
WHEN = "2026-12-26T03:00:00+00:00"


def page(body, heading=HEAD):
    return f"""<html><head><title>Short SEO title</title>
        <meta property="article:published_time" content="2026-12-25T14:12:00Z">
        <script>privateFrameworkData</script></head><body>
        <nav><h1>Navigation header</h1></nav><h1>{heading}</h1>
        <article>{body}<p hidden>privateHidden</p><p data-paid>privatePaid</p></article>
        </body></html>""".encode()


def record(body=TEXT, site=SITE):
    return news_text._from_page(site, URL, article.Listed(URL, "Listing title"), page(f"<p>{body}</p>"))


def answer(body=TEXT, title=HEAD):
    return [dict(url=URL, body=body, title=title, isArticle=True)]


class TestExtraction(TestCase):
    def test_hidden_root_of_an_html_fragment_cannot_expose_its_children(self):
        data = f'<article style="display:none"><h1>{HEAD}</h1><p>{TEXT}</p></article>'.encode()
        r = news_text._from_page(SITE, URL, article.Listed(URL, ""), data)
        self.assertEqual((r.body, r.level), ("", article.TITLE_ONLY))
        self.assertEqual(news_extract._headline(data, "Listing", HEAD), "Listing")

    def test_hidden_figure_does_not_turn_an_intro_into_a_full_article(self):
        table = f"<table><tr><th>Lab</th><th>Model</th></tr><tr><td>One</td><td>{TEXT}</td></tr></table>"
        for style in ("display:none", "color:red; DISPLAY : none !important;", "visibility: hidden"):
            with self.subTest(style=style):
                data = page(f'<p>Only the intro.</p><figure style="{style}">{table}</figure>')
                r = news_text._from_page(SITE, URL, article.Listed(URL, ""), data)
                self.assertEqual((r.body, r.words, r.level), ("Only the intro.", 3, article.OPENING))
                self.assertNotIn(b"word109", r.page)
                replay = news_text._from_page(SITE, URL, article.Listed(URL, ""), r.page)
                self.assertEqual((replay.body, replay.level), (r.body, r.level))

    def test_hidden_heading_is_not_evidence_for_an_alternative_title(self):
        hidden = "A placeholder heading that should never be shown"
        data = page(f"<p>{TEXT}</p>", f'<span style="visibility: hidden">{hidden}</span>')
        r = news_text._from_page(SITE, URL, article.Listed(URL, ""), data)
        with patch.object(news_extract, "_run", return_value=answer(title=hidden)):
            news_extract.compare([r])
        self.assertEqual(r.title, "Short SEO title")
        self.assertNotIn(hidden.encode(), r.page)

    def test_only_hidden_cells_are_removed_before_moving_a_visible_table(self):
        data = page("""<figure style="--display:none;display:table"><table>
            <tr><th>Lab</th><th>Model</th></tr>
            <tr style="visibility:hidden"><td>Hidden</td><td>Row</td></tr>
            <tr><td>A</td><td>One<span style="display:none">Extra</span></td></tr>
            </table></figure>""")
        r = news_text._from_page(SITE, URL, article.Listed(URL, ""), data)
        self.assertEqual(r.body.splitlines()[::2], ["Lab | Model", "A | One"])

    def test_data_table_is_in_place_but_only_for_news(self):
        data = page(f"""<p>Before the numbers.</p>
            <figure><figcaption>Ignore this image credit</figcaption>
            <table><thead><tr><th>Lab</th><th>Model</th></tr></thead>
            <tr><td>One</td><td><a href="/m">New</a></td></tr>
            <tr hidden><td>hidden</td><td>number</td></tr>
            <tr><td>Two</td><td>Old</td></tr></table></figure>
            <figure data-paid><table><tr><th>A</th><th>B</th></tr>
            <tr><td>private</td><td>number</td></tr></table></figure>
            <p>After the numbers. {TEXT}</p>""")
        r = news_text._from_page(SITE, URL, article.Listed(URL, ""), data)
        self.assertEqual(r.body.splitlines()[::2], ["Before the numbers.", "Lab | Model", "One | New",
                                                     "Two | Old", "After the numbers. " + TEXT])
        self.assertNotIn("Lab | Model", article.read_page(data, URL, SITE.extract).body)
        self.assertEqual(news_text._from_page(SITE, URL, article.Listed(URL, ""), r.page).body, r.body)

    def test_heading_needs_dom_evidence_and_the_date_and_access_level_survive(self):
        r = record("Just the first paragraph.", replace(SITE, teaser=True))
        with patch.object(news_extract, "_run", return_value=answer(TEXT, "Invented title")):
            news_extract.compare([r])
        self.assertEqual((r.title, r.published, r.level, r.body),
                         (HEAD, "2026-12-25T14:12:00+00:00", article.OPENING, "Just the first paragraph."))
        self.assertTrue(r.comparison.reason)

    def test_short_caption_does_not_force_a_review(self):
        r = record()
        with patch.object(news_extract, "_run", return_value=answer(TEXT + " Photo courtesy of the company")):
            news_extract.compare([r])
        self.assertFalse(r.comparison.reason)
        self.assertEqual(r.body, TEXT)

    def test_only_safe_html_is_passed_and_failure_is_local(self):
        r = record()
        with patch.object(news_extract.shutil, "which", return_value="/node"), \
                patch.object(Path, "is_file", return_value=True), \
                patch.object(news_extract.subprocess, "run") as node:
            node.return_value.stdout = json.dumps(answer()).encode()
            news_extract.compare([r])
        self.assertNotIn("private", json.loads(node.call_args.kwargs["input"])[0]["html"])
        self.assertNotIn(URL, node.call_args.args[0])
        for broken in [OSError("no node"), [dict(url="https://different.example", error=True)]]:
            r = record()
            with patch.object(news_extract, "_run", side_effect=broken if isinstance(broken, OSError) else None,
                              return_value=broken):
                self.assertIn("未能对照", news_extract.compare([r]))
                self.assertEqual(r.body, TEXT)
                self.assertIsNone(r.comparison)
                with self.assertRaises(ValueError):
                    news_extract.compare([r], strict=True)

    @skipUnless(shutil.which("node") and (news_extract.SCRIPT.parent / "node_modules/webxtract").is_dir(),
                "optional local webxtract package is not installed")
    def test_installed_extractor_reads_inline_html(self):
        r = record()
        actual = news_extract._run([r])[0]
        self.assertEqual(actual["url"], URL)
        self.assertIn("word109", actual["body"])
        self.assertNotIn("private", actual["body"])

    def test_collect_compares_the_one_page_it_already_read(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        result = news_text.SiteResult(SITE, records=[record()])
        with database(directory) as db, patch.object(news_text, "read_site", return_value=result) as read, \
                patch.object(news_extract, "_run", return_value=answer("A short fragment")) as compare:
            message = news_text.collect(db, [SITE], all_sites=[SITE], limit=1, keep_days=14)
            read.assert_called_once()
            compare.assert_called_once_with(result.records)
            self.assertIn("待核对 1 篇", message)
            diff, = news_extract.pending(db, [SITE])
            self.assertEqual((diff["title"], diff["body"], diff["alternative"]), (HEAD, TEXT, "A short fragment"))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM news_pages").fetchone()[0], 1)

    def test_review_is_an_offline_agent_task_and_only_new_differences_reopen_it(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        with database(directory) as db, db:
            news_text.prepare(db)
            news_text._save(db, record(), WHEN)
        with patch.object(news_text, "Client", side_effect=AssertionError("no network")), \
                patch.object(news_extract, "_run", return_value=answer(" ".join(TEXT.split()[:50]))) as run:
            with database(directory) as db:
                self.assertIn("待核对 1 篇", news_text.replay(db, [SITE]))
            todos = json.loads(daily_report.todo_list(directory, as_json=True))
            self.assertEqual([r["key"] for r in todos], ["news-extraction"])
            self.assertNotIn("word109", json.dumps(todos))

            def cli(*args):
                argv = ["news", "news-text", "--data-dir", str(directory), *args]
                with redirect_stdout(StringIO()) as captured, patch("sys.argv", argv):
                    self.assertEqual(main(), 0)
                return captured.getvalue()

            diff = json.loads(cli("--differences"))
            self.assertEqual(diff["body"], TEXT)
            self.assertNotIn("word109", diff["alternative"])
            self.assertEqual(cli("--differences", "--site", "fortune"), "")
            cli("--confirm-extraction", diff["version"], "站点正文完整")
            self.assertEqual(daily_report.todo_list(directory, as_json=True), "[]")
            with database(directory) as db:
                news_text.replay(db, [SITE])
                self.assertEqual(news_extract.pending(db, [SITE]), [])
                run.return_value = answer("A different result")
                news_text.replay(db, [SITE])
                self.assertEqual(len(news_extract.pending(db, [SITE])), 1)
                with self.assertRaises(ValueError):
                    news_extract.confirm(db, diff["version"], "过时的复核")
            with read_database(directory) as db:
                self.assertEqual(db.execute("SELECT body FROM news_articles").fetchone()[0], TEXT)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM news_pages").fetchone()[0], 1)
