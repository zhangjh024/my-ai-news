"""First pass: hand each collected item to a reader and keep its judgment.

The collection database is only read here. Judgments go to screened.sqlite3 in
the same directory, so a changed standard can be re-run without touching what
was collected. Every item keeps a row, including those left out of a brief.
"""

from collections import Counter, defaultdict
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, field, replace
from datetime import timedelta
import fcntl
from functools import cached_property
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

from . import github_search, x_timeline
from .agent_files import _unique, utc
from .events import Evidence, _utc_day, channel_feeds, channel_for, observations
from .gather import Signal
from .http import CollectionError
from .items import clean
from .priority import _PROMOTION
from .shortlist import _basis, _in_window

DOC = Path(__file__).resolve().parents[2] / "docs" / "processing.md"
LIMIT = 2000  # Characters of lead or body handed to the reader.
MAX_BYTES = 20_000_000
LABELS = {"V": "有价值", "L": "信息量低", "E": "活动招聘", "M": "营销教程", "A": "节目", "O": "无关", "?": "看不出"}
ROLES = ("一手", "转述", "讨论")
NEWS_STANDARD = "news-v2"
COMMUNITY = {"hn", "v2ex", "reddit", "linuxdo", "jike", "forum"}
COMMUNITY_REVIEW = COMMUNITY | {"producthunt"}
# These have a first pass of their own, so judge run leaves them alone.
DEDICATED = {"official": "official-review", "github": "github-review", "papers": "paper-review",
             "wechat": "wechat-review", **dict.fromkeys(sorted(COMMUNITY_REVIEW), "community-review")}
_HEAT = ("points", "likes", "votes", "comments", "replies", "reposts", "quotes", "views", "bookmarks", "stars",
         "today", "growth", "rank")
_FIELDS = ("publisher", "tags", "node", "category", "subreddit", "repo", "byline", "relation", "group", "listed",
           "created", "name")
_NEWS_LEVELS = {"全文": "全文", "只有开头": "开头", "只有导语": "导语", "只有标题": "标题"}
SUBJECT_LENGTH = 80
_URL = re.compile(r"https?://[^\s<>\"'）)】」]+")
_HIRING = re.compile(r"招聘|直招|hiring", re.I)
_PLAIN = str.maketrans("‐‑‒–—−‘’“”", "------''\"\"")
_HEADER = {"type", "export", "judge", "source", "judged_at", "standard"}
_ROW = {"id", "label", "role", "subjects", "what", "facts", "points_to", "need_more", "reason"}
_EXTRA = {"title_zh", "quote"}  # judge run always asks for these. Older result files do not have them.

SCHEMA = """
CREATE TABLE IF NOT EXISTS exports (
    id INTEGER PRIMARY KEY,
    created TEXT NOT NULL,
    standard TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    filters TEXT NOT NULL,
    items INTEGER NOT NULL
);
-- id is what the reader copies back. It never carries the feed name or text.
CREATE TABLE IF NOT EXISTS export_items (
    export_id INTEGER NOT NULL REFERENCES exports(id),
    id TEXT NOT NULL,
    feed TEXT NOT NULL,
    uid TEXT NOT NULL,
    material TEXT NOT NULL,
    level TEXT NOT NULL,
    PRIMARY KEY (export_id, id)
);
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    export_id INTEGER NOT NULL REFERENCES exports(id),
    file TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    judge TEXT NOT NULL,
    source TEXT NOT NULL,
    judged_at TEXT NOT NULL,
    standard TEXT NOT NULL,
    accepted INTEGER NOT NULL,
    refused INTEGER NOT NULL
);
-- feed and uid point into the collection database. material is the digest of
-- what was read, so a later change to the item shows the judgment is out of date.
-- Title and link are copied so this file can be read without the collection.
CREATE TABLE IF NOT EXISTS judgments (
    id INTEGER PRIMARY KEY,
    feed TEXT NOT NULL,
    uid TEXT NOT NULL,
    material TEXT NOT NULL,
    level TEXT NOT NULL,
    standard TEXT NOT NULL,
    source TEXT NOT NULL,
    judge TEXT NOT NULL,
    judged_at TEXT NOT NULL,
    import_id INTEGER REFERENCES imports(id),
    label TEXT NOT NULL,
    role TEXT NOT NULL,
    subjects TEXT NOT NULL,
    what TEXT NOT NULL,
    facts TEXT NOT NULL,
    points_to TEXT NOT NULL,
    need_more INTEGER NOT NULL,
    reason TEXT NOT NULL,
    channel TEXT NOT NULL,
    origin TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    day TEXT NOT NULL,
    UNIQUE (feed, uid, material, standard, source, judge)
);
CREATE INDEX IF NOT EXISTS judged_item ON judgments(feed, uid);
CREATE TABLE IF NOT EXISTS judgment_titles (
    judgment_id INTEGER PRIMARY KEY REFERENCES judgments(id),
    title_zh TEXT NOT NULL
);
"""


def standard(doc: Path | None = None) -> str:
    """Bumped by hand when the criteria change. A typo fix must not re-run everything."""
    match = re.search(r"^> 标准版本：(\S+)\s*$", (doc or DOC).read_text(encoding="utf-8"), re.M)
    if not match:
        raise CollectionError("方法文档里没有找到“标准版本”一行")
    return match[1]


def title_rules(doc: str) -> str:
    match = re.search(r"^### 中文标题提示词\s+```text\n(.+?)\n```", doc, re.M | re.S)
    if not match or "{{文章内容}}" not in match[1]:
        raise ValueError("找不到 docs/processing.md 的中文标题提示词")
    return match[1].split("{{文章内容}}")[0].removesuffix("文章内容\n").strip()


def item_id(feed: str, uid: str) -> str:
    return sha256(f"{feed}\0{uid}".encode()).hexdigest()[:12]


