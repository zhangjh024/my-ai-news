"""Durable per-source checkpoints and a change log independent of report delivery."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from urllib.parse import urlsplit

from lxml import etree

from .catalog import RETIRED_LOGS, Source, is_changelog
from .collect import Snapshot, collect
from .http import Client, CollectionError, Redirect, Restricted
from .items import Item, canonical
from .readers import (claude_leads, deepmind_cards, feed_leads, google_article_matches,
                      research_lead, spacexsi_article_matches)

# A trial sets MY_AI_NEWS_DATA_DIR once. Every command it runs then stays on the copy, also one that leaves
# out --data-dir and one that another command starts.
DEFAULT_DIR = (Path(os.environ["MY_AI_NEWS_DATA_DIR"]).expanduser().resolve() if os.environ.get("MY_AI_NEWS_DATA_DIR")
               else Path.home() / ".local" / "share" / "my-ai-news")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    observed TEXT NOT NULL,
    status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    anchors TEXT,
    scanned INTEGER DEFAULT 0,
    filtered INTEGER DEFAULT 0,
    duplicates INTEGER DEFAULT 0,
    accepted INTEGER DEFAULT 0,
    filters TEXT
);
CREATE INDEX IF NOT EXISTS by_source ON runs(source, id);
CREATE TABLE IF NOT EXISTS access_stops (
    run INTEGER PRIMARY KEY REFERENCES runs(id),
    host TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entries (
    source TEXT NOT NULL,
    key TEXT NOT NULL,
    link TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    item TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    PRIMARY KEY(source, key)
);
CREATE INDEX IF NOT EXISTS by_link ON entries(link);
CREATE TABLE IF NOT EXISTS verified_articles (
    origin TEXT PRIMARY KEY,
    target TEXT NOT NULL,
    title TEXT NOT NULL,
    day TEXT NOT NULL,
    observed TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS changes (
    run INTEGER NOT NULL REFERENCES runs(id),
    source TEXT NOT NULL,
    key TEXT NOT NULL,
    kind TEXT NOT NULL,
    link TEXT NOT NULL,
    item TEXT NOT NULL,
    previous TEXT,
    PRIMARY KEY(run, key)
);
CREATE TABLE IF NOT EXISTS reports (
    day TEXT PRIMARY KEY,
    written TEXT NOT NULL,
    through_run INTEGER NOT NULL,
    path TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS report_copies (
    day TEXT PRIMARY KEY REFERENCES reports(day),
    markdown TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS report_drafts (
    day TEXT PRIMARY KEY,
    written TEXT NOT NULL,
    through_run INTEGER NOT NULL,
    markdown TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS github_trending (
    day TEXT NOT NULL,
    observed TEXT NOT NULL,
    rank INTEGER NOT NULL,
    repo TEXT NOT NULL COLLATE NOCASE,
    stars INTEGER NOT NULL,
    today INTEGER NOT NULL,
    repo_id INTEGER,
    description TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT '',
    forks INTEGER,
    -- observed is when the day first listed the repository, seen when it last did. A repository that
    -- has left the board since stays, with listed=0 and the numbers of its last sighting.
    seen TEXT NOT NULL DEFAULT '',
    readings INTEGER NOT NULL DEFAULT 1,
    listed INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY(day, rank),
    UNIQUE(repo, day)
);
CREATE TABLE IF NOT EXISTS github_search (
    day TEXT NOT NULL,
    position INTEGER NOT NULL,
    page INTEGER NOT NULL,
    observed TEXT NOT NULL,
    total INTEGER NOT NULL,
    pages INTEGER NOT NULL,
    repo_id INTEGER NOT NULL,
    repo TEXT NOT NULL COLLATE NOCASE,
    stars INTEGER NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'page',
    forks INTEGER,
    query TEXT NOT NULL DEFAULT '',
    query_total INTEGER,
    language TEXT NOT NULL DEFAULT '',
    topics TEXT NOT NULL DEFAULT '[]',
    license TEXT NOT NULL DEFAULT '',
    owner_type TEXT NOT NULL DEFAULT '',
    homepage TEXT NOT NULL DEFAULT '',
    pushed TEXT NOT NULL DEFAULT '',
    size INTEGER,
    open_issues INTEGER,
    PRIMARY KEY(day, position),
    UNIQUE(day, repo_id),
    UNIQUE(day, repo)
);
CREATE TABLE IF NOT EXISTS paper_editions (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    previous_day TEXT,
    observed TEXT NOT NULL,
    url TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS by_paper_day ON paper_editions(day, id);
CREATE TABLE IF NOT EXISTS daily_papers (
    edition INTEGER NOT NULL REFERENCES paper_editions(id),
    position INTEGER NOT NULL,
    paper_id TEXT NOT NULL,
    title TEXT NOT NULL,
    published TEXT NOT NULL,
    votes INTEGER NOT NULL,
    repo TEXT NOT NULL,
    stars INTEGER,
    PRIMARY KEY(edition, paper_id),
    UNIQUE(edition, position)
);
-- Old editions remain readable without manufacturing abstracts for them.
CREATE TABLE IF NOT EXISTS paper_metadata (
    edition INTEGER NOT NULL,
    paper_id TEXT NOT NULL,
    abstract TEXT NOT NULL,
    organization TEXT NOT NULL,
    authors TEXT NOT NULL,
    PRIMARY KEY(edition, paper_id),
    FOREIGN KEY(edition, paper_id) REFERENCES daily_papers(edition, paper_id)
);
"""


