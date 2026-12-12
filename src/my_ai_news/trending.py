"""GitHub's public daily directory. Rankings are observations, not endorsements."""

from dataclasses import dataclass
import re

from lxml import etree, html

from .http import CollectionError
from .readers import text

URL = "https://github.com/trending"


@dataclass(frozen=True)
class Repository:
    name: str
    stars: int
    today: int


def _count(value: str) -> int:
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", value):
        raise CollectionError("榜单缺少精确的 star 数")
    return int(value.replace(",", ""))


def parse_daily(data: bytes) -> list[Repository]:
    try:
        document = html.fromstring(data.decode("utf-8"))
    except (ValueError, etree.LxmlError) as exc:
        raise CollectionError("GitHub 日榜页面无法解析") from exc
    filters = {text(e) for e in document.xpath("//main//summary")}
    if not {"Spoken Language: Any", "Language: Any", "Date range: Today"} <= filters:
        raise CollectionError("没能核实是全语言的 GitHub 日榜")
    rows = document.xpath("//main//article | //main//*[contains(concat(' ',normalize-space(@class),' '),' Box-row ')]")
    if not rows:
        raise CollectionError("日榜没有解析到仓库，请检查页面")
    repos, seen = [], set()
    for row in rows:
        links = row.xpath(".//h2/a[@href]")
        if len(links) != 1:
            raise CollectionError("日榜仓库缺少唯一链接")
        href = links[0].get("href")
        if (not re.fullmatch(r"/[A-Za-z0-9-]+/[A-Za-z0-9._-]+", href)
                or href.rsplit("/", 1)[1] in (".", "..")
                or text(links[0]).replace(" ", "") != href[1:]):
            raise CollectionError("仓库名与链接无法对应")
        name = href[1:]
        if name.lower() in seen:
            raise CollectionError("日榜出现重复仓库")
        seen.add(name.lower())
        total = row.xpath(".//a[@href=$url]", url=href + "/stargazers")
        today = row.xpath(".//span[contains(., 'today')]")
        if len(total) != 1 or len(today) != 1:
            raise CollectionError("日榜仓库缺少独立的总数或当天新增")
        change = re.fullmatch(r"([0-9,]+) stars? today", text(today[0]))
        if not change:
            raise CollectionError("无法核对当天新增的 star 数")
        repos.append(Repository(name, _count(text(total[0])), _count(change[1])))
    return repos
