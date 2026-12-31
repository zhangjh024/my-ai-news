"""Read a news article the way an anonymous visitor sees it.

A site rule lists where the text may come from, tried in order:
- "jsonld": the articleBody the publisher puts in its own JSON-LD;
- an XPath: the visible paragraphs inside the article container;
- "generic": the element holding most of the page's long paragraphs.

Framework state blobs (__NEXT_DATA__ and the like) are never read. Some sites
keep text there that they only show to subscribers. Hidden elements are dropped
for the same reason.
"""

import copy
from dataclasses import dataclass
import json
import re
from urllib.parse import urljoin, urlsplit, urlunsplit

from lxml import etree, html

from .items import clean, date_text

FULL, OPENING, SUMMARY, TITLE_ONLY = "全文", "只有开头", "只有导语", "只有标题"
LEVELS = (FULL, OPENING, SUMMARY, TITLE_ONLY)
# Ignore only layout marks touching an ordinary space in publisher listings and quote alignment.
SPACE_MARK = re.compile(r"(?<= )[\u200b\u200c\u2060\ufeff]+|[\u200b\u200c\u2060\ufeff]+(?= )")

ARTICLE_TYPES = frozenset({
    "article", "newsarticle", "reportagenewsarticle", "analysisnewsarticle", "opinionnewsarticle",
    "backgroundnewsarticle", "reviewnewsarticle", "blogposting", "liveblogposting", "techarticle",
    "report", "scholarlyarticle",
})
_DROP = ("//script|//style|//noscript|//template|//svg|//nav|//footer|//aside|//form|//button"
         "|//figcaption|//iframe|//dialog|//*[@hidden]|//*[@aria-hidden='true']")
_BLOCKS = ("p", "h2", "h3", "h4", "blockquote", "li")
# Newsletter boxes, share prompts and credits sit inside many article containers.
_PROMO = re.compile(
    r"^(?:follow|sign up|subscribe|get (?:the|our)|join|read more|related|recommended|click here|"
    r"download|copyright|©|all rights reserved|by submitting|enter your email|share this|listen to|"
    r"watch:|photo:|image:|advertisement|you can also|we may earn|want more)|straight to your inbox|"
    r"newsletter|sign up for|add (?:us|bi) (?:as a preferred source|in google)", re.I)
_SOCIAL = ("x.com", "twitter.com", "bsky.app", "threads.net", "threads.com", "linkedin.com",
           "facebook.com", "instagram.com", "youtube.com", "tiktok.com", "reddit.com", "mastodon.social",
           "whatsapp.com", "pinterest.com", "flipboard.com", "news.google.com")


@dataclass(frozen=True)
class Article:
    url: str
    title: str
    dek: str = ""
    published: str = ""
    modified: str = ""
    section: str = ""
    keywords: tuple[str, ...] = ()
    authors: tuple[str, ...] = ()
    paragraphs: tuple[str, ...] = ()
    method: str = ""
    paid: bool | None = None
    declared_words: int | None = None
    links: tuple[str, ...] = ()
    level: str = TITLE_ONLY

    @property
    def body(self) -> str:
        return "\n\n".join(self.paragraphs)

    @property
    def words(self) -> int:
        return sum(len(p.split()) for p in self.paragraphs)


@dataclass(frozen=True)
class Listed:
    """One row from a listing: a feed item, a section page link or a Techmeme cluster."""
    url: str
    title: str
    summary: str = ""
    content: tuple[str, ...] = ()
    published: str = ""
    authors: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    outlet: str = ""
    related: tuple[tuple[str, str, str], ...] = ()  # (outlet, url, title)
    links: tuple[str, ...] = ()


def article_key(url: str) -> str:
    """News sites do not use the query string for article identity, only for tracking."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"不是网页地址：{url}")
    return urlunsplit(("https", parts.hostname.lower(), parts.path.rstrip("/") or "/", "", ""))


def decode(data: bytes) -> str:
    head = data[:4096]
    found = (re.search(rb"""<meta[^>]+charset=["']?([A-Za-z0-9_.:-]+)""", head, re.I)
             or re.search(rb"""<\?xml[^>]+encoding=["']([A-Za-z0-9_.:-]+)""", head, re.I))
    name = found.group(1).decode("ascii") if found else "utf-8"
    try:
        text = data.decode(name, "replace")
    except LookupError:
        text = data.decode("utf-8", "replace")
    return re.sub(r"^\s*<\?xml[^>]*\?>", "", text)


