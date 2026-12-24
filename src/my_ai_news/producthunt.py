"""One finished day of the Product Hunt leaderboard, read by an agent in a browser.

Plain requests to producthunt.com meet a Cloudflare check. The agent reads the
day's "All" leaderboard and saves every ranked launch with enough votes.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from .agent_files import checked, count, read, text, utc, words

MIN_VOTES = 50
AFTER = 10  # Places to read past the last launch that counts. Votes still move a little once the ranks are fixed.
PACIFIC = ZoneInfo("America/Los_Angeles")  # Product Hunt days follow Pacific time
_FIELDS = {"rank", "name", "tagline", "topics", "url", "votes", "comments"}
_PRODUCT = re.compile(r"https://www\.producthunt\.com/products/([a-z0-9][a-z0-9-]{0,99})")


def source(day: date) -> str:
    return f"https://www.producthunt.com/leaderboard/daily/{day.year}/{day.month}/{day.day}/all"


@dataclass(frozen=True)
class Launch:
    day: date
    rank: int
    name: str
    tagline: str
    topics: tuple[str, ...]
    url: str
    slug: str
    votes: int
    comments: int


@dataclass(frozen=True)
class Board:
    day: date
    observed: datetime
    launches: list[Launch]
    below: list[tuple[int, int]]  # Rank and votes of the launches read but left out


def _launch(row, day):
    if not isinstance(row, dict) or set(row) != _FIELDS:
        raise ValueError("产品的字段和约定不符，不接受制作者等其他字段")
    match = _PRODUCT.fullmatch(row["url"]) if isinstance(row["url"], str) else None
    if not match:
        raise ValueError("产品地址不是 producthunt.com/products/ 下的页面")
    tagline = row["tagline"]
    if not isinstance(tagline, str) or len(tagline) > 300:
        raise ValueError("简介格式异常")
    return Launch(day, count(row["rank"], 1), text(row["name"], 120), " ".join(tagline.split()),
                  words(row["topics"]), row["url"], match[1], count(row["votes"]), count(row["comments"]))


def load(path: Path, now: datetime) -> Board:
    """Every launch of one finished day with enough votes, and proof that none was missed on the way."""
    data = read(path, {"source", "day", "observed", "launches", "below"}, "Product Hunt")

    def check():
        day = date.fromisoformat(data["day"]) if isinstance(data["day"], str) else None
        if day is None or data["source"] != source(day):
            raise ValueError("来源不是这一天的全部发布榜")
        observed = utc(data["observed"])
        closed = datetime.combine(day + timedelta(days=1), time(), PACIFIC)
        if not closed <= observed <= now + timedelta(minutes=5) or observed - closed > timedelta(days=30):
            raise ValueError("这一天按太平洋时间还没结束，或读取时间在未来、晚于结束 30 天")
        rows = data["launches"]
        if not isinstance(rows, list) or not rows:
            raise ValueError("没有产品")
        launches = [_launch(row, day) for row in rows]
        if len({l.slug for l in launches}) != len(launches):
            raise ValueError("同一产品出现两次")
        if not isinstance(data["below"], list) or not all(isinstance(p, list) and len(p) == 2 for p in data["below"]):
            raise ValueError("below 要逐个写没过线的 [名次, 票数]")
        below = [(count(rank, 1), count(votes)) for rank, votes in data["below"]]
        if any(l.votes < MIN_VOTES for l in launches) or any(votes >= MIN_VOTES for _, votes in below):
            raise ValueError(f"不足 {MIN_VOTES} 票的只写进 below，够 {MIN_VOTES} 票的只写进 launches")
        # Launches can share a rank, and the next one then skips a number. A rank ahead of its place means one is missing.
        ranks = sorted([l.rank for l in launches] + [rank for rank, _ in below])
        if missing := next((n for n, rank in enumerate(ranks, 1) if rank > n), 0):
            raise ValueError(f"名次读到第 {missing} 名时有缺口")
        last = max(l.rank for l in launches)
        if sum(rank > last for rank, _ in below) < AFTER:
            raise ValueError(f"最后一个过线的是第 {last} 名，之后至少还要读 {AFTER} 名，才能确认名单没有截断")
        return Board(day, observed, sorted(launches, key=lambda l: l.rank), below)

    return checked("Product Hunt", check)