def excerpt(feed: str, body: str) -> tuple[str, bool]:
    """What a reader is handed of a saved body, and whether it was cut. A WeChat article is read whole."""
    if feed.startswith("wechat/"):
        return body.strip(), False
    return body[:LIMIT].strip(), len(body) > LIMIT


def surround(db, heads):
    """Many X posts mean little without the one they quote or answer. It follows the author's own words."""
    for key, (own, cut) in heads.items():
        if key[0].startswith("x/"):
            heads[key] = x_timeline.plain(own), cut
    for key, context in x_timeline.contexts(db, lambda key: LIMIT - len(heads.get(key, ("",))[0])).items():
        own, cut = heads.get(key, ("", False))
        room = LIMIT - len(context) - 2
        heads[key] = ("\n\n".join(filter(None, (own[:room].strip(), context))), cut or len(own) > room)
    return heads


@dataclass(frozen=True)
class Material:
    feed: str
    uid: str
    channel: str
    origin: str
    title: str
    url: str
    published: str
    day: str
    basis: str
    level: str
    text: str = ""
    truncated: bool = False
    discussion: str = ""
    heat: dict = field(default_factory=dict)
    fields: dict = field(default_factory=dict)
    links: tuple[str, ...] = ()
    note: str = ""
    initial: "Material | None" = None
    readme_at: str = ""
    body_source: str = ""
    body_kind: str = ""
    body_at: str = ""

    @cached_property
    def id(self) -> str:
        return item_id(self.feed, self.uid)

    @cached_property
    def digest(self) -> str:
        """Heat is left out. A post gaining points is not new material."""
        fields = [self.title, self.text, self.level, self.url]
        if self.channel == "news" and (self.links or self.truncated):
            fields.extend((self.links, self.truncated))
        if self.initial:
            fields.append(self.initial.digest)
            if self.body_source:
                fields.extend((self.body_source, self.body_kind))
        seen = json.dumps(fields, ensure_ascii=False)
        return sha256(seen.encode()).hexdigest()[:16]

    def record(self) -> dict:
        row = {"id": self.id, "channel": self.channel, "source": self.origin, "title": self.title, "url": self.url,
               "published": self.published, "day": self.day, "date_basis": self.basis, "level": self.level,
               "material": self.text}
        for key in ("truncated", "discussion", "heat", "fields", "note"):
            if value := getattr(self, key):
                row[key] = value
        if self.links:
            row["links"] = list(self.links)
        return row


def _links(*groups) -> tuple[str, ...]:
    found = dict.fromkeys(u.rstrip(".,;:，。；：") for g in groups for u in g
                          if isinstance(u, str) and u.startswith(("http://", "https://")))
    return tuple(found)[:20]


