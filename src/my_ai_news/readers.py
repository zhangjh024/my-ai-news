"""Read listings only. No embedded instructions or linked code are executed."""

import json
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timezone
from hashlib import sha256
from urllib.parse import urljoin

from lxml import etree, html

from .catalog import Source
from .http import CollectionError
from .items import Item, Page, canonical, card_hash, clean, date_text


def _plain_text(value: str) -> str:
    if not value:
        return ""
    if "<" in value or "&" in value:
        try:
            fragment = html.fragment_fromstring(value, create_parent=True)
            for node in fragment.xpath(".//script | .//style"):
                node.drop_tree()
            value = text(fragment)
        except etree.ParserError:
            return ""
    return clean(value)


def _excerpt(value: str) -> str:
    return value[:280] + ("…" if len(value) > 280 else "")


def snippet(value: str) -> str:
    return _excerpt(_plain_text(value))


def _section_day(source: Source, title: str, url: str) -> str:
    # In this changelog Atom's updated timestamp is distinct from the section date.
    months = ("January February March April May June July August September October "
              "November December").split()
    match = re.fullmatch(r"([A-Za-z]+) (\d{2}), (\d{4})", title)
    if (not match or match[1] not in months or
            url != source.url + "#" + title.replace(",", "").replace(" ", "_")):
        raise CollectionError("日志标题与日期锚点不一致")
    try:
        return date(int(match[3]), months.index(match[1]) + 1, int(match[2])).isoformat()
    except ValueError as exc:
        raise CollectionError("日志标题日期无效") from exc


def feed_page(source: Source, data: bytes, *,
              inspect_entry: Callable[[Item, str, str], None] | None = None) -> Page:
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    try:
        root = etree.fromstring(data, parser)
    except etree.XMLSyntaxError as exc:
        raise CollectionError(f"订阅 XML 解析失败，行 {exc.lineno}") from exc
    if root.getroottree().docinfo.doctype:
        raise CollectionError("订阅包含文档类型声明，停止解析")
    entries = root.findall("./{*}channel/{*}item") or root.findall("{*}entry") or root.findall("{*}item")
    items = []
    for entry in entries:
        def field(name):
            return clean(entry.findtext("{*}" + name))

        title = field("title")
        link = next((e.get("href") or clean(e.text) for e in entry.findall("{*}link")
                     if e.get("rel", "alternate") == "alternate"), "")
        if not link:
            raise CollectionError("订阅条目缺少原文链接")
        url = urljoin(source.url, link)
        uid = field("guid") or field("id")
        if uid.startswith(("https://", "http://")):
            uid = ""  # Normalize tracking parameters on permalink IDs.
        if source.identity == "version":
            match = re.search(r"\b\d+\.\d+\.\d+(?:-[\w.-]+)?\b", title)
            if not match:
                raise CollectionError("版本号格式变化，无法确认条目标识")
            uid = match.group()
        tags = tuple(filter(None, (clean(e.get("term") or e.text) for e in entry.findall("{*}category"))))
        published = (_section_day(source, title, url) if source.dated_sections else
                     date_text(field("pubDate") or field("published") or field("date")))
        description = _plain_text(field("description") or field("summary"))
        summary = _excerpt(description)
        short = body = ""
        if inspect_entry or source.track_details or not summary or summary in title:
            body = entry.findtext("{*}encoded") or entry.findtext("{*}content") or ""
            if body.startswith("# "):
                heading, _, rest = body.partition("\n")
                if heading[2:].strip() == title:
                    body = rest
                body = _plain_markdown(re.sub(r"^#{1,6}\s+", "", body, flags=re.M))
            body = _plain_text(body)
            fuller = _excerpt(body)
            if (not summary or summary in title) and fuller and fuller not in title:
                short, summary = summary, fuller
        item = Item(title, url, published, summary, tags, uid, updated=date_text(field("updated")),
                    short_summary=short)
        if source.track_details:
            if not summary or summary in title:
                raise CollectionError("订阅条目缺少更新说明，未推进进度")
            # Hash all visible release text but retain only the short excerpt.
            details = json.dumps([item.fingerprint, description, body], ensure_ascii=False)
            item = replace(item, content_hash=sha256(details.encode()).hexdigest())
        if inspect_entry:
            inspect_entry(item, description, body)
        items.append(item)
    nxt = root.find(".//{*}link[@rel='next']")
    note = "按订阅所列小节日期记录，网页另有的小节未计入" if source.dated_sections else ""
    return Page(items, nxt.get("href", "") if nxt is not None else "", note)


