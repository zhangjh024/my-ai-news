"""Shared representation of a listing. Preserve original links for the reader."""

from dataclasses import dataclass, fields, replace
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
    # Dates on policy and system prompt pages have separate anchors.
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
    # An optional excerpt from the linked article is not a change to the feed.
    article_lead: str = ""
    legacy_caption_hash: str = ""
    reference_hash: str = ""
    # The whole lead when the summary dropped part of it. Never compared for revisions.
    full_lead: str = ""
    # Only for the local reader. Neither the lead nor a signal that an entry changed.
    feed_blocks: tuple[tuple[str, str], ...] = ()

    @classmethod
    def from_record(cls, record: dict) -> "Item":
        """Earlier databases include extra fields from discontinued listing types."""
        return cls(**{f.name: record[f.name] for f in fields(cls) if f.name in record})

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
        lead = self if self.summary else other
        return replace(self, tags=tags, published=published, summary=lead.summary, full_lead=lead.full_lead)

    @property
    def fingerprint(self) -> str:
        if self.content_hash:
            if self.reference_hash:
                return sha256((self.content_hash + self.reference_hash).encode()).hexdigest()
            return self.content_hash
        # Date-only corrections and tag reordering should not generate news.
        fields = [self.title, self.summary, sorted(set(self.tags))]
        return sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest()

    def matches(self, fingerprint: str, previous: str) -> bool:
        if self.fingerprint == fingerprint:
            return True
        old = json.loads(previous)
        # On upgrade compare only fields actually available to the old reader.
        if self.reference_hash and not old.get("reference_hash"):
            return replace(self, reference_hash="").matches(fingerprint, previous)
        if ("legacy_caption_hash" not in old and self.legacy_caption_hash
                and self.legacy_caption_hash == fingerprint and not self.content_hash):
            return True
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


@dataclass(frozen=True)
class Batch:
    items: list[Item]
    scanned: int
    filtered: int
    duplicates: int
    note: str = ""


def _mentions(words: tuple[str, ...], text: str) -> bool:
    """Whole English words, which may directly adjoin Chinese text."""
    terms = "|".join(map(re.escape, words))
    return bool(words and re.search(rf"(?<!\w)(?:{terms})(?!\w)", text, re.I | re.ASCII))


def exclusion_reason(source: Source, item: Item) -> str:
    if is_changelog(item.title, item.url, item.tags):
        return "更新日志或版本说明"
    tags = {tag.casefold() for tag in item.tags}
    if source.require_tags and not tags:
        return "缺少分类"
    if any(tag.casefold() in tags for tag in source.exclude):
        return "命中排除分类"
    if source.include and not any(tag.casefold() in tags for tag in source.include):
        # Search the excerpt only. Full posts mention products in availability notes and recaps.
        if not _mentions(source.include_words, f"{item.title}\n{item.summary}"):
            return "未命中指定分类或关键词" if source.include_words else "未命中指定分类"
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
        if prior.link != item.link:
            raise CollectionError("同一批次中一个条目标识对应多个原文地址，没能核实是否重复")
    return Batch(list(unique.values()), len(entries), filtered,
                 len(entries) - filtered - len(unique), note)
