"""Linux.do topics an agent read in a verified browser and saved to a file.

The program never requests linux.do: every plain request meets a Cloudflare check.
It only checks the file and keeps topics, never authors or post text.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .agent_files import checked, count, read, text, utc, words

SOURCE = "https://linux.do/top?period=daily"
MIN_LIKES = 50
_PAGE = 50
_FIELDS = {"id", "title", "category", "tags", "created_at", "posts_count", "views", "like_count"}


@dataclass(frozen=True)
class Topic:
    id: int
    title: str
    created: datetime
    likes: int
    replies: int
    views: int
    category: str
    tags: tuple[str, ...]

    @property
    def url(self):
        return f"https://linux.do/t/topic/{self.id}"


@dataclass(frozen=True)
class Reading:
    observed: datetime
    pages: int
    seen: int
    topics: list[Topic]


def _topic(row, observed):
    if not isinstance(row, dict) or set(row) != _FIELDS:
        raise ValueError("主题的字段和约定不符，不接受作者、正文等其他字段")
    created = utc(row["created_at"])
    if not observed - timedelta(days=3) <= created <= observed:
        raise ValueError("发帖时间不在读取前三天内")
    return Topic(count(row["id"], 1), text(row["title"]), created, count(row["like_count"]),
                 count(row["posts_count"], 1) - 1, count(row["views"]), text(row["category"], 60),
                 words(row["tags"]))


def load(path: Path, now: datetime) -> Reading:
    """Refuse the whole file if any part of it cannot be checked."""
    data = read(path, {"source", "observed", "pages", "seen", "topics"}, "Linux.do")

    def check():
        if data["source"] != SOURCE:
            raise ValueError("来源不是当天热门页")
        observed = utc(data["observed"])
        if not now - timedelta(days=7) <= observed <= now + timedelta(minutes=5):
            raise ValueError("读取时间在未来，或早于七天前")
        pages, seen, rows = count(data["pages"], 1), count(data["seen"], 1), data["topics"]
        if pages > 40 or seen > pages * _PAGE or not isinstance(rows, list) or not 0 < len(rows) <= seen:
            raise ValueError("页数、读到的主题数和文件里的主题数对不上")
        topics = [_topic(row, observed) for row in rows]
        if len({t.id for t in topics}) != len(topics):
            raise ValueError("主题编号重复")
        return Reading(observed, pages, seen, topics)

    return checked("Linux.do", check)
