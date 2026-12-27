"""Read listings only. No embedded instructions or linked code are executed."""

import json
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timezone
from hashlib import sha256
from urllib.parse import urljoin

from lxml import etree, html

from . import article
from .catalog import Source, is_changelog
from .http import CollectionError
from .items import Item, Page, canonical, clean, date_text, exclusion_reason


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


# Discourse ends each topic with a live reply count, which is not part of the lead.
_REPLIES = re.compile(r"\s*\d+ posts? - \d+ participants?\s*Read full topic\s*$")
LEAD_LIMIT = 2000  # Some feeds carry entire articles.


def _full_lead(value: str, summary: str) -> str:
    """What the excerpt dropped. The excerpt itself must stay as is, or old entries look revised."""
    value = _REPLIES.sub("", value)
    if value == summary:
        return ""
    return value[:LEAD_LIMIT] + ("…" if len(value) > LEAD_LIMIT else "")


def _lead_fields(value: str) -> dict:
    value = _plain_text(value)
    summary = _excerpt(value)
    return dict(summary=summary, full_lead=_full_lead(value, summary))


_BLOCKS = frozenset({"address", "article", "blockquote", "br", "dd", "div", "dl", "dt", "figcaption",
                     "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li",
                     "ol", "p", "pre", "section", "table", "td", "th", "tr", "ul"})


def paragraphs(value: str) -> str:
    """Readable text of an HTML fragment, one block per line, without scripts or styles."""
    if not value or not value.strip():
        return ""
    try:
        fragment = html.fragment_fromstring(value, create_parent=True)
    except (etree.ParserError, ValueError):
        return ""
    return block_text(fragment)


def block_text(fragment) -> str:
    """Extract paragraphs from an already parsed element, discarding non-text content."""
    for node in fragment.xpath(".//script | .//style"):
        node.drop_tree()
    chunks = []
    for event, element in etree.iterwalk(fragment, events=("start", "end", "comment", "pi")):
        block = element.tag in _BLOCKS
        if event == "start":
            chunks.append("\n" if block else "")
            chunks.append(element.text or "")
            continue
        if block:
            chunks.append("\n")
        if element is not fragment:
            chunks.append(element.tail or "")
    lines = (clean(line) for line in "".join(chunks).split("\n"))
    return "\n".join(line for line in lines if line)


MEDIA = ("[图片]", "[视频]")  # What a reader is told stands where a post had a picture or a video.


def post_text(fragment) -> str:
    """A community post as its author wrote it. Quoted posts and link cards are dropped.

    A picture or video leaves a marker, so a reader knows something there could not be read.
    """
    for node in fragment.xpath('.//aside | .//div[@class="meta"] | .//img[contains(concat(" ",@class," ")," emoji ")]'):
        node.drop_tree()
    for node in fragment.xpath(".//img | .//video | .//iframe"):
        node.tail = f" {MEDIA[node.tag != 'img']} " + (node.tail or "")
        node.drop_tree()
    return block_text(fragment)


def post_from_html(value: str) -> str:
    """post_text for the HTML a list or feed carries for one post."""
    if not value or not value.strip():
        return ""
    try:
        return post_text(html.fragment_fromstring(value, create_parent=True))
    except (etree.ParserError, ValueError):
        return ""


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
        # A Media RSS title, category or caption describes the attachment.
        # Keep only a comparison hash for older readers that used its caption.
        caption = ""
        first_description = entry.find("{*}description")
        for media in entry.findall("{http://search.yahoo.com/mrss/}*"):
            if media is first_description:
                caption = _excerpt(_plain_text(clean(media.text)))
            entry.remove(media)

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
        tags = tuple(filter(None, (clean(e.get("term") or e.text) for e in entry.findall("{*}category"))))
        published = date_text(field("pubDate") or field("published") or field("date"))
        lead = description = _plain_text(field("description") or field("summary"))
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
                short, summary, lead = summary, fuller, body
        item = Item(title, url, published, summary, tags, uid, updated=date_text(field("updated")),
                    short_summary=short, full_lead=_full_lead(lead, summary))
        if (source.keep_feed_body and url.startswith(source.url.rstrip("/") + "/")
                and not exclusion_reason(source, item)):
            encoded = entry.findtext("{http://purl.org/rss/1.0/modules/content/}encoded")
            if encoded:
                item = replace(item, feed_blocks=article.feed_blocks(encoded, lead))
        if caption and caption != summary:
            item = replace(item, legacy_caption_hash=replace(item, summary=caption).fingerprint)
        if source.track_details:
            if not summary or summary in title:
                raise CollectionError("订阅条目缺少可比对的正文，未推进进度")
            # Hash the visible text but retain only the short excerpt.
            details = json.dumps([item.fingerprint, description, body], ensure_ascii=False)
            item = replace(item, content_hash=sha256(details.encode()).hexdigest())
        if inspect_entry:
            inspect_entry(item, description, body)
        items.append(item)
    nxt = root.find(".//{*}link[@rel='next']")
    return Page(items, nxt.get("href", "") if nxt is not None else "")