def _version_sections(content) -> str:
    """Count top-level changes, checking the totals declared by collapsed panels."""
    labels = {"improvement": "改进", "improvements": "改进", "bug fix": "修复", "bug fixes": "修复"}
    groups = []
    for panel in content.xpath(".//details"):
        headings = panel.xpath("./summary")
        label = text(headings[0]) if len(headings) == 1 else ""
        match = re.fullmatch(r"Show (\d+) (.+)", label)
        rows = panel.xpath(".//ul[not(ancestor::li)]/li")
        if not match or len(rows) != int(match[1]) or any(not text(row) for row in rows):
            raise CollectionError("折叠区的变更说明与标注数量不符")
        groups.append(f"{labels.get(match[2], match[2])} {len(rows)} 项")
    if not groups:
        return ""
    total = len(content.xpath(".//ul[not(ancestor::li)]/li"))
    return f"网页共 {total} 项，折叠区含" + "、".join(groups)


def mintlify_versions(source: Source, data: bytes):
    """Read the public changelog in order, only as far as the last checkpoint."""
    document = html.fromstring(data.decode("utf-8"))
    last = None
    for row in document.xpath('//*[@id="content"]/*[contains(@class,"update-container")]'):
        def part(name):
            values = row.xpath('.//*[@data-component-part=$part]', part="update-" + name)
            if len(values) != 1 or not (value := text(values[0])):
                raise CollectionError("版本历史缺少唯一的版本、日期或正文")
            return values[0], value

        _, version = part("label")
        if not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise CollectionError("版本历史的版本号格式变化")
        number = tuple(map(int, version.split(".")))
        if last is not None and number >= last:
            raise CollectionError("版本历史顺序异常或有重复")
        last = number
        anchor = version.replace(".", "-")
        if row.get("id") != anchor or "#" + anchor not in row.xpath(".//a/@href"):
            raise CollectionError("版本历史与页面锚点不对应")
        _, stamp = part("description")
        published = date.fromisoformat(listing_date(stamp)).isoformat()
        content, body = part("content")
        yield Item(version, urljoin(source.url, "#" + anchor), published,
                   snippet(body), uid=version, subsection=_version_sections(content),
                   page_hash=sha256(body.encode()).hexdigest())


def read_page(source: Source, data: bytes) -> Page:
    if source.rule == "feed":
        return feed_page(source, data)
    if source.rule == "anthropic":
        return _anthropic(source, data)
    if source.rule in ("html", "openai-signals", "cursor-blog", "anchored-log"):
        return _listing(source, data)
    if source.rule == "daily":
        return _daily(source, data)
    if source.rule == "gemini-log":
        return _gemini_log(source, data)
    if source.rule == "meta-research":
        return _meta_research(source, data)
    if source.rule == "meta-blog":
        return _meta_blog(source, data)
    if source.rule == "openai-library":
        return _openai_library(source, data)
    raise CollectionError("未接入")


def next_payload(document) -> str:
    """Decode public page data as JSON, never as JavaScript."""
    chunks = []
    for script in document.xpath("//script/text()"):
        if not script.startswith("self.__next_f.push("):
            continue
        try:
            payload, _ = json.JSONDecoder().raw_decode(script.split("(", 1)[1])
        except ValueError:
            continue
        if isinstance(payload, list) and len(payload) >= 2 and payload[0] == 1 and isinstance(payload[1], str):
            chunks.append(payload[1])
    return "".join(chunks)


def next_data(document, field: str):
    data = next_payload(document)
    for match in re.finditer(re.escape(json.dumps(field)) + r"\s*:\s*", data):
        try:
            value, _ = json.JSONDecoder().raw_decode(data, match.end())
            yield value
        except ValueError:
            continue


