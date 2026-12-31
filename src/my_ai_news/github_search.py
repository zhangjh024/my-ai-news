"""Find recently created GitHub repositories through the public search API.

The API returns the whole result set in a few requests. One query serves at
most 1000 results, so a larger set is asked for one creation day at a time, and
a day still past that is split by stars. The public search page is the
fallback, and it only reaches the first pages by total stars.

A repository stays in the results for seven days. After days without a snapshot
the creation days that left the window meanwhile are asked for once more.
"""

from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from itertools import groupby
import json
import re
import sqlite3
import time
from urllib.parse import urlencode

from lxml import etree, html

from . import raw_files
from .http import Client, CollectionError, Restricted
from .readers import text

SITE = "https://github.com"
API = "https://api.github.com/search/repositories"
PER_PAGE = 100
API_PAGES = 10
CAP = PER_PAGE * API_PAGES  # The search API serves at most 1000 results for one query.
DAYS = 7
EXTRA = 7  # After days without a snapshot, how many more creation days one capture reaches back for at most.
SPLITS = ((101, 150), (151, 200), (201, 300), (301, 500), (501, None))
PER_MINUTE = 9  # Unauthenticated search allows 10 requests a minute. Keep one spare.
RISING = 20
BATCH = 5  # Smallest group reported as a likely star-farming batch.
# One person at several accounts: seconds from one creation to the next and from one push to the next, and
# how few accounts are enough. Four snapshots of December 2026, 3772 rows, held no innocent group of three.
MADE, PUSHED, HANDS = 60, 300, 3
_clock, _sleep = time.monotonic, time.sleep
_CREATED = re.compile(r"created:(>?)(\d{4}-\d\d-\d\d)")
COLUMNS = ("day", "position", "page", "observed", "total", "pages", "repo_id", "repo", "stars", "description",
           "created", "source", "forks", "query", "query_total", "language", "topics", "license", "owner_type",
           "homepage", "pushed", "size", "open_issues")


def _query(day: date, span: int = DAYS) -> str:
    return f"created:>{day - timedelta(days=span)} stars:>100"


def day_query(created: date, stars: str = ">100") -> str:
    """One creation day. GitHub reads a bare date as a UTC day."""
    return f"created:{created.isoformat()} stars:{stars}"


def search_url(day: date, page: int = 1, span: int = DAYS) -> str:
    params = {"q": _query(day, span), "type": "repositories", "s": "stars", "o": "desc"}
    if page > 1:
        params["p"] = str(page)
    return SITE + "/search?" + urlencode(params)


def api_url(target, page: int = 1) -> str:
    """`target` is the observation day, for the whole seven-day query, or a query string."""
    query = _query(target) if isinstance(target, date) else target
    params = {"q": query, "sort": "stars", "order": "desc",
              "per_page": str(PER_PAGE), "page": str(page)}
    return API + "?" + urlencode(params)


@dataclass(frozen=True)
class Candidate:
    repo_id: int
    name: str
    stars: int
    description: str = ""
    created: str = ""
    forks: int | None = None
    language: str = ""
    topics: tuple[str, ...] = ()
    license: str = ""
    owner_type: str = ""
    homepage: str = ""
    pushed: str = ""
    size: int | None = None
    open_issues: int | None = None


@dataclass(frozen=True)
class SearchPage:
    total: int
    pages: int
    rows: list[Candidate]


def _valid_name(name) -> bool:
    return (isinstance(name, str) and bool(re.fullmatch(r"[A-Za-z0-9-]+/[\w.-]+", name, re.ASCII))
            and name.split("/")[1] not in (".", ".."))


def parse_api(data: bytes, day: date, span: int = DAYS) -> SearchPage:
    """`span` is how many creation days the query asked for, counted back from `day`."""
    try:
        return _parse_api(json.loads(data.decode("utf-8")), day, span)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise CollectionError("无法核对 GitHub 搜索接口的返回内容") from exc


