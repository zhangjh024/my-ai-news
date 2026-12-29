"""Bounded, same-origin pagination. Continuity is checked before filtering."""

from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from lxml import etree

from .catalog import RETIRED_LOGS, Source, is_changelog
from .http import Client, CollectionError
from .items import Batch, canonical, exclusion_reason, select
from .readers import expanded_articles, meta_archive, prompt_dates, prompt_models, read_page


@dataclass(frozen=True)
class Snapshot:
    batch: Batch
    anchors: tuple[str, ...]
    pages: int
    baseline_keys: frozenset[str] = frozenset()
    partial: bool = False
    partial_tag_keys: frozenset[str] = frozenset()
    discovery_only_keys: frozenset[str] = frozenset()
    listed_before: frozenset[str] = frozenset()  # On the list at the last check, even if a rule dropped it.


def _older_keys(items, previous) -> frozenset[str]:
    """A catch-up page may extend beyond everything we saw on the last visit."""
    keys = tuple(dict.fromkeys(item.key for item in items))
    last = max(i for i, key in enumerate(keys) if key in previous)
    return frozenset(keys[last + 1:])


def collect(source: Source, client: Client, previous: tuple[str, ...] = (),
            *, max_pages: int = 5, all_prompts=False) -> Snapshot:
    if source.id in RETIRED_LOGS or is_changelog(source.name, source.url):
        raise CollectionError("官网不收更新日志和版本说明")
    if source.rule == "prompts":
        try:
            return _prompts(source, client, previous, all_prompts)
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
        seen.update(keys)
        # An archive belongs to the main timeline. An independent dynamic
        # section must establish continuity separately from the pinned cards.
        overlap = seen.intersection(previous)
        if extra and not source.browser_section:
            overlap.update({item.key for item in extra}.intersection(previous))
        # One pinned item alone is not evidence of overlap for a multi-item list.
        if not previous or len(overlap) >= min(2, len(previous)):
            listed = frozenset()
            if seen.intersection(previous):
                listed = frozenset(previous) | _older_keys(items, previous)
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
            return Snapshot(batch, anchors + extra_prior, number, initial, listed_before=listed)
        if not page.next_url:
            if source.id in ("meta-engineering", "meta-news") and number == 1 and max_pages > 1:
                return _meta_gap(source, client, previous, page.items, anchors, max_pages)
            if (source.rule == "anthropic" and page.note and client.browser is True
                    and number == 1 and max_pages > 1):
                return _catch_up(source, client, previous, page.items, anchors, max_pages)
            raise CollectionError("与上次成功列表重叠不足，未找到可继续的下一页，可能漏收")
        url = urljoin(url, page.next_url)
    raise CollectionError(f"读取 {max_pages} 页仍未接上上次记录，可能漏收")


def _meta_gap(source, client, previous, feed, anchors, max_pages):
    """Bridge a short feed only through consecutive pages of the same listing."""
    home = source.url + "tag/ai/" if source.id == "meta-news" else source.url
    if source.feed != home + "feed/":
        raise CollectionError("Meta 归档与已核实的订阅地址不符")
    url, prior, last_date = home, "", ""
    archive = {}
    for number in range(1, max_pages):  # The feed already used one request.
        try:
            page = meta_archive(source, client.get(url), url, prior)
        except (ValueError, etree.LxmlError) as exc:
            raise CollectionError("无法读取 Meta 归档页") from exc
        if number == 1 and (len(page.items) < len(feed) or any(
                a.key != b.key or a.title != b.title or not b.published.startswith(a.published)
                or exclusion_reason(source, a) != exclusion_reason(source, b)
                for a, b in zip(page.items, feed))):
            raise CollectionError("Meta 归档首页与订阅的顺序、文章或分类不符")
        for item in page.items:
            if item.key in archive or (last_date and item.published > last_date):
                raise CollectionError("Meta 归档文章重复或日期倒序异常，未确认连续性")
            last_date = item.published or last_date
            archive[item.key] = item
        overlap = [key for key in archive if key in previous]
        if len(overlap) >= min(2, len(previous)):
            if overlap != [key for key in previous if key in archive]:
                raise CollectionError("Meta 归档与上次记录顺序不符")
            # Keep the feed's full metadata and checkpoint. Ignore cards older
            # than the overlap and never overwrite an old excerpt with a card.
            end = list(archive).index(overlap[-1])
            extra = [item for item in list(archive.values())[len(feed):end] if item.key not in previous]
            batch = select(source, feed + extra, f"订阅不足，通过 {number} 页官网归档接上旧记录")
            return Snapshot(batch, anchors, number + 1,
                            discovery_only_keys=frozenset(item.key for item in extra))
        if page.next_url != f"{home}page/{number + 1}/":
            raise CollectionError("Meta 归档缺少连续的下一页，可能漏收")
        prior, url = url, page.next_url
    raise CollectionError("Meta 归档仍未接上上次记录，可能漏收")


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


def _prompts(source, client, previous, all_prompts):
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
    # A full pass returns to the same place in the rotation.
    batch, waiting = (queue, []) if all_prompts else (queue[:6], queue[6:])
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
    mode = "模型页全部检查" if all_prompts else "模型页分批轮查"
    note = f"{mode}，本次检查 {len(batch)} 个，已建基线 {ready} / {len(models)} 个"
    if unresolved:
        note += "，以下模型页的日期或正文结构仍未核实：" + "、".join(unresolved)
        if not items and len(models) == len(batch):
            raise CollectionError(note)
    if known.keys() - models.keys():
        note += "，部分旧模型已不在目录中"
    result = select(source, items, note) if items else Batch([], 0, 0, 0, note)
    return Snapshot(result, tuple(waiting), len(batch) + 1, frozenset(initial), partial=bool(unresolved))
