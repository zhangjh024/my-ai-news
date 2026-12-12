"""Bounded, same-origin pagination. Continuity is checked before filtering."""

from dataclasses import dataclass, replace
from urllib.parse import urljoin, urlsplit

from lxml import etree

from .catalog import RETIRED_LOGS, Source, is_changelog
from .http import Client, CollectionError, Restricted
from .items import Batch, canonical, select
from .readers import expanded_articles, mintlify_versions, prompt_dates, prompt_models, read_page


@dataclass(frozen=True)
class Snapshot:
    batch: Batch
    anchors: tuple[str, ...]
    pages: int
    baseline_keys: frozenset[str] = frozenset()
    partial: bool = False
    partial_tag_keys: frozenset[str] = frozenset()
    new_section_keys: frozenset[str] = frozenset()


def _older_keys(items, previous) -> frozenset[str]:
    """A catch-up page may extend beyond everything we saw on the last visit."""
    keys = tuple(dict.fromkeys(item.key for item in items))
    last = max(i for i, key in enumerate(keys) if key in previous)
    return frozenset(keys[last + 1:])


def collect(source: Source, client: Client, previous: tuple[str, ...] = (),
            *, max_pages: int = 5) -> Snapshot:
    if source.id in RETIRED_LOGS or is_changelog(source.name, source.url):
        raise CollectionError("官网不收更新日志和版本说明")
    if source.channels:
        return _channels(source, client, previous, max_pages)
    if source.rule == "prompts":
        try:
            return _prompts(source, client, previous)
        except (etree.LxmlError, ValueError) as exc:
            raise CollectionError("模型页缺少可识别的日期或正文") from exc
    extra_prior = tuple(k for k in previous if k.startswith("extra:"))
    previous = tuple(k for k in previous if not k.startswith("extra:"))
    url = source.feed if source.rule == "feed" else source.listing_url or source.url
    origin = urlsplit(url).netloc
    visited = set()
    items = []
    notes = []
    seen = set()
    for number in range(1, max_pages + 1):
        if urlsplit(url).netloc != origin or urlsplit(url).scheme != "https":
            raise CollectionError("下一页超出原站范围，已停止")
        if is_changelog("", url):
            raise CollectionError("请求地址指向更新日志或版本说明，已停止")
        if canonical(url) in visited:
            raise CollectionError("翻页循环，未确认连续性")
        visited.add(canonical(url))
        if source.browser_section and client.browser is True and number == 1:
            if extra_prior:
                links = tuple(key.removeprefix("extra:url:") for key in extra_prior)
                data = client.get(url, section=source.browser_section,
                                  until_ids=links, max_pages=max_pages)
            else:
                data = client.get(url, section=source.browser_section)
        else:
            data = client.get(url)
        try:
            page = read_page(source, data)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, etree.LxmlError) as exc:
            raise CollectionError(f"页面结构异常：{type(exc).__name__}") from exc
        if page.number is not None and page.number != number:
            raise CollectionError("返回的页码与请求不符，未推进进度")
        if not page.items:
            raise CollectionError("未解析到任何条目，请核对页面结构")
        if page.panels:
            return _panel_snapshot(source, page, previous)
        if number == 1 and source.browser_section and client.browser is True and not page.extra:
            raise CollectionError("未能识别动态栏目里的文章，未推进进度")
        items.extend(page.items)
        if page.note:
            notes.append(page.note)
        keys = [item.key for item in page.items]
        if number == 1:
            # Keep the recent boundary, not the oldest items read during catch-up.
            anchors = tuple(dict.fromkeys(keys))[:12]
            extra = page.extra
            if source.version_archive:
                if max_pages < 2:
                    raise CollectionError("需要同时核对版本页和订阅")
                return _version_snapshot(source, client, previous, page.items, anchors)
        seen.update(keys)
        # An archive belongs to the main timeline. An independent dynamic
        # section must establish continuity separately from the pinned cards.
        overlap = seen.intersection(previous)
        if extra and not source.browser_section:
            overlap.update({item.key for item in extra}.intersection(previous))
        # One pinned item alone is not evidence of overlap for a multi-item list.
        if not previous or len(overlap) >= min(2, len(previous)):
            initial = frozenset()
            if number > 1 and not source.review_only:
                initial = _older_keys(items, previous)
            if extra:
                current = tuple(dict.fromkeys("extra:" + item.key for item in extra))
                if source.browser_section and extra_prior:
                    if len(set(current) & set(extra_prior)) < min(2, len(extra_prior)):
                        raise CollectionError("动态栏目与上次重叠不足，可能漏收")
                    prior = {key.removeprefix("extra:") for key in extra_prior}
                    initial |= _older_keys(extra, prior) - seen
                elif not extra_prior and (source.browser_section or seen.intersection(previous)):
                    initial = frozenset(item.key for item in extra if item.key not in seen)
                elif not extra_prior and previous and source.rule == "cursor-blog":
                    # First upgrade during a burst. Only entries beyond the
                    # previous window of the date-ordered archive are backfill.
                    initial = _older_keys(extra, previous)
                extra_prior = current[:12]
                items.extend(extra)
            batch = select(source, items, "；".join(dict.fromkeys(notes)))
            return Snapshot(batch, anchors + extra_prior, number, initial)
        if not page.next_url:
            if (source.rule == "anthropic" and page.note and client.browser is True
                    and number == 1 and max_pages > 1):
                return _catch_up(source, client, previous, page.items, anchors, max_pages)
            raise CollectionError("与上次成功列表重叠不足，未找到可继续的下一页，可能漏收")
        url = urljoin(url, page.next_url)
    raise CollectionError(f"读取 {max_pages} 页仍未接上上次记录，可能漏收")


