"""Read-only grouping of independent observations. A match never replaces an input."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re
from urllib.parse import urlsplit

from .catalog import is_changelog
from .discussions import _repository
from .gather import Signal
from .items import canonical
from .report import _lead, _published_day, _verified_articles


def _utc_day(value):
    if not _published_day(value):
        return ""
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo:
        stamp = stamp.astimezone(timezone.utc)
    return stamp.date().isoformat()


@dataclass(frozen=True)
class Evidence:
    feed: str
    label: str
    item: Signal
    first_seen: str
    observed: str
    original: str = ""
    headline: str = ""

    @property
    def channel(self):
        if self.feed in ("trending", "github-search"):
            return "github"
        return self.feed.partition("/")[0]

    @property
    def day(self):
        """Time basis for filtering, never overwrite the publisher's date."""
        if self.feed == "papers":
            return self.item.metrics["listed"]
        if self.channel == "github":
            return _utc_day(self.item.metrics["observed"])
        if self.feed in ("skills", "terminal-bench", "models"):
            return _utc_day(self.observed)
        return _utc_day(self.item.published) or _utc_day(self.first_seen)


@dataclass(frozen=True)
class Event:
    key: tuple[str, ...]
    sources: list[Evidence]

    @property
    def primary(self):
        return self.sources[0]

    @property
    def title(self):
        return self.primary.headline or self.primary.item.title

    @property
    def url(self):
        return self.primary.original or self.primary.item.url


def observations(db, sources):
    """Support the existing official archive before and after the first gather."""
    catalog = {s.id: s for s in sources if s.rule}
    verified = _verified_articles(db, catalog)
    for row in db.execute("SELECT * FROM entries WHERE eligible_news(source,item) ORDER BY rowid"):
        source = catalog.get(row["source"])
        if not source:
            continue
        record = json.loads(row["item"])
        item = Signal(row["key"], record["title"], source.reader_url(record["url"]),
                      record["published"], _lead(record), via=source.url,
                      metrics={"tags": record["tags"], "review": bool(record.get("review") or source.review_only)})
        proof = verified.get(row["link"])
        yield Evidence("official/" + source.id, source.label, item, row["first_seen"], row["last_seen"],
                       proof["url"] if proof else "", proof["title"] if proof else "")
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='channel_entries'").fetchone():
        return
    labels = {"trending": "GitHub Trending", "github-search": "GitHub 搜索",
              "hn": "Hacker News", "v2ex": "V2EX", "papers": "Hugging Face 每日论文",
              "hf-blog": "Hugging Face 博客", "terminal-bench": "Terminal-Bench",
              "skills": "skills.sh", "models": "Hugging Face 热门模型"}
    for row in db.execute("""
        SELECT e.feed, e.item, f.observed AS first_seen, l.observed
        FROM channel_entries e JOIN channel_runs f ON e.first_run=f.id
        JOIN channel_runs l ON e.last_run=l.id ORDER BY e.rowid
    """):
        item = Signal(**json.loads(row["item"]))
        if is_changelog(item.title, item.url):
            continue
        feed = row["feed"]
        label = labels.get(feed, feed.replace("wechat/", "公众号 · "))
        yield Evidence(feed, label, item, row["first_seen"], row["observed"])


def _paper_id(link):
    parts = urlsplit(link)
    if parts.netloc == "arxiv.org":
        match = re.fullmatch(r"/(?:abs|pdf)/(\d{4}\.\d{4,5})(?:v[1-9]\d*)?(?:\.pdf)?", parts.path)
    elif parts.netloc == "huggingface.co":
        match = re.fullmatch(r"/papers/(\d{4}\.\d{4,5})", parts.path)
    else:
        return None
    return match[1] if match else None


def _identity(ref, repo_ids):
    item = ref.item
    if ref.feed == "terminal-bench":
        return ("benchmark", item.uid)
    if ref.feed == "models":
        return ("model", item.metrics["group"])
    if ref.channel == "wechat":
        return ("wechat", item.uid)
    link = canonical(ref.original or item.url)
    if pid := _paper_id(link):
        return ("paper", pid)
    target = _repository(link)
    if target and target[1] == "项目":
        name = target[0]
        if rid := item.metrics.get("repo_id"):
            return ("repo-id", str(rid))
        ids = repo_ids.get(name, set())
        if len(ids) == 1:
            return ("repo-id", str(next(iter(ids))))
        return ("repo", name)
    if urlsplit(link).path == "/":
        # A reused homepage is not an article identifier.
        return ("entry", ref.feed, item.uid)
    return ("url", link)


def _order(ref):
    # Prefer the original publisher over a discussion or a ranking. Keep every
    # headline, link and metric on the underlying observations.
    order = {"official": 0, "hf-blog": 1, "papers": 2, "github": 3, "wechat": 4}
    derivative = ref.feed == "models" and ref.item.metrics["group"] != ref.item.uid
    return (bool(ref.item.metrics.get("review")), order.get(ref.channel, 5),
            derivative, bool(ref.original and canonical(ref.original) != canonical(ref.item.url)),
            ref.feed, ref.item.uid)


def group(records, repo_ids=None):
    records = list(records)
    ids = defaultdict(set)
    for name, rid in repo_ids or ():
        ids[name.casefold()].add(rid)
    for ref in records:
        if ref.channel == "github" and (rid := ref.item.metrics.get("repo_id")):
            ids[ref.item.metrics["repo"].casefold()].add(rid)
    groups = defaultdict(list)
    for ref in records:
        groups[_identity(ref, ids)].append(ref)
    return [Event(key, sorted(items, key=_order)) for key, items in groups.items()]


def from_archive(db, sources):
    # Detect name reuse even if the older repository is outside the selected window.
    ids = []
    for table in ("github_search", "github_trending"):
        if "repo_id" in {r[1] for r in db.execute(f"PRAGMA table_info({table})")}:
            ids.extend(db.execute(f"SELECT DISTINCT repo, repo_id FROM {table} WHERE repo_id IS NOT NULL"))
    return group(observations(db, sources), ids)
