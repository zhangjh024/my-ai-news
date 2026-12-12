"""Shared representation of a listing. Preserve original links for the reader."""

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
import re
from urllib.parse import unquote_plus, urlsplit, urlunsplit

from .catalog import Source, is_changelog
from .http import CollectionError


def clean(text: str | None) -> str:
    return " ".join((text or "").split())


def card_hash(title: str, tags, summary: str, details: list[str]) -> str:
    fields = [title, sorted(set(tags)), summary, details]
    return sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()


def prior_announcement_hash(fingerprint: str, payload: str) -> str:
    # Old shared cards included the tab label. Only remove it if the entire
    # old card can be reconstructed and verified from its stored paragraph.
    old = json.loads(payload)
    if old["tags"]:
        title, summary = old["title"], old["summary"]
        if card_hash(title, old["tags"], summary, [summary]) == fingerprint:
            return card_hash(title, [], summary, [summary])
    return fingerprint


def date_text(text: str | None) -> str:
    """Do not invent the day, timezone, or a missing publication date."""
    text = clean(text)
    if not text or re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", text):
        return text
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        try:
            dt = parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            return text
    if dt.tzinfo:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat(timespec="seconds")


def canonical(url: str) -> str:
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
            or any(ord(c) < 32 for c in url)):
        raise CollectionError("条目缺少可核对的原文地址")
    query = []
    for part in parts.query.split("&"):
        key = unquote_plus(part.partition("=")[0]).lower()
        if not key.startswith("utm_") and key not in {"gclid", "fbclid", "mc_cid", "mc_eid"}:
            query.append(part)
    # Many changelogs use fragments as the only way to distinguish versions.
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/") or "/",
                       "&".join(query), parts.fragment))


@dataclass(frozen=True)
class Item:
    title: str
    url: str
    published: str = ""
    summary: str = ""
    tags: tuple[str, ...] = ()
    uid: str = ""
    review: bool = False
    updated: str = ""
    content_hash: str = ""
    short_summary: str = ""
    subsection: str = ""
    other_headings: tuple[str, ...] = ()
    page_hash: str = ""
    # Temporary input for checking legacy hashes, never part of the stored record.
    version_body: str = field(default="", compare=False, repr=False)

    @property
    def date_label(self) -> str:
        if self.published:
            return self.published
        return "更新于 " + self.updated if self.updated else "日期未知"

    @property
    def link(self) -> str:
        return canonical(self.url)

    @property
    def key(self) -> str:
        return "id:" + self.uid if self.uid else "url:" + self.link

    @property
    def story_id(self) -> str:
        # A day without its own deep link still has to survive cross-feed deduplication.
        if self.uid.startswith("day:"):
            return f"{self.uid}|{self.link}"
        return self.link

    def with_card_details(self, other: "Item") -> "Item":
        """Featured cards can omit the time, lead or secondary topics of the same article."""
        if self.title != other.title or self.link != other.link:
            return self
        published = self.published
        if len(published) == 10 and other.published.startswith(published + "T"):
            published = other.published
        tags = self.tags
        if len(tags) == 1 and len(other.tags) > 1 and tags[0] in other.tags:
            tags = tuple(other.tags)
        return replace(self, tags=tags, published=published, summary=self.summary or other.summary)

    @property
    def fingerprint(self) -> str:
        if self.page_hash:
            return sha256(f"{self.content_hash}|{self.page_hash}".encode()).hexdigest()
        if self.content_hash:
            return self.content_hash
        # Date-only corrections and tag reordering should not generate news.
        fields = [self.title, self.summary, sorted(set(self.tags))]
        return sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()

    def matches(self, fingerprint: str, previous: str) -> bool:
        if self.fingerprint == fingerprint:
            return True
        old = json.loads(previous)
        if self.version_body and old.get("published") and old.get("content_hash") == fingerprint:
            # Older Muse Code records included the date paragraph. Compare the
            # full text against that exact hash even if the date has since moved.
            try:
                stamp = datetime.fromisoformat(old["published"])
            except ValueError:
                return False
            for month in (stamp.strftime("%B"), stamp.strftime("%b")):
                legacy = f"{month} {stamp.day}, {stamp.year} {self.version_body}"
                if sha256(legacy.encode()).hexdigest() == fingerprint:
                    return True
        # On upgrade compare only fields actually available to the old reader.
        if self.page_hash and not old.get("page_hash"):
            return replace(self, page_hash="").matches(fingerprint, previous)
        if self.page_hash and not old.get("content_hash"):
            # A version first recovered from the archive may later enter the feed.
            return self.page_hash == old["page_hash"]
        if self.content_hash and not old.get("content_hash"):
            summary = self.summary if old.get("summary") else ""
            return replace(self, content_hash="", summary=summary).matches(fingerprint, previous)
        # The same response used to display just the title/version. Enriching
        # that preview is not an upstream edit. Later detail edits still count.
        if not self.short_summary or "short_summary" in old:
            return False
        return replace(self, summary=self.short_summary).fingerprint == fingerprint


@dataclass(frozen=True)
class Page:
    items: list[Item]
    next_url: str = ""
    note: str = ""
    extra: tuple[Item, ...] = ()
    number: int | None = None
    panels: dict[str, list[str]] | None = None
    announcement_panels: dict[str, set[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class Batch:
    items: list[Item]
    scanned: int
    filtered: int
    duplicates: int
    note: str = ""


def exclusion_reason(source: Source, item: Item) -> str:
    if is_changelog(item.title, item.url, item.tags):
        return "更新日志或版本说明"
    tags = {tag.casefold() for tag in item.tags}
    if source.require_tags and not tags:
        return "缺少分类"
    if any(tag.casefold() in tags for tag in source.exclude):
        return "命中排除分类"
    if source.include and not any(tag.casefold() in tags for tag in source.include):
        return "未命中指定分类"
    return ""


def select(source: Source, entries: list[Item], note: str = "") -> Batch:
    if not entries:
        raise CollectionError("未解析到任何条目，请核对页面结构")
    if (source.require_tags or source.include or source.exclude) and not any(e.tags for e in entries):
        raise CollectionError("全部分类缺失，无法执行筛选")
    unique = {}
    filtered = 0
    for item in entries:
        if not item.title or not item.link:
            raise CollectionError("条目缺少标题或链接")
        if exclusion_reason(source, item):
            filtered += 1
            continue
        prior = unique.setdefault(item.key, item)
        if source.browser_section and prior is not item:
            unique[item.key] = prior.with_card_details(item)
        if prior is item or not item.uid:
            continue
        if source.selectors and source.selectors.tabs:
            if item.published != prior.published:
                raise CollectionError("同一发布标识的日期不一致")
            # Use a stable, actually listed card irrespective of tab order.
            unique[item.key] = min(prior, item, key=lambda i: (i.tags, i.link))
        elif prior.link != item.link:
            raise CollectionError("同一批次中一个条目标识对应多个原文地址，没能核实是否重复")
    return Batch(list(unique.values()), len(entries), filtered,
                 len(entries) - filtered - len(unique), note)