def _details(item) -> dict:
    """Descriptive fields. A missing or odd value stays empty and is never guessed."""
    def words(value, limit):
        return " ".join(value.split())[:limit] if isinstance(value, str) else ""

    def count(value):
        return value if type(value) is int and 0 <= value < 2**63 else None

    licence, owner, topics = item.get("license"), item.get("owner"), item.get("topics")
    pushed = ""
    if isinstance(item.get("pushed_at"), str):
        try:
            stamp = datetime.fromisoformat(item["pushed_at"].replace("Z", "+00:00"))
            if stamp.tzinfo:
                pushed = stamp.astimezone(timezone.utc).isoformat(timespec="seconds")
        except ValueError:
            pass
    return dict(
        language=words(item.get("language"), 60),
        topics=tuple(words(t, 60) for t in topics if isinstance(t, str) and t.strip())[:40]
        if isinstance(topics, list) else (),
        license=words(licence.get("spdx_id") or licence.get("name"), 80) if isinstance(licence, dict) else "",
        owner_type=words(owner.get("type"), 30) if isinstance(owner, dict) else "",
        homepage=words(item.get("homepage"), 300),
        pushed=pushed,
        size=count(item.get("size")),
        open_issues=count(item.get("open_issues_count")),
    )


def _parse_api(result, day, span):
    total, items = result["total_count"], result["items"]
    if result["incomplete_results"] is not False:
        raise CollectionError("搜索接口提示结果不完整")
    # A single creation day can have no result. The caller decides whether that is plausible.
    if (type(total) is not int or not 0 <= total < 2**63 or type(items) is not list
            or len(items) > min(PER_PAGE, total)):
        raise CollectionError("搜索接口的总数或条数异常")
    earliest = day - timedelta(days=span)
    rows, ids = [], set()
    for item in items:
        rid, name, count = item["id"], item["full_name"], item["stargazers_count"]
        if (item["private"] is not False or type(rid) is not int or not 0 < rid < 2**63
                or rid in ids or not _valid_name(name)):
            raise CollectionError("仓库编号、名称或公开状态异常")
        if type(count) is not int or not 100 < count < 2**63:
            raise CollectionError("无法核对精确 star 数")
        created = datetime.fromisoformat(item["created_at"].replace("Z", "+00:00"))
        if created.tzinfo is None or not earliest < created.astimezone(timezone.utc).date() <= day:
            raise CollectionError("仓库创建时间不在查询范围内")
        description, forks = item["description"], item["forks_count"]
        if description is not None and not isinstance(description, str):
            raise CollectionError("仓库简介格式异常")
        if type(forks) is not int or not 0 <= forks < 2**63:
            raise CollectionError("无法核对 fork 数")
        ids.add(rid)
        rows.append(Candidate(rid, name, count, " ".join((description or "").split()),
                              created.astimezone(timezone.utc).isoformat(timespec="seconds"), forks,
                              **_details(item)))
    return SearchPage(total, -(-total // PER_PAGE), rows)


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
                or str(rid) != record["id"] or not _valid_name(name)):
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


def _stamp(day: date, *, manual=False) -> str:
    observed = datetime.now(timezone.utc)
    if observed.date() != day:
        raise CollectionError("搜索跨过 UTC 午夜，未保存混合日期的结果")
    return observed.isoformat(timespec="microseconds" if manual else "seconds")


class _Pacer:
    """Stay under the unauthenticated limit in any sixty seconds."""

    def __init__(self):
        self.sent: list[float] = []

    def wait(self) -> None:
        now = _clock()
        self.sent = [t for t in self.sent if now - t < 60]
        if len(self.sent) >= PER_MINUTE:
            _sleep(60 - (now - self.sent[0]) + 0.5)
        self.sent.append(_clock())


def _record(day: date, position: int, found: dict, total: int, pages: int, source: str) -> tuple:
    row = found["row"]
    return (day.isoformat(), position, found["page"], found["observed"], total, pages, row.repo_id, row.name,
            row.stars, row.description, row.created, source, row.forks, found["query"], found["query_total"],
            row.language, json.dumps(list(row.topics), ensure_ascii=False), row.license, row.owner_type,
            row.homepage, row.pushed, row.size, row.open_issues)


class _Pages(raw_files.Keep):
    """Keep raw responses as usual. Only a manual job can resume between pages."""

    def __init__(self, db, day, kind, job):
        super().__init__(raw_files.root_of(db, "github"), day, kind)
        self.db, self.job = db, job

    def read(self, client, url, parse, *, pacer=None, **meta):
        if self.job:
            # Split queries for a creation day can have the same URL on two
            # observation dates. Never assemble a snapshot from different UTC days.
            part = f"{self.day} {url}"
            saved = self.db.execute("SELECT payload FROM github_search_manual WHERE job=? AND part=?",
                                    (self.job, part)).fetchone()
            if saved:
                observed, page = json.loads(saved[0])
                return observed, SearchPage(page["total"], page["pages"], [Candidate(**r) for r in page["rows"]])
        if pacer:
            pacer.wait()
        data = client.get(url)
        observed = _stamp(self.day, manual=bool(self.job))
        self.save(data, observed, url=url, **meta)
        page = parse(data)
        if self.job:
            # A timeout on the following page must not cost the pages already checked.
            with self.db:
                self.db.execute("INSERT INTO github_search_manual VALUES (?,?,?)",
                                (self.job, part, json.dumps([observed, asdict(page)], ensure_ascii=False)))
        return observed, page


class _Reader:
    """All API requests of one capture. Results can shift between requests, so keep
    each repository once and let the stored totals show whether the set is whole."""

    def __init__(self, client: Client, day: date, keep: _Pages, span: int = DAYS):
        self.client, self.day, self.keep, self.span = client, day, keep, span
        self.pacer = _Pacer()
        self.found: list[dict] = []
        self.totals: list[int] = []
        self.requests = 0
        self.ids: set[int] = set()
        self.names: set[str] = set()

    def collect(self, query: str, *, split: bool = False) -> bool:
        """Read every page of one query. With `split`, stop after the first page
        when the cap would cut the results, and return True."""
        number = 1
        while True:
            observed, page = self.keep.read(self.client, api_url(query, number),
                                            lambda data: parse_api(data, self.day, self.span),
                                            pacer=self.pacer, query=query, page=number)
            self.requests += 1
            if number == 1 and split and page.total > CAP:
                return True
            for row in page.rows:
                if row.repo_id in self.ids or row.name.lower() in self.names:
                    continue
                self.ids.add(row.repo_id)
                self.names.add(row.name.lower())
                self.found.append(dict(row=row, query=query, query_total=page.total, page=number,
                                       observed=observed))
            if number * PER_PAGE >= min(page.total, CAP) or len(page.rows) < PER_PAGE:
                break
            number += 1
        self.totals.append(page.total)
        return False

    def records(self, total, pages):
        self.found.sort(key=lambda found: (-found["row"].stars, found["row"].repo_id))
        return [_record(self.day, position, found, total, pages, "api")
                for position, found in enumerate(self.found, 1)]

    def covers_fallback(self, fallback):
        """Keep verified whole pages of one interrupted query only if they include every web hit."""
        if self.span != DAYS or len(self.found) != self.requests * PER_PAGE or len(self.found) <= len(fallback):
            return False
        total = self.found[0]["query_total"]
        if not len(self.found) < total <= CAP:
            return False
        query = _query(self.day)
        if any(v["query"] != query or v["query_total"] != total for v in self.found):
            return False
        names = {v["row"].repo_id: v["row"].name.casefold() for v in self.found}
        for row in fallback:
            web = dict(zip(COLUMNS, row, strict=True))
            if web["total"] != total or names.get(web["repo_id"]) != web["repo"].casefold():
                return False
        return True


def _from_api(reader: _Reader) -> list[tuple]:
    """The whole window in one query first. Past the cap, one query per creation day, and a
    day still past it is split by stars."""
    day, span = reader.day, reader.span
    if reader.collect(_query(day, span), split=True):
        for offset in range(span - 1, -1, -1):
            created = day - timedelta(days=offset)
            if reader.collect(day_query(created), split=True):
                for low, high in SPLITS:
                    reader.collect(day_query(created, f"{low}..{high}" if high else f">{low - 1}"))
    if not reader.found:
        raise CollectionError("搜索接口没有返回结果")
    return reader.records(sum(reader.totals), reader.requests)


def _from_pages(client: Client, day: date, limit: int, keep: _Pages) -> list[tuple]:
    found = []
    ids, names = set(), set()
    previous = None
    for number in range(1, limit + 1):
        observed, result = keep.read(client, search_url(day, number),
                                     lambda data: parse_page(data, day, number), page=number)
        if number == 1:
            total, pages, size = result.total, result.pages, len(result.rows)
        elif (total, pages) != (result.total, result.pages):
            raise CollectionError("分页期间搜索结果总数变化，未保存")
        if number < pages and (len(result.rows) != size or len(found) + size >= total):
            raise CollectionError("搜索结果中间页长度变化，未保存")
        for row in result.rows:
            if row.repo_id in ids or row.name.lower() in names:
                raise CollectionError("搜索结果含重复仓库，未保存")
            if previous is not None and row.stars > previous:
                raise CollectionError("搜索结果跨页排序变化，未保存")
            previous = row.stars
            ids.add(row.repo_id)
            names.add(row.name.lower())
            found.append(dict(row=row, query=_query(day), query_total=total, page=number, observed=observed))
        if number == pages:
            if len(found) != total:
                raise CollectionError("末页合计与搜索总数不符，未保存")
            break
    return [_record(day, position, item, total, pages, "page") for position, item in enumerate(found, 1)]


def _asked(db: sqlite3.Connection, day: date) -> dict[date, date]:
    """For each creation day, the last API snapshot that covered it in full.

    A repository can appear on two pages. Compare distinct saved rows with the reported counts
    before treating an API query as complete. The search page only shows the top of the list.
    """
    found = {}
    rows = db.execute("""
        SELECT day, query, count(*) AS kept, max(total) AS total,
               min(query_total) AS low, max(query_total) AS expected
        FROM github_search WHERE day<? AND day>=? AND source='api'
        GROUP BY day, query ORDER BY day
    """, (day.isoformat(), (day - timedelta(days=DAYS + EXTRA)).isoformat()))
    for when, group in groupby(rows, key=lambda row: row["day"]):
        observed, queries = date.fromisoformat(when), list(group)
        span = min(window(queries), DAYS + EXTRA)
        covered = {observed - timedelta(days=n) for n in range(span)}
        if sum(q["kept"] for q in queries) != queries[0]["total"]:
            # A split search can still vouch for its other creation days, including days with
            # no results. If the shortfall cannot be located, leave the whole window open.
            if sum(q["expected"] or 0 for q in queries) != queries[0]["total"]:
                continue
            for q in queries:
                if q["kept"] == q["low"] == q["expected"]:
                    continue
                target = _CREATED.search(q["query"])
                if not target or target[1]:
                    covered.clear()
                    break
                covered.discard(date.fromisoformat(target[2]))
        for created in covered:
            found[created] = observed
    return found


def reach(db: sqlite3.Connection, day: date) -> int:
    """How many creation days a capture on `day` asks for.

    A repository is in the results for seven days. One created on a day whose last day in the window
    went by without a whole snapshot may have come and gone unseen. It can still be found by its
    creation day, with the stars it has now, so the window reaches back to the oldest such day, EXTRA
    days at most. A day that an earlier, wider capture already asked for is not asked for again. What
    left the window before the first snapshot ever is not this library's to catch up on.
    """
    first = db.execute("SELECT min(day) FROM github_search").fetchone()[0]
    if not first or first >= day.isoformat():
        return DAYS
    began, asked, oldest = date.fromisoformat(first), _asked(db, day), None
    for back in range(DAYS, DAYS + EXTRA):
        created = day - timedelta(days=back)
        last = created + timedelta(days=DAYS - 1)  # The last day it was in the usual window.
        if last >= began and asked.get(created, date.min) < last:
            oldest = created
    return (day - oldest).days + 1 if oldest else DAYS


def _fetch(db, client, day, limit, api=True, *, job=None):
    """Return the snapshot and whether a verified API prefix can resume on the next page."""
    if limit < 1:
        raise ValueError("至少读取一页")
    reader = None
    if api:
        # The wider window first. When it cannot be read, the usual one is still asked for: one old creation
        # day that keeps failing must not leave only the search page, day after day. A host that has stopped
        # answering is not asked again.
        for span in dict.fromkeys((reach(db, day), DAYS)):
            try:
                reader = _Reader(client, day, _Pages(db, day, "search-api", job), span)
                return _from_api(reader), False
            except Restricted:
                break
            except CollectionError:
                continue
    fallback = _from_pages(client, day, limit, _Pages(db, day, "search-page", job))
    if reader and reader.covers_fallback(fallback):
        total = reader.found[0]["query_total"]
        return reader.records(total, (total + PER_PAGE - 1) // PER_PAGE), True
    return fallback, False


def capture(db: sqlite3.Connection, client: Client, limit: int, *, api: bool = True) -> date:
    """Keep the first ordinary snapshot of each UTC day."""
    day = datetime.now(timezone.utc).date()
    if db.execute("SELECT 1 FROM github_search WHERE day=?", (day.isoformat(),)).fetchone():
        return day
    records, _ = _fetch(db, client, day, limit, api)
    with db:
        db.executemany(f"INSERT INTO github_search({', '.join(COLUMNS)}) "
                       f"VALUES ({', '.join('?' * len(COLUMNS))})", records)
    raw_files.prune(raw_files.root_of(db, "github"), day)
    return day


def refresh(db, client, limit, job):
    """A manual search never replaces or consumes the scheduled snapshot.

    Save a complete result before publishing the candidates. A restart after that
    point can finish the same round without asking GitHub for those pages again.
    """
    # During a search each part is a page URL. Once whole, replace the parts
    # atomically with the parsed snapshot. Raw responses stay in raw/github.
    db.execute("""CREATE TABLE IF NOT EXISTS github_search_manual (
        job TEXT NOT NULL, part TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY (job, part)
    )""")
    saved = db.execute("SELECT payload FROM github_search_manual WHERE job=? AND part='snapshot'", (job,)).fetchone()
    if saved:
        rows = json.loads(saved[0])
        day = date.fromisoformat(rows[0]["day"])
    else:
        day = datetime.now(timezone.utc).date()
        records, interrupted = _fetch(db, client, day, limit, job=job)
        rows = [dict(zip(COLUMNS, record, strict=True)) for record in records]
        with db:
            if complete(rows):
                db.execute("DELETE FROM github_search_manual WHERE job=?", (job,))
                db.execute("INSERT INTO github_search_manual VALUES (?,'snapshot',?)",
                           (job, json.dumps(rows, ensure_ascii=False)))
            elif rows[0]["source"] == "api" and not interrupted:
                # The pages themselves disagree (duplicate hits or a short page).
                # Replaying this inconsistent set could never fill the gap.
                db.execute("DELETE FROM github_search_manual WHERE job=?", (job,))
        raw_files.prune(raw_files.root_of(db, "github"), day)
    # Use the same historical baseline as snapshot(), never an earlier run today.
    history = dict(db.execute("""
        SELECT repo_id, max(CASE WHEN day=date(?,'-1 day') THEN stars END)
        FROM github_search WHERE day<? GROUP BY repo_id
    """, (day.isoformat(), day.isoformat())))
    for row in rows:
        before = history.get(row["repo_id"])
        row.update(fresh=row["repo_id"] not in history, growth=row["stars"] - before if before is not None else None)
    return day, rows, bool(saved)


def snapshot(db: sqlite3.Connection, day: date) -> list[sqlite3.Row]:
    """One day's rows with the change since the day before and whether this is
    the first local sighting of the repository."""
    if not db.execute("PRAGMA table_info(github_search)").fetchone():
        raise CollectionError(f"{day} 没有新仓库搜索快照")
    rows = db.execute("""
        SELECT curr.*, curr.stars - prev.stars AS growth,
               NOT EXISTS(SELECT 1 FROM github_search old
                          WHERE old.repo_id=curr.repo_id AND old.day<curr.day) AS fresh
        FROM github_search curr LEFT JOIN github_search prev
          ON prev.repo_id=curr.repo_id AND prev.day=date(curr.day,'-1 day')
        WHERE curr.day=? ORDER BY curr.position
    """, (day.isoformat(),)).fetchall()
    if not rows:
        raise CollectionError(f"{day} 没有新仓库搜索快照")
    return rows


def complete(rows) -> bool:
    """Whether a snapshot holds every result the search reported."""
    return len(rows) == rows[-1]["total"] and len({row["total"] for row in rows}) == 1


def window(rows) -> int:
    """How many creation days a stored snapshot asked for, read back from its own queries.

    Rows saved before the query was kept say nothing, and count as the usual window.
    """
    day, spans = date.fromisoformat(rows[0]["day"]), [DAYS]
    # A library that was last written before the query was kept has no such column when it is only read.
    for query in {row["query"] if "query" in row.keys() else "" for row in rows}:
        if found := _CREATED.search(query or ""):
            # created:>DAY leaves that day out. created:DAY is that one day.
            spans.append((day - date.fromisoformat(found[2])).days + (not found[1]))
    return max(spans)


def highlights(rows) -> tuple[list, list]:
    """Repositories first seen today, and the fastest risers since yesterday."""
    fresh = [row for row in rows if row["fresh"]]
    rising = sorted((row for row in rows if row["growth"] is not None and row["growth"] > 0),
                    key=lambda row: (-row["growth"], row["position"]))[:RISING]
    return fresh, rising


@dataclass(frozen=True)
class Batch:
    created: str
    size: int
    stars: tuple[int, int]
    forks: tuple[int, int]
    accounts: int = 0  # How many accounts one person was caught using. 0 when only the numbers are alike.

    @property
    def why(self) -> str:
        return describe(self.stored())

    def stored(self) -> dict:
        """What is kept with an entry."""
        kept = dict(size=self.size, stars=self.stars, forks=self.forks)
        return dict(kept, accounts=self.accounts) if self.accounts else kept


def describe(batch) -> str:
    """What gave a batch away, from what is kept with an entry."""
    if batch.get("accounts"):
        return f"{batch['accounts']} 个账号在几分钟内接连建库和推送，名下共 {batch['size']} 个"
    return f"同批 {batch['size']} 个"


def _close(rows, field, gap):
    """The rows in the order of that time, cut wherever the next one comes more than gap seconds later."""
    runs, last = [], None
    for row in sorted(rows, key=lambda row: row[field]):
        at = datetime.fromisoformat(row[field])
        if last and (at - last).total_seconds() <= gap:
            runs[-1].append(row)
        else:
            runs.append([row])
        last = at
    return runs


def _span(rows, field):
    values = [row[field] or 0 for row in rows]
    return min(values), max(values)


def one_hand(rows) -> dict[int, Batch]:
    """Everything here by accounts that one person runs, by repository ID.

    The accounts make their repositories one after another within minutes, and later push to all of them within
    minutes. In December 2026 eleven accounts collected stars with stock tools made that way and four days later
    renamed all eleven after well-known AI tools. Their star counts were far apart, so the numbers gave nothing away.
    """
    owner = lambda row: row["repo"].split("/")[0].casefold()  # noqa: E731
    dated = [row for row in rows if "pushed" in row.keys() and row["created"] and row["pushed"]]
    hands = []
    for made in _close(dated, "created", MADE):
        for group in _close(made, "pushed", PUSHED):
            owners = {owner(row) for row in group}
            if len(owners) < HANDS:
                continue
            # Groups that share an account are the same person's.
            for other in [known for known in hands if known & owners]:
                hands.remove(other)
                owners |= other
            hands.append(owners)
    found = {}
    for owners in hands:
        members = [row for row in rows if owner(row) in owners]
        batch = Batch(min(row["created"] for row in members)[:10], len(members), _span(members, "stars"),
                      _span(members, "forks"), len(owners))
        found.update((row["repo_id"], batch) for row in members)
    return found


def given_away(db: sqlite3.Connection, day: date) -> dict[int, Batch]:
    """`one_hand` over the snapshots of the last days. What gave a batch away may have left today's results."""
    found = {}
    for when, in db.execute("SELECT DISTINCT day FROM github_search WHERE day BETWEEN ? AND ? ORDER BY day",
                            ((day - timedelta(days=DAYS - 1)).isoformat(), day.isoformat())).fetchall():
        found.update(one_hand(snapshot(db, date.fromisoformat(when))))
    return found


def batches(rows) -> dict[int, Batch]:
    """Repositories that look like star farming, by repository ID: alike in number, or made by one hand.

    Organic repositories spread out. A batch is created on one UTC day and its
    star and fork counts are both nearly identical. Requiring the forks to agree
    too keeps ordinary repositories that happen to share a star count out of it.
    Rows read from the search page carry no creation day or forks and are skipped.
    """
    days = {}
    for row in rows:
        if row["created"] and row["forks"] is not None:
            days.setdefault(row["created"][:10], []).append(row)
    found = {}
    for created, group in days.items():
        group.sort(key=lambda row: (row["stars"], row["position"]))
        runs, run = [], [group[0]]
        for row in group[1:]:
            if row["stars"] - run[-1]["stars"] <= max(1, run[-1]["stars"] // 100):
                run.append(row)
            else:
                runs.append(run)
                run = [row]
        runs.append(run)
        for run in runs:
            best = []
            for centre in sorted({row["forks"] for row in run}):
                near = [row for row in run if abs(row["forks"] - centre) <= max(1, centre // 5)]
                if len(near) > len(best):
                    best = near
            if len(best) >= BATCH:
                batch = Batch(created, len(best), (best[0]["stars"], best[-1]["stars"]),
                              (min(row["forks"] for row in best), max(row["forks"] for row in best)))
                found.update((row["repo_id"], batch) for row in best)
    return {**one_hand(rows), **found}


def baseline(db: sqlite3.Connection, day: date) -> str:
    """Say how far the 'first seen' list can be trusted."""
    earlier = db.execute("""
        SELECT day, count(*) AS kept, max(total) AS total, min(total) AS low
        FROM github_search WHERE day<? GROUP BY day ORDER BY day DESC LIMIT 1
    """, (day.isoformat(),)).fetchone()
    if not earlier:
        return "这是本地第一份快照，没有可对照的记录，全部仓库都算第一次出现。"
    whole = earlier["kept"] == earlier["total"] == earlier["low"]
    today = db.execute("SELECT * FROM github_search WHERE day=?", (day.isoformat(),)).fetchall()
    extra = window(today) - DAYS if today else 0
    caught = (f"这次把建库日期的范围往前多查了 {extra} 天，这几天里出了窗口的仓库也算第一次出现，"
              "star 数是今天的。")
    if earlier["day"] != (day - timedelta(days=1)).isoformat():
        missed = (day - date.fromisoformat(earlier["day"])).days - 1
        if extra:
            note = f"上一份快照在 {earlier['day']}，不是前一天，中间缺了 {missed} 天。{caught}较前一日的变化全部留空。"
            return note + (f"缺的天数超过 {EXTRA} 天，更早出了窗口的补不到。" if missed > EXTRA else "")
        return (f"上一份快照在 {earlier['day']}，不是前一天。较前一日的变化全部留空，"
                "第一次出现的仓库里可能有前几天就存在的。")
    partial = "" if whole else (f"前一天的快照只有 {earlier['kept']} / {earlier['total']} 个。"
                                "第一次出现的仓库里可能有前一天就存在、只是没读到的。")
    if extra:
        return "前些天有几天没有完整的快照，那时出了窗口的仓库还没补过。" + caught + partial
    return partial


def _over_cap(row) -> bool:
    """Older snapshots have no per-query total. Then the whole day was one query."""
    total = row["query_total"] if "query_total" in row.keys() else None
    return (total if total is not None else row["total"]) > CAP


def render_search(db: sqlite3.Connection, day: date, *, everything: bool = False) -> str:
    rows = snapshot(db, day)
    last = rows[-1]
    source = "搜索接口" if last["source"] == "api" else "网页搜索"
    if complete(rows):
        coverage = "已取全"
    elif last["source"] == "api" and any(_over_cap(row) for row in rows):
        coverage = f"有一部分查询超过接口每次 {CAP} 个的上限，只取到按总 star 排在前面的部分"
    elif (last["source"] == "api" and last["query"] == _query(day)
          and max(row["page"] for row in rows) < last["pages"]):
        coverage = "搜索中断，保留已核实的接口页，未取全"
    elif last["source"] == "api" or last["page"] == last["pages"]:
        coverage = "分页期间结果有变化，可能不完整"
    else:
        coverage = "只读了部分结果"
    span = window(rows)
    lines = [f"# GitHub 新仓库搜索 · {day}", "",
             f"[查看搜索条件]({search_url(day, span=span)}) · 最近 {span} 天创建，超过 100 星。",
             f"来源：{source}。{coverage}，收录候选 {len(rows)} / {last['total']}。",
             "", "按 UTC 记录。变化是同一仓库编号与前一日快照的总星数之差，缺少对照时留空。",
             "尚未核实 AI 相关性、项目质量或 star 真实性。"]
    if note := baseline(db, day):
        lines.append(note)
    suspect = batches(rows)
    groups = sorted(set(suspect.values()), key=lambda b: (-b.size, b.created, b.stars))
    if suspect:
        lines.append(f"疑似成批刷量 {len(suspect)} 个，分 {len(groups)} 批。只是按数字规律标出，没有逐个核实。")

    def table(title, chosen):
        lines.extend(["", f"## {title}", ""])
        if not chosen:
            lines.append("没有。")
            return
        lines.extend(["| 仓库 | 总 star | 较前一日 | 创建日 | 备注 |", "|---|---:|---:|---|---|"])
        for row in chosen:
            growth = "" if row["growth"] is None else f"{row['growth']:+d}"
            repo = row["repo"]
            batch = suspect.get(row["repo_id"])
            remark = f"疑似成批刷量，{batch.why}" if batch else ""
            lines.append(f"| [`{repo}`]({SITE}/{repo}) | {row['stars']} | {growth} | "
                         f"{row['created'][:10]} | {remark} |")

    if everything:
        table(f"全部 {len(rows)} 个，按总 star 降序", rows)
    else:
        fresh, rising = highlights(rows)
        clean = [row for row in fresh if row["repo_id"] not in suspect]
        title = f"今天第一次出现（{len(clean)} 个）"
        if len(clean) < len(fresh):
            title = f"今天第一次出现（{len(clean)} 个，另有 {len(fresh) - len(clean)} 个疑似成批刷量，列在最后）"
        table(title, clean)
        table(f"涨得快（较前一日新增最多的 {len(rising)} 个）", rising)
        if groups:
            lines.extend(["", "## 疑似成批刷量", "",
                          f"同一天建、star 数和 fork 数都几乎一样、至少 {BATCH} 个的仓库算一批。"
                          f"至少 {HANDS} 个账号在几分钟内接连建库、又接连推送的，这些账号名下的全部算一批。",
                          "", "| 创建日 | 个数 | star | fork | 例子 |", "|---|---:|---|---|---|"])
            for batch in groups:
                names = [row["repo"] for row in rows if suspect.get(row["repo_id"]) is batch][:3]
                lines.append(f"| {batch.created} | {batch.size} | {batch.stars[0]} 到 {batch.stars[1]} | "
                             f"{batch.forks[0]} 到 {batch.forks[1]} | " + "、".join(f"`{n}`" for n in names) + " |")
        lines.extend(["", f"完整列表共 {len(rows)} 个，加 `--all` 查看。"])
    return "\n".join(lines) + "\n"
