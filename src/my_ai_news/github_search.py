"""Read the public GitHub repository search, checking both IDs and visible links."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
import re
import sqlite3
from urllib.parse import urlencode

from lxml import etree, html

from .http import Client, CollectionError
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
    description: str = ""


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
        # A search hit can have no description. Do not borrow a topic or text
        # from an adjacent result when the markup changes.
        descriptions = titles[0].xpath("ancestor::h3[1]/following-sibling::*[1]"
                                       "[self::div[starts-with(@class,'Content__')]]")
        description = text(descriptions[0]) if len(descriptions) == 1 else ""
        rows.append(Candidate(rid, name, count, description))
    return SearchPage(total, pages, rows)


def capture(db: sqlite3.Connection, client: Client, limit: int) -> date:
    """Keep the first consistent, explicitly bounded sample for each UTC day."""
    day = datetime.now(timezone.utc).date()
    if db.execute("SELECT 1 FROM github_search WHERE day=?", (day.isoformat(),)).fetchone():
        return day
    if limit < 1:
        raise ValueError("至少读取一页")
    records = []
    ids, names = set(), set()
    previous = None
    for number in range(1, limit + 1):
        data = client.get(search_url(day, number))
        observed = datetime.now(timezone.utc)
        if observed.date() != day:
            raise CollectionError("搜索跨过 UTC 午夜，未保存混合日期的结果")
        result = parse_page(data, day, number)
        if number == 1:
            total, pages, size = result.total, result.pages, len(result.rows)
        elif (total, pages) != (result.total, result.pages):
            raise CollectionError("分页期间搜索结果总数变化，未保存")
        if number < pages and (len(result.rows) != size or len(records) + size >= total):
            raise CollectionError("搜索结果中间页长度变化，未保存")
        for row in result.rows:
            if row.repo_id in ids or row.name.lower() in names:
                raise CollectionError("搜索结果含重复仓库，未保存")
            if previous is not None and row.stars > previous:
                raise CollectionError("搜索结果跨页排序变化，未保存")
            previous = row.stars
            ids.add(row.repo_id)
            names.add(row.name.lower())
            records.append((day.isoformat(), len(records) + 1, number,
                            observed.isoformat(timespec="seconds"), total, pages,
                            row.repo_id, row.name, row.stars, row.description))
        if number == pages:
            if len(records) != total:
                raise CollectionError("末页合计与搜索总数不符，未保存")
            break
    with db:
        db.executemany("""
            INSERT INTO github_search(day, position, page, observed, total, pages, repo_id, repo, stars, description)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, records)
    return day


def snapshot(db: sqlite3.Connection, day: date) -> list[sqlite3.Row]:
    if not db.execute("PRAGMA table_info(github_search)").fetchone():
        raise CollectionError(f"{day} 没有新仓库搜索快照")
    rows = db.execute("""
        SELECT curr.*, curr.stars - prev.stars AS growth
        FROM github_search curr LEFT JOIN github_search prev
          ON prev.repo_id=curr.repo_id AND prev.day=date(curr.day,'-1 day')
        WHERE curr.day=? ORDER BY curr.position
    """, (day.isoformat(),)).fetchall()
    if not rows:
        raise CollectionError(f"{day} 没有新仓库搜索快照")
    return rows


def render_search(db: sqlite3.Connection, day: date) -> str:
    rows = snapshot(db, day)
    last = rows[-1]
    coverage = "只读了部分结果" if last["page"] < last["pages"] else "已核对末页合计"
    lines = [f"# GitHub 新仓库搜索 · {day}", "",
             f"[查看搜索条件]({search_url(day)}) · 最近 7 天创建，超过 100 星，按总星数降序。",
             f"{coverage}，收录候选 {len(rows)} / {last['total']}，页数 {last['page']} / {last['pages']}。",
             "", "按 UTC 记录。变化是同一仓库编号与前一日快照的总星数之差，缺少对照时留空。",
             "分页时结果可能变化。尚未核实 AI 相关性、项目质量或 star 真实性。", "",
             "| 顺序 | 仓库 | 总 star | 较前一日 | 页码 | 观察时间（UTC） |",
             "|---:|---|---:|---:|---:|---|"]
    for row in rows:
        growth = "" if row["growth"] is None else f"{row['growth']:+d}"
        repo = row["repo"]
        lines.append(f"| {row['position']} | [`{repo}`]({SITE}/{repo}) | {row['stars']} | "
                     f"{growth} | {row['page']} | {row['observed'][11:19]} |")
    return "\n".join(lines) + "\n"