def _panel_snapshot(source, page, previous):
    prior = {}
    for key in previous:
        if key.startswith("tab:"):
            panel, _, version = key[4:].partition("|")
            prior.setdefault(panel, set()).add(version)
    if previous and not prior:
        # Older databases only recorded the beginning of the first product.
        if len(set(previous) & {item.key for item in page.items}) < min(2, len(previous)):
            raise CollectionError("产品分栏与原列表重叠不足，可能漏收")
    for panel, versions in prior.items():
        if len(versions.intersection(page.panels.get(panel, []))) < min(2, len(versions)):
            raise CollectionError(f"产品分栏 {panel} 缺失或未接上旧版本，可能漏收")
    anchors = tuple(f"tab:{panel}|{key}" for panel, keys in page.panels.items() for key in keys[:12])
    # A newly introduced product can bring its entire release history.
    # Keep announcements also present in an established tab on its normal timeline.
    introduced = set()
    if prior:
        for panel in page.panels.keys() - prior.keys():
            introduced.update(page.panels[panel])
        introduced.update(key for key, panels in page.announcement_panels.items() if panels.isdisjoint(prior))
    # Choose the same representative link as before, then show all the
    # product tabs where the publisher actually displayed the announcement.
    locations = {}
    for item in page.items:
        if item.uid:
            locations.setdefault(item.key, set()).add(item.subsection)
    batch = select(source, page.items)
    items = [replace(item, tags=(), subsection="出现栏目 · " + "、".join(sorted(locations[item.key])))
             if item.uid else item for item in batch.items]
    return Snapshot(replace(batch, items=items), anchors, 1, new_section_keys=frozenset(introduced))


def _version_snapshot(source, client, previous, feed, anchors):
    # The feed carries timestamps but omits collapsed improvements and fixes.
    history = mintlify_versions(source, client.get(source.url))
    items = []
    seen = set()
    try:
        for index, item in enumerate(history):
            if index < len(feed):
                entry = feed[index]
                if (item.key, item.link) != (entry.key, entry.link):
                    raise CollectionError("版本历史开头与订阅不一致，未推进进度")
                notes = [item.subsection] if item.subsection else []
                if item.published != entry.published[:10]:
                    notes.append(f"网页标注 {item.published}")
                items.append(replace(entry, page_hash=item.page_hash, subsection="，".join(notes)))
            elif item.key not in previous:
                items.append(item)
            if item.key in previous:
                seen.add(item.key)
            if index + 1 >= len(feed) and len(seen) >= min(2, len(previous)):
                note = ""
                if index >= len(feed):
                    note = "已从官网版本历史接上旧记录"
                    if len(items) > len(feed):
                        note += f"，补入 {len(items) - len(feed)} 个版本，补录日期按网页标注"
                return Snapshot(select(source, items, note), anchors, 2)
    except (ValueError, etree.LxmlError) as exc:
        raise CollectionError("版本历史的日期或页面结构异常") from exc
    raise CollectionError("版本历史未能接上上次记录，可能漏收")


def _catch_up(source, client, previous, first_page, anchors, max_pages):
    data = client.get(source.url, until_ids=tuple(k.removeprefix("id:") for k in previous),
                      max_pages=max_pages)
    try:
        expanded = expanded_articles(source, data)
    except (ValueError, etree.LxmlError) as exc:
        raise CollectionError("无法读取浏览器展开的文章") from exc
    links = {item.key: item.link for item in expanded}
    if any(links.get(item.key) != item.link for item in first_page):
        raise CollectionError("展开后与首次读取的文章标识或链接不符")
    if len(set(previous).intersection(links)) < min(2, len(previous)):
        raise CollectionError("展开后仍未接上上次记录，可能漏收")
    known = {item.key for item in first_page}
    older = [item for item in expanded if item.key not in known]
    pages = 1 + (len(older) + len(first_page) - 1) // len(first_page)
    batch = select(source, first_page + older, "首屏不足，已通过公开页面展开并接上旧记录")
    return Snapshot(batch, anchors, pages, _older_keys(expanded, previous),
                    partial_tag_keys=frozenset(item.key for item in older))