def _words(text: str) -> int:
    return len(text.split())


def _text(node) -> str:
    return clean("".join(node.itertext()))


def _str(value) -> str:
    return clean(value) if isinstance(value, str) else ""


def _json_ld(doc) -> list[dict]:
    found = []
    for raw in doc.xpath("//script[@type='application/ld+json']/text()"):
        try:
            data = json.loads(raw, strict=False)
        except ValueError:
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(reversed(node))
            elif isinstance(node, dict):
                found.append(node)
                for key in ("@graph", "mainEntity"):
                    if isinstance(node.get(key), (dict, list)):
                        stack.append(node[key])
    return found


def _kinds(node: dict) -> set[str]:
    kind = node.get("@type")
    return {k.casefold() for k in (kind if isinstance(kind, list) else [kind]) if isinstance(k, str)}


def _article_node(nodes: list[dict]) -> dict:
    best = {}
    for node in nodes:
        if _kinds(node) & ARTICLE_TYPES and (
                not best or _words(_raw_body(node)) > _words(_raw_body(best))):
            best = node
    return best


def _raw_body(node: dict) -> str:
    body = node.get("articleBody")
    return body if isinstance(body, str) else ""


def _names(value) -> tuple[str, ...]:
    values = value if isinstance(value, list) else [value]
    names = []
    for v in values:
        name = _str(v.get("name")) if isinstance(v, dict) else _str(v)
        if name and name not in names:
            names.append(name)
    return tuple(names)


def _keywords(value) -> tuple[str, ...]:
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        return ()
    out = []
    for v in value:
        word = _str(v)
        if word and word.casefold() not in {w.casefold() for w in out}:
            out.append(word)
    return tuple(out[:25])


def _section(value) -> str:
    if isinstance(value, list):
        return ", ".join(filter(None, map(_str, value)))
    return _str(value)


def _paid(node: dict) -> bool | None:
    value = node.get("isAccessibleForFree")
    if isinstance(value, bool):
        return not value
    if isinstance(value, str) and value.strip().casefold() in ("true", "false", "yes", "no"):
        return value.strip().casefold() in ("false", "no")
    return None


def _declared(node: dict) -> int | None:
    value = node.get("wordCount")
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, str) and value.strip().isdigit() and int(value) > 0:
        return int(value)
    return None


def _meta(doc, *names: str) -> str:
    for name in names:
        for value in doc.xpath("//meta[@property=$n or @name=$n or @itemprop=$n]/@content", n=name):
            if clean(value):
                return clean(value)
    return ""


def _news_tables(doc):
    """Keep data rows in reading order, including WordPress tables wrapped in a figure."""
    for table in doc.xpath("//table[not(ancestor::table)]"):
        rows = table.xpath("./tr|./thead/tr|./tbody/tr|./tfoot/tr")
        if (table.get("role") in ("presentation", "none") or table.xpath(".//table")
                or not table.xpath(".//th|./thead") or len(rows) < 2):
            continue
        # Move only the cells out of the figure, never the image caption. At this
        # point hidden, withheld, navigation and form elements have been removed.
        figures = list(table.iterancestors("figure"))
        anchor = figures[-1] if figures else table
        for row in rows:
            cells = [_text(c) for c in row.xpath("./th|./td")]
            if len(cells) >= 2 and any(cells):
                paragraph = html.Element("p")
                paragraph.text = " | ".join(cells)
                anchor.addprevious(paragraph)
        table.drop_tree()


def _visible(page, withheld: tuple[str, ...] = (), *, news_tables=False):
    doc = copy.deepcopy(page)
    for br in doc.iter("br"):
        br.tail = " " + (br.tail or "")
    for node in doc.xpath(_DROP + "".join(f"|{x}" for x in withheld)):
        if node is doc:  # A hidden fragment root cannot be detached from itself.
            return html.Element("html")
        if isinstance(node, etree._Element) and node.getparent() is not None:
            node.drop_tree()
    if news_tables:
        _news_tables(doc)
    for figure in doc.xpath("//figure"):
        if figure.getparent() is not None:
            figure.drop_tree()
    return doc


def _outermost(nodes: list) -> list:
    ids = {id(n) for n in nodes}
    return [n for n in nodes if not any(id(a) in ids for a in n.iterancestors())]