def _eligible_news(source: str, payload: str) -> bool:
    # Old snapshots can contain both entire retired feeds and individual log
    # links from a mixed news feed. Never rewrite their historical rows.
    if source in RETIRED_LOGS:
        return False
    item = json.loads(payload)
    return not is_changelog(item["title"], item["url"], item.get("tags", ()))


def _configure(db: sqlite3.Connection) -> None:
    db.row_factory = sqlite3.Row
    db.create_function("eligible_news", 2, _eligible_news, deterministic=True)


@contextmanager
def read_database(directory: Path):
    """Take a consistent read-only view, including any in-progress run."""
    path = directory / "news.sqlite3"
    if not path.is_file():
        raise OSError(f"没有采集库，请核对数据目录：{directory}")
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        _configure(db)
        db.execute("BEGIN")
        yield db


@contextmanager
def evidence(directory: Path, schema=""):
    """Write only previously fetched, material-keyed evidence in one short SQLite transaction.

    Collectors keep their process lock over network I/O. Adding a body needs no checkpoint,
    migration or report changes. Open an existing archive only and wait for the actual writer.
    Never fetch a page or call a model while inside this block.
    """
    path = (directory / "news.sqlite3").absolute().as_uri()
    with closing(sqlite3.connect(path + "?mode=rw", uri=True, timeout=600)) as db:
        _configure(db)
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            # executescript commits prior work, so the transaction must begin inside the script.
            db.executescript("BEGIN IMMEDIATE;\n" + schema)
            yield db


