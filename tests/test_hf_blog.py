from html import escape
import json
from unittest import TestCase
from unittest.mock import Mock

from my_ai_news.hf_blog import check
from my_ai_news.http import CollectionError, Restricted


def article(slug, flags, **overrides):
    authors = [dict(type="user", name=f"name{i}", isHf=v) for i, v in enumerate(flags)]
    return {"title": slug, "url": "/blog/" + slug, "authorsData": authors,
            "numCoauthors": len(flags) - 1, "publishedAt": "2026-01-02T09:00:00Z", **overrides}


def listing(rows, **overrides):
    index = {"allBlogs": rows, "url": "/blog", "lang": "en", "pageIndex": 0, "query": {},
             "numTotalItems": len(rows), "numItemsPerPage": len(rows),
             "communityBlogPosts": [article("unrelated", [True])], **overrides}
    cards = []
    for r in rows:
        avatars = "".join(f'<i title="{x["name"]}"></i>' for x in r["authorsData"][:4])
        cards.append(f"""<a href="{r["url"]}"><h2>{r["title"]}</h2>{avatars}
            <span class="whitespace-nowrap">January 2, 2026</span></a>""")
    props = escape(json.dumps(index))
    return f'<div data-target="Articles" data-props="{props}">{"".join(cards)}</div>'.encode()


class TestBlog(TestCase):
    def setUp(self):
        self.client = Mock()

    def test_mixed_and_incomplete_byline_and_organization_are_distinct(self):
        self.client.get.return_value = listing([
            article("mixed", [False] * 4 + [True]),
            article("single", [True]),
            article("company", [], authorsData=[{"type": "org", "name": "Group"}], numCoauthors=7),
            article("missing", [True], numCoauthors=3),
            article("invalid", ["false"]), article("release-notes", [True]),
            article("excluded", [True], isHFChangelog=True)])
        report = check(self.client)
        self.assertIn("1 / 5 · 混合署名", report)
        self.assertIn("1 / 1", report)
        self.assertIn("机构署名 · Group", report)
        self.assertEqual(report.count("作者标记未核实"), 2)
        for hidden in ("unrelated", "release-notes", "excluded"):
            self.assertNotIn(hidden, report)

    def test_mismatched_avatar_does_not_verify_authorship(self):
        self.client.get.return_value = listing([article("example", [True])]).replace(
            b'title="name0"', b'title="other"')
        report = check(self.client)
        self.assertIn("署名未核实", report)
        self.assertNotIn("1 / 1", report)

    def test_bad_scope_duplicate_or_wrong_card_stops_publication(self):
        one = article("example", [True])
        for raw in (listing([]), listing([one], query={"tag": "news"}), listing([one, one]),
                    listing([one], numItemsPerPage=2, numTotalItems=4),
                    listing([article("bad", [False], url="https://other.org/blog/bad")]),
                    listing([one]).replace(b">example<", b">other<"),
                    listing([one]).replace(b"January 2", b"January 3")):
            self.client.get.return_value = raw
            with self.subTest(raw=raw), self.assertRaises(CollectionError):
                check(self.client)

    def test_stop_at_access_gate(self):
        self.client.get.side_effect = Restricted("access")
        with self.assertRaises(Restricted):
            check(self.client)
        self.client.get.assert_called_once()
