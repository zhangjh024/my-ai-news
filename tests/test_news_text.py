from contextlib import redirect_stdout
from datetime import datetime, timezone
import gzip
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import article, news_text
from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError, Restricted
from my_ai_news.state import database, read_database

FILLER = " ".join(["word"] * 80)
LD = {
    "@context": "https://schema.org", "@type": "NewsArticle", "headline": "Lab ships a model",
    "datePublished": "2026-12-14T08:00:00-05:00", "dateModified": "2026-12-14T09:00:00-05:00",
    "articleSection": ["Tech", "AI"], "keywords": "AI, Models, ai", "author": [{"name": "Ana Writer"}],
    "isAccessibleForFree": "False", "wordCount": 170,
    "articleBody": f"Lab ships a model today. {FILLER}\nIt is faster. {FILLER}",
}


def page(body: str, ld: dict | None = LD, extra_head: str = "") -> bytes:
    script = f'<script type="application/ld+json">{json.dumps(ld)}</script>' if ld else ""
    return f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="canonical" href="https://news.example/2026/12/14/model">
<meta property="og:title" content="Lab ships a model | News">
<meta property="og:description" content="A lab released a model.">
{script}{extra_head}
<script id="__NEXT_DATA__" type="application/json">{{"body": "SECRET text kept for subscribers only."}}</script>
</head><body><nav><p>Menu {FILLER} {FILLER}</p></nav>{body}</body></html>""".encode()


STORY = f"""<article><div class="story"><div class="story">
<p>Lab ships a model today, the company said. {FILLER}</p>
<p>Sign up for our newsletter.</p>
<ul><li><a href="/2026/12/13/other">An earlier story about the same lab</a></li></ul>
<p>It is faster, according to <a href="https://lab.example/blog/model">the lab's post</a>. {FILLER}</p>
<p hidden>Hidden note for staff only.</p>
<figure><figcaption>Photo credit line here</figcaption></figure>
</div></div></article>"""
XPATH = "//div[contains(@class,'story')]"


class TestReadPage(TestCase):
    def test_cnbc_live_preview_is_always_partial(self):
        site = next(s for s in news_text.load() if s.id == "cnbc")
        url = "https://www.cnbc.com/2026/12/28/stock-market-today-live-updates.html"
        body = f"""
        <div class="FeaturedContent-articleBody"><p>Opening report of the day.</p></div>
        <div class="LiveBlogBody-articleBody">
          <div class="LiveBlogBody-meteredPaywallPreview">
            <div class="LiveBlogBody-post"><h2>Chip shares climb</h2><p>{FILLER}</p>
              <p hidden>Hidden content</p></div>
            <div class="LiveBlogBody-post" style="display:none"><p>Invisible</p></div>
          </div>
          <div class="LiveBlogBody-post"><p>Outside preview</p></div>
          <p>Related news</p>
        </div>"""
        item = article.Listed(url, "Stocks")
        result = news_text._from_page(site, url, item, page(body, None))
        self.assertEqual(result.level, article.OPENING)
        self.assertIn("Opening report", result.body)
        self.assertIn("Chip shares climb", result.body)
        self.assertIn(FILLER, result.body)
        for discarded in ("Hidden content", "Invisible", "Outside preview", "Related news"):
            self.assertNotIn(discarded, result.body)
        normal = url.replace("-live-updates.html", ".html")
        self.assertFalse(news_text._from_page(site, normal, item, page(body, None)).body)
        regular = f'<div class="ArticleBody-articleBody"><p>{FILLER}</p></div>'
        self.assertEqual(news_text._from_page(site, normal, item, page(regular, None)).level, article.FULL)

    def test_visible_paragraphs_once_with_metadata(self):
        art = article.read_page(page(STORY), "https://news.example/2026/12/14/model?utm_source=x", (XPATH,))
        self.assertEqual(len(art.paragraphs), 2)
        self.assertTrue(art.paragraphs[0].startswith("Lab ships a model today"))
        self.assertEqual(art.method, XPATH)
        self.assertEqual(art.url, "https://news.example/2026/12/14/model")
        self.assertEqual(art.title, "Lab ships a model")
        self.assertEqual(art.dek, "A lab released a model.")
        self.assertEqual(art.published, "2026-12-14T13:00:00+00:00")
        self.assertEqual(art.section, "Tech, AI")
        self.assertEqual(art.keywords, ("AI", "Models"))
        self.assertEqual(art.authors, ("Ana Writer",))
        self.assertIs(art.paid, True)
        self.assertEqual(art.links, ("https://lab.example/blog/model",))
        self.assertEqual(art.level, article.FULL)

    def test_never_reads_framework_state_or_hidden_text(self):
        for methods in ((XPATH,), ("generic",), ("jsonld",)):
            art = article.read_page(page(STORY), "https://news.example/a", methods)
            self.assertNotIn("SECRET", art.body)
            self.assertNotIn("Hidden note", art.body)
            self.assertNotIn("Menu", art.body)

    def test_json_ld_used_when_page_text_is_partial(self):
        partial = "<article><div class='story'><p>Lab ships a model today.</p></div></article>"
        art = article.read_page(page(partial), "https://news.example/a", ("jsonld", XPATH))
        self.assertEqual(art.method, "jsonld")
        self.assertEqual(len(art.paragraphs), 2)
        self.assertEqual(art.level, article.FULL)

    def test_order_is_kept_when_first_method_is_long_enough(self):
        art = article.read_page(page(STORY), "https://news.example/a", (XPATH, "jsonld"))
        self.assertEqual(art.method, XPATH)

    def test_withheld_part_is_neither_read_nor_stored(self):
        withheld = f"""<div class="story"><p>Visible opening paragraph.</p></div>
            <div data-subscriber-content="true"><p>Subscriber part. {FILLER}</p></div>"""
        rule = ("//*[@data-subscriber-content]",)
        art = article.read_page(page(withheld, ld=None), "https://news.example/a", (XPATH, "generic"),
                                withheld=rule)
        self.assertNotIn("Subscriber part", art.body)
        self.assertEqual(art.level, article.OPENING)
        stored = article.trim(page(withheld, ld=None), rule)
        self.assertNotIn(b"Subscriber part", stored)
        self.assertNotIn(b"SECRET", stored)
        again = article.read_page(stored, "https://news.example/a", (XPATH,), withheld=rule)
        self.assertEqual((again.body, again.level), (art.body, art.level))

    def test_trimmed_copy_reads_the_same(self):
        gated = f"""<div class="story"><p>Visible opening. {FILLER} {FILLER}</p>
            <p aria-hidden="true">Rest one. {FILLER}</p><p aria-hidden="true">Rest two. {FILLER}</p></div>"""
        for body in (STORY, gated):
            original = article.read_page(page(body), "https://news.example/a", (XPATH, "jsonld"))
            stored = article.trim(page(body))
            self.assertNotIn(b"Rest one", stored)
            copy = article.read_page(stored, "https://news.example/a", (XPATH, "jsonld"))
            self.assertEqual((copy.body, copy.level, copy.title, copy.published, copy.links),
                             (original.body, original.level, original.title, original.published, original.links))

    def test_hidden_remainder_means_opening_only(self):
        gated = f"""<div class="story"><p>Visible opening. {FILLER} {FILLER}</p>
            <p aria-hidden="true" class="wall">Rest one. {FILLER}</p>
            <p aria-hidden="true" class="wall">Rest two. {FILLER}</p>
            <p aria-hidden="true" class="wall">Rest three. {FILLER}</p></div>"""
        art = article.read_page(page(gated, ld=None), "https://news.example/a", (XPATH,))
        self.assertEqual(art.level, article.OPENING)
        self.assertNotIn("Rest one", art.body)

    def test_teaser_applies_only_to_articles_marked_paid(self):
        free = dict(LD, isAccessibleForFree=True)
        art = article.read_page(page(STORY, ld=free), "https://news.example/a", (XPATH,), teaser=True)
        self.assertEqual(art.level, article.FULL)
        art = article.read_page(page(STORY), "https://news.example/a", (XPATH,), teaser=True)
        self.assertEqual(art.level, article.OPENING)

    def test_levels(self):
        self.assertEqual(article.level_of(0, dek="Lead"), article.SUMMARY)
        self.assertEqual(article.level_of(0), article.TITLE_ONLY)
        self.assertEqual(article.level_of(400, teaser=True), article.OPENING)
        self.assertEqual(article.level_of(500, declared=1000), article.OPENING)
        self.assertEqual(article.level_of(100, paid=True), article.OPENING)
        self.assertEqual(article.level_of(100, paid=False), article.FULL)
        self.assertEqual(article.level_of(40), article.OPENING)

    def test_charset_and_article_key(self):
        data = '<html><head><meta charset="windows-1252"></head><body><p>caf\xe9</p></body></html>'.encode("cp1252")
        self.assertIn("café", article.decode(data))
        self.assertEqual(article.article_key("http://WWW.Site.com/a/b/?utm=1#x"), "https://www.site.com/a/b")


class TestListings(TestCase):
    def test_feed_full_text_summary_and_formats(self):
        rss = f"""<?xml version="1.0" encoding="utf-8"?><rss xmlns:content="http://purl.org/rss/1.0/modules/content/"
            xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>
            <item><title>Full story</title><link>https://feed.example/a?utm_source=rss</link>
            <description>&lt;p&gt;Short &lt;b&gt;summary&lt;/b&gt;.&lt;/p&gt;</description>
            <content:encoded><![CDATA[<p>One. {FILLER}</p><p>Two. {FILLER}</p>]]></content:encoded>
            <pubDate>Sun, 14 Dec 2026 08:00:00 -0500</pubDate><dc:creator>Ann</dc:creator>
            <category>AI</category></item>
            <item><title>No link</title></item></channel></rss>""".encode()
        first, = article.read_feed(rss)
        self.assertEqual(first.summary, "Short summary.")
        self.assertEqual(len(first.content), 2)
        self.assertEqual(first.published, "2026-12-14T13:00:00+00:00")
        self.assertEqual((first.authors, first.tags), (("Ann",), ("AI",)))
        atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Atom</title>
            <link rel="alternate" href="https://feed.example/b"/><summary>Lead</summary>
            <updated>2026-12-14T08:00:00Z</updated></entry></feed>"""
        self.assertEqual(article.read_feed(atom)[0].url, "https://feed.example/b")
        rdf = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/">
            <item><title>RDF</title><link>https://feed.example/c</link></item></rdf:RDF>"""
        self.assertEqual(article.read_feed(rdf)[0].title, "RDF")

    def test_section_page_links(self):
        data = b"""<html><body><a href="/2026/12/14/one?x=1"><img></a>
            <a href="/2026/12/14/one">A long enough headline for one</a>
            <a href="https://other.example/2026/12/14/two">Off-site headline that is long</a>
            <a href="/topics/ai">AI topic page link text here</a>
            <a href="/2026/12/14/short">Short</a></body></html>"""
        rows = article.read_listing(data, "https://www.site.example/ai", r"^/\d{4}/\d{2}/\d{2}/",
                                    ("www.site.example",))
        self.assertEqual([(r.url, r.title) for r in rows],
                         [("https://www.site.example/2026/12/14/one", "A long enough headline for one")])

    def test_a_link_to_an_image_cannot_outvote_a_shorter_headline_on_the_same_page(self):
        key = "/2026/12/22/a-very-long-slug-for-a-story-about-a-model-release/"
        picture = f'<a href="{key}" aria-label="Go to {key}"><img></a>'
        title = f'<a href="{key}?ref=x" aria-label="Go to {key}">Lab releases a model</a>'
        for body in (picture + title, title + picture, picture):
            with self.subTest(body=body):
                rows = article.read_listing(body.encode(), "https://site.example/ai", r"^/2026/", ("site.example",))
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0].title, "Go to " + key if body == picture else "Lab releases a model")

    def test_techmeme_cluster(self):
        data = b"""<html><body><div class="clus"><div class="itc1"><div class="ii">
            <cite>Jo Reporter / <a href="https://www.bloomberg.com">Bloomberg</a>:</cite>
            <strong><a class="ourh" href="https://www.bloomberg.com/news/articles/2026-12-14/x">Lab raises $1B</a></strong>
            &mdash; The lab raised money on Monday &hellip;</div></div>
            <div class="di"><cite>FT:</cite><a href="https://www.ft.com/content/1">FT story</a></div>
            <span class="bls"><a href="https://x.com/someone/status/1">X</a>
            <a href="https://www.techmeme.com/261214/p1">Permalink</a></span></div></body></html>"""
        cluster, = article.read_techmeme(data)
        self.assertEqual((cluster.title, cluster.outlet), ("Lab raises $1B", "Bloomberg"))
        self.assertTrue(cluster.summary.startswith("The lab raised money"))
        self.assertEqual(cluster.related, (("FT", "https://www.ft.com/content/1", "FT story"),))


