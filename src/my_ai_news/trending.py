"""GitHub's public daily directory. Rankings are observations, not endorsements."""

from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import re
import sqlite3

from lxml import etree, html

from . import raw_files
from .http import Client, CollectionError
from .readers import text

URL = "https://github.com/trending"


@dataclass(frozen=True)
class Repository:
    name: str
    stars: int
    today: int
    repo_id: int | None = None
    description: str = ""
    language: str = ""
    forks: int | None = None


def public_readme(data, repo, *, allow_missing=False):
    """Match the public repository, not a fork, redirect, profile or search result."""
    try:
        doc = html.fromstring(data.decode("utf-8"))
        url = f"https://github.com/{repo}"
        if doc.xpath('//meta[@property="og:url"]/@content') != [url]:
            raise CollectionError("仓库规范地址与请求地址不一致")
        for key, value in (("nwo", repo), ("public", "true"), ("is_fork", "false")):
            name = "octolytics-dimension-repository_" + key
            if doc.xpath('//meta[@name=$name]/@content', name=name) != [value]:
                raise CollectionError("没能核实仓库全名、公开状态或原始仓库身份")
        raw, = doc.xpath('//meta[@name="octolytics-dimension-repository_id"]/@content')
        if not re.fullmatch("[1-9][0-9]*", raw) or int(raw) >= 2**63:
            raise CollectionError("没能核实仓库编号")
        articles = doc.xpath('//article[contains(concat(" ", normalize-space(@class), " "), " markdown-body ")]')
        if not articles:
            if allow_missing:
                return int(raw), None
            raise CollectionError("仓库首页未显示 README 正文")
        if len(articles) != 1:
            raise CollectionError("仓库首页有多个正文区，无法核对仓库 README")
        return int(raw), articles[0]
    except (ValueError, etree.LxmlError) as exc:
        raise CollectionError("无法核对仓库 README") from exc


def project(data, repo):
    rid, article = public_readme(data, repo)
    doc = article.getroottree()
    about = {text(p) for p in doc.xpath('//h2[normalize-space(.)="About"]/following-sibling::p[1]')}
    if len(about) != 1 or not text(article):
        raise CollectionError("仓库缺少可核对的简介或 README")
    description = about.pop()
    if (not description or doc.xpath('//meta[@property="og:description"]/@content')
            != [f"{description} - {repo}"]):
        raise CollectionError("仓库简介与页面分享说明不一致")
    return rid, description


def _repository_id(link) -> int | None:
    """Use only metadata attached to the visible repository title."""
    try:
        payload = json.loads(link.get("data-hydro-click", "{}"))["payload"]
        if payload["click_target"] == "REPOSITORY":
            number = payload["record_id"]
            if type(number) is int and 0 < number < 2**63:
                return number
    except (KeyError, TypeError, ValueError, RecursionError):
        pass
    return None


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
    repos, seen, ids = [], set(), set()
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
        repo_id = _repository_id(links[0])
        if name.lower() in seen or repo_id in ids:
            raise CollectionError("日榜出现重复仓库")
        seen.add(name.lower())
        if repo_id is not None:
            ids.add(repo_id)
        total = row.xpath(".//a[@href=$url]", url=href + "/stargazers")
        today = row.xpath(".//span[contains(., 'today')]")
        if len(total) != 1 or len(today) != 1:
            raise CollectionError("日榜仓库缺少独立的总数或当天新增")
        change = re.fullmatch(r"([0-9,]+) stars? today", text(today[0]))
        if not change:
            raise CollectionError("无法核对当天新增的 star 数")
        paragraphs = row.xpath("./p[not(.//script or .//style)]")
        description = text(paragraphs[0]) if len(paragraphs) == 1 else ""
        # Descriptive only. A missing or rounded value stays empty.
        languages = row.xpath('.//span[@itemprop="programmingLanguage"]')
        language = text(languages[0]) if len(languages) == 1 else ""
        forks = None
        fork_links = row.xpath(".//a[@href=$url]", url=href + "/forks")
        if len(fork_links) == 1:
            try:
                forks = _count(text(fork_links[0]))
            except CollectionError:
                forks = None
        repos.append(Repository(name, _count(text(total[0])), _count(change[1]), repo_id, description,
                                language, forks))
    return repos


