"""Read the page of an official article whose title and lead did not say enough to place it."""

from datetime import datetime, timezone
import re
from urllib.parse import urlsplit

from lxml import etree

from . import article, http, state
from .community_body import BLOCKED, FAILED, GONE, OK, UNSURE, WAIT, due

SCHEMA = """
-- One row for each try, so a failure keeps its reason and a retry has a limit. material is the title and
-- lead that left the article undecided. body is empty unless the page was read.
CREATE TABLE IF NOT EXISTS official_bodies (
    id INTEGER PRIMARY KEY,
    link TEXT NOT NULL,
    material TEXT NOT NULL,
    url TEXT NOT NULL,
    at TEXT NOT NULL,
    outcome TEXT NOT NULL,
    reason TEXT NOT NULL,
    body TEXT NOT NULL
)
"""
LEAST = 200  # Characters. A page with less than this shows a notice or a video, not an article.


class _Unsuitable(ValueError):
    """The page answered, but it is not the article that was listed. The message is written for a person."""


def _alike(listed, shown):
    """Page titles add the site's name or change a quote mark. A notice or a front page shares hardly a word."""
    wanted, found = (set(re.findall(r"\w+", text.casefold())) for text in (listed, shown))
    return 2 * len(wanted & found) >= len(wanted)


def _fetch(client, url, title, hosts):
    try:
        data = client.get(url, follow=False)
    except http.Redirect as exc:
        # An article can move between the company's own sites. Anywhere else is not followed.
        if urlsplit(exc.target).hostname not in {*hosts, urlsplit(url).hostname}:
            raise _Unsuitable("原文地址跳转到清单以外的网站") from exc
        url = exc.target
        data = client.get(url)
    page = article.read_page(data, url, ("//article", "//main", "generic"))
    if not _alike(title, page.title):
        raise _Unsuitable(f"页面标题是「{page.title[:60]}」，和列表里的对不上")
    if page.paid or len(page.body) < LEAST:
        raise _Unsuitable("页面上没有可读的正文")
    return page.body


def _read(client, url, title, hosts):
    """One try. Returns how it ended, why, and the text when there is one."""
    try:
        return OK, "", _fetch(client, url, title, hosts)
    except http.Restricted as exc:
        return BLOCKED, str(exc), ""
    except http.NotFound as exc:
        return GONE, str(exc), ""
    except http.CollectionError as exc:
        return FAILED, str(exc), ""
    except _Unsuitable as exc:
        return UNSURE, str(exc), ""
    except (UnicodeError, etree.LxmlError, ValueError, KeyError, TypeError, IndexError):
        return UNSURE, "页面的结构读不懂", ""


def known(raw):
    """What is known of each page so far, by article and material: its text, or how the tries at it went."""
    if not raw.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='official_bodies'").fetchone():
        return {}
    found = {}
    for r in raw.execute("SELECT * FROM official_bodies ORDER BY id"):
        before = found.get((r["link"], r["material"]), {"failed": 0, "body": ""})
        found[r["link"], r["material"]] = dict(
            at=r["at"], outcome=r["outcome"], reason=r["reason"], url=r["url"], body=r["body"] or before["body"],
            failed=0 if r["outcome"] == OK else before["failed"] + 1)
    return found


def collect(directory, articles, hosts):
    """Request each page that is due and keep every try at once. Returns what is known of the pages afterwards."""
    with state.read_database(directory) as raw:
        pages = known(raw)
    now = datetime.now(timezone.utc)
    refused = {urlsplit(p["url"]).hostname for p in pages.values()
               if p["outcome"] == BLOCKED and now - datetime.fromisoformat(p["at"]) < WAIT}
    client = None
    for one in articles:
        page, host = pages.get((one.link, one.material)), urlsplit(one.url).hostname
        if host in refused or page and (page["body"] or not due(
                (page["failed"], page["at"], page["outcome"], page["reason"]), now)):
            continue
        client = client or http.Client(official=True)
        outcome, reason, body = _read(client, one.url, one.input["title"], hosts)
        if outcome == BLOCKED:
            refused.add(host)
        # The page is read already. Whoever is writing the library is let finish.
        with state.database(directory, supplement=True, wait=600) as raw, raw:
            raw.execute(SCHEMA)
            raw.execute("INSERT INTO official_bodies (link,material,url,at,outcome,reason,body) VALUES (?,?,?,?,?,?,?)",
                        (one.link, one.material, one.url, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         outcome, reason[:200], body))
            pages = known(raw)
    return pages