def readmes(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='github_readmes'").fetchone():
        return {}
    return {(feed, uid, digest): (body, observed) for feed, uid, digest, body, observed in db.execute(
        "SELECT feed,uid,base_digest,body,observed FROM github_readmes")}


def supplements(db, channels=None):
    result = readmes(db) if not channels or "github" in channels else {}
    if (not channels or COMMUNITY_REVIEW.intersection(channels)) and db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='community_bodies'").fetchone():
        # A Jike edit beyond the first-pass excerpt changes the full text only.
        has_posts = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='channel_bodies'").fetchone()
        condition = ("OR EXISTS (SELECT 1 FROM channel_bodies p WHERE p.feed=c.feed AND p.uid=c.uid "
                     "AND trim(p.body)=c.body)") if has_posts else ""
        for feed, uid, digest, text, at, kind, url in db.execute(
                "SELECT feed,uid,base_digest,body,observed,kind,url FROM community_bodies c "
                "WHERE kind!='即刻原文' " + condition):
            result[feed, uid, digest] = (text, at, kind, url)
    if (not channels or COMMUNITY_REVIEW.intersection(channels)) and db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='channel_bodies'").fetchone():
        # A post saved at collection needs no fetching to be read whole. It is handed out apart from the first
        # reading when it is longer than that takes, or when it only came after the post was first collected:
        # whatever was judged from the title alone must stay as it was.
        for feed, uid, text, at, late in db.execute(
                "SELECT b.feed,b.uid,b.body,r.observed,b.run>e.first_run FROM channel_bodies b "
                "JOIN channel_entries e ON e.feed=b.feed AND e.uid=b.uid JOIN channel_runs r ON r.id=b.run "
                "WHERE (length(b.body)>? OR b.run>e.first_run) AND b.feed NOT LIKE 'wechat/%'", (LIMIT,)):
            if feed.partition("/")[0] in COMMUNITY_REVIEW:
                result[feed, uid] = (text.strip(), at, bool(late))
    return result


def _from_evidence(ref, bodies, supplements=None) -> Material:
    item, metrics = ref.item, ref.item.metrics
    text, level, cut = "", "标题", False
    saved = supplements.get((ref.feed, item.uid)) if supplements and ref.channel in COMMUNITY_REVIEW else None
    if (body := bodies.get((ref.feed, item.uid))) and not (saved and saved[2]):
        text, level, cut = body[0], "开头" if metrics.get("opening") else "全文", body[1]
    elif ref.channel == "models":
        level = "结构化"
    elif metrics.get("excerpt"):
        level = "开头"  # The title of a Jike post is the excerpt itself.
    elif lead := clean(item.summary):
        text, level, cut = lead[:LIMIT], "导语", len(lead) > LIMIT
    batch = metrics.get("batch")
    refs = [r.get("url") for r in metrics.get("references", ()) if isinstance(r, dict)]
    # Only these two keep the thread apart from the page a post links to.
    thread = ref.channel in ("hn", "reddit") and item.via and item.via != item.url
    material = Material(
        ref.feed, item.uid, ref.channel, ref.label, clean(item.title), item.url, item.published, ref.day, _basis(ref),
        level, text, cut, item.via if thread else "",
        {k: metrics[k] for k in _HEAT if type(metrics.get(k)) in (int, float)},
        {k: metrics[k] for k in _FIELDS if metrics.get(k) not in (None, "", [], ())}
        | (x_timeline.about(ref.feed, metrics) if ref.channel == "x" else {}),
        tuple(u for u in _links(refs, metrics.get("links", ()), [metrics.get("quoted_url")], _URL.findall(text))
              if u != item.url),
        f"疑似成批刷量，{github_search.describe(batch)}" if batch else "原帖后来读不到，可能已被删除" if metrics.get("gone") else "")
    if supplements and material.channel == "github" and not material.note:
        cached = supplements.get((material.feed, material.uid, material.digest))
        if cached:
            body, observed = cached
            return replace(material, initial=material, text=body, level="全文", truncated=False, readme_at=observed)
    if supplements and material.channel in COMMUNITY_REVIEW:
        cached = supplements.get((material.feed, material.uid, material.digest))
        if not cached and saved:
            material = _supplemented(material, *saved[:2], "即刻原文" if material.channel == "jike" else "主帖",
                                     material.discussion or material.url)
            # The page it links to, when the author's own words turned out not to be enough.
            cached = supplements.get((material.feed, material.uid, material.digest))
        if cached:
            return _supplemented(material, *cached)
    return material


def _supplemented(material, body, observed, kind, url):
    level = {"摘要": "导语", "开头": "开头", "产品介绍": "导语"}.get(kind, "全文")
    return replace(material, initial=material, text=body, level=level, truncated=False,
                   body_kind=kind, body_source=url, body_at=observed)


def _news(db, start, end, *, also=(), ready=False):
    """news-text keeps its articles outside the gathered channels.

    The manual ready-only mode skips pending pages. Automatic screening also takes
    listings and rechecks them only after the material changes.
    """
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='news_articles'").fetchone():
        return
    from .news_text import load, unread
    names = {s.id: s.name for s in load()}
    waiting = unread(db) if ready else ()
    for row in db.execute("SELECT * FROM news_articles ORDER BY rowid"):
        day = _utc_day(row["published"]) or _utc_day(row["first_seen"])
        if not start <= day <= end and not (also and item_id("news/" + row["site"], row["key"]) in also):
            continue
        if row["key"] in waiting:
            continue
        level = _NEWS_LEVELS.get(row["level"], "标题")
        text = "" if level == "标题" else (row["body"] or row["dek"]).strip()
        yield Material(
            "news/" + row["site"], row["key"], "news", "新闻 · " + names.get(row["site"], row["site"]),
            clean(row["title"]), row["url"], row["published"], day,
            "发表" if _utc_day(row["published"]) else "首次发现", level, text[:LIMIT], len(text) > LIMIT,
            # These are parsed hrefs. Keep punctuation in the exact collected addresses.
            links=tuple(dict.fromkeys(u for u in json.loads(row["links"]) if isinstance(u, str)
                                      and u.startswith(("http://", "https://")) and u != row["url"]))[:20])


def late(db, since: str, before: str, channels=None, *, skip=()) -> set[str]:
    """Items that only came in since that moment although their own day lies before the given one.

    A range of days passes these over: a post that reached the line a week after it was written, what a
    collection caught up on after a stop, an older report a listing names only now, a text that arrived
    after its title. What the very first reading of a source brought along is its back catalogue, and stays out.
    """
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    found = set()
    feeds = channel_feeds(db, channels, skip)
    if "channel_entries" in tables and feeds != ():
        # A text that arrived after its entry counts whenever the entry itself was first stored.
        bodies = ("OR EXISTS (SELECT 1 FROM channel_bodies b JOIN channel_runs r ON r.id=b.run "
                  "WHERE b.feed=e.feed AND b.uid=e.uid AND b.run>e.first_run AND r.observed>=:since)"
                  if "channel_bodies" in tables else "")
        scope = "AND e.feed IN (SELECT value FROM json_each(:feeds))" if feeds is not None else ""
        for feed, raw, seen in db.execute(f"""
                SELECT e.feed, e.item, f.observed FROM channel_entries e JOIN channel_runs f ON f.id=e.first_run
                WHERE ((f.observed>=:since AND e.first_run>(
                    SELECT min(b.id) FROM channel_runs b WHERE b.feed=e.feed AND b.status IN ('ok','partial')))
                {bodies}) {scope}
                """, dict(since=since, feeds=json.dumps(feeds))):
            ref = Evidence(feed, "", Signal(**json.loads(raw)), seen, seen)
            if (ref.day or seen[:10]) < before:
                found.add(item_id(feed, ref.item.uid))
    if "news_articles" in tables and "news" not in skip and (not channels or "news" in channels):
        # Browser listings can improve an old article originally found through e.g. Techmeme.
        # Only a change in the article advances read_at. A repeat visit to the listing isn't one.
        chrome = ("OR EXISTS (SELECT 1 FROM news_chrome b WHERE b.key=news_articles.key AND b.seen>=:since)"
                  if "news_chrome" in tables else "")
        for site, key, published, seen in db.execute(f"""
                WITH earliest AS (SELECT site, min(first_seen) AS baseline FROM news_articles GROUP BY site)
                SELECT site, key, published, first_seen FROM news_articles JOIN earliest USING (site)
                WHERE (first_seen>=:since OR (read_at>=:since AND read_at>first_seen
                        AND (via IN ('文章页','本机 Chrome') {chrome})))
                AND first_seen>baseline
                """, dict(since=since)):
            if (_utc_day(published) or _utc_day(seen)) < before:
                found.add(item_id("news/" + site, key))
    if "entries" in tables and "official" not in skip and (not channels or "official" in channels):
        for source, key, published, seen in db.execute("""
                SELECT source, key, json_extract(item,'$.published'), first_seen FROM entries e
                WHERE first_seen>=:since AND first_seen>(
                    SELECT min(observed) FROM runs r WHERE r.source=e.source AND r.status='baseline')
                """, dict(since=since)):
            if (_utc_day(published) or _utc_day(seen)) < before:
                found.add(item_id("official/" + source, key))
    return found


def materials(db, sources, start: str, end: str, channels=None, *, skip=(), also=(), ready=False, body_since=None):
    """Every collected item in the window, with what a reader may see of it.

    skip leaves whole channels out. also names item ids that are wanted whatever their day.
    ready leaves out news articles whose page is still to be read.
    body_since includes older community posts with a recently added, still applicable supplement.
    """
    feeds = channel_feeds(db, channels, skip)
    selected = {channel_for(feed) for feed in feeds} if feeds is not None else None
    bodies = {}
    extra = supplements(db, selected) if feeds != () else {}
    # A three-part key includes the first pass digest. Two-part keys can be long posts that
    # arrived with the very first collection of a source, which must stay out of the backlog.
    later = {key[:2] for key, value in extra.items() if len(key) == 3 and value[1] >= body_since} if body_since else ()
    saved = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='channel_bodies'").fetchone()
    if saved and feeds != ():
        # WeChat articles are read whole. Only the wanted ones are loaded, further down,
        # so a growing archive costs neither memory nor a scan of every article.
        where, args = (" AND feed IN (SELECT value FROM json_each(?))", (json.dumps(feeds),)) \
            if feeds is not None else ("", ())
        for row in db.execute("SELECT feed, uid, substr(body, 1, ?) AS head, length(body) AS size FROM channel_bodies "
                              "WHERE feed NOT LIKE 'wechat/%'" + where, (LIMIT, *args)):
            if head := row["head"].strip():
                bodies[row["feed"], row["uid"]] = (head, row["size"] > LIMIT)
        if selected is None or "x" in selected:
            surround(db, bodies)
    # A first collection also brings in the back catalogue. Without a publication
    # date those pages cannot be told from this week's, so they are left unread.
    if "official" in skip or (channels and "official" not in channels):
        sources = ()
    baseline = {"official/" + source: seen for source, seen in db.execute(
        "SELECT source, min(observed) FROM runs WHERE status='baseline' GROUP BY source")}
    for ref in observations(db, sources, feeds=feeds):
        if ref.channel == "papers":
            continue  # paper-review reads complete abstracts with a separate rubric.
        if ref.channel in skip or (channels and ref.channel not in channels):
            continue
        ordinary = _in_window(ref, start, end) or (also and item_id(ref.feed, ref.item.uid) in also)
        if not ordinary and not (later and ref.day < start and (ref.feed, ref.item.uid) in later):
            continue
        if not _utc_day(ref.item.published) and ref.first_seen <= baseline.get(ref.feed, ""):
            continue
        # A quantized or uncensored copy belongs to its base model, which has its own row.
        group = ref.item.metrics.get("group") if ref.channel == "models" else None
        if group and group.casefold() != ref.item.uid.casefold():
            continue
        if saved and ref.channel == "wechat":
            row = db.execute("SELECT body FROM channel_bodies WHERE feed=? AND uid=?",
                             (ref.feed, ref.item.uid)).fetchone()
            if row and (whole := excerpt(ref.feed, row["body"]))[0]:
                bodies[ref.feed, ref.item.uid] = whole
        material = _from_evidence(ref, bodies, extra)
        if ordinary or (body_since and material.body_at >= body_since):
            yield material
    if "news" not in skip and (not channels or "news" in channels):
        yield from _news(db, start, end, also=also, ready=ready)


def _rule(item: Material):
    """Only the obvious. A matched post is recorded without being read."""
    if item.channel == "github" and item.note:
        return "?", item.note + "，只按数字规律标出，没有逐个核实"
    if item.channel in COMMUNITY and (hit := _PROMOTION.search(item.title)):
        return ("E" if _HIRING.search(hit[0]) else "M"), f"标题命中预筛词“{hit[0]}”"
    return None


def store_rule(sdb, item, version, stamp, rule):
    label, reason = rule
    _store(sdb, _snapshot(item), version, "rule", "规则预筛", stamp, None,
           dict(label=label, role="", subjects=[], what="", facts=[], points_to=[],
                need_more=False, reason=reason))


@contextmanager
def review_lock(directory, name, channels, busy):
    """A single-channel review can coexist with another channel, never with its own or a full pass."""
    scope = set(channels or ())
    one = next(iter(scope)) if len(scope) == 1 else ""
    if not re.fullmatch(r"[a-z0-9-]+", one):
        one = ""
    with ExitStack() as stack:
        shared = stack.enter_context((directory / f".{name}.lock").open("a"))
        try:
            fcntl.flock(shared, (fcntl.LOCK_SH if one else fcntl.LOCK_EX) | fcntl.LOCK_NB)
            if one:
                lock = stack.enter_context((directory / f".{name}-{one}.lock").open("a"))
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError(busy) from exc
        yield


@contextmanager
def screened(directory: Path, *, create=True):
    path = directory / "screened.sqlite3"
    if not create and path.is_file():
        with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=30)) as db:
            db.row_factory = sqlite3.Row
            yield db
        return
    # Looking at results must not leave an empty file behind.
    with closing(sqlite3.connect(path if create or path.is_file() else ":memory:", timeout=30)) as db:
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        yield db