def _anthropic(source: Source, data: bytes) -> Page:
    document = html.fromstring(data.decode("utf-8"))
    page = next((p for p in next_data(document, "initialPage")
                 if isinstance(p, dict) and isinstance(p.get("posts"), list)), None)
    if not page:
        raise CollectionError("页面没有找到文章列表")
    items = []
    for post in page["posts"]:
        path = post.get("linkedUrl") or "/" + post["articleType"] + "/" + post["slug"]["current"]
        url = urljoin(source.url, path)
        teams = [team["title"] for team in (post.get("cardTeams") or [])]
        tags = post.get("newsCategories") or teams or post.get("topics") or []
        items.append(Item(clean(post["title"]), url, date_text(post.get("publishedOn")),
                          snippet(post.get("summary")), tuple(tags), post["_id"]))
    # Navigation and featured cards can still contain links absent from the
    # listing. Check the article rows themselves, in both directions.
    visible = _article_rows(source, document)
    cards = {a.uid: (a.link, a.title, a.published) for a in visible}
    expected = {a.uid: (a.link, a.title, a.published) for a in items}
    if cards != expected or len(cards) != len(visible) or len(expected) != len(items):
        raise CollectionError("首屏文章与页面内的列表不一致，未推进进度")
    # The exposed cards are the only description shared by both views. The
    # structured first page can have additional categories or an empty lead.
    by_id = {card.uid: card for card in visible}
    for index, item in enumerate(items):
        card = by_id[item.uid]
        if card.summary or not item.summary:
            items[index] = replace(item, summary=card.summary, content_hash=card.content_hash)
    next_links = document.xpath('//a[@rel="next"]/@href')
    if next_links:
        return Page(items, next_links[0])
    note = "页面有更多文章，但未提供下一页链接，只核对首屏" if page.get("hasNextPage") else ""
    return Page(items, note=note)


def expanded_articles(source: Source, data: bytes) -> list[Item]:
    """Read only the article rows revealed by the public See more button."""
    return _article_rows(source, html.fromstring(data.decode("utf-8")))


def _article_rows(source: Source, document) -> list[Item]:
    items = []
    for row in document.xpath("//*[@data-listing-row]"):
        link = row.xpath('.//a[contains(@class,"_title-link") or contains(@class,"_metaTitleLink")]')
        dates = row.xpath(".//time")
        if len(link) != 1 or not link[0].get("href") or not dates or not row.get("data-listing-row"):
            raise CollectionError("文章行缺少可核实的标题、链接、日期或标识")
        summary = row.xpath('.//a[contains(@class, "_above-link")]//p | .//p[contains(@class,"_metaDescription")]')
        tags = tuple(dict.fromkeys(text(a) for a in row.xpath('.//a[contains(@class,"_link")]')))
        card = Item(text(link[0]), urljoin(source.url, link[0].get("href")),
                    listing_date(text(dates[0])), text(summary[0]) if summary else "",
                    tags, row.get("data-listing-row"))
        items.append(replace(card, summary=_excerpt(card.summary), content_hash=card.fingerprint))
    return items


def _openai_library(source: Source, data: bytes) -> Page:
    document = html.fromstring(data.decode("utf-8"))
    cards = {canonical(urljoin(source.url, link)) for link in document.xpath("//main//a[.//time]/@href")}
    topics = {option["value"]: option["label"]
              for filters in next_data(document, "filters") if isinstance(filters, list)
              for field in filters if field.get("field") == "topic" for option in field["options"]}
    for rows in next_data(document, "items"):
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            continue
        if not {"title", "href", "date", "filters"} <= rows[0].keys():
            continue
        visible, more = [], []
        for row in rows:
            item = Item(clean(row["title"]), urljoin(source.url, row["href"]),
                        date_text(row["date"]), clean(row.get("description"))[:280])
            tags = tuple(topics[tag] for tag in row["filters"]["topic"])
            # Adding a filter label does not change the article itself.
            target = visible if item.link in cards else more
            target.append(replace(item, tags=tags, content_hash=item.fingerprint))
        if cards and cards == {item.link for item in visible}:
            if not more and document.xpath('//main//button[normalize-space(.)="Load more"]'):
                raise CollectionError("页面仍可展开，但未找到更多文章")
            return Page(visible, extra=tuple(more))
    raise CollectionError("页面时间卡片和完整文章列表无法对应")


