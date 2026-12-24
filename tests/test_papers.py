from datetime import date
from html import escape
import json
from unittest import TestCase

from my_ai_news.http import CollectionError
from my_ai_news.papers import parse_listing

DAY = date(2026, 2, 2)


def paper(pid="2601.12345", *, title="Demo", votes=10, repo=None, stars=None, day=DAY):
    return {"id": pid, "title": title, "publishedAt": "2026-01-24T00:00:00Z",
            "submittedOnDailyAt": f"{day}T00:00:00Z", "upvotes": votes,
            "githubRepo": "https://github.com/" + repo if repo else None, "githubStars": stars}


def page(*papers, day=DAY, previous=None, **options):
    props = {"dateString": str(day), "periodType": "day", "isTrending": False,
             "dailyPapers": [{"title": p["title"], "paper": p, "publishedAt": "2026-01-23T19:00:00Z"}
                             for p in papers], **options}
    back = ""
    if previous:
        props["prevDate"] = str(previous)
        back = f'<a href="/papers/date/{previous}">Previous</a>'
    cards = "".join(f"""<article><h3><a href="/papers/{p['id']}">{escape(p['title'])}</a></h3>
        <a href="/login?next=%2Fpapers%2F{p['id']}">{p['upvotes'] or '-'}</a></article>""" for p in papers)
    return (f"""<div data-target="DailyPapers" data-props="{escape(json.dumps(props))}">"""
            f"{back}{cards}</div>").encode()


class TestDailyPapers(TestCase):
    def test_read_all_cards_and_distinguish_publication_votes_and_repository(self):
        previous = date(2026, 1, 30)
        data = page(paper(title="A & B", repo="team/demo", stars=0),
                    paper("2601.01234", votes=0, repo="team/docs"), previous=previous)
        listing = parse_listing(data, DAY)
        self.assertEqual((listing.day, listing.previous), (DAY, previous))
        a, b = listing.papers
        self.assertEqual(a.title, "A & B")
        self.assertEqual(a.published, date(2026, 1, 24))
        self.assertEqual((a.votes, a.repo, a.stars), (10, "team/demo", 0))
        self.assertEqual((b.votes, b.stars), (0, None))
        large = parse_listing(page(*(paper(f"2601.{i:05d}") for i in range(75))))
        self.assertEqual(len(large.papers), 75)

    def test_reject_empty_partial_wrong_day_and_inconsistent_cards(self):
        raw = page(paper())
        for broken in (b"", b"<h1>Sorry</h1>", page(), page(paper(), paper()),
                       page(paper(), periodType="week"), page(paper(), isTrending=True),
                       page(paper(), day=date(2026, 2, 3)), page(paper(), previous=DAY),
                       raw.replace(b"</div>", b"<article></article></div>"),
                       raw.replace(b">Demo<", b">Changed<"), raw.replace(b">10<", b">100<"),
                       raw.replace(b"/papers/2601.", b"/papers/2602."),
                       raw.replace(b"00:00:00Z", b"00:00:00")):
            with self.subTest(data=broken[:120]), self.assertRaises(CollectionError):
                parse_listing(broken)
        with self.assertRaises(CollectionError):
            parse_listing(raw, date(2026, 2, 1))

    def test_reject_unverified_counts_and_repository_paths(self):
        for p in (paper("bad"), paper(votes=True), paper(votes=-1), paper(stars=12),
                  paper(repo="team/name", stars="1k"), paper(repo="team/.."),
                  paper(repo="team/repo/issues/1"), paper(repo="team/repo?other")):
            with self.subTest(row=p), self.assertRaises(CollectionError):
                parse_listing(page(p))