@contextmanager
def database(directory: Path, *, supplement=False, wait=0):
    """Hold a process lock across fetching, checkpointing and report creation.

    wait is for callers that already did their fetching: how many seconds to let another task finish.
    """
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / ".lock").open("a") as lock:
        for left in range(2 * wait, -1, -1):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as exc:
                if not left:
                    raise OSError("该目录已有任务在运行") from exc
                if left == 2 * wait:
                    print("另一个任务在写这个目录，等它写完再存", file=sys.stderr, flush=True)
                time.sleep(0.5)
        with closing(sqlite3.connect(directory / "news.sqlite3")) as db:
            _configure(db)
            db.execute("PRAGMA foreign_keys=ON")
            if supplement:
                # Attach evidence to an existing collection without starting a run,
                # migrating other feeds or marking interrupted runs.
                yield db
                return
            proofs = {row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE name IN ('verified_articles','verified_google_articles')")}
            if proofs == {"verified_google_articles"}:
                db.execute("ALTER TABLE verified_google_articles RENAME TO verified_articles")
            db.executescript(_SCHEMA)
            with db:
                if "filters" not in {row[1] for row in db.execute("PRAGMA table_info(runs)")}:
                    db.execute("ALTER TABLE runs ADD COLUMN filters TEXT")
                if "repo_id" not in {row[1] for row in db.execute("PRAGMA table_info(github_trending)")}:
                    db.execute("ALTER TABLE github_trending ADD COLUMN repo_id INTEGER")
                for table in ("github_trending", "github_search"):
                    if "description" not in {row[1] for row in db.execute(f"PRAGMA table_info({table})")}:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN description TEXT NOT NULL DEFAULT ''")
                search_columns = {row[1] for row in db.execute("PRAGMA table_info(github_search)")}
                if "created" not in search_columns:
                    db.execute("ALTER TABLE github_search ADD COLUMN created TEXT NOT NULL DEFAULT ''")
                if "source" not in search_columns:
                    db.execute("ALTER TABLE github_search ADD COLUMN source TEXT NOT NULL DEFAULT 'page'")
                if "forks" not in search_columns:
                    db.execute("ALTER TABLE github_search ADD COLUMN forks INTEGER")
                # Fields kept since 2026-12-20. Older rows stay empty rather than guessed.
                for table, column, kind in (
                        ("github_search", "query", "TEXT NOT NULL DEFAULT ''"),
                        ("github_search", "query_total", "INTEGER"),
                        ("github_search", "language", "TEXT NOT NULL DEFAULT ''"),
                        ("github_search", "topics", "TEXT NOT NULL DEFAULT '[]'"),
                        ("github_search", "license", "TEXT NOT NULL DEFAULT ''"),
                        ("github_search", "owner_type", "TEXT NOT NULL DEFAULT ''"),
                        ("github_search", "homepage", "TEXT NOT NULL DEFAULT ''"),
                        ("github_search", "pushed", "TEXT NOT NULL DEFAULT ''"),
                        ("github_search", "size", "INTEGER"),
                        ("github_search", "open_issues", "INTEGER"),
                        ("github_trending", "language", "TEXT NOT NULL DEFAULT ''"),
                        ("github_trending", "forks", "INTEGER"),
                        # Since 2026-12-23 the board is read several times a day.
                        ("github_trending", "seen", "TEXT NOT NULL DEFAULT ''"),
                        ("github_trending", "readings", "INTEGER NOT NULL DEFAULT 1"),
                        ("github_trending", "listed", "INTEGER NOT NULL DEFAULT 1")):
                    if column not in {row[1] for row in db.execute(f"PRAGMA table_info({table})")}:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
                db.execute("UPDATE runs SET status='error', note='上次采集中断' WHERE status='running'")
            yield db


@dataclass(frozen=True)
class Result:
    status: str
    note: str
    count: int = 0
    new: int = 0
    revised: int = 0
    review: int = 0
    preview: tuple[Item, ...] = ()


def reported_article(db, link, day, through=None):
    """Check the other listing against the edition boundary, including a recovered draft."""
    return db.execute("""
        SELECT 1 FROM changes
        WHERE link=? AND kind='new' AND eligible_news(source,item)
          AND substr(json_extract(item,'$.published'),1,10)=?
          AND run <= coalesce(?, (SELECT max(through_run) FROM reports))
        LIMIT 1
    """, (link, day, through)).fetchone() is not None


def _already_known(db, source, item, last, now, partner=None):
    """A new listing's initial import must not mask another listing's actual update."""
    # Preserve each pending observation until publication. A temporary redirect
    # can change again while both items are waiting for the same edition.
    if partner and db.execute("""
        SELECT 1 FROM changes WHERE link=? AND kind='new'
        AND run > (SELECT coalesce(max(through_run), 0) FROM reports) LIMIT 1
    """, (partner,)).fetchone():
        partner = None
    matches = db.execute("""
        SELECT source, first_seen, item FROM entries WHERE link IN (?,?) AND eligible_news(source,item)
    """, (item.link, partner)).fetchall()
    if not matches:
        return False
    if item.review or any(row["source"] == source for row in matches):
        return True
    # Only reconsider undelivered baselines that arrived after the last
    # successful check of this source. Keep history and earlier changes deduped.
    for row in matches:
        if not db.execute("""
            SELECT 1 FROM runs WHERE source=? AND observed=? AND status='baseline'
              AND id > ? AND id > (SELECT coalesce(max(through_run), 0) FROM reports)
        """, (row["source"], row["first_seen"], last["id"])).fetchone():
            return True
    if db.execute("""
        SELECT 1 FROM changes WHERE run>? AND link IN (?,?) AND eligible_news(source,item) LIMIT 1
    """, (last["id"], item.link, partner)).fetchone():
        return True
    # Require an explicit, consistent publication time. A date without a
    # timezone, a future announcement or an old article isn't enough.
    published, dates = set(), set()
    for entry in [item.published, *(json.loads(r["item"])["published"] for r in matches)]:
        if not entry:
            continue
        if len(entry) in (4, 7, 10):
            dates.add(entry)
            continue
        try:
            stamp = datetime.fromisoformat(entry)
        except ValueError:
            return True
        if not stamp.tzinfo:
            return True
        published.add(stamp)
    if len(published) != 1:
        return True
    stamp, = published
    start = datetime.fromisoformat(last["observed"])
    observed = [datetime.fromisoformat(now), *(datetime.fromisoformat(r["first_seen"]) for r in matches)]
    return not (start.tzinfo and all(t.tzinfo for t in observed)
                and start < stamp <= min(observed)
                and all(stamp.date().isoformat().startswith(day) for day in dates))


def _save(db: sqlite3.Connection, run: int, config: Source, now: str,
          snapshot: Snapshot, last: sqlite3.Row | None, partners: dict[str, str],
          relaxed: frozenset[str] = frozenset()) -> Result:
    source = config.id
    baseline = last is None
    started = db.execute("SELECT min(observed) FROM runs WHERE source=? AND status='baseline'",
                         (source,)).fetchone()[0] if relaxed else None
    counts = {"new": 0, "revised": 0, "review": 0}
    batch = snapshot.batch
    status = "partial" if snapshot.partial else "baseline" if baseline else "ok"
    for item in batch.items:
        old = db.execute("""
            SELECT fingerprint, item FROM entries WHERE source=? AND key=? AND eligible_news(source,item)
        """, (source, item.key)).fetchone()
        if old and item.key in snapshot.discovery_only_keys:
            continue
        fingerprint = old["fingerprint"] if old else None
        if old and config.browser_section:
            # Compare like-for-like when the same link moves between kinds of cards.
            prior = Item.from_record(json.loads(old["item"]))
            item = item.with_card_details(prior)
            fingerprint = prior.with_card_details(item).fingerprint
        if old and item.key in snapshot.partial_tag_keys:
            # The expanded listing may only show the first category.
            tags = tuple(json.loads(old["item"])["tags"])
            if {t.casefold() for t in item.tags} <= {t.casefold() for t in tags}:
                item = replace(item, tags=tags)
        record = asdict(item)
        if not item.feed_blocks:
            del record["feed_blocks"]
        payload = json.dumps(record, ensure_ascii=False)
        seen = now
        if (started and not old and item.key in relaxed and re.match(r"\d{4}-\d{2}-\d{2}", item.published)
                and item.published[:10] < started[:10]):
            seen = started  # Would have been part of the first import but for the former rules.
        if (not baseline and (old or item.key not in snapshot.baseline_keys)
                and (not old or not item.matches(fingerprint, old["item"]))):
            kind = "revised" if old else "new"
            if item.review:
                kind = "review"
            # Keep a late cross-post until delivery in case the redirect changes.
            # Only a confirmed match to an earlier edition can suppress its count.
            partner = partners.get(item.link)
            delivered = kind == "new" and partner and reported_article(db, partner, item.published[:10])
            if old or not _already_known(db, source, item, last, now, None if delivered else partner):
                db.execute("INSERT INTO changes VALUES (?, ?, ?, ?, ?, ?, ?)",
                           (run, source, item.key, kind, item.link, payload, old["item"] if old else None))
                if not delivered:
                    counts[kind] += 1
        db.execute("""
            INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source, key) DO UPDATE SET
              link=excluded.link, fingerprint=excluded.fingerprint,
              last_seen=excluded.last_seen, item=excluded.item
        """, (source, item.key, item.link, item.fingerprint, payload, seen, now))
    db.execute("""
        UPDATE runs SET status=?, note=?, anchors=?, scanned=?, filtered=?, duplicates=?, accepted=?, filters=?
        WHERE id=?
    """, (status, batch.note, json.dumps(snapshot.anchors), batch.scanned,
          batch.filtered, batch.duplicates, len(batch.items), config.filters, run))
    preview = tuple(batch.items[:3]) if baseline else ()
    return Result(status, batch.note, len(batch.items), **counts, preview=preview)


def _article_leads(db: sqlite3.Connection, source: Source, client: Client,
                   snapshot: Snapshot) -> tuple[Snapshot, str]:
    """No requests for historical entries, including the first run after an upgrade."""
    batch = snapshot.batch
    items = batch.items.copy()
    fetched = missing = 0
    cards = None
    stopped = None
    path = r"(?:/[a-z0-9-]+)+/?" if source.lead_feed else r"/[a-z0-9-]+/?"
    route = re.compile(re.escape(source.url.rstrip("/")) + path)
    for index, item in enumerate(items):
        if item.summary and item.summary not in (item.title, *item.tags):
            continue
        old = db.execute("SELECT item FROM entries WHERE source=? AND key=?",
                         (source.id, item.key)).fetchone()
        if old:
            prior = json.loads(old["item"])
            same_date = prior["published"] == item.published
            if source.lead_feed:
                same_date = prior["published"][:10] == item.published[:10]
            if (prior.get("article_lead") and prior["url"] == item.url
                    and same_date and prior["title"] == item.title):
                items[index] = replace(item, article_lead=prior["article_lead"])
            continue
        if item.key in snapshot.baseline_keys:
            continue
        lead = ""
        if (stopped is None and route.fullmatch(item.url)
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}", item.published[:10])):
            try:
                if source.lead_feed or source.article_lead == "claude-articles":
                    if cards is None:
                        cards = {}  # Even a failed index read is attempted only once.
                        if source.lead_feed:
                            cards = feed_leads(source, client.get(source.lead_feed))
                        else:
                            cards = claude_leads(source, client.get(source.url))
                    lead = cards.get((item.link, item.title, item.published[:10]), "")
                elif fetched < 3:
                    fetched += 1
                    lead = research_lead(item, client.get(item.url))
            except Restricted as exc:
                stopped = exc
            except (CollectionError, ValueError, etree.LxmlError):
                pass  # The feed article remains usable without an excerpt.
        if lead:
            items[index] = replace(item, article_lead=lead)
        else:
            missing += 1
    note = batch.note
    if missing:
        note = "；".join(filter(None, (note, f"{missing} 篇新文章的导语没能核实")))
    if stopped is not None:
        note += f"；已停止补读导语：{stopped}"
    result = replace(snapshot, batch=replace(batch, items=items, note=note),
                     partial=snapshot.partial or stopped is not None)
    return result, stopped.host if stopped is not None else ""


def _deepmind_pairs(db, client, posts, blogs):
    targets = {(i.link, i.published[:10]): i.url for i in blogs if not i.review
               and re.fullmatch(r"https://blog\.google(?:/[a-z0-9-]+)+", i.link)}
    days = {day for _, day in targets if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day)}
    candidates = [i for i in posts if i.published[:10] in days and not i.review
                  and re.fullmatch(r"https://deepmind\.google/blog/[a-z0-9-]+/?", i.url)]
    if not candidates:
        return

    # A temporary redirect is not permanent evidence. Recheck previously matched
    # pairs still in the two listings and withdraw the match on conflicting data.
    prior = {row["origin"]: row for row in db.execute("SELECT * FROM verified_articles")
             if (row["target"], row["day"]) in targets}
    candidates.sort(key=lambda i: prior[i.link]["observed"] if i.link in prior else "")
    try:
        cards = deepmind_cards(client.get("https://deepmind.google/blog/"))
        if not cards:
            raise CollectionError("未能识别 DeepMind 新闻卡片")
    except (CollectionError, ValueError, etree.LxmlError):
        # A failed check isn't evidence that the card simply left the front
        # page. Withdraw only the pairs in this check before reporting failure.
        for post in candidates:
            if post.link in prior:
                yield post, None
        raise
    for post in candidates:
        if post.title not in cards:
            continue
        day = post.published[:10]
        target, month = cards[post.title] or ("", "")
        article = targets.get((target, day))
        if article and month == day[:7]:
            yield post, article
        elif post.link in prior:
            yield post, None