def _signal_reports(source, document, items):
    cards = {canonical(urljoin(source.url, path)) for path in document.xpath("//main//a[.//h3]/@href")}
    seen = {item.link for item in items}
    for rows in next_data(document, "items"):
        if not isinstance(rows, list) or not rows or not all(
            isinstance(r, dict) and r.get("__typename") == "listItem" for r in rows
        ):
            continue
        reports = []
        for row in rows:
            month, sep, summary = clean(row["description"]).partition("|")
            if not sep:
                raise CollectionError("Signals 报告缺少日期分隔符")
            reports.append(Item(clean(row["title"]), urljoin(source.url, row["url"]),
                                listing_date(month.strip()), summary.strip()[:280]))
        if cards and cards <= {r.link for r in reports}:
            return tuple(r for r in reports if r.link not in seen)
    raise CollectionError("Signals 首屏与报告列表不一致")


def _meta_research(source: Source, data: bytes) -> Page:
    """The public 'Show more' grid reuses pinned posts and their topic labels."""
    document = html.fromstring(data.decode("utf-8"))
    groups = {}
    for line in next_payload(document).splitlines():
        group, _, raw = line.partition(":")
        match = re.search(r'"posts":\s*\[', raw)
        if match:
            groups[group], _ = json.JSONDecoder().raw_decode(raw, match.end() - 1)

    def resolve(value):
        if isinstance(value, dict):
            return value
        match = re.fullmatch(r"\$([a-f0-9]+):[\w:]+:posts:(\d+)(?::topics:(\d+))?", value)
        if not match:
            raise CollectionError("研究列表中有无法核对的文章或主题引用")
        item = groups[match[1]][int(match[2])]
        return item["topics"][int(match[3])] if match[3] else item

    items = []
    for group in groups.values():
        for post in group:
            post = resolve(post)
            if post["status"] not in ("published", "migration"):
                continue
            link = urljoin(source.url, post["cardHref"])
            tags = tuple(resolve(tag)["label"] for tag in post["topics"])
            items.append(Item(clean(post["title"]), link, date_text(post["publishedAt"]),
                              snippet(post.get("description")), tags, post["id"]))
    _check_cards(source, document, items, "//article//a[.//time]/@href")
    items.sort(key=lambda i: i.published, reverse=True)
    return Page(items)


def _meta_created(post: dict) -> str:
    stamp = post.get("creation_time")
    if type(stamp) is not int or stamp <= 0:
        return ""
    try:
        return datetime.fromtimestamp(stamp, timezone.utc).date().isoformat()
    except (ValueError, OverflowError, OSError):
        return ""


def _meta_blog(source: Source, data: bytes) -> Page:
    document = html.fromstring(data.decode("utf-8"))
    posts = next((group for group in next_data(document, "posts")
                  if isinstance(group, list) and group and group[0].get("collection") == "blog"), [])
    # Some archive cards point to the older blog. A slug by itself is not a URL.
    archive = {}
    for card in document.xpath('//main//a[@data-post-card-slot]'):
        href = card.get("href", "")
        if not href:
            raise CollectionError("开发者博客的文章卡片缺少链接")
        match = re.fullmatch(r"https://ai\.meta\.com/blog/([\w-]+)/?", href)
        if match:
            archive[match[1]] = (href, {text(e) for e in card.xpath(".//span")})
    items = []
    skipped = reviews = undated = 0
    last_missing = ""
    for post in posts:
        if post.get("portal_href"):
            url = urljoin(source.url, post["portal_href"])
            when = _meta_created(post)
            if not when:
                raise CollectionError("开发者博客的站内文章缺少有效创建日")
        elif post.get("slug") in archive:
            url, labels = archive[post["slug"]]
            if clean(post["title"]) not in labels:
                raise CollectionError("旧博客卡片与目录标题不一致")
            when = ""
            reviews += 1
        else:
            skipped += 1
            # Creation dates describe directory records, not verified articles.
            if created := _meta_created(post):
                last_missing = max(last_missing, created)
            else:
                undated += 1
            continue
        items.append(Item(clean(post["title"]), url, when, snippet(post.get("description")),
                          tuple(post["categories"]), str(post["cms_id"]), review=not when))
    _check_cards(source, document, items,
                 '//main//a[@data-post-card-slot or starts-with(@href,"/resources/blog/")]/@href')
    items.sort(key=lambda i: i.published, reverse=True)
    notes = []
    if skipped:
        note = f"另有 {skipped} 条在当前页面未找到原文链接，未采集"
        if last_missing:
            note += f"。其中可核实的目录创建日最晚为 {last_missing}（UTC）"
            if items and items[0].published and last_missing >= items[0].published:
                note += "，有记录不早于已收最新文章，请核对是否漏收"
        if undated:
            note += f"。{undated} 条目录创建日没能核实"
        notes.append(note)
    if reviews:
        notes.append(f"旧博客卡片 {reviews} 条，首次出现只列为待核对")
    return Page(items, note="；".join(notes))


