"""Read a public Hugging Face Daily Papers listing, without opening papers or repositories."""

from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import re

from lxml import etree, html

from .http import CollectionError
from .items import clean
from .readers import text

URL = "https://huggingface.co/papers"


@dataclass(frozen=True)
class Paper:
    id: str
    title: str
    published: date
    votes: int
    repo: str
    stars: int | None


@dataclass(frozen=True)
class Listing:
    day: date
    previous: date | None
    papers: list[Paper]


def _date(value: str) -> date:
    stamp = datetime.fromisoformat(value)
    if not stamp.tzinfo:
        raise CollectionError("论文时间缺少时区")
    return stamp.astimezone(timezone.utc).date()


def _count(value: int) -> int:
    if type(value) is not int or not 0 <= value < 2**63:
        raise CollectionError("论文点赞或仓库星数不可核实")
    return value


def _paper(card, row, day):
    paper = row["paper"]
    pid = paper["id"]
    title = clean(paper["title"])
    links = card.xpath(".//h3/a[@href]")
    if (not re.fullmatch(r"[0-9]{4}\.[0-9]{4,5}", pid)
            or len(links) != 1 or links[0].get("href") != "/papers/" + pid
            or not title or text(links[0]) != title or clean(row["title"]) != title):
        raise CollectionError("论文标题或编号和页面不一致")
    if _date(paper["submittedOnDailyAt"]) != day:
        raise CollectionError("论文提交上榜日期与榜单日期不符")
    votes = _count(paper["upvotes"])
    # Read the visible number only. Never request the sign-in target.
    counts = card.xpath(".//a[@href=$path]", path="/login?next=%2Fpapers%2F" + pid)
    if len(counts) != 1 or (text(counts[0]) != str(votes)
                            and not (votes == 0 and text(counts[0]) == "-")):
        raise CollectionError("论文点赞数与页面不符")
    repo = paper.get("githubRepo") or ""
    stars = paper.get("githubStars")
    if repo:
        match = re.fullmatch(r"https://github\.com/([A-Za-z0-9-]+/[\w.-]+)/?", repo, re.ASCII)
        if not match or match[1].split("/")[1] in (".", ".."):
            raise CollectionError("论文对应的仓库地址格式异常")
        repo = match[1]
    if stars is not None:
        if not repo:
            raise CollectionError("论文有仓库星数但缺少仓库地址")
        stars = _count(stars)
    # The enclosing card's publishedAt can fall on a different calendar day.
    return Paper(pid, title, _date(paper["publishedAt"]), votes, repo, stars)


def parse_listing(raw: bytes, requested: date | None = None) -> Listing:
    try:
        doc = html.fromstring(raw.decode("utf-8"))
        root, = doc.xpath('//*[@data-target="DailyPapers"]')
        props = json.loads(root.get("data-props"))
        if props["periodType"] != "day" or props["isTrending"] is not False:
            raise CollectionError("没能核实是每日论文榜")
        day = date.fromisoformat(props["dateString"])
        if requested is not None and requested != day:
            raise CollectionError("论文榜日期与请求的日期不一致")
        previous = date.fromisoformat(props["prevDate"]) if props.get("prevDate") else None
        if previous and (previous >= day or not root.xpath(
                ".//a[@href=$path]", path=f"/papers/date/{previous}")):
            raise CollectionError("论文榜上一期的日期和入口不符")
        cards = root.xpath(".//article")
        rows = props["dailyPapers"]
        if not cards or len(cards) != len(rows):
            raise CollectionError("论文卡片为空或与页面记录数不符")
        papers = [_paper(card, row, day) for card, row in zip(cards, rows)]
        if len({paper.id for paper in papers}) != len(papers):
            raise CollectionError("论文榜出现重复编号")
        return Listing(day, previous, papers)
    except (AttributeError, TypeError, ValueError, KeyError, RecursionError, OverflowError, etree.LxmlError) as exc:
        raise CollectionError("无法核对每日论文榜页面结构") from exc