def _channels(source, client, previous, max_pages):
    """A busy product must not hide a gap in another product's list."""
    anchors, items = [], []
    history, current = set(), set()
    existing_links = set()
    introduced = set()
    pages = scanned = filtered = 0
    for name, feed in source.channels.items():
        prefix = name + "|"
        prior = tuple(k[len(prefix):] for k in previous if k.startswith(prefix))
        part = replace(source, rule="feed", channels=None, feed=feed)
        try:
            result = collect(part, client, prior, max_pages=max_pages)
        except CollectionError as exc:
            message = f"{name} 分栏失败，未推进这组进度。{exc}"
            if isinstance(exc, Restricted):
                raise Restricted(message, host=exc.host) from exc
            raise CollectionError(message) from exc
        anchors.extend(prefix + k for k in result.anchors)
        for item in result.batch.items:
            tagged = replace(item, tags=(name, *item.tags), uid=prefix + item.uid if item.uid else "")
            items.append(tagged)
            # IDs are scoped to the product. A URL without an ID can also
            # appear as a current update in a different product.
            keys = history if item.key in result.baseline_keys else current
            keys.add(tagged.key)
            if prior:
                existing_links.add(tagged.story_id)
            elif previous:
                introduced.add(tagged.key)
        scanned += result.batch.scanned
        filtered += result.batch.filtered
        pages += result.pages
    items.sort(key=lambda i: i.published, reverse=True)
    batch = select(source, items)
    filtered += batch.filtered
    batch = replace(batch, scanned=scanned, filtered=filtered,
                    duplicates=scanned - filtered - len(batch.items))
    exclusive = frozenset(item.key for item in batch.items
                          if item.key in introduced and item.story_id not in existing_links)
    return Snapshot(batch, tuple(anchors), pages, frozenset(history - current), new_section_keys=exclusive)


def _prompts(source, client, previous):
    """Rotate model pages. The first visit to a pre-existing model is a baseline."""
    models = prompt_models(source.url, client.get(source.url))
    # Keep unvisited pages distinct from completed ones across rotations.
    # Only a model added after initial setup should announce its latest section.
    def model_url(key):
        return key.removeprefix("retry:").removeprefix("pending:").removeprefix("new:")

    known = {model_url(key): key for key in previous}
    if known and not models.keys() & known.keys():
        raise CollectionError("模型目录与上次没有重合，请核对页面")
    if previous:
        fresh = ["new:" + url for url in models if url not in known]
        queue = fresh + [key for url, key in known.items() if url in models]
    else:
        queue = ["pending:" + url for url in models]
    # At the default cadence this checks up to 24 models per day.
    batch, waiting = queue[:6], queue[6:]
    items, initial = [], set()
    for key in batch:
        key = key.removeprefix("retry:")
        url = model_url(key)
        # Fetch errors (including access gates) abort the round immediately.
        # Only isolate a malformed detail within a successfully read listing.
        data = client.get(url)
        try:
            entries = prompt_dates(models[url], url, data)
        except (CollectionError, etree.LxmlError, ValueError):
            waiting.append("retry:" + key)
            continue
        if key.startswith("pending:"):
            initial.update(item.key for item in entries)
        elif key.startswith("new:"):
            initial.update(item.key for item in entries[1:])
        waiting.append(url)
        items.extend(entries)
    items.sort(key=lambda item: item.published, reverse=True)
    unresolved = [models[model_url(key)] for key in waiting if key.startswith("retry:")]
    ready = sum(key.removeprefix("retry:") in models for key in waiting)
    note = f"模型页分批轮查，本次检查 {len(batch)} 个，已建基线 {ready} / {len(models)} 个"
    if unresolved:
        note += "，以下模型页的日期或正文结构仍未核实：" + "、".join(unresolved)
        if not items and len(models) == len(batch):
            raise CollectionError(note)
    if known.keys() - models.keys():
        note += "，部分旧模型已不在目录中"
    result = select(source, items, note) if items else Batch([], 0, 0, 0, note)
    return Snapshot(result, tuple(waiting), len(batch) + 1, frozenset(initial), partial=bool(unresolved))