def _spacexsi_pairs(posts, news):
    """Cursor sometimes links directly to an old x.ai news address."""
    targets = {(i.link, i.title, i.published): i.url for i in news if not i.review
               and re.fullmatch(r"https://spacexsi\.com/news/[a-z0-9-]+/?", i.url)}
    for post in posts:
        if post.review or not re.fullmatch(r"https://x\.ai/news/[a-z0-9-]+/?", post.url):
            continue
        target = post.link.replace("https://x.ai/", "https://spacexsi.com/", 1)
        day = post.published[:10]
        article = targets.get((target, post.title, day))
        if article and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            yield post, article


def _partners(source):
    if source.id in ("deepmind-news", "google-innovation", "google-ai"):
        return "deepmind-news", ("google-innovation", "google-ai"), "DeepMind 与 Google 博客", google_article_matches
    if source.id in ("cursor-blog", "spacexsi-news"):
        return "cursor-blog", ("spacexsi-news",), "Cursor 博客与 SpaceXSI 新闻", spacexsi_article_matches
    return None


def _article_checks(db, source, client, snapshot):
    """Only compare the original URLs already selected by both collectors."""
    if not (pair := _partners(source)):
        return snapshot, "", {}
    origin, targets, label, matches = pair

    def existing(ids):
        return [Item.from_record(json.loads(row[0])) for sid in ids for row in db.execute(
            "SELECT item FROM entries WHERE source=? AND eligible_news(source,item)", (sid,))]

    incoming = snapshot.batch.items
    if source.id == origin:
        posts, blogs = incoming, existing(targets)
    else:
        # The target can arrive second. Don't repeat checks for unchanged targets.
        known = {tuple(row) for row in db.execute("""
            SELECT link, json_extract(item,'$.title'), substr(json_extract(item,'$.published'),1,10)
            FROM entries WHERE source=?
        """, (source.id,))}
        blogs = [i for i in incoming if (i.link, i.title, i.published[:10]) not in known]
        posts = existing((origin,)) if blogs else []
    pairs = (_deepmind_pairs(db, client, posts, blogs) if origin == "deepmind-news"
             else _spacexsi_pairs(posts, blogs))
    checks = {}
    note, stopped = "", None
    try:
        fetched = 0
        for post, article in pairs:
            if not article:
                checks[post.link] = None
                continue
            if fetched >= 3:
                note = f"本次只核对了 3 对 {label}的原文地址"
                break
            fetched += 1
            target, day = canonical(article), post.published[:10]
            checks[post.link] = None
            try:
                client.get(post.url, follow=False)
            except Redirect as redirect:
                # Never request an arbitrary Location. Read only the selected blog URL.
                if canonical(redirect.target) == target and matches(
                        client.get(article, follow=False), target, post.title, day):
                    checks[post.link] = (target, post.title, day)
    except Restricted as exc:
        # A host skipped due to an earlier stop has no new host to persist.
        stopped = exc
        note = f"已停止核对 {label}的原文地址：{exc}"
    except (CollectionError, ValueError, RecursionError, etree.LxmlError):
        note = f"没能核实 {label}的原文地址"
    if not note and None in checks.values():
        note = f"{label}的跳转或原文信息不一致，分开保留"
    if note:
        batch = replace(snapshot.batch, note="；".join(filter(None, (snapshot.batch.note, note))))
        snapshot = replace(snapshot, batch=batch, partial=snapshot.partial or stopped is not None)
    return snapshot, stopped.host if stopped is not None else "", checks