def capture(db: sqlite3.Connection, client: Client, now: datetime, *, again: bool = True) -> date:
    """Read the board and keep every repository it listed during the UTC day.

    The board changes within a day, so one reading misses what came and went. The rows of a day are
    replaced as a whole: what the board lists now comes first, in its order, then what an earlier
    reading of the same day listed, as it was last seen. A reading that cannot be checked changes nothing.
    again=False leaves a day that already has a reading as it is, without a request.
    """
    observed = now.astimezone(timezone.utc)
    day, stamp = observed.date(), observed.isoformat(timespec="seconds")
    if not again and db.execute("SELECT 1 FROM github_trending WHERE day=?", (day.isoformat(),)).fetchone():
        return day
    data = client.get(URL)
    root = raw_files.root_of(db, "github")
    raw_files.Keep(root, day, "trending").save(data, stamp, url=URL)
    repos = parse_daily(data)
    earlier = db.execute("SELECT * FROM github_trending WHERE day=? ORDER BY rank", (day.isoformat(),)).fetchall()
    by_id = {row["repo_id"]: row for row in earlier if row["repo_id"] is not None}
    by_name = {row["repo"].lower(): row for row in earlier}
    rows, again = [], set()
    for repo in repos:
        old = by_id.get(repo.repo_id) if repo.repo_id is not None else None
        if old is None:
            old = by_name.get(repo.name.lower())
            # One name with two numbers is two repositories. The one listed now takes the name.
            if old is not None and None not in (old["repo_id"], repo.repo_id):
                old = None
        if old is not None:
            again.add(old["rank"])
        rows.append((old["observed"] if old is not None else stamp, repo.name, repo.stars, repo.today, repo.repo_id,
                     repo.description, repo.language, repo.forks, stamp,
                     old["readings"] + 1 if old is not None else 1, 1))
    listed = {repo.name.lower() for repo in repos}
    rows += [(old["observed"], old["repo"], old["stars"], old["today"], old["repo_id"], old["description"],
              old["language"], old["forks"], old["seen"] or old["observed"], old["readings"], 0)
             for old in earlier if old["rank"] not in again and old["repo"].lower() not in listed]
    with db:
        db.execute("DELETE FROM github_trending WHERE day=?", (day.isoformat(),))
        db.executemany("""
            INSERT INTO github_trending(day, rank, observed, repo, stars, today, repo_id, description,
                                        language, forks, seen, readings, listed)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [(day.isoformat(), rank, *row) for rank, row in enumerate(rows, 1)])
    raw_files.prune(root, day)
    return day


def days_listed(db: sqlite3.Connection, day: date) -> dict[int, int]:
    """On how many UTC days up to this one each repository of the day was on the board, by repository ID.

    However often a day is read, it counts once.
    """
    return dict(db.execute("""
        SELECT repo_id, count(DISTINCT day) FROM github_trending
        WHERE day<=? AND repo_id IN (SELECT repo_id FROM github_trending WHERE day=? AND repo_id IS NOT NULL)
        GROUP BY repo_id
    """, (day.isoformat(), day.isoformat())))


def render_daily(db: sqlite3.Connection, day: date) -> str:
    columns = {row[1] for row in db.execute("PRAGMA table_info(github_trending)")}
    # Read-only historical queries must also work before the first schema upgrade.
    identity = "repo_id" if "repo_id" in columns else "NULL"
    rows = db.execute(f"""
        WITH ranked AS (
            SELECT *, {identity} AS rid FROM github_trending WHERE day<=?
        ), reused AS (
            SELECT repo FROM ranked GROUP BY repo HAVING count(DISTINCT rid)>1
        )
        SELECT current.*,
               (SELECT count(DISTINCT history.day) FROM ranked history
                WHERE history.rid=current.rid OR
                    (history.repo=current.repo AND
                     (history.day=current.day OR current.repo NOT IN (SELECT repo FROM reused)))
               ) AS appearances
        FROM ranked current WHERE current.day=? ORDER BY current.rank
    """, (day.isoformat(), day.isoformat())).fetchall() if columns else []
    if not rows:
        raise CollectionError(f"{day} 没有 GitHub 日榜快照")
    # Snapshots from before the board was read several times a day have none of these columns.
    seen = max(row["seen"] or row["observed"] if "seen" in columns else row["observed"] for row in rows)
    gone = sum(not row["listed"] for row in rows) if "listed" in columns else 0
    readings = max(row["readings"] for row in rows) if "readings" in columns else 1
    lines = [f"# GitHub Trending 日榜 · {day}", "",
             f"[公开榜单]({URL}) · 观察时间 {seen} · 共 {len(rows)} 个仓库。",
             *([f"当天读了 {readings} 次。{gone} 个仓库后来掉出榜单，按最后一次上榜时的数字列在后面。"]
               if readings > 1 else []),
             "", "观察日按 UTC 记录。当日新增取自榜单，上榜天数只统计截至当天已有的本地快照。",
             "优先按仓库编号统计，缺少编号时按仓库全名匹配。已知同名对应不同编号时，不合并身份不明的历史记录。",
             "这些是待筛选线索，尚未核实 AI 相关性、项目质量和 star 真实性。",
             "", "| 名次 | 仓库 | 总 star | 当日新增 | 已观察到的上榜天数 |",
             "|---:|---|---:|---:|---:|"]
    for row in rows:
        repo = row["repo"]
        lines.append(f"| {row['rank']} | [`{repo}`](https://github.com/{repo}) | "
                     f"{row['stars']} | {row['today']} | {row['appearances']} |")
    return "\n".join(lines) + "\n"