FEED = f"""<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
<item><title>AI lab ships model</title><link>https://www.open.example/2026/12/14/model?utm_source=rss</link>
<description>Lab ships a model.</description></item>
<item><title>Gardening tips</title><link>https://www.open.example/2026/12/14/garden</link></item>
</channel></rss>""".encode()
FULLFEED = f"""<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
<item><title>OpenAI news</title><link>https://www.full.example/2026/12/14/openai</link>
<description>Lead.</description><content:encoded><![CDATA[<p>Body. {FILLER} {FILLER}</p>]]></content:encoded></item>
<item><title>Election results</title><link>https://www.full.example/2026/12/14/vote</link></item>
</channel></rss>""".encode()
TECHMEME = b"""<html><body><div class="clus"><div class="ii"><cite>Wire:</cite>
<strong><a class="ourh" href="https://www.closed.example/2026/12/14/chips">Chip curbs widen</a></strong>
&mdash; Officials widened curbs &hellip;</div>
<div class="di"><cite>Open:</cite><a href="https://www.open.example/2026/12/14/model">Lab ships</a></div></div>
<div class="clus"><div class="ii"><cite>Open:</cite>
<strong><a class="ourh" href="https://www.open.example/2026/12/14/model">Lab ships a model</a></strong>
&mdash; A lab shipped &hellip;</div></div></body></html>"""
SITES = [
    news_text.Site("open", "Open News", ("www.open.example",), "page", listing="https://www.open.example/feed",
                   listing_kind="feed", ai_listing=False, extract=(XPATH,)),
    news_text.Site("full", "Full Feed", ("www.full.example",), "feed", listing="https://www.full.example/feed",
                   listing_kind="feed", ai_listing=False),
    news_text.Site("closed", "Closed Wire", ("www.closed.example",), "none"),
    news_text.Site("techmeme", "Techmeme", ("www.techmeme.com",), "none", listing="https://www.techmeme.com/",
                   listing_kind="techmeme"),
]