def _start(db, source, now):
    last = db.execute("""
        SELECT id, observed, anchors, filtered, filters FROM runs
        WHERE source=? AND status IN ('baseline', 'ok', 'partial') ORDER BY id DESC LIMIT 1
    """, (source.id,)).fetchone()
    previous = tuple(json.loads(last["anchors"])) if last else ()
    with db:
        run = db.execute("INSERT INTO runs(source, observed, status) VALUES (?, ?, 'running')",
                         (source.id, now)).lastrowid
    return run, last, previous


def update(db: sqlite3.Connection, source: Source, client: Client, now: str, *, all_prompts=False) -> Result:
    run, last, previous = _start(db, source, now)
    return _finish(db, source, client, now, run, last,
                   lambda: collect(source, client, previous, all_prompts=all_prompts))


def read_ahead(db, sources, client, clock, *, all_prompts=False):
    """Fetch listings from independent hosts. Only the owner uses SQLite, in catalogue order."""
    pending = deque()

    def finish():
        _, source, now, run, last, future = pending.popleft()
        return source, _finish(db, source, client, now, run, last, future.result)

    workers = 3
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for source in sources:
            # Cross-site verification can visit a second host depending on what has just been
            # saved. Finish it before requesting anything else, as in the single-site command.
            if _partners(source):
                while pending:
                    yield finish()
                yield source, update(db, source, client, clock(), all_prompts=all_prompts)
                continue
            hosts = {urlsplit(u).hostname for u in (source.url, source.feed, source.listing_url, source.lead_feed) if u}
            while len(pending) >= workers or any(hosts & row[0] for row in pending):
                yield finish()
            now = clock()
            run, last, previous = _start(db, source, now)
            future = pool.submit(collect, source, client, previous, all_prompts=all_prompts)
            pending.append((hosts, source, now, run, last, future))
        while pending:
            yield finish()


