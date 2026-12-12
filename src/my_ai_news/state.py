"""Durable per-source checkpoints and a change log independent of report delivery."""

from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta, timezone
import fcntl
import json
from pathlib import Path
import sqlite3

from .catalog import RETIRED_LOGS, Source, is_changelog
from .collect import Snapshot, collect
from .http import Client, CollectionError, Restricted
from .items import Item, prior_announcement_hash

DEFAULT_DIR = Path.home() / ".local" / "share" / "my-ai-news"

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
    accepted INTEGER DEFAULT 0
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
def database(directory: Path):
    """Hold a process lock across fetching, checkpointing and report creation."""
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise OSError("该目录已有任务在运行") from exc
        with closing(sqlite3.connect(directory / "news.sqlite3")) as db:
            _configure(db)
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(_SCHEMA)
            with db:
                if "repo_id" not in {row[1] for row in db.execute("PRAGMA table_info(github_trending)")}:
                    db.execute("ALTER TABLE github_trending ADD COLUMN repo_id INTEGER")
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


def _already_known(db, source, item, last, now):
    """A new listing's initial import must not mask another listing's actual update."""
    matches = db.execute("""
        SELECT source, first_seen, item FROM entries WHERE link=? AND eligible_news(source,item)
    """, (item.story_id,)).fetchall()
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
        SELECT 1 FROM changes WHERE run>? AND link=? AND eligible_news(source,item) LIMIT 1
    """, (last["id"], item.story_id)).fetchone():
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


def _predates_check(published: str, previous: str, now: str) -> bool:
    """Only baseline releases that are older even in the last time zone to change day."""
    try:
        times = (datetime.fromisoformat(previous), datetime.fromisoformat(now))
        if not all(stamp.tzinfo for stamp in times):
            return False
        boundary = min(times)
        # All Grok product feeds give midnight UTC even for unrelated releases.
        if len(published) == 10 or published.endswith("T00:00:00+00:00"):
            day = date.fromisoformat(published[:10])
            return day < boundary.astimezone(timezone(-timedelta(hours=12))).date()
        stamp = datetime.fromisoformat(published)
        return stamp.tzinfo is not None and stamp < boundary
    except (ValueError, OverflowError):
        return False


def _save(db: sqlite3.Connection, run: int, config: Source, now: str,
          snapshot: Snapshot, last: sqlite3.Row | None) -> Result:
    source = config.id
    baseline = last is None
    counts = {"new": 0, "revised": 0, "review": 0}
    batch = snapshot.batch
    historical = 0
    status = "partial" if snapshot.partial else "baseline" if baseline else "ok"
    for item in batch.items:
        old = db.execute("""
            SELECT fingerprint, item FROM entries WHERE source=? AND key=? AND eligible_news(source,item)
        """, (source, item.key)).fetchone()
        fingerprint = old["fingerprint"] if old else None
        if old and config.browser_section:
            # Compare like-for-like when the same link moves between kinds of cards.
            prior = Item(**json.loads(old["item"]))
            item = item.with_card_details(prior)
            fingerprint = prior.with_card_details(item).fingerprint
        if old and item.uid and config.selectors and config.selectors.tabs:
            fingerprint = prior_announcement_hash(fingerprint, old["item"])
        if old and item.key in snapshot.partial_tag_keys:
            # The expanded listing may only show the first category.
            tags = tuple(json.loads(old["item"])["tags"])
            if {t.casefold() for t in item.tags} <= {t.casefold() for t in tags}:
                item = replace(item, tags=tags)
        record = asdict(item)
        record.pop("version_body")  # Only needed while comparing the incoming page.
        payload = json.dumps(record, ensure_ascii=False)
        if (last and not old and item.key in snapshot.new_section_keys
                and _predates_check(item.published, last["observed"], now)):
            historical += 1
        elif (not baseline and (old or item.key not in snapshot.baseline_keys)
                and (not old or not item.matches(fingerprint, old["item"]))):
            kind = "revised" if old else "new"
            if item.review:
                kind = "review"
            # A later listing of the same original is another attribution, not another story.
            if old or not _already_known(db, source, item, last, now):
                db.execute("INSERT INTO changes VALUES (?, ?, ?, ?, ?, ?, ?)",
                           (run, source, item.key, kind, item.story_id, payload, old["item"] if old else None))
                counts[kind] += 1
        db.execute("""
            INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source, key) DO UPDATE SET
              link=excluded.link, fingerprint=excluded.fingerprint,
              last_seen=excluded.last_seen, item=excluded.item
        """, (source, item.key, item.story_id, item.fingerprint, payload, now, now))
    if historical:
        notice = f"新分栏中有 {historical} 条发布早于上次检查，仅建基线"
        batch = replace(batch, note="；".join(filter(None, (batch.note, notice))))
    db.execute("""
        UPDATE runs SET status=?, note=?, anchors=?, scanned=?, filtered=?, duplicates=?, accepted=?
        WHERE id=?
    """, (status, batch.note, json.dumps(snapshot.anchors), batch.scanned,
          batch.filtered, batch.duplicates, len(batch.items), run))
    preview = tuple(replace(i, version_body="") if i.version_body else i
                    for i in batch.items[:3]) if baseline else ()
    return Result(status, batch.note, len(batch.items), **counts, preview=preview)


def update(db: sqlite3.Connection, source: Source, client: Client, now: str) -> Result:
    last = db.execute("""
        SELECT id, observed, anchors FROM runs WHERE source=? AND status IN ('baseline', 'ok', 'partial')
        ORDER BY id DESC LIMIT 1
    """, (source.id,)).fetchone()
    previous = tuple(json.loads(last["anchors"])) if last else ()
    with db:
        run = db.execute("INSERT INTO runs(source, observed, status) VALUES (?, ?, 'running')",
                         (source.id, now)).lastrowid
    try:
        snapshot = collect(source, client, previous)
        # No partial batch or progress marker survives a failed write.
        with db:
            return _save(db, run, source, now, snapshot, last)
    except (CollectionError, ValueError, OverflowError) as exc:
        with db:
            db.execute("UPDATE runs SET status='error', note=? WHERE id=?", (str(exc), run))
            if isinstance(exc, Restricted) and exc.host:
                db.execute("INSERT INTO access_stops VALUES (?, ?)", (run, exc.host))
        return Result("error", str(exc))