def _known(sdb, *, feeds=None):
    rows = defaultdict(list)
    tables = {r[0] for r in sdb.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "judgments" not in tables:
        return rows
    fields, joins = ["j.*"], []
    if "news_analysis" in tables:
        fields.extend(("n.decision AS news_decision", "n.quote AS news_quote", "n.check_points AS news_questions"))
        joins.append("LEFT JOIN news_analysis n ON j.id=n.judgment_id")
    if "github_analysis" in tables:
        fields.extend(("a.title_zh", "a.category"))
        joins.append("LEFT JOIN github_analysis a ON j.id=a.judgment_id AND j.import_id IS NULL")
    if "community_analysis" in tables:
        fields.append("c.title_zh AS community_title")
        joins.append("LEFT JOIN community_analysis c ON j.id=c.judgment_id AND j.import_id IS NULL")
    if "judgment_titles" in tables:
        fields.append("t.title_zh AS general_title")
        joins.append("LEFT JOIN judgment_titles t ON j.id=t.judgment_id")
    where, args = (" WHERE j.feed IN (SELECT value FROM json_each(?))", (json.dumps(feeds),)) \
        if feeds is not None else ("", ())
    query = f"SELECT {', '.join(fields)} FROM judgments j {' '.join(joins)}{where} ORDER BY j.judged_at, j.id"
    for row in sdb.execute(query, args):
        rows[row["feed"], row["uid"]].append(row)
    return rows


def news_details(row):
    if row and "news_decision" in row.keys() and row["news_decision"]:
        return dict(decision=row["news_decision"], quote=row["news_quote"],
                    check_points=json.loads(row["news_questions"]))
    return {}


def verdict(rows, digest: str, version: str):
    """The judgment in force and whether its material has since changed.

    A person's correction outranks a reader and survives changed material.
    """
    human = [r for r in rows if r["source"] == "human"]
    if human:
        return human[-1], human[-1]["material"] != digest
    same = [r for r in rows if r["standard"] == version]
    # Only news changed in v3. Prefer a v3 judgment if one has since been made.
    if version == "3" and not same:
        same = [r for r in rows if r["standard"] == "2" and r["channel"] != "news"]
    fresh = [r for r in same if r["material"] == digest]
    if fresh:
        return fresh[-1], False
    return (same[-1], True) if same else (None, False)


def _settled(row, stale) -> bool:
    return bool(row) and (row["source"] == "human" or not stale)


def current(known, item, version, *, news_v2=False):
    rows = known.get((item.feed, item.uid), ())
    if not rows:
        return None, False
    # Keep legacy judgments readable until the first dedicated pass. Human corrections always win.
    if item.channel == "news" and (news_v2 or any(r["standard"] == NEWS_STANDARD for r in rows)):
        version = NEWS_STANDARD
    if item.channel == "github":
        # A batch flag can appear or disappear without changing the description.
        rows = [r for r in rows if r["source"] == "human" or (r["source"] == "rule") == bool(item.note)]
    while item.initial:
        row, stale = verdict(rows, item.digest, version)
        if _settled(row, stale):
            return row, stale
        # A cached supplement by itself must not displace a valid first pass.
        item = item.initial
    if item.channel in COMMUNITY_REVIEW:
        # A v3 body review must not hide a valid v2 first pass, including after an edit.
        rows = [r for r in rows if "community_title" not in r.keys() or not r["community_title"]]
    return verdict(rows, item.digest, version)


def _title(row, *more):
    return next((row[key] for key in ("community_title", "general_title", *more) if key in row.keys() and row[key]), "")


def titled(rows, item):
    """The latest reading that wrote a Chinese title for this exact material, or None.

    A title describes the material and not the verdict, so a corrected label or a newer standard keeps it.
    """
    if not rows:
        return None
    for digest in dict.fromkeys((item.digest, (item.initial or item).digest)):
        for row in reversed(rows):
            if row["material"] == digest and _title(row):
                return dict(title_zh=_title(row), summary_zh=row["what"] or row["reason"], model=row["judge"])
    return None


def _store(sdb, snap: dict, version, source, judge, at, import_id, result: dict):
    number = sdb.execute("""
        INSERT INTO judgments (feed, uid, material, level, standard, source, judge, judged_at, import_id,
                               label, role, subjects, what, facts, points_to, need_more, reason,
                               channel, origin, title, url, day)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(feed, uid, material, standard, source, judge) DO UPDATE SET
            judged_at=excluded.judged_at, import_id=excluded.import_id, label=excluded.label, role=excluded.role,
            subjects=excluded.subjects, what=excluded.what, facts=excluded.facts, points_to=excluded.points_to,
            need_more=excluded.need_more, reason=excluded.reason
        RETURNING id
    """, (snap["feed"], snap["uid"], snap["material"], snap["level"], version, source, judge, at, import_id,
          result["label"], result["role"], json.dumps(result["subjects"], ensure_ascii=False), result["what"],
          json.dumps(result["facts"], ensure_ascii=False), json.dumps(result["points_to"], ensure_ascii=False),
          int(result["need_more"]), result["reason"],
          snap["channel"], snap["origin"], snap["title"], snap["url"], snap["day"])).fetchone()[0]
    if result.get("title_zh"):
        sdb.execute("INSERT INTO judgment_titles VALUES (?, ?) "
                    "ON CONFLICT(judgment_id) DO UPDATE SET title_zh=excluded.title_zh", (number, result["title_zh"]))
    return number


def _window(now, since):
    today = now.date()
    start = since or today - timedelta(days=6)
    if start > today:
        raise ValueError("不能从未来开始")
    return start.isoformat(), today.isoformat()


def waiting(items, known, version, again=False, *, news_v2=False):
    """Split items into those for a reader and those a rule settles, and count the ones already judged."""
    pending, ruled, settled = [], [], 0
    for item in items:
        if _settled(*current(known, item, version, news_v2=news_v2)) and not again:
            settled += 1
        elif rule := _rule(item):
            ruled.append((item, rule))
        else:
            pending.append(item)
    return pending, ruled, settled


def export(raw, sdb, sources, output: Path, *, now, since=None, channels=None, per_channel=None, limit=None,
           again=False) -> str:
    version = standard()
    start, end = _window(now, since)
    if any(n is not None and n < 1 for n in (per_channel, limit)):
        raise ValueError("条数必须为正整数")
    if output.exists():
        raise ValueError(f"{output} 已存在，请换一个文件名")
    # WeChat articles are read whole by their own command. A named channel still exports them,
    # which is how a person corrects one.
    apart = () if channels and "wechat" in channels else ("wechat",)
    pending, ruled, settled = waiting(materials(raw, sources, start, end, channels, skip=apart, ready=True),
                                      _known(sdb), version, again)
    total = len(pending)
    # A stable shuffle, so a small batch is a sample and not the top of one feed.
    pending.sort(key=lambda m: sha256(m.id.encode()).hexdigest())
    if per_channel:
        taken = Counter()
        pending = [m for m in pending if taken.update([m.channel]) or taken[m.channel] <= per_channel]
    pending = sorted(pending[:limit], key=lambda m: (m.channel, m.feed, m.day, m.id))
    stamp = now.isoformat(timespec="seconds")
    lines = [f"标准版本 {version}，范围 {start} 至 {end} UTC。",
             f"已有判断 {settled} 条，规则预筛 {len(ruled)} 条，待判断 {total} 条，本次导出 {len(pending)} 条。"]
    if apart and not channels:
        lines.append(f"公众号不在这里导出，请用 ./news {DEDICATED['wechat']}。要人工修订某一篇时加 --channel wechat。")
    with sdb:
        for item, rule in ruled:
            store_rule(sdb, item, version, stamp, rule)
        if pending:
            number = sdb.execute(
                "INSERT INTO exports (created, standard, path, sha256, filters, items) VALUES (?, ?, ?, '', ?, ?)",
                (stamp, version, str(output.resolve()), json.dumps(dict(
                    since=start, through=end, channels=sorted(channels or ()), per_channel=per_channel, limit=limit,
                    again=again), ensure_ascii=False), len(pending))).lastrowid
            head = {"type": "export", "export": number, "standard": version, "created": stamp, "items": len(pending),
                    "instructions": "docs/processing.md"}
            data = "".join(json.dumps(row, ensure_ascii=False) + "\n"
                           for row in (head, *(m.record() for m in pending))).encode()
            sdb.executemany("INSERT INTO export_items VALUES (?, ?, ?, ?, ?, ?)",
                            ((number, m.id, m.feed, m.uid, m.digest, m.level) for m in pending))
            sdb.execute("UPDATE exports SET sha256=? WHERE id=?", (sha256(data).hexdigest(), number))
            with output.open("xb") as file:
                file.write(data)
            lines.append(f"导出编号 {number}，文件 {output}")
            groups = defaultdict(Counter)
            for item in pending:
                groups[item.channel][item.level] += 1
            lines.extend(f"  {channel} {sum(levels.values())}（" + "，".join(
                f"{k} {v}" for k, v in levels.most_common()) + "）" for channel, levels in sorted(groups.items()))
            lines.append("按 docs/processing.md 的“第一遍：逐条读”逐条填写。结果文件第一行写："
                         + json.dumps({"type": "judgments", "export": number, "judge": "谁判的", "source": "model",
                                       "judged_at": "带时区的时间", "standard": version}, ensure_ascii=False))
        else:
            lines.append("没有要导出的条目。")
    return "\n".join(lines)


def _snapshot(item: Material) -> dict:
    return dict(feed=item.feed, uid=item.uid, material=item.digest, level=item.level, channel=item.channel,
                origin=item.origin, title=item.title, url=item.url, day=item.day)


def _fold(text: str) -> str:
    """Typography must not decide whether a quote was really in the material."""
    return " ".join(unicodedata.normalize("NFKC", text).translate(_PLAIN).split()).casefold()


def _words(value, most, longest, name):
    if not isinstance(value, list) or len(value) > most:
        raise ValueError(f"{name} 不是列表或太长")
    if not all(isinstance(v, str) and clean(v) and len(v) <= longest for v in value):
        raise ValueError(f"{name} 里有空项、非文字或过长的项")
    return [clean(v) for v in value]


def _check(row, exported: dict, *, allow_blank_role=False) -> dict:
    if not isinstance(row, dict) or set(row) - _EXTRA != _ROW:
        raise ValueError("字段和约定不符")
    record = exported.get(row["id"]) if isinstance(row["id"], str) else None
    if not record:
        raise ValueError("编号不是这次导出的")
    label, role, need = row["label"], row["role"], row["need_more"]
    if not isinstance(label, str) or label not in LABELS:
        raise ValueError("标签不在七类里")
    if role not in ROLES and (role != "" or (not allow_blank_role and label in ("V", "L"))):
        raise ValueError("角色不在约定范围内，有价值和信息量低的条目必须填")
    if type(need) is not bool or (label == "?" and not need):
        raise ValueError("need_more 不是真假值，或者看不出的条目没有标 need_more")
    what, reason = row["what"], row["reason"]
    if not isinstance(what, str) or len(what) > 200 or (label in ("V", "L") and not clean(what)):
        raise ValueError("what 过长，或者有价值和信息量低的条目没有写")
    if not isinstance(reason, str) or not clean(reason) or len(reason) > 300:
        raise ValueError("理由为空或过长")
    title, text = record["title"], record.get("material", "")
    around = _fold(" ".join((title, text, record["url"], *record.get("links", ()), record.get("source", ""),
                             json.dumps(record.get("fields", {}), ensure_ascii=False))))
    subjects = _words(row["subjects"], 12, SUBJECT_LENGTH, "subjects")
    for name in subjects:
        if _fold(name) not in around:
            raise ValueError(f"主体“{name}”不在素材里")
    read, facts = _fold(title + "\n" + text), []
    if not isinstance(row["facts"], list) or len(row["facts"]) > 8:
        raise ValueError("facts 不是列表或太长")
    for fact in row["facts"]:
        if not isinstance(fact, dict) or set(fact) != {"fact", "quote"}:
            raise ValueError("facts 的每一项要有 fact 和 quote")
        said, quote = _words([fact["fact"], fact["quote"]], 2, 300, "facts")
        if _fold(quote) not in read:
            raise ValueError(f"原句在素材里找不到：{quote[:40]}")
        facts.append({"fact": said, "quote": quote})
    # Only checked, never stored, so a whole paragraph is as good as a sentence.
    if "quote" in row and _fold(_words([row["quote"]], 1, LIMIT, "quote")[0]) not in read:
        raise ValueError(f"依据在素材里找不到：{row['quote'][:40]}")
    heading = row.get("title_zh")
    if heading is not None and (not isinstance(heading, str) or len(heading) > 100 or len(heading.splitlines()) != 1
                                or not re.search(r"[\u4e00-\u9fff]", heading)):
        # Diagnose format failures without keeping the rejected response in the log.
        shape = "非字符串"
        if isinstance(heading, str):
            shape = f"{len(heading.splitlines())} 行、{len(heading)} 字"
            if not re.search(r"[\u4e00-\u9fff]", heading):
                shape += "、不含汉字"
        raise ValueError(f"title_zh 应为一行中文，100 字以内（收到{shape}）")
    allowed = {u.rstrip("/") for u in (record["url"], *record.get("links", ()))}
    points = _words(row["points_to"], 5, 500, "points_to")
    for link in points:
        if link.rstrip("/") not in allowed:
            raise ValueError(f"链接不在素材里：{link[:60]}")
    return dict(label=label, role=role, subjects=subjects, what=clean(what), facts=facts, points_to=points,
                need_more=need, reason=clean(reason), title_zh=clean(heading or ""))


def _objects(path: Path, label: str):
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_BYTES:
            raise ValueError("不是普通文件，或超过 20 MB")
        data = path.read_bytes()
        return data, [line for line in data.decode("utf-8").splitlines() if line.strip()]
    except (OSError, ValueError) as exc:
        raise CollectionError(f"{label}没能通过校验：{exc}") from exc


def import_file(sdb, path: Path, *, now, export_file: Path | None = None):
    """Refuse a bad header outright. Refuse bad rows one by one and say why."""
    data, lines = _objects(path, "判断文件")
    try:
        head = json.loads(lines[0], object_pairs_hook=_unique) if lines else None
        if not isinstance(head, dict) or set(head) != _HEADER or head["type"] != "judgments":
            raise ValueError("第一行不是约定的文件头")
        made = sdb.execute("SELECT * FROM exports WHERE id=?", (head["export"],)).fetchone() \
            if type(head["export"]) is int else None
        if not made:
            raise ValueError("文件头里的导出编号不存在")
        if head["standard"] != made["standard"]:
            raise ValueError(f"标准版本和导出时的 {made['standard']} 不一致")
        if head["source"] not in ("model", "human"):
            raise ValueError("source 只能是 model 或 human")
        judge = head["judge"]
        if not isinstance(judge, str) or not clean(judge) or len(judge) > 100:
            raise ValueError("judge 为空或过长")
        judged = utc(head["judged_at"])
        if judged > now + timedelta(minutes=5):
            raise ValueError("判断时间在未来")
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        raise CollectionError(f"判断文件没能通过校验：{exc}") from exc
    source = Path(export_file or made["path"])
    sent, sent_lines = _objects(source, "导出文件")
    if sha256(sent).hexdigest() != made["sha256"]:
        raise CollectionError(f"导出文件 {source} 和导出时不一样，无法核对原句和链接")
    exported = {r["id"]: r for r in map(json.loads, sent_lines[1:])}
    snaps = {r["id"]: r for r in sdb.execute("SELECT * FROM export_items WHERE export_id=?", (made["id"],))}
    accepted, refused = {}, []
    for number, line in enumerate(lines[1:], 2):
        ident = "?"
        try:
            row = json.loads(line, object_pairs_hook=_unique)
            ident = row["id"] if isinstance(row, dict) and isinstance(row.get("id"), str) else "?"
            if ident in accepted:
                raise ValueError("编号重复")
            accepted[ident] = _check(row, exported)
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            refused.append(f"  第 {number} 行 {ident}：{exc}")
    stamp = judged.isoformat(timespec="seconds")
    with sdb:
        number = sdb.execute("""
            INSERT INTO imports (at, export_id, file, sha256, judge, source, judged_at, standard, accepted, refused)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (now.isoformat(timespec="seconds"), made["id"], str(path.resolve()), sha256(data).hexdigest(),
              clean(judge), head["source"], stamp, made["standard"], len(accepted), len(refused))).lastrowid
        for ident, result in accepted.items():
            snap, record = snaps[ident], exported[ident]
            _store(sdb, dict(feed=snap["feed"], uid=snap["uid"], material=snap["material"], level=snap["level"],
                             channel=record["channel"], origin=record["source"], title=record["title"],
                             url=record["url"], day=record["day"]),
                   made["standard"], head["source"], clean(judge), stamp, number, result)
    counts = Counter(r["label"] for r in accepted.values())
    text = [f"导出编号 {made['id']} 共 {len(snaps)} 条。收下 {len(accepted)} 条，拒收 {len(refused)} 条，"
            f"还有 {len(snaps) - len(accepted)} 条没有判断。",
            "收下的：" + ("，".join(f"{k} {LABELS[k]} {counts[k]}" for k in LABELS if counts[k]) or "无")]
    if refused:
        text += ["拒收的：", *refused]
    return "\n".join(text), bool(refused)


def _current(raw, sdb, sources, now, since, channels, *, news_v2=False, skip=()):
    version = standard()
    known = _known(sdb)
    for item in materials(raw, sources, *_window(now, since), channels, skip=skip):
        yield item, *current(known, item, version, news_v2=news_v2)


def github_unknowns(unknown):
    parts = [f"{name} {unknown[key]} 条" for key, name in
             (("rule", "规则标记疑似刷量"), ("model", "模型看不出"), ("human", "人工标记"))
             if unknown[key]]
    return "GitHub 看不出中，" + "，".join(parts) + "。"


def status(raw, sdb, sources, *, now, since=None, channels=None) -> str:
    from .news_text import unread
    waiting = unread(raw, now) if not channels or "news" in channels else ()
    table, open_items, deferred = defaultdict(Counter), 0, 0
    unknown = Counter()
    # Official articles and papers are screened by original, outside the seven-label table.
    for item, row, stale in _current(raw, sdb, sources, now, since, channels, news_v2=True, skip=("official",)):
        if item.channel not in DEDICATED and not _settled(row, stale):
            if item.channel == "news" and item.uid in waiting:
                deferred += 1
            else:
                open_items += 1
        count = table[item.channel]
        count["条目"] += 1
        if not row:
            count["待判断"] += 1
        elif not _settled(row, stale):
            count["素材已变"] += 1
        else:
            count["已判断"] += 1
            count[row["label"]] += 1
            count["要补材料"] += row["need_more"]
            if item.channel == "github" and row["label"] == "?":
                unknown[row["source"]] += 1
    start, end = _window(now, since)
    heads = ["条目", "已判断", "素材已变", "待判断", *LABELS, "要补材料"]
    total = sum(table.values(), Counter())
    lines = [f"标准版本 {standard()}，范围 {start} 至 {end} UTC。", "",
             "渠道 | " + " | ".join(heads), "---|" + "---:|" * len(heads)]
    lines += [f"{name} | " + " | ".join(str(count[h]) for h in heads) for name, count in sorted(table.items())]
    lines.append("合计 | " + " | ".join(str(total[h]) for h in heads))
    lines.append("")
    lines.append("标签：" + "，".join(f"{k} {v}" for k, v in LABELS.items()))
    if unknown:
        lines.append(github_unknowns(unknown))
    lines.append(f"judge run 可以处理其中 {open_items} 条。" + (f"另有 {deferred} 条新闻还在等文章页。" if deferred else ""))
    lines.append(f"GitHub、公众号和社区分别用 {DEDICATED['github']}、{DEDICATED['wechat']} 和 {DEDICATED['hn']}。")
    lines.append(f"官网和论文单独统计，见 {DEDICATED['official']} --status 和 {DEDICATED['papers']} --status。")
    return "\n".join(lines)


def show(raw, sdb, sources, *, now, since=None, channels=None, labels=None, limit=None, as_json=False) -> str:
    """Every judgment in force, skipped items included, so a wrong call can be found."""
    if limit is not None and limit < 1:
        raise ValueError("--limit 必须为正整数")
    order = list(LABELS)
    hits = [(item, row, stale) for item, row, stale in _current(raw, sdb, sources, now, since, channels)
            if row and (not labels or row["label"] in labels)]
    hits.sort(key=lambda h: (order.index(h[1]["label"]), h[0].channel, h[0].day, h[0].id))
    rows = [dict(channel=item.channel, source=item.origin, title=item.title, title_zh=_title(row, "title_zh"),
                 url=item.url, day=item.day,
                 level=row["level"], label=row["label"], role=row["role"], subjects=json.loads(row["subjects"]),
                 what=row["what"], facts=json.loads(row["facts"]), points_to=json.loads(row["points_to"]),
                 need_more=bool(row["need_more"]), reason=row["reason"], judged_by=row["judge"],
                 judged_from=row["source"], judged_at=row["judged_at"], standard=row["standard"],
                 material_changed=stale, **news_details(row)) for item, row, stale in hits[:limit]]
    if as_json:
        return json.dumps(dict(matched=len(hits), items=rows), ensure_ascii=False, indent=2)
    lines = [f"共 {len(hits)} 条，显示 {len(rows)} 条。"]
    for row in rows:
        marks = [row.get("decision", LABELS[row["label"]]), row["role"], "素材：" + row["level"]]
        marks += ["要补材料"] * row["need_more"] + ["判断后素材变了"] * row["material_changed"]
        lines += ["", f"[{row['label']}] {row['title']}", "  " + " · ".join(m for m in marks if m)]
        if row["title_zh"] not in ("", row["title"]):
            lines.append("  标题：" + row["title_zh"])
        if row["what"]:
            lines.append("  " + row["what"])
        lines.append(f"  理由：{row['reason']}（{row['judged_by']}）")
        lines += [f"  事实：{f['fact']}" for f in row["facts"]]
        lines += [f"  一手出处：{u}" for u in row["points_to"]]
        lines += [f"  补读问题：{q}" for q in row.get("check_points", [])]
        lines.append(f"  {row['source']}  {row['url']}")
    return "\n".join(lines)


def main(args) -> int:
    from datetime import datetime, timezone

    from . import catalog
    from .state import DEFAULT_DIR, read_database

    directory = args.data_dir or DEFAULT_DIR
    now = datetime.now(timezone.utc)
    if args.action == "run":
        from .judge_run import execute
        print(execute(directory, since=args.since, channels=args.channel, client=args.client, limit=args.limit,
                      news_limit=args.news_limit, late_since=args.late_since, include_listings=args.include_listings))
        return 0
    if getattr(args, "channel", None) == ["papers"]:
        raise ValueError("论文使用独立的摘要初筛，请用 ./news paper-review --status 查看进度")
    if args.action == "import":
        with screened(directory) as sdb:
            text, refused = import_file(sdb, args.file, now=now, export_file=args.export_file)
        print(text)
        return 1 if refused else 0
    sources = catalog.load()
    with read_database(directory) as raw, screened(directory, create=args.action == "export") as sdb:
        if args.action == "export":
            text = export(raw, sdb, sources, args.output, now=now, since=args.since, channels=args.channel,
                          per_channel=args.per_channel, limit=args.limit, again=args.again)
        elif args.action == "status":
            text = status(raw, sdb, sources, now=now, since=args.since, channels=args.channel)
        else:
            text = show(raw, sdb, sources, now=now, since=args.since, channels=args.channel, labels=args.label,
                        limit=args.limit, as_json=args.json)
    print(text)
    return 0
