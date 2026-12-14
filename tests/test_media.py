from contextlib import redirect_stdout
from datetime import date
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news.__main__ import main
from my_ai_news.media import VERGE, verge
from my_ai_news.http import CollectionError
from my_ai_news.shortlist import select
from my_ai_news.state import read_database


def story(n, title="AI hiring trends", kind="post", category="Tech"):
    return dict(wpId=n, resourceType=kind, site=dict(isCrossCommunity=False),
                publishedAt="2026-03-02T13:30:00+00:00", title=title,
                primaryCategory=dict(title=category), permalink=f"{VERGE}news/{n}/topic",
                blocks=[dict(content="Not for storage")])


def page(*stories):
    cards = []
    for s in stories:
        href = "/" + s["permalink"][len(VERGE):]
        title = s["title"]
        if s["resourceType"] == "quickPost":
            headline = f'<a aria-label="{title}" href="{href}"></a><div>{title}</div>'
        else:
            headline = f'<a href="{href}">{title}</a>'
        cards.append(f'<div>{headline}<time datetime="{s["publishedAt"]}">Mar 2</time></div>')
    resource = {"__typename": "HomepageResourceType", "posts": {"nodes": stories}}
    props = dict(hydration=dict(responses=[dict(data=dict(resource=resource))]))
    data = dict(page="/resource/homepage", props=dict(pageProps=props))
    return (f'<head><title>The Verge</title><link rel="canonical" href="{VERGE[:-1]}"></head>'
            f'<main>{"".join(cards)}</main>'
            f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>').encode()


class MediaTests(TestCase):
    def test_one_public_listing_no_bodies_or_followups_and_no_podcast(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        raw = page(story(1), story(2, "Can AI help?", "quickPost"),
                   story(3, "A talk on AI", category="Podcasts"),
                   story(4, "Release Notes"), story(5, "Book fair opens"))
        with patch("sys.argv", ["news", "gather", "--channel", "news", "--data-dir", str(root)]), \
                patch("my_ai_news.http.Client") as client, redirect_stdout(StringIO()):
            client.return_value.get.return_value = raw
            self.assertEqual(main(), 0)
            self.assertEqual(main(), 0)
            self.assertEqual([c.args for c in client.return_value.get.call_args_list], [(VERGE,), (VERGE,)])
        with read_database(root) as db:
            stored = db.execute("SELECT * FROM channel_entries ORDER BY uid").fetchall()
            self.assertEqual([r["uid"] for r in stored], ["1", "2", "5"])
            self.assertTrue(all(r["first_run"] == 1 and r["last_run"] == 2 for r in stored))
            self.assertFalse(any("Not for storage" in r["item"] for r in stored))
            d = select(db, [], date(2026, 3, 2), channels=["news"], level="all")
            self.assertEqual(d["counts"], dict(priority=0, keep=1, review=1, skip=1))
            self.assertEqual(d["items"][0]["sources"][0]["via"], VERGE)

    def test_reject_mismatch_wrong_host_missing_zone_and_unknown_card(self):
        raw = page(story(3))
        quick = page(story(2, kind="quickPost"))
        for bad in (page(), page(story(3), story(3)), raw.replace(b">AI hiring", b">Other", 1),
                    raw.replace(b"/news/3", b"/news/5"), raw.replace(b"13:30", b"13:00", 1),
                    raw.replace(b"+00:00", b""), raw.replace(b"www.theverge.com", b"example.org"),
                    page(dict(story(2), site=dict(isCrossCommunity=True))),
                    quick.replace(b">AI hiring", b">X", 1), quick.replace(b"aria-label", b"other"),
                    raw.replace(b"HomepageResourceType", b"Article")):
            with self.subTest(data=bad[:100]), self.assertRaises(CollectionError):
                verge(bad)
