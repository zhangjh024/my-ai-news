"""Read a public Hugging Face Daily Papers listing, without opening papers or repositories."""

from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import re
import sqlite3
from urllib.parse import urlsplit

from lxml import etree, html

from .http import Client, CollectionError
from .items import clean
from .readers import text
from .report import _safe
from .trending import public_readme

URL = "https://huggingface.co/papers"


def paper_id(link):
    parts = urlsplit(link)
    if parts.netloc == "arxiv.org":
        match = re.fullmatch(r"/(?:abs|pdf)/(\d{4}\.\d{4,5})(?:v[1-9]\d*)?(?:\.pdf)?", parts.path)
    elif parts.netloc == "huggingface.co":
        match = re.fullmatch(r"/papers/(\d{4}\.\d{4,5})", parts.path)
    else:
        return None
    return match[1] if match else None


def readme_paper(data, repo, rid, pid):
    """Confirm an explicit paper link on the public project page. Never follow it."""
    try:
        number, article = public_readme(data, repo)
        if number != rid:
            raise CollectionError("仓库编号与搜索结果不同")
        links = {}
        for a in article.xpath(".//a[@href]"):
            href = a.get("href")
            key = paper_id(href)
            if not key:
                continue
            if (not href.startswith("https://") or key != pid or urlsplit(href).query
                    or urlsplit(href).fragment):
                raise CollectionError("README 论文指向不唯一或链接不明确")
            if text(a).casefold() in ("paper", "arxiv", "论文"):
                links[key] = href
        if pid not in links:
            raise CollectionError("README 没有明确标注对应论文")
        return links[pid]
    except (ValueError, etree.LxmlError) as exc:
        raise CollectionError("无法核对仓库 README") from exc


@dataclass(frozen=True)
class Paper:
    id: str
    title: str
    published: date
    votes: int
    repo: str
    stars: int | None
    abstract: str = ""
    organization: str = ""
    authors: tuple[str, ...] = ()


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
    # Keep original punctuation and whitespace for verbatim evidence. Never use ai_summary.
    abstract = paper.get("summary") or row.get("summary")
    abstract = abstract.strip() if isinstance(abstract, str) else ""
    org = paper.get("organization") or row.get("organization") or {}
    organization = (org.get("fullname") or org.get("name")) if isinstance(org, dict) else org
    authors = tuple(clean(a["name"]) for a in paper.get("authors") or []
                    if isinstance(a, dict) and not a.get("hidden")
                    and isinstance(a.get("name"), str) and a["name"].strip())
    # The enclosing card's publishedAt can fall on a different calendar day.
    return Paper(pid, title, _date(paper["publishedAt"]), votes, repo, stars, abstract,
                 clean(organization) if isinstance(organization, str) else "", authors)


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


def _rows(db, edition):
    return db.execute("""
        SELECT paper_id, title, published, votes, repo, stars
        FROM daily_papers WHERE edition=? ORDER BY position
    """, (edition,)).fetchall()


