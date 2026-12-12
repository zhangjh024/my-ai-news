"""Read listings only. No embedded instructions or linked code are executed."""

import re
from urllib.parse import urljoin

from lxml import etree, html

from .catalog import Source
from .http import CollectionError
from .items import Item, Page, clean, date_text


def snippet(value: str) -> str:
    if not value:
        return ""
    if "<" in value or "&" in value:
        try:
            fragment = html.fragment_fromstring(value, create_parent=True)
            for node in fragment.xpath(".//script | .//style"):
                node.drop_tree()
            value = " ".join(fragment.itertext())
        except etree.ParserError:
            return ""
    text = clean(value)
    return text[:280] + ("…" if len(text) > 280 else "")


def _feed(source: Source, data: bytes) -> Page:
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
        published = date_text(field("pubDate") or field("published") or field("date"))
        summary = snippet(field("description") or field("summary") or field("encoded") or field("content"))
        items.append(Item(title, url, published, summary, tags, uid))
    nxt = root.find(".//{*}link[@rel='next']")
    return Page(items, nxt.get("href", "") if nxt is not None else "")


def read_page(source: Source, data: bytes) -> Page:
    if source.rule == "feed":
        return _feed(source, data)
    raise CollectionError("未接入")