def _check_cards(source, document, items, selector):
    visible = {urljoin(source.url, link) for link in document.xpath(selector)}
    if not visible or not visible <= {item.url for item in items}:
        raise CollectionError("页面卡片与文章列表链接不一致")


def text(node) -> str:
    if isinstance(node, str):
        return clean(node)
    # Inline markup may split one identifier across several nodes. Only block
    # elements and explicit line breaks imply a space between adjacent words.
    chunks = []
    for event, element in etree.iterwalk(node, events=("start", "end", "comment")):
        if event == "start" and element.text and isinstance(element.tag, str):
            chunks.append(element.text)
        if event in ("end", "comment"):
            if element.tag in {"p", "br", "li", "div", "h1", "h2", "h3", "h4", "pre"}:
                chunks.append(" ")
            if element is not node and element.tail:
                chunks.append(element.tail)
    return clean("".join(chunks))


_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def listing_date(value: str) -> str:
    if value.startswith("{"):
        # Google Blog cards expose the publication date as JSON metadata.
        return json.loads(value).get("publish_date", "").partition("|")[0]
    european = re.fullmatch(r"(\d{1,2}) ([a-zA-Z]{3,}) (\d{4})", value)
    if european:
        value = f"{european[2]} {european[1]}, {european[3]}"
    match = re.fullmatch(r"([a-zA-Z]{3,})\.?\s+(\d{1,2},?\s+)?(\d{4})", value)
    if match and match[1][:3].lower() in _MONTHS:
        month = _MONTHS.index(match[1][:3].lower()) + 1
        day = int(match[2].split(",")[0]) if match[2] else None
        return f"{match[3]}-{month:02}" + (f"-{day:02}" if day else "")
    return date_text(value)


def _cursor_directory(source: Source, document, visible: list[Item], has_more: bool) -> Page:
    # The page embeds the Press carousel alongside the expandable directory.
    rows = next((group for group in next_data(document, "posts")
                 if isinstance(group, list) and group and "categoryValue" in group[0]), [])
    directory = []
    for row in rows:
        if row["categoryValue"] == "news":
            continue
        if not row["href"] or not row["categoryLabel"]:
            raise CollectionError("博客目录缺少链接或分类")
        published = date_text(row["date"])
        date.fromisoformat(published[:10])
        if directory and published > directory[-1].published:
            raise CollectionError("博客目录没有按日期倒序排列")
        directory.append(Item(clean(row["title"]), urljoin(source.url, row["href"]),
                              published, tags=(clean(row["categoryLabel"]),)))
    if (not visible or directory[:len(visible)] != visible
            or len({item.link for item in directory}) != len(directory)):
        raise CollectionError("博客目录与可见卡片不一致或有重复")
    archive = tuple(directory[len(visible):])
    if has_more and not archive:
        raise CollectionError("博客仍可展开，但没有找到更多文章")
    return Page(visible, extra=archive)