def _data_table(table, previous: str) -> str:
    """A paragraph of tab-separated rows, with its own header. Normal prose cannot contain tabs."""
    if table.get("role", "").strip().lower() in ("none", "presentation") or table.xpath(
            "ancestor::table | ancestor::li | ancestor::blockquote | .//table | .//*[@colspan or @rowspan]"
            " | .//p | .//li | .//blockquote | .//h2 | .//h3 | .//h4 | .//pre | ./thead/tr[2]"):
        return ""
    styles = table.xpath("ancestor-or-self::*/@style | .//*/@style")
    if any(re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", s, re.I) for s in styles):
        return ""
    rows = table.xpath("./thead/tr | ./tr | ./tbody/tr | ./tfoot/tr")
    if len(rows) < 2 or not rows[0].xpath("./th") or rows[0].xpath("./td") or any(
            row.xpath("./th[2]") for row in rows[1:]):
        return ""
    lines = [[_text(c) for c in row.xpath("./th | ./td")] for row in rows]
    if len(lines[0]) < 2 or any(len(row) != len(lines[0]) or not any(row) for row in lines):
        return ""
    caption = table.find("caption")
    label = _text(caption) if caption is not None else ""
    prefix = label + "\n" if label and label != previous else ""
    return prefix + "\n".join("\t".join(row) for row in lines)


def _blocks(nodes, *, tables, code=False):
    seen, previous = set(), ""
    tags = _BLOCKS + ("table",) if tables else _BLOCKS
    if code:
        tags += ("pre",)
    for node in nodes:
        for block in node.iter(*tags):
            if block.tag == "table":
                if table := _data_table(block, previous):
                    previous = table
                    yield "table", table
                continue
            if block.tag == "pre":
                snippet = block.find("./code")
                if (snippet is not None and len(block) == 1 and not block.xpath(
                        "ancestor::table|ancestor::li|ancestor::blockquote|.//code//*[not(self::span)]")):
                    value = "".join(snippet.itertext()).strip("\n")
                    if value.strip():
                        previous = value
                        yield "code", value
                continue
            if block.tag in ("li", "blockquote") and block.xpath(".//p|.//li"):
                continue  # Read the inner blocks on their own.
            text = _text(block)
            if not text or text in seen:
                continue
            count = _words(text)
            if (block.tag == "li" and count < 4) or (count < 45 and _PROMO.search(text)):
                continue
            linked = sum(len(_text(a)) for a in block.xpath(".//a"))
            if linked >= 0.9 * len(text) and (block.tag == "li" or count < 30):
                continue  # A list of related links, not part of the story.
            seen.add(text)
            previous = text
            yield "text", text


def paragraphs(nodes, *, tables=False) -> list[str]:
    return [text for _, text in _blocks(nodes, tables=tables)]


def feed_blocks(value: str, lead: str) -> tuple[tuple[str, str], ...]:
    """A verified listing can include the article itself. Keep only readable text, never markup."""
    if len(value) > 256 * 1024:
        return ()
    try:
        doc = html.fragment_fromstring(value, create_parent="article")
        for node in doc.xpath(".//*[@style]"):
            if re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", node.get("style"), re.I):
                node.drop_tree()
        doc = _visible(doc)
        blocks = tuple(_blocks([doc], tables=True, code=True))
    except (etree.LxmlError, ValueError):
        return ()
    prose = sum(len(t) for kind, t in blocks if kind == "text")
    return blocks if prose > max(200, len(lead)) else ()


def _split_body(body: str) -> list[str]:
    return [clean(p) for p in re.split(r"\n+", body) if clean(p)]


def _generic(doc):
    weight = {}
    blocks = [(p, len(_text(p))) for p in doc.iter("p")]
    blocks = [(p, n) for p, n in blocks if n >= 60]
    total = sum(n for _, n in blocks)
    for p, n in blocks:
        for parent in p.iterancestors():
            weight[parent] = weight.get(parent, 0) + n
    found = [node for node, w in weight.items() if w >= 0.8 * total and node.tag not in ("html", "body")]
    return max(found, key=lambda node: sum(1 for _ in node.iterancestors())) if found else None


def _links(nodes, base: str) -> tuple[str, ...]:
    host = (urlsplit(base).hostname or "").removeprefix("www.")
    out = []
    for node in nodes:
        for href in node.xpath(".//a/@href"):
            url = urljoin(base, href.strip())
            parts = urlsplit(url)
            other = (parts.hostname or "").lower().removeprefix("www.")
            if (parts.scheme not in ("http", "https") or not other or other == host
                    or other.endswith("." + host) or any(other == s or other.endswith("." + s) for s in _SOCIAL)):
                continue
            if url not in out:
                out.append(url)
    return tuple(out[:40])


_HIDDEN = "descendant-or-self::*[@hidden or @aria-hidden='true']"
_HIDDEN_STYLE = re.compile(
    r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\s*(?:!\s*important\s*)?(?:;|$)", re.I
)


def _news_page(data: bytes):
    """Apply the same inline visibility rules before reading, storing and comparing a news page."""
    page = html.fromstring(decode(data))
    for node in page.xpath("//*[@style]"):
        if _HIDDEN_STYLE.search(node.get("style")):
            node.set("aria-hidden", "true")
    return page


def _size(block) -> int:
    """A stored copy keeps only the size of withheld text, in data-hidden-words."""
    size = block.get("data-hidden-words")
    return int(size) if size and size.isdigit() else sum(_words(_text(p)) for p in block.iter("p"))


def _withheld(page, withheld: tuple[str, ...]) -> list:
    found = []
    for rule in withheld:
        found += [n for n in page.xpath(rule) if isinstance(n, etree._Element)]
    return _outermost(found)


def trim(data: bytes, withheld: tuple[str, ...] = ()) -> bytes:
    """What extraction reads: visible markup, meta tags and JSON-LD.

    Scripts other than JSON-LD and styles are dropped. Hidden text, and the parts a
    site rule names as withheld from anonymous visitors, are replaced by their word
    count, so a stored copy never holds what the site does not show.
    """
    page = _news_page(data)
    for node in page.xpath("//script[not(@type='application/ld+json')]|//style|//noscript|//template|//svg"
                           "|//link[@rel!='canonical']|//comment()"):
        if node.getparent() is not None:
            node.drop_tree()
    for node in _outermost(page.xpath("//*[@hidden or @aria-hidden='true']") + _withheld(page, withheld)):
        size = _size(node)
        for child in list(node):
            node.remove(child)
        node.text = None
        node.set("aria-hidden", "true")
        node.set("data-hidden-words", str(size))
    return html.tostring(page, encoding="utf-8", doctype="<!doctype html>")


def level_of(words: int, *, dek: str = "", paid: bool | None = None, declared: int | None = None,
             teaser: bool = False) -> str:
    if words == 0:
        return SUMMARY if dek else TITLE_ONLY
    if teaser or (declared and words < 0.85 * declared) or (paid and words < 150) or words < 60:
        return OPENING
    return FULL


def _listed_heading(doc, listed: str) -> str:
    """A heading can precede the article inside main. Reject lists and ambiguous headings."""
    mains, articles, headings = (doc.xpath(path) for path in ("//main", "//article", "//h1"))
    if len(mains) != 1 or len(articles) != 1 or len(headings) != 1:
        return ""
    main, heading = mains[0], headings[0]
    if main not in heading.iterancestors() or main not in articles[0].iterancestors():
        return ""
    if heading.xpath("preceding::article"):
        return ""
    styles = heading.xpath("ancestor-or-self::*/@style | .//*/@style")
    if any(re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", s, re.I) for s in styles):
        return ""
    shown = _text(heading)
    return shown if shown == clean(listed) else ""


def read_page(data: bytes, url: str, methods: tuple[str, ...], *, teaser: bool = False,
              withheld: tuple[str, ...] = (), min_words: int = 80, news_tables: bool = False,
              listed_title: str = "", official_tables: bool = False) -> Article:
    page = _news_page(data) if news_tables else html.fromstring(decode(data))
    node = _article_node(_json_ld(page))
    doc = _visible(page, withheld, news_tables=news_tables)
    tried = []
    with_tables = []
    link_nodes = []
    hidden = {}
    for method in methods:
        if method == "jsonld":
            found = _split_body(_raw_body(node))
        elif method == "generic":
            container = _generic(doc)
            found = paragraphs([container]) if container is not None else []
            link_nodes = link_nodes or ([container] if container is not None else [])
        else:
            matched = [n for n in doc.xpath(method) if isinstance(n, etree._Element)]
            matched = _outermost(matched)
            if official_tables and method == "//article":
                with_tables = paragraphs(matched, tables=True)
                found = [block for block in with_tables if "\t" not in block]
            else:
                found = paragraphs(matched)
            link_nodes = link_nodes or matched
            raw = _outermost([n for n in page.xpath(method) if isinstance(n, etree._Element)])
            hidden[method] = [h for n in raw for h in n.xpath(_HIDDEN)]
        tried.append((method, found))
    count = lambda pair: sum(_words(p) for p in pair[1])  # noqa: E731
    chosen = next((pair for pair in tried if count(pair) >= min_words), None)
    if chosen is None and tried:
        chosen = max(tried, key=count)
    method, found = chosen if chosen and count(chosen) else ("", [])
    canonical = (page.xpath("//link[@rel='canonical']/@href") or [""])[0].strip()
    title = (_str(node.get("headline")) or _meta(page, "og:title", "twitter:title")
             or clean("".join(page.xpath("//title//text()"))))
    # Some official sites shorten the title in metadata. Never trust the listing alone.
    if (listed_title and listed_title != title and method == "//article" and urlsplit(url).path.strip("/")
            and page.xpath("//head/link[@rel='canonical']/@href") == [url]):
        title = _listed_heading(doc, listed_title) or title
    dek = _meta(page, "og:description", "description", "twitter:description") or _str(node.get("description"))
    paid = _paid(node)
    declared = _declared(node)
    words = sum(_words(p) for p in found)
    concealed = sum(_size(n) for n in _outermost(hidden.get(method, []) + _withheld(page, withheld)))
    gated = concealed >= 50 and concealed >= 0.3 * (words + concealed)
    # Choose and assess the article on prose alone, as before.
    if method == "//article" and with_tables:
        found = with_tables
    return Article(
        url=urljoin(url, canonical) if canonical else url,
        title=title,
        dek=dek,
        published=date_text(_str(node.get("datePublished")) or _meta(
            page, "article:published_time", "parsely-pub-date", "publish-date", "pubdate", "date")),
        modified=date_text(_str(node.get("dateModified")) or _meta(page, "article:modified_time")),
        section=_section(node.get("articleSection")) or _meta(page, "article:section", "parsely-section"),
        keywords=_keywords(node.get("keywords")) or _keywords(_meta(page, "news_keywords", "keywords")),
        authors=_names(node.get("author")) or _names(_meta(page, "author", "parsely-author")),
        paragraphs=tuple(found),
        method=method,
        paid=paid,
        declared_words=declared,
        links=_links(link_nodes, url),
        level=level_of(words, dek=dek, paid=paid, declared=declared,
                       teaser=(teaser and paid is not False) or gated),
    )


def _plain(fragment: str) -> list[str]:
    if not fragment.strip():
        return []
    if "<" not in fragment:
        return _split_body(fragment)
    try:
        doc = html.fromstring(f"<div>{fragment}</div>")
    except (etree.ParserError, ValueError):
        return _split_body(re.sub(r"<[^>]+>", " ", fragment))
    whole = _text(doc)
    return (paragraphs([doc]) or [whole]) if whole else []


def read_feed(data: bytes) -> list[Listed]:
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True, recover=True)
    root = etree.fromstring(data, parser)
    if root is None:
        raise ValueError("订阅内容无法解析")
    atom = "{http://www.w3.org/2005/Atom}"
    rss1 = "{http://purl.org/rss/1.0/}"
    out = []
    for item in root.iter("item", atom + "entry", rss1 + "item"):
        def first(*tags):
            for tag in tags:
                node = item.find(tag)
                if node is not None:
                    return node
            return None

        title = first("title", atom + "title", rss1 + "title")
        link = None
        for node in item.findall(atom + "link"):
            if node.get("rel", "alternate") == "alternate":
                link = node.get("href")
                break
        if link is None:
            node = first("link", rss1 + "link", "guid")
            link = (node.text or "") if node is not None else ""
        summary = first("description", atom + "summary", rss1 + "description")
        content = first("{http://purl.org/rss/1.0/modules/content/}encoded", atom + "content")
        when = first("pubDate", atom + "published", atom + "updated", "{http://purl.org/dc/elements/1.1/}date")
        authors = [clean("".join(n.itertext())) for n in item.findall("{http://purl.org/dc/elements/1.1/}creator")]
        authors += [clean(n.findtext(atom + "name") or "") for n in item.findall(atom + "author")]
        tags = [clean(n.text or n.get("term") or "") for n in item.findall("category") + item.findall(atom + "category")]
        text = lambda n: "".join(n.itertext()) if n is not None else ""  # noqa: E731
        link = (link or "").strip()
        if not link or title is None:
            continue
        links = ()
        if "<" in text(content):
            try:
                links = _links([html.fromstring(f"<div>{text(content)}</div>")], link)
            except (etree.ParserError, ValueError):
                pass
        out.append(Listed(
            url=link,
            title=clean(" ".join(_plain(text(title))) or text(title)),
            summary=" ".join(_plain(text(summary))),
            content=tuple(_plain(text(content))),
            published=date_text(clean(text(when))),
            authors=tuple(dict.fromkeys(a for a in authors if a)),
            tags=tuple(dict.fromkeys(t for t in tags if t)),
            links=links,
        ))
    return out


def navigation_label(title: str, key: str) -> bool:
    """Some image links use the article's entire path as an accessibility label."""
    return title.startswith("Go to /") and title.removeprefix("Go to ").rstrip("/") == urlsplit(key).path.rstrip("/")


def read_listing(data: bytes, base: str, pattern: str, hosts: tuple[str, ...]) -> list[Listed]:
    """Keep the longest headline per address. A navigation label is only a last resort."""
    doc = html.fromstring(decode(data))
    rule = re.compile(pattern)
    titles: dict[str, str] = {}
    for anchor in doc.xpath("//a[@href]"):
        url = urljoin(base, anchor.get("href").strip())
        parts = urlsplit(url)
        if parts.hostname not in hosts or not rule.search(parts.path):
            continue
        key = article_key(url)
        title = _text(anchor) or clean(anchor.get("aria-label"))
        old = titles.setdefault(key, "")
        if not 15 <= len(title) < 400:
            continue
        if not old or (not navigation_label(title, key), len(title)) > (not navigation_label(old, key), len(old)):
            titles[key] = title
    return [Listed(url, title) for url, title in titles.items() if title]


def read_techmeme(data: bytes, base: str = "https://www.techmeme.com/") -> list[Listed]:
    """One row per cluster: lead link, Techmeme's headline, the quoted opening and other coverage."""
    doc = html.fromstring(decode(data))
    out = []
    for cluster in doc.xpath("//div[contains(concat(' ',@class,' '),' clus ')]"):
        heads = cluster.xpath(".//a[contains(concat(' ',@class,' '),' ourh ')][@href]")
        if not heads:
            continue
        lead = heads[0]
        headline = _text(lead)
        box = lead.xpath("ancestor::div[contains(concat(' ',@class,' '),' ii ')][1]")
        block = _text(box[0]) if box else ""
        snippet = block.split(headline, 1)[1].strip(" —-–") if headline and headline in block else ""
        cite = cluster.xpath(".//cite")
        outlet = _text(cite[0]).split("/")[-1].strip().rstrip(":").strip() if cite else ""
        lead_url = urljoin(base, lead.get("href"))
        seen, related = {article_key(lead_url)}, []

        def add(name, href, title):
            url = urljoin(base, href)
            host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
            if not host or host.endswith("techmeme.com") or any(host == s or host.endswith("." + s) for s in _SOCIAL):
                return
            key = article_key(url)
            if key not in seen:
                seen.add(key)
                related.append((name, url, title))

        for anchor in heads[1:]:
            add("", anchor.get("href"), _text(anchor))
        for row in cluster.xpath(".//div[contains(concat(' ',@class,' '),' di ')]"):
            links = [a for a in row.xpath(".//a[@href]") if not a.xpath("ancestor::cite")]
            name = row.xpath(".//cite")
            if links:
                add(_text(name[0]).split("/")[-1].strip().rstrip(":") if name else "",
                    links[0].get("href"), _text(links[0]))
        for anchor in cluster.xpath(".//span[contains(concat(' ',@class,' '),' bls ')]//a[@href]"):
            add(_text(anchor), anchor.get("href"), "")
        out.append(Listed(lead_url, headline, summary=snippet, outlet=outlet, related=tuple(related)))
    return out