def read_page(source: Source, data: bytes) -> Page:
    if source.rule == "feed":
        return feed_page(source, data)
    if source.rule == "anthropic":
        return _anthropic(source, data)
    if source.rule in ("html", "openai-signals", "cursor-blog", "anchored-log"):
        return _listing(source, data)
    if source.rule == "meta-research":
        return _meta_research(source, data)
    if source.rule == "meta-blog":
        return _meta_blog(source, data)
    if source.rule == "openai-library":
        return _openai_library(source, data)
    raise CollectionError("未接入")


def deepmind_cards(data: bytes) -> dict[str, tuple[str, str] | None]:
    """Keep a visible conflict distinct from an article that has left the front page."""
    doc = html.fromstring(data.decode("utf-8"))
    cards = {}
    for card in doc.xpath("//main//article"):
        titles = card.xpath(".//h3")
        dates = card.xpath(".//time")
        if len(titles) != 1 or not (title := text(titles[0])):
            continue
        targets = cards.setdefault(title, set())
        try:
            urls = {canonical(href) for href in card.xpath(".//a/@href")}
            month = listing_date(text(dates[0])) if len(dates) == 1 else ""
            if len(urls) == 1:
                url, = urls
                if (re.fullmatch(r"https://blog\.google(?:/[a-z0-9-]+)+", url)
                        and re.fullmatch(r"\d{4}-\d{2}", month) and not is_changelog(title, url)):
                    targets.add((url, month))
                    continue
        except (CollectionError, ValueError):
            pass
        targets.add(None)  # A conflicting card with the same title invalidates the match.
    return {title: next(iter(values)) if len(values) == 1 else None for title, values in cards.items()}


def google_article_matches(data: bytes, target: str, title: str, day: str) -> bool:
    """Compare the visible headline and date with the publisher's canonical metadata."""
    doc = html.fromstring(data.decode("utf-8"))
    links = doc.xpath("//link[@rel='canonical']/@href")
    titles = doc.xpath("//main//article//h1")
    dates = doc.xpath("//main//article//p[contains(@class, 'uni-article-hero__date')]")
    stamps = doc.xpath("//meta[@property='article:published_time']/@content")
    return (len(links) == 1 and canonical(links[0]) == target
            and len(titles) == 1 and text(titles[0]) == title
            and len(dates) == 1 and listing_date(text(dates[0])) == day
            and stamps == [day] and date.fromisoformat(day).isoformat() == day)


def spacexsi_article_matches(data: bytes, target: str, title: str, day: str) -> bool:
    """The article header has one date. Other dates belong to related stories."""
    doc = html.fromstring(data.decode("utf-8"))
    links = doc.xpath("//link[@rel='canonical']/@href")
    titles = doc.xpath("//header//h1")
    dates = doc.xpath("//header[.//h1]//time")
    if not (len(links) == 1 and canonical(links[0]) == target
            and len(titles) == 1 and text(titles[0]) == title
            and len(dates) == 1 and dates[0].get("datetime") == day
            and listing_date(text(dates[0])) == day):
        return False
    articles = []
    for raw in doc.xpath("//script[@type='application/ld+json']/text()"):
        entry = json.loads(raw)
        if isinstance(entry, dict) and entry.get("@type") == "NewsArticle":
            articles.append(entry)
    if len(articles) != 1 or articles[0].get("headline") != title:
        return False
    stamp = articles[0].get("datePublished")
    try:
        published = datetime.fromisoformat(stamp)
        return bool(published.tzinfo and published.astimezone(timezone.utc).date().isoformat() == day)
    except (TypeError, ValueError, OverflowError):
        return False


def research_lead(item: Item, data: bytes) -> str:
    """Read only the publisher's lead from a verified Google Research article."""
    doc = html.fromstring(data.decode("utf-8"))
    links = doc.xpath("//link[@rel='canonical']/@href")
    titles = doc.xpath("//main//h1")
    dates = doc.xpath("//main//div[@class='basic-hero--blog-detail__description']/p[1]")
    leads = doc.xpath("//main//div[@class='blog-summary__summary']/p")
    if (len(links) != 1 or canonical(links[0]) != item.link or
            len(titles) != 1 or text(titles[0]) != item.title or
            len(dates) != 1 or listing_date(text(dates[0])) != item.published[:10] or
            len(leads) != 1 or leads[0].xpath(".//script|.//style")):
        return ""
    lead = text(leads[0])
    return "" if lead in (item.title, *item.tags) else _excerpt(lead)