def _panels(document, tabs, rows, items) -> Page:
    """Pair nested tab controls with their panels and the cards inside them."""
    controls, labels = {}, {}
    for tab in document.xpath(tabs):
        panel = tab.get("aria-controls", "")
        if not re.fullmatch(r"[\w-]+", panel) or panel in controls or not tab.get("id"):
            raise CollectionError("产品分栏的按钮标识缺失或重复")
        controls[panel] = tab.get("id")
        labels[panel] = text(tab)
    areas = document.xpath("//*[@role='tabpanel']")
    if (not controls or len(controls) != len(areas) or len(set(controls.values())) != len(controls) or
            {el.get("id"): el.get("aria-labelledby") for el in areas} != controls):
        raise CollectionError("产品分栏和按钮无法一一对应")
    if any(not row.get("id") for row in rows) or len({row.get("id") for row in rows}) != len(rows):
        raise CollectionError("产品分栏中有缺失或重复的卡片锚点")
    present, groups, announcements, annotated = set(), {}, {}, []
    for row, item in zip(rows, items):
        path = [el.get("id") for el in row.iterancestors() if el.get("role") == "tabpanel"]
        if not path:
            raise CollectionError("变更卡片不在产品分栏内")
        present.update(path)
        # A shared model announcement can be repeated in every product.
        # Only product-specific versions can prove continuity of each list.
        versions = groups.setdefault(path[0], [])
        if item.uid:
            if not labels[path[0]]:
                raise CollectionError("模型公告所在的产品栏目缺少名称")
            announcements.setdefault(item.key, set()).add(path[0])
            item = replace(item, subsection=labels[path[0]])
        else:
            versions.append(item.key)
            if len(path) > 1:
                # The editor name is navigation context. Renaming a tab
                # doesn't change the contents of its releases.
                if not labels[path[0]]:
                    raise CollectionError("产品子栏目缺少名称")
                item = replace(item, subsection=labels[path[0]])
        annotated.append(item)
    if present != set(controls) or any(not keys or len(keys) != len(set(keys)) for keys in groups.values()):
        raise CollectionError("产品分栏为空、缺少独立版本或有重复")
    return Page(annotated, panels=groups, announcement_panels=announcements)