class FakeClient:
    pages: dict = {}
    calls: list = []

    def __init__(self, **kwargs):
        pass

    def get(self, url, **kwargs):
        FakeClient.calls.append(url)
        value = FakeClient.pages.get(url)
        if isinstance(value, Exception):
            raise value
        if value is None:
            raise CollectionError("HTTP 404")
        return value


class FakeResponse:
    def __init__(self, url, data):
        self.url, self.data, self.status = url, data, 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def geturl(self):
        return self.url

    def read(self, limit=-1):
        return self.data


def fake_urlopen(request, timeout=None):
    url = request.full_url
    FakeClient.calls.append(url)
    value = FakeClient.pages.get(url)
    if value is None or isinstance(value, Exception):
        raise OSError("HTTP 404")
    return FakeResponse(url, value)


class TestCollect(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        FakeClient.calls = []
        FakeClient.pages = {
            "https://www.open.example/feed": FEED,
            "https://www.open.example/robots.txt": b"User-agent: *\nDisallow: /private/\n",
            "https://www.open.example/2026/12/14/model": page(STORY),
            "https://www.full.example/feed": FULLFEED,
            "https://www.techmeme.com/": TECHMEME,
        }
        self.enterContext(patch.object(news_text, "Client", FakeClient))
        self.enterContext(patch.object(news_text, "urlopen", fake_urlopen))
        self.now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)

    def collect(self, sites=SITES, **kwargs):
        with database(self.root) as db:
            return news_text.collect(db, sites, all_sites=SITES, limit=5, keep_days=14, now=self.now,
                                     pause=0, **kwargs)

    def rows(self):
        with read_database(self.root) as db:
            return {r["key"]: dict(r) for r in db.execute("SELECT * FROM news_articles")}

    def test_reads_stores_and_attaches_techmeme(self):
        out = self.collect()
        rows = self.rows()
        model = rows["https://www.open.example/2026/12/14/model"]
        self.assertEqual((model["via"], model["level"], model["method"]), ("文章页", article.FULL, XPATH))
        self.assertNotIn("SECRET", model["body"])
        self.assertEqual(json.loads(model["related"])["techmeme"]["title"], "Lab ships a model")
        self.assertNotIn("https://www.open.example/2026/12/14/garden", rows)
        full = rows["https://www.full.example/2026/12/14/openai"]
        self.assertEqual((full["via"], full["level"], full["method"]), ("订阅全文", article.FULL, "feed-content"))
        chips = rows["https://www.closed.example/2026/12/14/chips"]
        self.assertEqual((chips["via"], chips["level"], chips["dek"]),
                         ("Techmeme", article.SUMMARY, "Officials widened curbs …"))
        self.assertEqual(json.loads(chips["related"])["coverage"][0][1], "https://www.open.example/2026/12/14/model")
        self.assertIn("按 AI 关键词粗筛去掉 1 条", out)
        self.assertIn("原始网页共存 1 份", out)
        with read_database(self.root) as db:
            stored, = db.execute("SELECT page FROM news_pages").fetchone()
        stored = gzip.decompress(stored)
        self.assertNotIn(b"SECRET", stored)
        self.assertNotIn(b"Hidden note", stored)
        self.assertIn(b"application/ld+json", stored)
        self.assertIn(b'data-hidden-words="5"', stored)

    def test_dotted_ai_in_listing_titles_and_summaries(self):
        site = SITES[1]
        examples = [
            ("An A.I. agent goes shopping", ""),
            ("A.I.’s next step", ""),
            ("The year in tech", "A look at A.I."),
            ("A.I.B. reports earnings", ""),
            ("BA.I. results", ""),
        ]
        FakeClient.pages[site.listing] = ("<rss><channel>" + "".join(
            f"<item><title>{title}</title><description>{lead}</description>"
            f"<link>https://www.full.example/story/{i}</link></item>"
            for i, (title, lead) in enumerate(examples)
        ) + "</channel></rss>").encode()
        self.collect(sites=[site])
        self.assertEqual(set(self.rows()), {f"https://www.full.example/story/{i}" for i in range(3)})

    def test_known_article_is_not_fetched_again(self):
        self.collect()
        FakeClient.calls = []
        out = self.collect()
        self.assertNotIn("https://www.open.example/2026/12/14/model", FakeClient.calls)
        self.assertIn("Open News：入口 2 条（按 AI 关键词粗筛去掉 1 条），新的 0 条", out)

    def test_robots_disallow_keeps_listing_only(self):
        FakeClient.pages["https://www.open.example/robots.txt"] = b"User-agent: *\nDisallow: /\n"
        self.collect(sites=SITES[:1])
        row = self.rows()["https://www.open.example/2026/12/14/model"]
        self.assertEqual((row["via"], row["level"], row["note"]), ("栏目页", article.SUMMARY, "robots.txt 不允许读文章页"))
        self.assertNotIn("https://www.open.example/2026/12/14/model", FakeClient.calls)

    def test_block_keeps_what_the_listing_said_and_leaves_the_site_alone_for_a_while(self):
        url = "https://www.open.example/2026/12/14/model"
        FakeClient.pages[url] = Restricted("HTTP 403 访问受限，已停止")
        out = self.collect(sites=SITES[:1])
        row = self.rows()[url]
        self.assertEqual((row["via"], row["level"], row["note"], row["body"]), ("栏目页", article.SUMMARY, "", ""))
        self.assertIn("文章页被挡，本轮停止读这一家", out)
        self.assertIn("还有 1 篇的文章页留到下次读", out)
        self.assertEqual(news_text.unread(self.connection(), self.now, SITES), {url})
        # Two hours later the listing is read and the page is not asked for. After the wait it is.
        FakeClient.pages[url] = page(STORY)
        for hours, asked, via in ((2, False, "栏目页"), (7, True, "文章页")):
            FakeClient.calls = []
            self.now = datetime(2026, 12, 14, 12 + hours, tzinfo=timezone.utc)
            out = self.collect(sites=SITES[:1])
            self.assertEqual(url in FakeClient.calls, asked)
            self.assertEqual(self.rows()[url]["via"], via)
        self.assertEqual(self.rows()[url]["first_seen"], "2026-12-14T12:00:00+00:00")
        self.assertEqual([r["status"] for r in self.listings()], ["pages-blocked", "ok", "ok"])
        self.assertEqual(news_text.unread(self.connection(), self.now, SITES), set())

    def connection(self):
        import sqlite3
        db = sqlite3.connect(self.root / "news.sqlite3")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        return db

    def listings(self):
        return [dict(r) for r in self.connection().execute("SELECT * FROM news_listings ORDER BY id")]

    def many(self, count):
        items = "".join(f"<item><title>AI story {n}</title><link>https://www.open.example/2026/12/14/s{n}</link>"
                        f"<description>Lead {n}.</description></item>" for n in range(count))
        FakeClient.pages["https://www.open.example/feed"] = f"<rss><channel>{items}</channel></rss>".encode()
        for n in range(count):
            FakeClient.pages[f"https://www.open.example/2026/12/14/s{n}"] = page(STORY)

    def test_every_listed_article_is_saved_before_its_page_and_pages_follow_in_later_runs(self):
        self.many(12)
        out = self.collect(sites=SITES[:1])
        rows = self.rows()
        self.assertEqual(len(rows), 12)
        self.assertEqual(sorted(r["via"] for r in rows.values()), ["文章页"] * 5 + ["栏目页"] * 7)
        self.assertIn("新的 12 条，本次存 12 条", out)
        self.assertIn("还有 7 篇的文章页留到下次读", out)
        self.assertEqual(len(news_text.unread(self.connection(), self.now, SITES)), 7)
        # The listing moves on. What it no longer names is still read, a few pages at a time.
        FakeClient.pages["https://www.open.example/feed"] = FEED
        FakeClient.pages["https://www.open.example/2026/12/14/model"] = page(STORY)
        self.collect(sites=SITES[:1])
        self.assertEqual(sorted(r["via"] for r in self.rows().values()), ["文章页"] * 10 + ["栏目页"] * 3)
        out = self.collect(sites=SITES[:1])
        self.assertTrue(all(r["via"] == "文章页" for r in self.rows().values()))
        self.assertNotIn("留到下次读", out)
        self.assertEqual([(r["fresh"], r["fetched"], r["waiting"], r["overlap"]) for r in self.listings()],
                         [(12, 5, 7, None), (1, 5, 3, 0), (0, 3, 0, 1)])
        self.assertIn("没有重合", self.listings()[1]["note"])
        self.assertEqual(json.loads(self.listings()[1]["keys"]), [])
        self.assertEqual(len(json.loads(self.listings()[2]["keys"])), 2)

    def test_a_corrected_headline_repairs_only_waiting_navigation_labels_without_rereading_pages(self):
        site = news_text.Site("open", "Open News", ("www.open.example",), "page",
                              listing="https://www.open.example/section", listing_kind="page", links=r"^/2026/")
        path = "/2026/12/14/a-very-long-permalink-about-an-ai-model/"
        key = "https://www.open.example" + path.rstrip("/")
        with database(self.root) as db, db:
            news_text.prepare(db)
            db.execute("INSERT INTO news_articles (key,site,url,first_seen,read_at,via,level,title,tries) "
                       "VALUES (?,'open',?,?,?,'栏目页','只有标题',?,1)",
                       (key, key, self.now.isoformat(), self.now.isoformat(), "Go to " + path))
            db.execute("INSERT INTO news_listings (site,observed,status,listed,fresh,saved,fetched,waiting,keys,note) "
                       "VALUES ('open',?,'pages-blocked',1,1,1,0,1,'[]','')", (self.now.isoformat(),))
        for title in ("New AI model arrives", "New AI model arrives, updated"):
            FakeClient.pages[site.listing] = f'<a href="{path}">{title}</a>'.encode()
            self.collect([site])
            saved = self.rows()[key]
            self.assertEqual((saved["title"], saved["tries"], saved["read_at"], saved["via"]),
                             ("New AI model arrives", 1, self.now.isoformat(), "栏目页"))
            self.assertEqual(self.listings()[-1]["fresh"], 0)
        self.assertEqual(FakeClient.calls, [site.listing] * 2)

    def test_a_page_that_keeps_failing_is_left_as_listed_after_three_tries(self):
        url = "https://www.open.example/2026/12/14/model"
        del FakeClient.pages[url]
        for attempt in range(1, 4):
            FakeClient.calls = []
            self.collect(sites=SITES[:1])
            self.assertIn(url, FakeClient.calls)
            self.assertEqual(self.rows()[url]["tries"], attempt)
        self.assertIn("3 次没读到", self.rows()[url]["note"])
        FakeClient.calls = []
        self.collect(sites=SITES[:1])
        self.assertNotIn(url, FakeClient.calls)
        self.assertEqual(news_text.unread(self.connection(), self.now, SITES), set())

    def test_an_article_listed_a_week_ago_is_no_longer_waited_for(self):
        url = "https://www.open.example/2026/12/14/model"
        FakeClient.pages[url] = Restricted("HTTP 403 访问受限，已停止")
        self.collect(sites=SITES[:1])
        self.now = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
        self.assertEqual(news_text.unread(self.connection(), self.now, SITES), set())
        FakeClient.calls = []
        self.collect(sites=SITES[:1])
        self.assertNotIn(url, FakeClient.calls)
        self.assertIn("7 天没读到文章页", self.rows()[url]["note"])

    def test_a_blocked_listing_is_not_asked_again_until_the_wait_is_over(self):
        FakeClient.pages["https://www.open.example/feed"] = Restricted("HTTP 403 访问受限，已停止")
        self.assertIn("入口没读到", self.collect(sites=SITES[:1]))
        FakeClient.calls = []
        self.now = datetime(2026, 12, 14, 15, tzinfo=timezone.utc)
        self.assertIn("这次没有请求", self.collect(sites=SITES[:1]))
        self.assertEqual(FakeClient.calls, [])
        FakeClient.pages["https://www.open.example/feed"] = FEED
        self.now = datetime(2026, 12, 14, 19, tzinfo=timezone.utc)
        self.collect(sites=SITES[:1])
        self.assertEqual([r["status"] for r in self.listings()], ["blocked", "cooling", "ok"])

    def test_techmeme_readings_are_logged_with_what_they_added(self):
        self.collect()
        log = {r["site"]: r for r in self.listings()}
        self.assertEqual(set(log), {"open", "full", "techmeme"})
        self.assertEqual((log["techmeme"]["listed"], log["techmeme"]["fresh"], log["techmeme"]["status"]), (2, 1, "ok"))
        self.assertEqual(len(json.loads(log["techmeme"]["keys"])), 2)

    def test_replay_uses_stored_page_with_new_rules(self):
        self.collect(sites=SITES[:1])
        changed = [news_text.Site("open", "Open News", ("www.open.example",), "page", extract=("jsonld",))]
        with database(self.root) as db:
            out = news_text.replay(db, changed)
        self.assertIn("重新提取 1 篇，结果有变化的 1 篇", out)
        self.assertEqual(self.rows()["https://www.open.example/2026/12/14/model"]["method"], "jsonld")

    def test_old_pages_are_dropped(self):
        self.collect(sites=SITES[:1])
        self.now = datetime(2027, 1, 14, 12, tzinfo=timezone.utc)
        out = self.collect(sites=SITES[:1])
        self.assertIn("删了 1 份", out)
        self.assertEqual(len(self.rows()), 1)


class TestConfigAndCli(TestCase):
    def test_config_covers_news_list(self):
        sites = news_text.load()
        self.assertEqual(news_text.check(sites), [])
        self.assertEqual(len(sites), 15)

    def test_cli_summary_and_export(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(news_text, "Client", FakeClient))
        self.enterContext(patch.object(news_text, "urlopen", fake_urlopen))
        FakeClient.pages = {"https://www.wired.com/feed/tag/ai/latest/rss": b"<rss><channel/></rss>"}
        with redirect_stdout(StringIO()) as out, patch("sys.argv", ["news", "news-text", "--data-dir", str(root),
                                                                     "--site", "wired"]):
            self.assertEqual(main(), 0)
        self.assertIn("Wired：入口 0 条", out.getvalue())
        with redirect_stdout(StringIO()) as out, patch("sys.argv", ["news", "news-text", "--data-dir", str(root),
                                                                     "--summary"]):
            self.assertEqual(main(), 0)
        self.assertIn("Wired | 文章页 | 0", out.getvalue())
        with redirect_stdout(StringIO()) as out, patch("sys.argv", ["news", "news-text", "--data-dir", str(root),
                                                                     "--export"]):
            self.assertEqual(main(), 0)
        self.assertEqual(out.getvalue(), "")
