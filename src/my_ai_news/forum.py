"""Check public Google AI forum topics against their original posting dates."""

from datetime import timezone
from email.utils import parsedate_to_datetime
import re
from urllib.parse import urlsplit

from lxml import etree, html

from .catalog import is_changelog
from .discussions import FORUMS, Topic, _collect_link
from .http import CollectionError
from .items import clean
from .readers import text

ORIGIN = FORUMS["google"][0]
LATEST = ORIGIN + "/latest"


def _number(url):
    match = re.fullmatch(re.escape(ORIGIN) + r"/t/[a-zA-Z0-9_%~-]+/([1-9][0-9]*)", url)
    if not match:
        raise CollectionError("论坛主题地址或编号异常")
    return int(match[1])


def _cards(data):
    page = html.fromstring(data.decode("utf-8"))
    if (page.xpath("//link[@rel='canonical']/@href") != [LATEST]
            or LATEST + ".rss" not in page.xpath("//link[@rel='alternate'][@type='application/rss+xml']/@href")):
        raise CollectionError("论坛首页或新帖订阅入口与预期不符")
    cards = {}
    for pos, row in enumerate(page.xpath("//tr[@class='topic-list-item']"), 1):
        a, = row.xpath(".//a[@itemprop='url'][@href]")
        category, = row.xpath(".//span[@class='category-name']")
        count, = row.xpath(".//td[@class='replies']/span")
        url = a.get("href")
        tid = _number(url)
        if (tid in cards or not text(a) or not text(category) or not text(count).isdecimal()
                or row.xpath(".//meta[@itemprop='position']/@content") != [str(pos)]):
            raise CollectionError("论坛主题重复、缺标题或分类、位置或回复计数异常")
        cards[tid] = (url, text(a), text(category), int(text(count)))
    if not cards:
        raise CollectionError("论坛主题列表为空")
    return cards


def _references(description):
    # Retain literal GitHub anchors, never the author's text or links in quotes.
    body = html.fragment_fromstring(description, create_parent=True)
    groups = {}
    for link in body.xpath(".//a[not(ancestor::blockquote or ancestor::aside)]/@href"):
        _collect_link(groups, link, "主帖正文")
    return [dict(repo=repo, kind=kind, url=url)
            for repo, links in groups.items() for kind, url in links if not is_changelog("", url)]


def latest(client):
    """The HTML activity column can date a reply. Use only verified feed dates."""
    try:
        cards = _cards(client.get(LATEST, follow=False))
        parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
        root = etree.fromstring(client.get(LATEST + ".rss", follow=False), parser)
        if (root.getroottree().docinfo.doctype or root.tag != "rss" or len(root.findall("channel")) != 1
                or root.findtext("channel/link") != LATEST):
            raise CollectionError("论坛订阅不属于当前主题列表")
        topics, seen = [], set()
        for node in root.findall("channel/item"):
            url, title = clean(node.findtext("link")), clean(node.findtext("title"))
            tid = _number(url)
            category = clean(node.findtext("category"))
            source, = node.findall("source")
            stamp = parsedate_to_datetime(clean(node.findtext("pubDate")))
            if (not stamp.tzinfo or not title or not category or tid in seen
                    or node.findtext("guid") != f"{urlsplit(ORIGIN).hostname}-topic-{tid}"
                    or source.get("url") != url + ".rss" or clean(source.text) != title):
                raise CollectionError("论坛订阅的编号、原帖、标题或时间无法核实")
            seen.add(tid)
            if tid not in cards or cards[tid][:3] != (url, title, category):
                continue
            if is_changelog(title, url, (category,)):
                continue
            topics.append(Topic(tid, title, url, stamp.astimezone(timezone.utc), cards[tid][3], category,
                                _references(node.findtext("description") or "")))
        if not topics:
            raise CollectionError("论坛列表与新帖订阅没有可核实的共同主题")
        return topics, len(cards), len(seen)
    except (ValueError, TypeError, OverflowError, etree.LxmlError) as exc:
        raise CollectionError("没能核实论坛主题列表、订阅结构或时间") from exc
