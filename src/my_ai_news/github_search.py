"""Read the public GitHub repository search, checking both IDs and visible links."""

from dataclasses import dataclass
from datetime import date, timedelta
import json
import re
from urllib.parse import urlencode

from lxml import etree, html

from .http import CollectionError
from .readers import text

SITE = "https://github.com"


def search_url(day: date, page: int = 1) -> str:
    query = f"created:>{day - timedelta(days=7)} stars:>100"
    params = {"q": query, "type": "repositories", "s": "stars", "o": "desc"}
    if page > 1:
        params["p"] = str(page)
    return SITE + "/search?" + urlencode(params)


@dataclass(frozen=True)
class Candidate:
    repo_id: int
    name: str
    stars: int


@dataclass(frozen=True)
class SearchPage:
    total: int
    pages: int
    rows: list[Candidate]


def parse_page(data: bytes, day: date, number: int) -> SearchPage:
    try:
        doc = html.fromstring(data.decode("utf-8"))
        return _parse(doc, day, number)
    except (ValueError, KeyError, TypeError, IndexError, RecursionError, etree.LxmlError) as exc:
        raise CollectionError("无法核对 GitHub 仓库搜索页结构") from exc


def _parse(doc, day, number):
    path = search_url(day, number).removeprefix(SITE)
    buttons = doc.xpath('//button[@data-testid="sort-button"]')
    if (doc.xpath("//react-app/@initial-path") != [path] or len(buttons) != 1
            or text(buttons[0]) != "Sort by: Most stars"):
        raise CollectionError("仓库搜索条件或排序不符")
    script, = doc.xpath('//script[@data-target="react-app.embeddedData"]/text()')
    result = json.loads(script)["payload"]["blackbirdSearchRoute"]
    total, pages, current = result["result_count"], result["page_count"], result["page"]
    if (result["type"] != "repositories" or result["errors"]
            or not all(type(n) is int and 0 < n < 2**63 for n in (total, pages, current))
            or current != number or not number <= pages <= total):
        raise CollectionError("仓库搜索页码、总数或结果类型异常")
    upcoming = [search_url(day, number + 1)] if number < pages else []
    if doc.xpath('//a[@rel="next"]/@href') != upcoming:
        raise CollectionError("搜索结果的下一页不连续或查询条件改变")

    stars = [a for a in doc.xpath("//a[@href]") if a.get("href").endswith("/stargazers")]
    entries = result["results"]
    if not entries or len(entries) > total or len(entries) != len(stars):
        raise CollectionError("搜索结果为空或与页面计数行数不符")
    rows = []
    for record, link in zip(entries, stars):
        repo = record["repo"]["repository"]
        rid = repo["id"]
        name = repo["owner_login"] + "/" + repo["name"]
        if (record["public"] is not True or type(rid) is not int or not 0 < rid < 2**63
                or str(rid) != record["id"] or not re.fullmatch(r"[A-Za-z0-9-]+/[\w.-]+", name, re.ASCII)
                or repo["name"] in (".", "..")):
            raise CollectionError("仓库编号、名称或公开状态异常")
        href = "/" + name
        titles = doc.xpath("//a[@href=$href]", href=href)
        if (len(titles) != 1 or text(titles[0]).replace(" ", "") != name
                or link.get("href") != href + "/stargazers"):
            raise CollectionError("搜索页仓库名与链接不对应")
        count = record["followers"]
        if (type(count) is not int or not 100 < count < 2**63
                or link.get("aria-label") != f"{count} stars"):
            raise CollectionError("无法核对精确 star 数")
        if rows and rows[-1].stars < count:
            raise CollectionError("仓库没有按 star 数降序排列")
        rows.append(Candidate(rid, name, count))
    return SearchPage(total, pages, rows)
