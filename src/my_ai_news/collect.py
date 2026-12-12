"""Bounded, same-origin pagination. Continuity is checked before filtering."""

from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from lxml import etree

from .catalog import Source
from .http import Client, CollectionError
from .items import Batch, canonical, select
from .readers import read_page


@dataclass(frozen=True)
class Snapshot:
    batch: Batch
    anchors: tuple[str, ...]
    pages: int


def collect(source: Source, client: Client, previous: tuple[str, ...] = (),
            *, max_pages: int = 5) -> Snapshot:
    url = source.feed if source.rule == "feed" else source.url
    origin = urlsplit(url).netloc
    visited = set()
    items = []
    notes = []
    seen = set()
    for number in range(1, max_pages + 1):
        if urlsplit(url).netloc != origin or urlsplit(url).scheme != "https":
            raise CollectionError("下一页超出原站范围，已停止")
        if canonical(url) in visited:
            raise CollectionError("翻页循环，未确认连续性")
        visited.add(canonical(url))
        data = client.get(url)
        try:
            page = read_page(source, data)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, etree.LxmlError) as exc:
            raise CollectionError(f"页面结构异常：{type(exc).__name__}") from exc
        if not page.items:
            raise CollectionError("未解析到任何条目，请核对页面结构")
        items.extend(page.items)
        if page.note:
            notes.append(page.note)
        keys = [item.key for item in page.items]
        if number == 1:
            # Keep the recent boundary, not the oldest items read during catch-up.
            anchors = tuple(dict.fromkeys(keys))[:12]
        seen.update(keys)
        # One pinned item alone is not evidence of overlap for a multi-item list.
        if not previous or len(seen.intersection(previous)) >= min(2, len(previous)):
            batch = select(source, items, "；".join(dict.fromkeys(notes)))
            return Snapshot(batch, anchors, number)
        if not page.next_url:
            raise CollectionError("与上次成功列表重叠不足，未找到可继续的下一页，可能漏收")
        url = urljoin(url, page.next_url)
    raise CollectionError(f"读取 {max_pages} 页仍未接上上次记录，可能漏收")
