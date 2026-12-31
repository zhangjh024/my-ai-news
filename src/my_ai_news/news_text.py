"""Trial reader for the news list: find articles, keep their text where the site allows it.

Kept apart from gather. Nothing here touches entries, runs or reports. The stored
text is the input for later judging (is it AI, which event, how important); it is
never copied into a report.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import re
import sqlite3
import statistics
import tomllib
from urllib import robotparser
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from lxml import etree

from . import article as reader
from . import news_extract
from .catalog import ROOT
from .http import Client, CollectionError, Restricted

CONFIG = ROOT / "config/news-sites.toml"
NEWS_LIST = ROOT / "docs/sources/news/news.md"
UA_TOKEN = "my-ai-news"
USER_AGENT = "my-ai-news/0.1 (public news reader)"
# Only orders and narrows topic-wide listings before anything is fetched. Whether an
# article is really about AI is decided later, with the text in hand.
AI = re.compile(
    # A final period is not a word character, so \b after it would match A.I.B. but miss A.I. alone.
    r"\bA\.I\.(?!\w)|"
    r"\b(?:AI|artificial intelligence|OpenAI|ChatGPT|Anthropic|Claude|Gemini|DeepMind|Nvidia|"
    r"chips?|chipmakers?|semiconductors?|LLMs?|language models?|robots?|robotics|data cent(?:er|re)s?|"
    r"Copilot|Grok|xAI|DeepSeek|Llama|Mistral|AI agents?|agentic|superintelligence|AGI|chatbots?|"
    r"machine learning|deepfakes?|GPUs?)\b", re.I)

SCHEMA = """
CREATE TABLE IF NOT EXISTS news_articles (
    key TEXT PRIMARY KEY,
    site TEXT NOT NULL,
    url TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    read_at TEXT NOT NULL,
    via TEXT NOT NULL,
    level TEXT NOT NULL,
    method TEXT NOT NULL DEFAULT '',
    paid INTEGER,
    title TEXT NOT NULL,
    dek TEXT NOT NULL DEFAULT '',
    published TEXT NOT NULL DEFAULT '',
    modified TEXT NOT NULL DEFAULT '',
    section TEXT NOT NULL DEFAULT '',
    keywords TEXT NOT NULL DEFAULT '[]',
    authors TEXT NOT NULL DEFAULT '[]',
    body TEXT NOT NULL DEFAULT '',
    words INTEGER NOT NULL DEFAULT 0,
    declared_words INTEGER,
    links TEXT NOT NULL DEFAULT '[]',
    related TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT '',
    tries INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS news_pages (
    key TEXT NOT NULL,
    fetched TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    page BLOB NOT NULL,
    PRIMARY KEY (key, fetched)
);
-- One row for every reading of a site's listing. keys holds the addresses the listing showed,
-- kept only for the latest reading, so the next one can tell whether the two overlap.
CREATE TABLE IF NOT EXISTS news_listings (
    id INTEGER PRIMARY KEY,
    site TEXT NOT NULL,
    observed TEXT NOT NULL,
    status TEXT NOT NULL,
    listed INTEGER NOT NULL,
    fresh INTEGER NOT NULL,
    saved INTEGER NOT NULL,
    fetched INTEGER NOT NULL,
    waiting INTEGER NOT NULL,
    overlap INTEGER,
    keys TEXT NOT NULL,
    note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS news_listing_sites ON news_listings(site, id);
""" + news_extract.SCHEMA
LISTED = "栏目页"  # What a page site's article is saved from until its own page has been read.
TRIES = 3  # Failed readings of one article page before it is left as the listing showed it.
WAIT_DAYS = 7  # Nor is a page asked for once the listing named it this long ago.
COOLING = timedelta(hours=6)  # How long a site that turned the program away is left alone.
OK, FAILED, BLOCKED, PAGES_BLOCKED, RESTING = "ok", "error", "blocked", "pages-blocked", "cooling"
_LISTINGS = ("", "feed", "page", "techmeme")
_TEXTS = ("page", "feed", "none")
_FIELDS = {"id", "name", "hosts", "listing", "listing_kind", "links", "ai_listing", "text", "extract",
           "withheld", "teaser", "access", "note"}


@dataclass(frozen=True)
class Site:
    id: str
    name: str
    hosts: tuple[str, ...]
    text: str
    listing: str = ""
    listing_kind: str = ""
    links: str = ""
    ai_listing: bool = True
    extract: tuple[str, ...] = ()
    withheld: tuple[str, ...] = ()
    teaser: bool = False
    access: str = ""
    note: str = ""


@dataclass
class Record:
    key: str
    site: str
    url: str
    via: str
    level: str
    title: str
    method: str = ""
    paid: bool | None = None
    dek: str = ""
    published: str = ""
    modified: str = ""
    section: str = ""
    keywords: tuple[str, ...] = ()
    authors: tuple[str, ...] = ()
    body: str = ""
    words: int = 0
    declared_words: int | None = None
    links: tuple[str, ...] = ()
    note: str = ""
    page: bytes = b""
    comparison: news_extract.Comparison | None = None


@dataclass
class SiteResult:
    site: Site
    listed: int = 0
    non_ai: int = 0
    fresh: int = 0
    records: list[Record] = field(default_factory=list)
    supplements: list[Record] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    clusters: list[reader.Listed] = field(default_factory=list)
    error: str = ""
    notes: list[str] = field(default_factory=list)
    candidates: list[Record] = field(default_factory=list)  # Every new article of a page site, as listed.
    headlines: list[tuple[str, str, str]] = field(default_factory=list)  # (key, navigation label, real title)
    missed: list[str] = field(default_factory=list)  # Pages asked for that could not be read this time.
    keys: tuple[str, ...] = ()  # Every address the listing showed, whatever was kept of it.
    status: str = OK
    fetched: int = 0


def load(path: Path = CONFIG) -> list[Site]:
    with path.open("rb") as f:
        data = tomllib.load(f)
    if set(data) != {"site"} or not isinstance(data["site"], list) or not data["site"]:
        raise ValueError("新闻配置需要非空的 [[site]] 清单")
    sites, seen = [], set()
    for row in data["site"]:
        if not isinstance(row, dict) or set(row) - _FIELDS:
            raise ValueError(f"新闻配置字段错误：{sorted(set(row) - _FIELDS) if isinstance(row, dict) else row}")
        for name in ("hosts", "extract", "withheld"):
            if name in row:
                if not isinstance(row[name], list) or not all(isinstance(v, str) and v.strip() for v in row[name]):
                    raise ValueError(f"{row.get('id')} 的 {name} 需要非空字符串列表")
                row[name] = tuple(row[name])
        try:
            site = Site(**row)
        except TypeError as exc:
            raise ValueError(f"新闻配置缺少字段：{exc}") from exc
        if not re.fullmatch(r"[a-z0-9-]+", site.id) or site.id in seen:
            raise ValueError(f"网站 ID 无效或重复：{site.id}")
        seen.add(site.id)
        if not site.hosts or site.text not in _TEXTS or site.listing_kind not in _LISTINGS:
            raise ValueError(f"{site.id} 的 hosts、text 或 listing_kind 无效")
        if bool(site.listing) != bool(site.listing_kind) or (
                site.listing and urlsplit(site.listing).scheme != "https"):
            raise ValueError(f"{site.id} 的入口地址需要 https，并写明 listing_kind")
        if site.listing_kind == "page":
            re.compile(site.links or "^$")
            if not site.links:
                raise ValueError(f"{site.id} 的栏目页需要 links")
        if site.text == "page" and not site.extract:
            raise ValueError(f"{site.id} 读文章页需要 extract")
        for method in site.extract + site.withheld:
            if method not in ("jsonld", "generic") or method in site.withheld:
                try:
                    etree.XPath(method)
                except etree.XPathSyntaxError as exc:
                    raise ValueError(f"{site.id} 的 XPath 无效：{method}") from exc
        if not isinstance(site.ai_listing, bool) or not isinstance(site.teaser, bool):
            raise ValueError(f"{site.id} 的 ai_listing、teaser 需要布尔值")
        sites.append(site)
    return sites


def check(sites: list[Site], path: Path = NEWS_LIST) -> list[str]:
    """Every website in news.md has a rule, and every rule belongs to a listed website."""
    domains = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", cells[1]):
            domains.append(cells[1])

    def covers(site, domain):
        return any(h == domain or h.endswith("." + domain) for h in site.hosts)

    problems = [f"news.md 的 {d} 没有对应配置" for d in domains if not any(covers(s, d) for s in sites)]
    problems += [f"配置 {s.id} 不在 news.md 里" for s in sites if not any(covers(s, d) for d in domains)]
    return problems


def _robots(host: str) -> robotparser.RobotFileParser | None:
    """robots.txt is written for programs, so read it directly.

    The shared client stops a whole host on any Retry-After header, and some CDNs send
    Retry-After: 0 with an ordinary robots.txt.
    """
    url = f"https://{host}/robots.txt"
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
    try:
        with urlopen(request, timeout=15) as response:
            if response.status != 200 or urlsplit(response.geturl()).hostname != host:
                return None
            data = response.read(512 * 1024)
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
    except (OSError, ValueError, HTTPException, EOFError):
        return None
    rules = robotparser.RobotFileParser()
    rules.parse(reader.decode(data).splitlines())
    return rules


def _from_listing(site: Site, key: str, item: reader.Listed, via: str) -> Record:
    body = tuple(item.content) if site.text == "feed" else ()
    words = sum(len(p.split()) for p in body)
    return Record(key=key, site=site.id, url=item.url, via=via if words else via.replace("全文", "摘要"),
                  level=reader.level_of(words, dek=item.summary), title=item.title,
                  method="feed-content" if words else "", dek=item.summary, published=item.published,
                  keywords=item.tags, authors=item.authors, body="\n\n".join(body), words=words,
                  links=item.links if words else ())


def _from_page(site: Site, key: str, item: reader.Listed, data: bytes) -> Record:
    # CNBC live blogs expose the lead and a changing preview, not a complete article.
    live = site.id == "cnbc" and urlsplit(key).path.endswith("-live-updates.html")
    methods = site.extract
    if live:
        methods += ("//div[@class='FeaturedContent-articleBody'] | "
                    "//div[@class='LiveBlogBody-articleBody']//div[@class='LiveBlogBody-meteredPaywallPreview']"
                    "//div[@class='LiveBlogBody-post']",)
    art = reader.read_page(data, key, methods, teaser=site.teaser or live,
                           withheld=site.withheld, news_tables=True)
    return Record(key=key, site=site.id, url=item.url, via="文章页", level=art.level,
                  title=art.title or item.title, method=art.method, paid=art.paid,
                  dek=art.dek or item.summary, published=art.published or item.published,
                  modified=art.modified, section=art.section, keywords=art.keywords or item.tags,
                  authors=art.authors or item.authors, body=art.body, words=art.words,
                  declared_words=art.declared_words, links=art.links, page=reader.trim(data, site.withheld))


def _keys(urls) -> tuple[str, ...]:
    found = {}
    for url in urls:
        try:
            found[reader.article_key(url)] = None
        except ValueError:
            continue
    return tuple(found)


def read_site(site: Site, known: frozenset[str], limit: int, pause: float = 3.0, *,
              held: tuple = (), pages: bool = True) -> SiteResult:
    """Read one listing, then a few of the article pages it names.

    held are the (key, listed item) pairs an earlier reading saved without their page. pages=False
    leaves every article page alone, as after the site turned the program away not long ago.
    """
    result = SiteResult(site)
    if not site.listing:
        result.notes.append("没有入口，只靠 Techmeme")
        return result
    client = Client(pause=pause, timeout=25)
    try:
        data = client.get(site.listing)
        if site.listing_kind == "feed":
            listed = reader.read_feed(data)
        elif site.listing_kind == "page":
            listed = reader.read_listing(data, site.listing, site.links, site.hosts)
        else:
            listed = reader.read_techmeme(data)
    except (CollectionError, Restricted, ValueError, etree.LxmlError) as exc:
        result.error = f"入口没读到：{exc}"
        result.status = BLOCKED if isinstance(exc, Restricted) else FAILED
        return result
    result.listed = len(listed)
    if site.listing_kind == "techmeme":
        result.clusters = listed
        result.keys = _keys(cluster.url for cluster in listed)
        return result
    rows, seen = [], {}
    for item in listed:
        try:
            key = reader.article_key(item.url)
        except ValueError:
            continue
        if urlsplit(key).hostname not in site.hosts or key in seen:
            continue
        seen[key] = None
        if not site.ai_listing and not AI.search(f"{item.title} {item.summary}"):
            result.non_ai += 1
            continue
        rows.append((key, item))
    result.keys = tuple(seen)
    fresh = [(key, item) for key, item in rows if key not in known]
    result.fresh = len(fresh)
    if site.text != "page":
        via = "订阅全文" if site.text == "feed" else ("订阅摘要" if site.listing_kind == "feed" else "栏目页")
        result.records = [_from_listing(site, key, item, via) for key, item in fresh]
        if site.text == "none" and site.listing_kind == "feed":
            result.supplements = [_from_listing(site, key, item, via) for key, item in rows if key in known]
        return result
    # Everything new is kept as the listing shows it before a single page is asked for. A later
    # listing may no longer name it. The pages follow a few at a time, the newest first.
    result.candidates = [_from_listing(site, key, item, LISTED) for key, item in fresh]
    # Repair a queued image link only when its own listing now supplies a headline. Leave dates and tries alone.
    latest = dict(rows)
    pending = []
    for key, old in held:
        item = latest.get(key)
        if item and reader.navigation_label(old.title, key) and not reader.navigation_label(item.title, key):
            result.headlines.append((key, old.title, item.title))
            old = replace(old, title=item.title)
        pending.append((key, old))
    if not pages:
        result.notes.append("文章页前不久被挡，这次只存栏目页上的信息")
        return result
    rules: dict[str, robotparser.RobotFileParser | None] = {}
    for key, item in [*fresh, *pending][:limit]:
        host = urlsplit(key).hostname
        if host not in rules:
            rules[host] = _robots(host)
            if rules[host] is None:
                result.notes.append(f"{host} 的 robots.txt 没读到，按配置继续")
        if rules[host] is not None and not rules[host].can_fetch(UA_TOKEN, key):
            record = _from_listing(site, key, item, LISTED)
            record.note = "robots.txt 不允许读文章页"
            result.records.append(record)
            continue
        try:
            data = client.get(key)
        except Restricted as exc:
            result.failed.append(f"{key}：{exc}")
            result.notes.append("文章页被挡，本轮停止读这一家")
            result.status = PAGES_BLOCKED
            break
        except CollectionError as exc:
            result.failed.append(f"{key}：{exc}")
            result.missed.append(key)
            continue
        try:
            result.records.append(_from_page(site, key, item, data))
            result.fetched += 1
        except (ValueError, etree.LxmlError) as exc:
            result.failed.append(f"{key}：页面解析失败 {exc}")
            result.missed.append(key)
    return result


def _save(db: sqlite3.Connection, record: Record, now: str) -> None:
    db.execute("""
        INSERT INTO news_articles (key, site, url, first_seen, read_at, via, level, method, paid, title, dek,
            published, modified, section, keywords, authors, body, words, declared_words, links, note)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            read_at=excluded.read_at, via=excluded.via, level=excluded.level, method=excluded.method,
            paid=excluded.paid, title=excluded.title, dek=excluded.dek, published=excluded.published,
            modified=excluded.modified, section=excluded.section, keywords=excluded.keywords,
            authors=excluded.authors, body=excluded.body, words=excluded.words,
            declared_words=excluded.declared_words, links=excluded.links, note=excluded.note
    """, (record.key, record.site, record.url, now, now, record.via, record.level, record.method,
          None if record.paid is None else int(record.paid), record.title, record.dek, record.published,
          record.modified, record.section, json.dumps(record.keywords, ensure_ascii=False),
          json.dumps(record.authors, ensure_ascii=False), record.body, record.words, record.declared_words,
          json.dumps(record.links), record.note))
    news_extract.save(db, record)
    if record.page:
        db.execute("INSERT OR IGNORE INTO news_pages VALUES (?, ?, ?, ?)",
                   (record.key, now, hashlib.sha256(record.page).hexdigest(), gzip.compress(record.page)))


def _site_of(sites: list[Site], url: str) -> Site | None:
    host = urlsplit(url).hostname or ""
    return next((s for s in sites if host in s.hosts), None)


def _techmeme(db: sqlite3.Connection, sites: list[Site], clusters: list[reader.Listed], now: str) -> str:
    added = updated = outside = 0
    for cluster in clusters:
        site = _site_of(sites, cluster.url)
        if site is None:
            outside += 1
            continue
        try:
            key = reader.article_key(cluster.url)
        except ValueError:
            continue
        related = {"techmeme": {"title": cluster.title, "snippet": cluster.summary, "outlet": cluster.outlet},
                   "coverage": [list(r) for r in cluster.related]}
        payload = json.dumps(related, ensure_ascii=False)
        if db.execute("SELECT 1 FROM news_articles WHERE key=?", (key,)).fetchone():
            db.execute("UPDATE news_articles SET related=? WHERE key=?", (payload, key))
            updated += 1
        elif site.text == "none":
            _save(db, Record(key=key, site=site.id, url=cluster.url, via="Techmeme",
                             level=reader.level_of(0, dek=cluster.summary), title=cluster.title,
                             dek=cluster.summary), now)
            db.execute("UPDATE news_articles SET related=? WHERE key=?", (payload, key))
            added += 1
    return (f"Techmeme：首页 {len(clusters)} 组，给读不到正文的媒体补了 {added} 条摘录，"
            f"给已存文章补了 {updated} 条同题报道，{outside} 组的主报道不在清单里")


def _counts(records: list[Record]) -> str:
    parts = []
    for level in reader.LEVELS:
        n = sum(1 for r in records if r.level == level)
        if n:
            parts.append(f"{level} {n}")
    return "，".join(parts) or "无"


def prepare(db: sqlite3.Connection) -> None:
    db.executescript(SCHEMA)
    if "tries" not in {row[1] for row in db.execute("PRAGMA table_info(news_articles)")}:
        db.execute("ALTER TABLE news_articles ADD COLUMN tries INTEGER NOT NULL DEFAULT 0")


def _unread(db, ids, now: datetime, columns="key"):
    """Articles of these page sites that a listing named and whose own page is still to be read."""
    marks = ",".join("?" * len(ids))
    since = (now - timedelta(days=WAIT_DAYS)).isoformat(timespec="seconds")
    return db.execute(f"""
        SELECT {columns} FROM news_articles
        WHERE via=? AND note='' AND tries<? AND first_seen>=? AND site IN ({marks})
        ORDER BY first_seen DESC, key
    """, (LISTED, TRIES, since, *ids)).fetchall()


def page_queue(db: sqlite3.Connection, now: datetime | None = None, sites: list[Site] | None = None):
    """The collector's current queue, shared with screening and the read-only daily report."""
    if "tries" not in {row[1] for row in db.execute("PRAGMA table_info(news_articles)")}:
        return []
    ids = [site.id for site in sites or load() if site.text == "page"]
    return _unread(db, ids, now or datetime.now(timezone.utc), "key,site,first_seen,tries")


def unread(db: sqlite3.Connection, now: datetime | None = None, sites: list[Site] | None = None) -> set[str]:
    """A judgment made from the listing alone while a page is still queued would only be made again."""
    return {row[0] for row in page_queue(db, now, sites)}


def collect(db: sqlite3.Connection, sites: list[Site], *, all_sites: list[Site], limit: int,
            keep_days: int, now: datetime | None = None, pause: float = 3.0,
            cooling: timedelta = COOLING) -> str:
    prepare(db)
    now = now or datetime.now(timezone.utc)
    stamp = now.isoformat(timespec="seconds")
    known = frozenset(row[0] for row in db.execute("SELECT key FROM news_articles"))
    held = {site.id: [(row["key"], reader.Listed(row["url"], row["title"], row["dek"], published=row["published"]))
                      for row in _unread(db, [site.id], now, "key,url,title,dek,published")]
            for site in sites if site.text == "page"}
    # A site that turned the program away is left alone for a while, whoever asks.
    blocked = {site: status for site, status, at in db.execute(
        "SELECT site, status, max(observed) FROM news_listings WHERE status IN (?,?) GROUP BY site",
        (BLOCKED, PAGES_BLOCKED)) if datetime.fromisoformat(at) > now - cooling}
    before = {site: set(json.loads(keys)) for site, keys in db.execute("""
        SELECT site, keys FROM news_listings WHERE id IN (
            SELECT max(id) FROM news_listings WHERE status IN (?,?) GROUP BY site)
    """, (OK, PAGES_BLOCKED))}

    def read(site):
        if blocked.get(site.id) == BLOCKED and site.listing:
            return SiteResult(site, status=RESTING, error="入口前不久被挡，这次没有请求")
        return read_site(site, known, limit, pause, held=tuple(held.get(site.id, ())),
                         pages=blocked.get(site.id) != PAGES_BLOCKED)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(read, sites))
    lines, tail, saved, waiting = [], [], {}, {}
    warning = news_extract.compare(record for result in results for record in result.records)
    if warning:
        tail.append(warning)
    with db:
        for result in results:
            site = result.site
            # A page read in this run replaces what its listing said. Whatever is not read stays as listed.
            saved[site.id] = {record.key: record for record in [*result.candidates, *result.records]}
            db.executemany("UPDATE news_articles SET title=? WHERE key=? AND site=? AND title=? AND via=? AND note=''",
                           [(new, key, site.id, old, LISTED) for key, old, new in result.headlines])
            for record in [*result.candidates, *result.records]:
                _save(db, record, stamp)
            db.executemany("UPDATE news_articles SET tries=tries+1 WHERE key=?", [(key,) for key in result.missed])
            if result.supplements:
                from .news_chrome import add_feed_info
                add_feed_info(db, site, result.supplements)
            if site.text == "page":
                db.execute("UPDATE news_articles SET note=? WHERE site=? AND via=? AND note='' AND tries>=?",
                           (f"文章页 {TRIES} 次没读到，只有栏目页上的信息", site.id, LISTED, TRIES))
                db.execute("UPDATE news_articles SET note=? WHERE site=? AND via=? AND note='' AND first_seen<?",
                           (f"栏目页列出后 {WAIT_DAYS} 天没读到文章页", site.id, LISTED,
                            (now - timedelta(days=WAIT_DAYS)).isoformat(timespec="seconds")))
                waiting[site.id] = len(_unread(db, [site.id], now))
        for result in results:
            if result.clusters:
                tail.append(_techmeme(db, all_sites, result.clusters, stamp))
        for result in results:
            site = result.site
            if not site.listing:
                continue
            listing = result.status in (OK, PAGES_BLOCKED)
            # Only a listing can be compared with the one before. Two that share nothing may have a hole between them.
            overlap = (int(bool(before[site.id].intersection(result.keys)))
                       if listing and result.keys and before.get(site.id) else None)
            if overlap == 0:
                result.notes.append("和上次读到的列表没有重合，中间可能有没看到的")
            if result.clusters:
                # Techmeme's own finds are filed under the publishers they belong to.
                result.fresh = db.execute("SELECT count(*) FROM news_articles WHERE via='Techmeme' AND first_seen=?",
                                          (stamp,)).fetchone()[0]
                saved[site.id] = dict.fromkeys(range(result.fresh))
            db.execute("""
                INSERT INTO news_listings (site, observed, status, listed, fresh, saved, fetched, waiting, overlap,
                                           keys, note)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (site.id, stamp, result.status, result.listed, result.fresh, len(saved[site.id]), result.fetched,
                  waiting.get(site.id, 0), overlap, json.dumps(result.keys if listing else ()),
                  result.error or "；".join(dict.fromkeys(result.notes))))
            if listing:
                db.execute("UPDATE news_listings SET keys='[]' WHERE site=? AND id<? AND status IN (?,?)",
                           (site.id, db.execute("SELECT max(id) FROM news_listings WHERE site=?",
                                                (site.id,)).fetchone()[0], OK, PAGES_BLOCKED))
        cutoff = (now - timedelta(days=keep_days)).isoformat(timespec="seconds")
        removed = db.execute("DELETE FROM news_pages WHERE fetched < ?", (cutoff,)).rowcount
    for result in results:
        site = result.site
        if result.clusters:
            continue
        head = f"{site.name}："
        if result.error:
            lines.insert(0, head + result.error)
            continue
        if not site.listing:
            lines.append(head + "；".join(result.notes))
            continue
        kept = list(saved[site.id].values())
        text = f"入口 {result.listed} 条"
        if result.non_ai:
            text += f"（按 AI 关键词粗筛去掉 {result.non_ai} 条）"
        text += f"，新的 {result.fresh} 条，本次存 {len(kept)} 条：{_counts(kept)}"
        if waiting.get(site.id):
            text += f"；还有 {waiting[site.id]} 篇的文章页留到下次读"
        if result.failed:
            text += f"；失败 {len(result.failed)} 篇"
        if result.notes:
            text += "；" + "；".join(dict.fromkeys(result.notes))
        lines.append(head + text)
        lines += [f"  失败：{f}" for f in result.failed[:3]]
    lines += tail
    lines += _review_notice(db, sites)
    size, pages = db.execute("SELECT COALESCE(SUM(LENGTH(page)), 0), COUNT(*) FROM news_pages").fetchone()
    lines.append(f"原始网页共存 {pages} 份，压缩后 {size / 1048576:.1f} MB；超过 {keep_days} 天的删了 {removed} 份")
    return "\n".join(lines) + "\n"


def _review_notice(db, sites):
    count = len(news_extract.pending(db, sites))
    return [f"新闻正文提取差异待核对 {count} 篇，运行 ./news news-text --differences 查看"] if count else []


def replay(db: sqlite3.Connection, sites: list[Site]) -> str:
    """Re-extract from stored pages with the current rules. No network."""
    db.executescript(SCHEMA)
    by_id = {s.id: s for s in sites}
    rows = db.execute("""
        SELECT a.key, a.site, a.url, a.level, a.words, a.method, p.page, a.title, a.body FROM news_articles a
        JOIN news_pages p ON p.key = a.key
        WHERE p.fetched = (SELECT MAX(fetched) FROM news_pages WHERE key = a.key)
    """).fetchall()
    changed, work = [], []
    for row in rows:
        site = by_id.get(row[1])
        if site is not None and site.text == "page":
            record = _from_page(site, row[0], reader.Listed(row[2], ""), gzip.decompress(row[6]))
            work.append((row, record))
    warning = news_extract.compare(record for _, record in work)
    with db:
        for row, record in work:
            site = by_id[record.site]
            if ((record.level, record.words, record.method) != (row[3], row[4], row[5])
                    or (record.title or row[7]) != row[7] or record.body != row[8]):
                changed.append(f"  {site.name}：{row[0]}  {row[3]} {row[4]} 词 → {record.level} {record.words} 词")
            db.execute("""
                UPDATE news_articles SET level=?, method=?, paid=?, title=COALESCE(NULLIF(?, ''), title),
                    dek=COALESCE(NULLIF(?, ''), dek), published=COALESCE(NULLIF(?, ''), published),
                    modified=?, section=?, keywords=?, authors=?, body=?, words=?, declared_words=?, links=?
                WHERE key=?
            """, (record.level, record.method, None if record.paid is None else int(record.paid), record.title,
                  record.dek, record.published, record.modified, record.section,
                  json.dumps(record.keywords, ensure_ascii=False), json.dumps(record.authors, ensure_ascii=False),
                  record.body, record.words, record.declared_words, json.dumps(record.links), row[0]))
            news_extract.save(db, record)
    head = f"用存下的原始网页重新提取 {len(work)} 篇，结果有变化的 {len(changed)} 篇"
    return "\n".join(filter(None, [head, *changed, warning, *_review_notice(db, sites)])) + "\n"


def summary(db: sqlite3.Connection, sites: list[Site]) -> str:
    lines = ["网站 | 正文来源 | 已存 | " + " | ".join(reader.LEVELS) + " | 全文中位词数 | 标了收费 | 附 Techmeme 同题"]
    for site in sites:
        if site.listing_kind == "techmeme":
            continue
        rows = db.execute("SELECT level, words, paid, related FROM news_articles WHERE site=?",
                          (site.id,)).fetchall()
        full = [r[1] for r in rows if r[0] == reader.FULL]
        median = int(statistics.median(full)) if full else 0
        source = {"page": "文章页", "feed": "订阅全文", "none": "只存标题和导语"}[site.text]
        counts = " | ".join(str(sum(1 for r in rows if r[0] == level)) for level in reader.LEVELS)
        lines.append(f"{site.name} | {source} | {len(rows)} | {counts} | {median} | "
                     f"{sum(1 for r in rows if r[2] == 1)} | {sum(1 for r in rows if r[3] not in ('', '{}'))}")
    return "\n".join(lines) + "\n"


def export(db: sqlite3.Connection, since: str = "") -> str:
    columns = ("key", "site", "url", "first_seen", "read_at", "via", "level", "method", "paid", "title", "dek",
               "published", "modified", "section", "keywords", "authors", "body", "words", "declared_words",
               "links", "related", "note")
    out = []
    for row in db.execute(f"SELECT {', '.join(columns)} FROM news_articles WHERE first_seen >= ? "
                          "ORDER BY first_seen, key", (since,)):
        item = dict(zip(columns, row))
        for name in ("keywords", "authors", "links", "related"):
            item[name] = json.loads(item[name])
        item["paid"] = None if item["paid"] is None else bool(item["paid"])
        out.append(json.dumps(item, ensure_ascii=False))
    return "\n".join(out) + ("\n" if out else "")


def main(args, parser) -> int:
    from .state import DEFAULT_DIR, database, read_database

    if bool(args.client) != args.review:
        parser.error("采集后接着初筛请同时指定 --review 和 --client")
    sites = load()
    problems = check(sites)
    if problems:
        raise ValueError("；".join(problems))
    chosen = sites
    if args.site:
        unknown = sorted(set(args.site) - {s.id for s in sites})
        if unknown:
            parser.error("未知网站 ID：" + "、".join(unknown))
        chosen = [s for s in sites if s.id in args.site]
    if args.limit < 1 or args.keep_pages_days < 1:
        parser.error("--limit 和 --keep-pages-days 至少为 1")
    if args.since and not args.export:
        parser.error("--since 只和 --export 一起用")
    directory = args.data_dir or DEFAULT_DIR
    if args.summary or args.export or args.differences:
        with read_database(directory) as db:
            if args.differences:
                for item in news_extract.pending(db, chosen):
                    print(json.dumps(item, ensure_ascii=False))
                return 0
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='news_articles'").fetchone():
                raise ValueError("这个目录还没有新闻试读记录")
            print(summary(db, chosen) if args.summary else export(db, args.since.isoformat() if args.since else ""),
                  end="")
        return 0
    if args.confirm_extraction:
        if args.site:
            parser.error("--confirm-extraction 按版本匹配，不与 --site 一起使用")
        with database(directory, supplement=True) as db, db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='news_extraction_reviews'").fetchone():
                raise ValueError("没有待核对的正文差异")
            news_extract.confirm(db, *args.confirm_extraction)
        print("已记录复核依据，保留原程序提取的正文")
        return 0
    with database(directory) as db:
        if args.replay:
            print(replay(db, chosen), end="")
        else:
            print(collect(db, chosen, all_sites=sites, limit=args.limit, keep_days=args.keep_pages_days), end="")
    if args.review:
        from .judge_run import execute
        print(execute(directory, channels=["news"], client=args.client, news_sites=[s.id for s in chosen]))
    return 0
