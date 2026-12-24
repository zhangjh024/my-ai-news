"""Invented posts in the shape api.fxtwitter.com answers with. No real post is copied here."""

from datetime import datetime, timedelta, timezone
from itertools import count
import json

from my_ai_news.fxtwitter import API
from my_ai_news.http import NotFound

ME, HANDLE = "4398626122", "OpenAI"  # A listed account, so that the list and its ids are real.
_serial = count()


def ago(**delta):
    return datetime.now(timezone.utc).replace(microsecond=0) - timedelta(**delta)


def number(at):
    """X puts the time into the post number."""
    return str((int(at.timestamp() * 1000) - 1288834974657 << 22) + next(_serial))


def person(name=HANDLE, uid=ME):
    return dict(type="profile", id=uid, screen_name=name, name=name)


def link(short, full, **extra):
    return dict(type="url", indices=[0, 1], original=short, replacement=full, **extra)


def post(at, text, *, author=None, answers=None, links=(), likes=5, **extra):
    """answers is the post this one replies to."""
    row = dict(type="status", id=number(at), url="", text=text, author=author or person(),
               created_timestamp=int(at.timestamp()), likes=likes, reposts=1, quotes=0, replies=2, views=90,
               bookmarks=3, lang="en", replying_to=None, reposted_by=None, media={},
               raw_text=dict(text=text, facets=[link(f"https://t.co/a{n}", url) for n, url in enumerate(links)]))
    if answers:
        row["replying_to"] = dict(screen_name=answers["author"]["screen_name"], status=answers["id"])
    return row | extra


def thread(at, *texts, answers=None):
    rows = []
    for n, text in enumerate(texts):
        rows.append(post(at + timedelta(seconds=n), text, answers=rows[-1] if rows else answers))
    return rows


class Service:
    """A client that answers from memory and remembers what it was asked."""

    def __init__(self):
        self.answers, self.asked = {}, []
        self.sent = self.retried = 0

    def skip_hosts(self, hosts, *, explicit=False):
        self.skipped = hosts

    def get(self, url):
        path = url.removeprefix(API)
        self.asked.append(path)
        self.sent += 1
        answer = self.answers.get(path)
        if isinstance(answer, tuple):  # One answer after the other. The last one stays.
            answer, *rest = answer
            self.answers[path] = tuple(rest) or answer
        if answer is None:
            raise NotFound("HTTP 404")
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer).encode()

    def timeline(self, *pages, uid=ME, replies=True, end=True):
        """Pages in order. The last one goes on with posts from long ago, as on a real timeline, unless told not to."""
        if end and isinstance(pages[-1], list):
            authors = [row["author"] for page in pages if isinstance(page, list) for row in page]
            author = next((who for who in authors if who.get("id") == uid), person(uid=uid))
            pages = *pages[:-1], pages[-1] + [post(ago(days=days), "Long ago", author=author) for days in (90, 91)]
        cursor = ""
        for n, rows in enumerate(pages):
            query = "&".join(filter(None, ["with_replies=1" if replies else "", cursor and "cursor=" + cursor]))
            cursor = f"c{n}{int(replies)}"
            self.answers[f"profile/id:{uid}/statuses" + ("?" + query if query else "")] = rows if isinstance(
                rows, Exception) else dict(code=200, results=rows, cursor=dict(top="", bottom=cursor))

    def status(self, row):
        self.answers["status/" + row["id"]] = dict(code=200, status=row)

    def thread(self, asked, rows):
        focal = next((r for r in rows if r["id"] == asked), rows[-1])
        self.answers["thread/" + asked] = dict(code=200, status=focal, thread=rows)

    def count(self, kind):
        return sum(path.startswith(kind) for path in self.asked)
