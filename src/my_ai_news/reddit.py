"""Shared subreddit list and post format, plus dated lookups in the Arctic Shift archive."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from html import unescape
import json
import re
import time
from urllib.parse import urlencode, urlsplit

from .catalog import ROOT
from .http import CollectionError, Restricted
from .items import canonical, clean
from .readers import MEDIA

LIST = ROOT / "docs/sources/communities/communities.md"
API = "https://arctic-shift.photon-reddit.com/api/posts/search"
MIN_SCORE = 50
_SIZE = 100
_PAGES = 10
_RETRY_AFTER = 10  # seconds; the archive answers 422 when a query times out
_FIELDS = "id,title,created_utc,score,num_comments,url,subreddit,selftext"
_NAME = r"[A-Za-z0-9][A-Za-z0-9_]{1,20}"
_LISTED = re.compile(rf"https://www\.reddit\.com/r/({_NAME})/?")
_PICTURE = re.compile(r"!\[[^\]\n]*\]\([^)\n]*\)|<?https://(?:i|preview)\.redd\.it/[^\s)>]+>?")
_VIDEO = re.compile(r"<?https://(?:www\.)?reddit\.com/link/\w+/video/\w+/player>?")
_ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")  # Markdown puts a backslash before punctuation it must not read.


class Outage(CollectionError):
    """The archive itself is failing, so other boards and days would fail the same way."""


@dataclass(frozen=True)
class Post:
    id: str
    title: str
    created: datetime
    score: int
    comments: int
    thread: str
    link: str  # empty unless the post points outside Reddit
    text: str = ""  # what the author wrote under the title


def subreddits(names=()) -> list[str]:
    """The listed subreddits, or the given ones in the list's spelling."""
    rows = [line.split("|") for line in LIST.read_text(encoding="utf-8").splitlines() if line.startswith("|")]
    listed = {}
    for row in rows:
        if len(row) >= 4 and (match := _LISTED.fullmatch(row[2].strip())):
            listed.setdefault(match[1].casefold(), match[1])
    if not names:
        return list(listed.values())
    chosen = {}
    for name in names:
        if not re.fullmatch(_NAME, name):
            raise CollectionError("subreddit 名称只能含字母、数字和下划线，不带 r/")
        chosen.setdefault(name.casefold(), listed.get(name.casefold(), name))
    return list(chosen.values())


def _text(value, address):
    """The author's own words. A post that only shows something leaves a marker, so it is known to hold no more."""
    if value is not None and not isinstance(value, str):
        raise CollectionError("帖子正文格式异常")
    text = unescape(value or "").replace("\u200b", "").strip()
    if re.fullmatch(r"\[(?:removed|deleted|removed by reddit)\]", text, re.I):
        return ""
    text = _VIDEO.sub(MEDIA[1], _PICTURE.sub(MEDIA[0], text))
    if text := _ESCAPED.sub(r"\1", text).strip():
        return text
    if address.hostname == "v.redd.it":
        return MEDIA[1]
    return MEDIA[0] if address.hostname == "i.redd.it" or address.path.startswith("/gallery/") else ""


def parse_post(row, name):
    pid, title, stamp = row["id"], row["title"], row["created_utc"]
    score, comments, url = row["score"], row["num_comments"], row.get("url") or ""
    if (any(type(n) is not int for n in (stamp, score, comments)) or comments < 0
            or not isinstance(pid, str) or not re.fullmatch(r"[a-z0-9]{1,12}", pid)
            or not isinstance(title, str) or not isinstance(url, str)
            or not isinstance(row["subreddit"], str) or row["subreddit"].casefold() != name.casefold()):
        raise CollectionError("帖子编号、版块或热度格式异常")
    created = datetime.fromtimestamp(stamp, timezone.utc)
    thread = f"https://www.reddit.com/r/{row['subreddit']}/comments/{pid}/"
    link, address = "", urlsplit(url)
    host = (address.hostname or "").lower()
    if host and not host.endswith(("reddit.com", "redd.it")):
        try:
            canonical(url)
            link = url
        except CollectionError:
            pass
    return Post(pid, clean(title), created, score, comments, thread, link, _text(row.get("selftext"), address))


def _read(client, url):
    try:
        return client.get(url)
    except Restricted:
        raise  # The archive asked to be left alone. That is no outage to try again in a few minutes.
    except CollectionError as exc:
        if re.match(r"HTTP 5\d\d", str(exc)):
            raise Outage(f"Arctic Shift 服务出错（{exc}）") from exc
        if str(exc) != "HTTP 422":
            raise
    time.sleep(_RETRY_AFTER)
    try:
        return client.get(url)
    except CollectionError as exc:
        if str(exc) != "HTTP 422":
            raise
        raise CollectionError("Arctic Shift 查询超时（HTTP 422），重试一次仍失败，请稍后重跑这一天") from exc


def posts(client, name: str, day: date) -> list[Post]:
    """Every post of one UTC day, oldest first. Reject gaps and shifting pages."""
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    found, after = {}, int(start.timestamp())
    for _ in range(_PAGES):
        query = dict(subreddit=name, after=after, before=int(end.timestamp()),
                     limit=_SIZE, sort="asc", fields=_FIELDS)
        try:
            rows = json.loads(_read(client, API + "?" + urlencode(query)))["data"]
            if not isinstance(rows, list) or len(rows) > _SIZE:
                raise CollectionError("归档接口返回的结果格式异常")
            page = [parse_post(row, name) for row in rows]
        except (AttributeError, TypeError, ValueError, KeyError, OverflowError, RecursionError) as exc:
            raise CollectionError("无法核对 Arctic Shift 返回的帖子数据") from exc
        if any(not start <= p.created <= end for p in page):
            raise CollectionError("帖子时间超出查询的发帖日")
        if any(a.created > b.created for a, b in zip(page, page[1:])):
            raise CollectionError("帖子没有按发帖时间排序")
        fresh = [p for p in page if p.id not in found and p.created < end]
        found.update((p.id, p) for p in fresh)
        if len(rows) < _SIZE:
            return list(found.values())
        if not fresh:
            raise CollectionError("翻页没有读到新帖子，没能核实当天全部帖子")
        # Whether `after` includes its own second is not documented. Ask for
        # that second again and drop the repeats by ID.
        after = int(page[-1].created.timestamp()) - 1
    raise CollectionError("查询超过本次分页上限，没能核实当天全部帖子")
