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
    next_votes: int | None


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
    """The top launches of one finished day, without a gap before the vote line."""
    data = read(path, {"source", "day", "observed", "launches", "next_votes"}, "Product Hunt")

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
        if [l.rank for l in launches] != list(range(1, len(launches) + 1)):
            raise ValueError("名次不是从 1 开始连续排列")
        if len({l.slug for l in launches}) != len(launches):
            raise ValueError("同一产品出现两次")
        votes = [l.votes for l in launches]
        if votes != sorted(votes, reverse=True) or votes[-1] < MIN_VOTES:
            raise ValueError(f"票数没有随名次下降，或混入了不足 {MIN_VOTES} 票的产品")
        after = data["next_votes"]
        if after is not None and (count(after) >= MIN_VOTES or after > votes[-1]):
            raise ValueError(f"下一名的票数不低于 {MIN_VOTES}，名单可能被截断")
        return Board(day, observed, launches, after)

    return checked("Product Hunt", check)