def _listing(source: Source, data: bytes) -> Page:
    selectors = source.selectors
    document = html.fromstring(data.decode("utf-8"))

    def first(row, path):
        if not path:
            return ""
        result = row.xpath(path)
        if isinstance(result, str):
            return clean(result)
        return text(result[0]) if result else ""

    items = []
    extra = []
    anchors = set()
    shared = {}
    rows = document.xpath(selectors.rows)
    for row in rows:
        title = first(row, selectors.title)
        link = first(row, selectors.href)
        if not title or not link:
            raise CollectionError("列表中有记录缺少标题或链接，请核对选择器")
        labels = row.xpath(selectors.tags) if selectors.tags else []
        if isinstance(labels, str):
            labels = [labels]
        tags = tuple(filter(None, (text(tag) for tag in labels)))
        uid = first(row, selectors.uid)
        stamp = first(row, selectors.date)
        published = listing_date(stamp)
        digest = version_body = ""
        summary = first(row, selectors.summary)
        if selectors.details:
            parts = [text(node) for node in row.xpath(selectors.details)]
            if not summary or not parts or not all(parts):
                raise CollectionError("更新卡片缺少摘要或变更明细")
            if selectors.tabs and uid:
                # A model announcement has one release ID across different
                # products. Its text must agree before we combine listings.
                content = title, summary, parts
                if shared.setdefault(uid, content) != content:
                    raise CollectionError("同一发布标识的标题或说明不一致")
            digest = card_hash(title, () if selectors.tabs and uid else tags, summary, parts)
        if source.rule == "anchored-log" or source.identity == "version":
            if not row.get("id") or link != "#" + row.get("id") or link in anchors:
                raise CollectionError("更新小节锚点缺失、重复或与标题不一致")
            anchors.add(link)
        if source.rule == "anchored-log":
            blocks = [title]
            # Some sites wrap just the heading in a span. Stop before
            # the next section or a new date, including wrapped headings.
            parent = row.getparent()
            start = parent if parent.tag == "span" and len(parent) == 1 else row
            for node in start.itersiblings():
                if node.tag in ("h1", "h2", "h3") or node.xpath(".//h1 | .//h2 | .//h3"):
                    break
                if isinstance(node.tag, str) and node.tag not in ("script", "style"):
                    if part := text(node):
                        blocks.append(part)
            if len(blocks) == 1 or not summary:
                raise CollectionError("更新小节缺少说明")
            digest = sha256("\n".join(blocks).encode()).hexdigest()
        if source.identity == "version":
            if not re.fullmatch(r"\d+\.\d+\.(?:\d+|x)", title):
                raise CollectionError("版本标题格式变化，无法确认条目标识")
            uid = title
            blocks = []
            for block in row.itersiblings():
                if block.tag == row.tag:
                    break
                if isinstance(block.tag, str) and block.tag not in ("script", "style"):
                    blocks.append(text(block))
            # Only a standalone, valid date is metadata. An emphasized
            # warning in the same position is part of the release notes.
            if stamp:
                try:
                    date.fromisoformat(published)
                except ValueError:
                    published = ""
                if published and blocks and blocks[0] == stamp:
                    blocks.pop(0)
            version_body = clean(" ".join(blocks))
            if not version_body:
                raise CollectionError("版本小节缺少内容")
            digest = sha256(version_body.encode()).hexdigest()
            if summary not in version_body:
                summary = ""
        in_section = (source.browser_section
                      and next(row.iterancestors(source.browser_section), None) is not None)
        target = extra if in_section else items
        target.append(Item(selectors.prefix + title, urljoin(source.listing_url or source.url, link),
                           published, summary[:280], tags, uid, review=source.review_only,
                           content_hash=digest, version_body=version_body))
    if selectors.tabs:
        return _panels(document, selectors.tabs, rows, items)
    next_url = first(document, selectors.next)
    number = None
    if selectors.current_page:
        current = document.xpath(selectors.current_page)
        if len(current) != 1 or not re.fullmatch(r"[1-9][0-9]*", text(current[0])):
            raise CollectionError("当前页码缺失或不唯一")
        number = int(text(current[0]))
        if next_url:
            if next_url != str(number + 1):
                raise CollectionError("下一页页码不连续")
            next_url = "?page=" + next_url
    buttons = document.xpath("//main//button")
    has_more = any(text(b).casefold().rstrip(" ↓→›") in {"load more", "see more", "view more"}
                   for b in buttons)
    if number is None:
        has_more = has_more or bool(document.xpath('//nav[@aria-label="pagination"]//a'))
    if source.rule == "cursor-blog":
        has_more = has_more or bool(document.xpath(
            '//main//*[contains(@class,"blog-directory__item")]//button[starts-with(normalize-space(.),"View ")]'
        ))
        return _cursor_directory(source, document, items, has_more)
    if source.rule == "openai-signals":
        archive = _signal_reports(source, document, items)
        if has_more and not archive:
            raise CollectionError("Signals 仍可展开，但没有找到更多报告")
        return Page(items, extra=archive)
    note = "页面有更多内容，当前只核对首屏" if has_more and not next_url else ""
    if source.browser_section and not extra:
        note = "已检查网页卡片，未覆盖动态加载的最新消息"
    if extra:
        note = f"动态栏目只核对当前显示的 {len(extra)} 篇"
    if source.browser_section:
        block = next(document.iter(source.browser_section), None)
        if block is not None and block.get("tag-slugs"):
            topics = json.loads(block.get("tag-slugs"))
            if (isinstance(topics, list) and len(topics) == 1
                    and isinstance(topics[0], dict) and topics[0].get("name")):
                note += "；动态栏目仅指定 " + clean(topics[0]["name"]) + " 标签"
    if source.review_only:
        note = "；".join(filter(None, (note, "无法确认发布时间，首次出现的条目只列为待核对")))
    return Page(items, next_url, note, tuple(extra), number)


def _daily(source: Source, data: bytes) -> Page:
    """Group by day only where the publisher provides no permanent section URLs."""
    selectors = source.selectors
    document = html.fromstring(data.decode("utf-8"))
    days = {}
    for row in document.xpath(selectors.rows):
        raw = row.xpath(selectors.date)
        value = clean(raw) if isinstance(raw, str) else text(raw[0])
        day = date.fromisoformat(listing_date(value.replace(".", "-"))).isoformat()
        headings = [text(el) for el in row.xpath(selectors.title)]
        body = text(row).removeprefix(value).strip()
        headings = [h for h in headings if h]
        if not headings or not body:
            raise CollectionError("日志缺少小节标题或内容")
        days.setdefault(day, []).append((headings, body))
    return _day_items(source, days)