def _finish(db, source, client, now, run, last, read):
    try:
        snapshot = read()
        relaxed = frozenset()
        if last and last["filtered"] and last["filters"] != source.filters:
            # The former rules dropped these from a list we already read. They are not news now.
            relaxed = snapshot.listed_before
            snapshot = replace(snapshot, baseline_keys=snapshot.baseline_keys | relaxed)
        stopped = ""
        if (source.article_lead or source.lead_feed) and last:
            snapshot, stopped = _article_leads(db, source, client, snapshot)
        checks = {}
        if not stopped:
            snapshot, stopped, checks = _article_checks(db, source, client, snapshot)
        # No partial batch or progress marker survives a failed write.
        with db:
            if stopped:
                db.execute("INSERT INTO access_stops VALUES (?, ?)", (run, stopped))
            partners = {}
            for origin, proof in checks.items():
                if proof is None:
                    db.execute("DELETE FROM verified_articles WHERE origin=?", (origin,))
                    continue
                target, title, day = proof
                db.execute("INSERT OR REPLACE INTO verified_articles VALUES (?,?,?,?,?)",
                           (origin, target, title, day, now))
                partners[origin], partners[target] = target, origin
            return _save(db, run, source, now, snapshot, last, partners, relaxed)
    except (CollectionError, ValueError, OverflowError) as exc:
        with db:
            db.execute("UPDATE runs SET status='error', note=? WHERE id=?", (str(exc), run))
            if isinstance(exc, Restricted) and exc.host:
                db.execute("INSERT INTO access_stops VALUES (?, ?)", (run, exc.host))
        return Result("error", str(exc))
