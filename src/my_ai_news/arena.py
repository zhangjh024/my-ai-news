"""The top of the Arena leaderboards, read by an agent in a browser.

Plain requests to arena.ai meet a Cloudflare check. Each board page shows its
top 15 by default; the agent saves those rows with the date the page shows.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
import re

from .agent_files import checked, count, read, text, utc

BOARDS = {
    "/leaderboard/chat/text": "文本",
    "/leaderboard/code/webdev": "WebDev",
    "/leaderboard/agent": "Agent",
    "/leaderboard/image/text-to-image": "文生图",
    "/leaderboard/video/text-to-video": "文生视频",
}
_TOP = 15
_SLUG = re.compile(r"[a-z0-9][a-z0-9.-]{0,99}")
_PRICE = re.compile(r"\$[0-9]+(?:\.[0-9]+)?|N/A")
_TIME = re.compile(r"[0-9]+(?:\.[0-9]+)? min|N/A")


@dataclass(frozen=True)
class Row:
    board: str
    rank: int
    model: str
    slug: str
    score: int
    price: str
    minutes: str  # only the Agent board shows time per task

    @property
    def url(self):
        return f"https://arena.ai{self.board}/models/{self.slug}"


@dataclass(frozen=True)
class Board:
    path: str
    shown: date
    total: int
    unit: str
    models: int
    rows: list[Row]


def _row(raw, path):
    fields = {"rank", "model", "slug", "score", "price"} | ({"time"} if path == "/leaderboard/agent" else set())
    if not isinstance(raw, dict) or set(raw) != fields:
        raise ValueError("榜单行的字段和约定不符")
    slug, price = raw["slug"], raw["price"]
    minutes = raw.get("time", "")
    if (not isinstance(slug, str) or not _SLUG.fullmatch(slug) or not isinstance(price, str)
            or not _PRICE.fullmatch(price)
            or ("time" in raw and (not isinstance(minutes, str) or not _TIME.fullmatch(minutes)))):
        raise ValueError("模型标识、价格或耗时格式异常")
    return Row(path, count(raw["rank"], 1), text(raw["model"], 120), slug, count(raw["score"], 1), price, minutes)


def _board(raw, observed):
    if not isinstance(raw, dict) or set(raw) != {"path", "shown", "total", "unit", "models", "rows"}:
        raise ValueError("子榜的字段和约定不符")
    path = raw["path"]
    if path not in BOARDS:
        raise ValueError("不是清单里的五个子榜之一")
    shown = date.fromisoformat(raw["shown"])
    if shown > observed.date() or (observed.date() - shown).days > 400:
        raise ValueError("页面日期在读取日之后，或早于一年多前")
    unit = raw["unit"]
    if unit != ("sessions" if path == "/leaderboard/agent" else "votes"):
        raise ValueError("计数单位和子榜不符")
    models, rows = count(raw["models"], 1), raw["rows"]
    if not isinstance(rows, list) or not 0 < len(rows) <= min(_TOP, models):
        raise ValueError("行数为空、超过 15 行或超过模型总数")
    parsed = [_row(r, path) for r in rows]
    if [r.rank for r in parsed] != list(range(1, len(parsed) + 1)):
        raise ValueError("名次不是从 1 开始连续排列")
    scores = [r.score for r in parsed]
    if scores != sorted(scores, reverse=True) or len({r.slug for r in parsed}) != len(parsed):
        raise ValueError("分数没有随名次下降，或同一模型出现两次")
    return Board(path, shown, count(raw["total"], 1), unit, models, parsed)


def load(path: Path, now: datetime) -> tuple[datetime, list[Board]]:
    data = read(path, {"source", "observed", "boards"}, "Arena")

    def check():
        if data["source"] != "https://arena.ai/leaderboard":
            raise ValueError("来源不是 Arena 榜单")
        observed = utc(data["observed"])
        if not now - timedelta(days=7) <= observed <= now + timedelta(minutes=5):
            raise ValueError("读取时间在未来，或早于七天前")
        boards = data["boards"]
        if not isinstance(boards, list) or not boards:
            raise ValueError("没有子榜")
        parsed = [_board(b, observed) for b in boards]
        if len({b.path for b in parsed}) != len(parsed):
            raise ValueError("同一子榜出现两次")
        return observed, parsed

    return checked("Arena", check)