def capture(db: sqlite3.Connection, client: Client, requested: date | None) -> date:
    """One public page per call. A changed listing retains its previous edition."""
    url = f"{URL}/date/{requested}" if requested else URL
    listing = parse_listing(client.get(url), requested)
    day = listing.day.isoformat()
    previous = listing.previous.isoformat() if listing.previous else None
    records = [(p.id, p.title, p.published.isoformat(), p.votes, p.repo, p.stars)
               for p in listing.papers]
    metadata = {p.id: (p.abstract, p.organization, json.dumps(p.authors, ensure_ascii=False))
                for p in listing.papers}
    last = db.execute("""
        SELECT id, previous_day FROM paper_editions WHERE day=? ORDER BY id DESC LIMIT 1
    """, (day,)).fetchone()
    if last:
        old = [tuple(row) for row in _rows(db, last["id"])]
        missing = {r[0] for r in old} - {r[0] for r in records}
        if missing:
            raise CollectionError(f"{day} 论文榜缺少上次的 {len(missing)} 个编号，未保存，请核对原页")
        saved = {r[0]: tuple(r[1:]) for r in db.execute(
            "SELECT paper_id,abstract,organization,authors FROM paper_metadata WHERE edition=?", (last["id"],))}
        # Missing optional data on a later observation must not erase a verified abstract.
        titles = {p.id: p.title for p in listing.papers}
        for pid, title, *_ in old:
            if pid in saved and not metadata[pid][0] and saved[pid][0] and titles[pid] == title:
                metadata[pid] = (saved[pid][0], *metadata[pid][1:])
        if old == records and metadata == saved and previous == last["previous_day"]:
            return listing.day
    with db:
        observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
        edition = db.execute("""
            INSERT INTO paper_editions(day, previous_day, observed, url) VALUES (?, ?, ?, ?)
        """, (day, previous, observed, url)).lastrowid
        db.executemany("INSERT INTO daily_papers VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       ((edition, n, *row) for n, row in enumerate(records, 1)))
        db.executemany("INSERT INTO paper_metadata VALUES (?,?,?,?,?)",
                       ((edition, pid, *fields) for pid, fields in metadata.items()))
    return listing.day


def _changes(initial, rows) -> list[str]:
    before = {row["paper_id"]: (i, row) for i, row in enumerate(initial)}
    added = linked = moved = votes = stars = 0
    details = []
    for i, row in enumerate(rows):
        pid, repo = row["paper_id"], row["repo"]
        ref = f"[{pid}]({URL}/{pid})"
        if pid not in before:
            added += 1
            details.append(f"- 新增编号 · {ref} · {_safe(row['title'])}")
            continue
        position, old = before[pid]
        moved += position != i
        votes += old["votes"] != row["votes"]
        prior = old["repo"]
        if prior.casefold() == repo.casefold():
            if old["stars"] == row["stars"]:
                continue
            if old["stars"] is None:
                details.append(f"- 补充星数 · {ref} · `{repo}` · {row['stars']}")
            elif row["stars"] is None:
                details.append(f"- 不再列出星数 · {ref} · `{repo}`")
            else:
                stars += 1
        elif not prior:
            linked += 1
            details.append(f"- 补充仓库 · {ref} · `{repo}`")
        elif not repo:
            details.append(f"- 不再列出仓库 · {ref} · `{prior}`")
        else:
            details.append(f"- 更换仓库 · {ref} · `{prior}` → `{repo}`")
    lines = ["", f"与同日首次快照相比，多出 {added} 个论文编号，已有论文补充仓库 {linked} 篇。",
             f"已有论文中，位置变化 {moved} 篇，点赞数变化 {votes} 篇，同一仓库星数变化 {stars} 篇。"]
    if votes:
        prior_total = sum(row["votes"] for row in initial)
        current_total = sum(row["votes"] for row in rows if row["paper_id"] in before)
        lines.append(f"首次快照中这批论文的点赞合计从 {prior_total} 变为 {current_total}。")
    if details:
        lines.extend(["", *details])
    return lines


def render_papers(db: sqlite3.Connection, day: date) -> str:
    editions = db.execute("""
        SELECT * FROM paper_editions WHERE day=? ORDER BY id
    """, (day.isoformat(),)).fetchall() if db.execute("PRAGMA table_info(paper_editions)").fetchone() else []
    if not editions:
        raise CollectionError(f"{day} 没有每日论文榜快照")
    latest = editions[-1]
    rows = _rows(db, latest["id"])
    repos = sum(bool(r["repo"]) for r in rows)
    lines = [f"# Hugging Face 每日论文 · {day}", "",
             f"[采集入口]({latest['url']}) · 快照时间 {latest['observed']} · {len(rows)} 篇，"
             f"其中 {repos} 篇标有仓库。",
             "", "按网页上榜日归档，发表日取论文记录。点赞数和 GitHub 星数分列，空白表示未提供。",
             "仓库名取自榜单，未核实仓库内容、投票真实性或是否与官网重复。"]
    if len(editions) > 1:
        lines.extend(_changes(_rows(db, editions[0]["id"]), rows))
    prev = latest["previous_day"]
    if prev and not db.execute("SELECT 1 FROM paper_editions WHERE day=?", (prev,)).fetchone():
        lines.extend(["", f"上一期 {prev} 未保存在本地，可用 `papers --date {prev}` 单独核对。"])
    lines.extend(["", "| 顺序 | 论文 | 发表日 | 点赞 | 仓库 | 仓库星数 |", "|---:|---|---|---:|---|---:|"])
    for i, row in enumerate(rows, 1):
        repo = f"`{row['repo']}`" if row["repo"] else ""
        stars = row["stars"] if row["stars"] is not None else ""
        lines.append(f"| {i} | [{_safe(row['title'])}]({URL}/{row['paper_id']}) | {row['published']} | "
                     f"{row['votes']} | {repo} | {stars} |")
    return "\n".join(lines) + "\n"