def _gemini_log(source: Source, data: bytes) -> Page:
    """AI Studio publishes Markdown in a pre element, including a non-news preamble."""
    document = html.fromstring(data.decode("utf-8"))
    blocks = document.xpath("//pre")
    if len(blocks) != 1:
        raise CollectionError("找不到唯一的 Gemini API 更新日志")
    days = {}
    for section in re.split(r"^##\s+", blocks[0].text_content(), flags=re.M)[1:]:
        heading, _, raw = section.partition("\n")
        # The embedded id can disagree with the date shown to the reader.
        label = heading.partition("{%")[0].strip()
        day = date.fromisoformat(listing_date(label)).isoformat()
        body = clean(raw)
        if not body:
            raise CollectionError("Gemini API 日志有空白小节")
        titles = []
        for part in re.split(r"^\*\s+", raw, flags=re.M):
            line = clean(part)
            if line:
                title = line[2:].split("**", 1)[0] if line.startswith("**") else line.split(". ", 1)[0]
                titles.append(_plain_markdown(title))
        if not titles or not all(titles):
            raise CollectionError("Gemini API 日志缺少可显示的标题")
        days.setdefault(day, []).append((titles, body))
    return _day_items(source, days, markdown=True)


def _plain_markdown(value: str) -> str:
    value = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", value)
    return value.replace("**", "").replace("`", "").removeprefix("* ")


def prompt_models(url: str, data: bytes) -> dict[str, str]:
    """Read only model links under the public overview's own directory."""
    document = html.fromstring(data.decode("utf-8"))
    models = {}
    directory = url.rsplit("/", 1)[0] + "/"
    for link in document.xpath("//article//a[@href]"):
        path = urljoin(url, link.get("href"))
        if path.startswith(directory) and re.fullmatch(r"claude-[a-z0-9-]+", path[len(directory):]):
            models[path] = text(link)
    if not models or not all(models.values()):
        raise CollectionError("没有找到可核实的模型列表")
    return models


def prompt_dates(model: str, url: str, data: bytes) -> list[Item]:
    """Keep dates and hashes only. Multiple prompt variants can share one heading."""
    document = html.fromstring(data.decode("utf-8"))
    dates = []
    for h in document.xpath("//article//h2"):
        anchor = h.get("id")
        blocks = []
        for sibling in h.itersiblings():
            if sibling.tag == "h2":
                break
            blocks.extend(p.text_content().strip() for p in sibling.xpath("self::pre | .//pre"))
        if not anchor or not blocks or not all(blocks):
            raise CollectionError(f"{model} 的日期小节缺少锚点或内容")
        day = date.fromisoformat(listing_date(text(h))).isoformat()
        digest = sha256("\n".join(blocks).encode()).hexdigest()
        dates.append(Item(f"{model} · System prompt", url + "#" + anchor, day, content_hash=digest))
    if not dates or len({d.url for d in dates}) != len(dates):
        raise CollectionError(f"{model} 没有可区分的日期小节")
    return sorted(dates, key=lambda d: d.published, reverse=True)


def _headline(value: str) -> str:
    if len(value) <= 160:
        return value
    return value[:157].rsplit(" ", 1)[0] + "…"


def _day_items(source: Source, days: dict, *, markdown: bool = False) -> Page:
    items = []
    for day, blocks in days.items():
        titles = [title for headings, _ in blocks for title in headings]
        # Treat reordering as a no-op. Hash complete text, store only a short excerpt.
        digest = sha256("\n".join(sorted(body for _, body in blocks)).encode()).hexdigest()
        title = " · ".join(titles)
        others = ()
        if len(title) > 160 and len(titles) > 1:
            # Retain a short heading per change even if the first alone
            # fills the preview. The publisher still has one link per day.
            title = titles[0]
            others = tuple(_headline(t) for t in titles[1:])
        summary = blocks[0][1] if others else " ".join(body for _, body in blocks)
        if markdown:
            summary = _plain_markdown(summary)
        summary = summary.removeprefix(titles[0]).lstrip(" :")
        if others:
            summary = "" if summary.endswith(title) else summary.partition(titles[1])[0].rstrip()
        items.append(Item(_headline(title), source.url, day, _excerpt(summary),
                          uid="day:" + day, content_hash=digest, other_headings=others))
    return Page(items, note="页面没有独立条目链接，按天合并，同日追加内容列为修订")