def feed_leads(source: Source, data: bytes) -> dict[tuple[str, str, str], str]:
    """Return matching metadata only. Never emit a story or follow another feed page."""
    cards = {}

    def inspect(item: Item, description: str, body: str) -> None:
        if not description or description in (item.title, *item.tags) or is_changelog(
                item.title, item.url, item.tags):
            return
        try:
            day = date.fromisoformat(item.published[:10]).isoformat()
            link = item.link
        except (ValueError, CollectionError):
            return
        cards.setdefault(link, set()).add((item.title, day, description))

    feed_page(replace(source, url=source.lead_feed), data, inspect_entry=inspect)
    return _unique_leads(cards)


def claude_leads(source: Source, data: bytes) -> dict[tuple[str, str, str], str]:
    """A featured article can appear twice. Ignore conflicting or incomplete cards."""
    doc = html.fromstring(data.decode("utf-8"))
    cards = {}
    for link in doc.xpath("//main//a[@href][.//h3]"):
        titles = link.xpath(".//h3")
        dates = link.xpath(".//span[contains(@class,'__meta')]")
        leads = link.xpath(".//p[contains(@class,'__excerpt')]")
        if len(titles) != 1 or len(dates) != 1 or len(leads) != 1 or link.xpath(".//script|.//style"):
            continue
        try:
            url = canonical(urljoin(source.url, link.get("href")))
            if not url.startswith(source.url.rstrip("/") + "/"):
                continue
            day = date.fromisoformat(listing_date(text(dates[0]))).isoformat()
        except (ValueError, CollectionError):
            continue
        title, lead = text(titles[0]), text(leads[0])
        if lead and lead != title:
            cards.setdefault(url, set()).add((title, day, lead))
    return _unique_leads(cards)


def _unique_leads(cards) -> dict[tuple[str, str, str], str]:
    return {(url, title, day): _excerpt(lead) for url, values in cards.items()
            if len(values) == 1 for title, day, lead in values}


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
                          tags=tuple(tags), uid=post["_id"], **_lead_fields(post.get("summary"))))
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
        summary = _excerpt(card.summary)
        items.append(replace(card, summary=summary, full_lead=_full_lead(card.summary, summary),
                             content_hash=card.fingerprint))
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
            lead = clean(row.get("description"))
            item = Item(clean(row["title"]), urljoin(source.url, row["href"]),
                        date_text(row["date"]), lead[:280], full_lead=_full_lead(lead, lead[:280]))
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
            summary = summary.strip()
            reports.append(Item(clean(row["title"]), urljoin(source.url, row["url"]), listing_date(month.strip()),
                                summary[:280], full_lead=_full_lead(summary, summary[:280])))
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
                              tags=tags, uid=post["id"], **_lead_fields(post.get("description"))))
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


def _page_reference(payload: str, value: str):
    """Follow a reference such as $1f:0:props:posts:0, or return None if it leads nowhere."""
    match = re.fullmatch(r"\$([0-9a-f]+)((?::\w+)+)", value)
    row = match and re.search(rf"^{match[1]}:(.+)$", payload, re.MULTILINE)
    try:
        node = json.loads(row[1])
        for key in match[2][1:].split(":"):
            # React elements are serialized as ["$", type, key, props].
            if isinstance(node, list):
                key = 3 if key == "props" else int(key)
            node = node[key]
    except (TypeError, ValueError, LookupError):
        return None
    return node


def _blog_posts(document) -> list[dict]:
    """The pinned post has its own list, and the full list only refers back to it."""
    payload = next_payload(document)
    posts = []
    for group in next_data(document, "posts"):
        if not isinstance(group, list):
            continue
        group = [_page_reference(payload, post) if isinstance(post, str) else post for post in group]
        if not any(isinstance(post, dict) and post.get("collection") == "blog" for post in group):
            continue
        if not all(isinstance(post, dict) for post in group):
            raise CollectionError("开发者博客列表中有无法核对的文章引用")
        known = {post["cms_id"]: post for post in posts if "cms_id" in post}
        posts += [post for post in group if known.get(post.get("cms_id")) != post]
    return posts


def _meta_blog(source: Source, data: bytes) -> Page:
    document = html.fromstring(data.decode("utf-8"))
    posts = _blog_posts(document)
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
        items.append(Item(clean(post["title"]), url, when, tags=tuple(post["categories"]),
                          uid=str(post["cms_id"]), review=not when, **_lead_fields(post.get("description"))))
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


def meta_archive(source: Source, data: bytes, url: str, previous: str) -> Page:
    """The two Meta WordPress archives use different cards but the same page links."""
    document = html.fromstring(data.decode("utf-8"))
    if (document.xpath('//link[@rel="canonical"]/@href') != [url]
            or previous and document.xpath('//link[@rel="prev"]/@href') != [previous]):
        raise CollectionError("Meta 归档页地址或上一页不符")
    items = _news_cards(source, document) if source.id == "meta-news" else _engineering_cards(source, document)
    links = document.xpath('//link[@rel="next"]/@href')
    if not items or len(links) > 1:
        raise CollectionError("Meta 归档为空或下一页不唯一")
    return Page(items, links[0] if links else "")


def _news_cards(source: Source, document) -> list[Item]:
    if "tag-ai" not in document.xpath("string(//body/@class)").split():
        raise CollectionError("未核实 Meta 新闻的 AI 标签页")
    items = []
    for card in document.xpath('//div[@class="posts"]//article'):
        classes = card.get("class", "").split()
        links = card.xpath('.//h3//a[@rel="bookmark"][@href]')
        times = [t.get("datetime") for t in card.xpath(".//time") if "published" in t.get("class", "").split()]
        if ("tag-ai" not in classes or len(links) != 1 or not text(links[0])
                or len(times) != 1 or not times[0] or not datetime.fromisoformat(times[0]).tzinfo):
            raise CollectionError("Meta 新闻归档缺少 AI 标签、标题或发布时间")
        href = links[0].get("href")
        if not re.fullmatch(re.escape(source.url) + r"\d{4}/\d{2}/[^/?#]+/?", href):
            raise CollectionError("Meta 新闻归档的原文地址异常")
        labels = [c.partition("-")[2] for c in classes if c.startswith(("category-", "tag-"))]
        tags = ("AI", *(label for label in labels if is_changelog("", "", (label,))))
        items.append(Item(text(links[0]), href, date_text(times[0]), tags=tags))
    return items


def _engineering_cards(source: Source, document) -> list[Item]:
    items = []
    for card in document.xpath("//main//article"):
        links = card.xpath('.//*[@class="entry-title"]//a[@rel="bookmark"][@href]')
        category = card.xpath('.//a[@class="category"]')
        classes = card.get("class", "").split()
        labels = [c.partition("-")[2] for c in classes if c.startswith(("category-", "tag-"))]
        if (len(links) != 1 or not text(links[0]) or len(category) != 1 or not text(category[0])
                or not any(c.startswith("category-") for c in classes)):
            raise CollectionError("工程博客归档卡片缺少原文或分类")
        href = links[0].get("href")
        if not re.fullmatch(re.escape(source.url) + r"\d{4}/\d{2}/\d{2}/[^/?#]+/[^/?#]+/?", href):
            raise CollectionError("工程博客归档的原文地址异常")
        # The first card can omit its date. Do not infer it from the URL.
        times = card.xpath(".//time")
        published = listing_date(text(times[0])) if times else ""
        if times and (len(times) != 1 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", published)
                      or not href.startswith(source.url + published.replace("-", "/") + "/")):
            raise CollectionError("工程博客归档卡片日期不符")
        tags = [text(category[0])]
        tags.extend(tag for tag in (*source.include, *source.exclude) if tag.lower().replace(" ", "-") in labels)
        tags.extend(label for label in labels if is_changelog("", "", (label,)))
        items.append(Item(text(links[0]), href, published, tags=tuple(dict.fromkeys(tags))))
    return items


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
        digest = reference_hash = ""
        summary = first(row, selectors.summary)
        if source.rule == "anchored-log":
            if not row.get("id") or link != "#" + row.get("id") or link in anchors:
                raise CollectionError("更新小节锚点缺失、重复或与标题不一致")
            anchors.add(link)
            blocks = [title]
            references = []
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
                    # Preserve order: two report links may both be labelled "here".
                    # Only compare destinations on this page, never fetch the files.
                    for href in node.xpath("self::a/@href | .//a/@href"):
                        if href.strip():
                            try:
                                references.append(canonical(urljoin(source.url, href.strip())))
                            except (ValueError, CollectionError):
                                continue
            if len(blocks) == 1 or not summary:
                raise CollectionError("更新小节缺少说明")
            digest = sha256("\n".join(blocks).encode()).hexdigest()
            reference_hash = sha256("\n".join(references).encode()).hexdigest()
        in_section = (source.browser_section
                      and next(row.iterancestors(source.browser_section), None) is not None)
        target = extra if in_section else items
        target.append(Item(selectors.prefix + title, urljoin(source.listing_url or source.url, link),
                           published, summary[:280], tags, uid, review=source.review_only,
                           content_hash=digest, reference_hash=reference_hash,
                           full_lead=_full_lead(summary, summary[:280])))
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
