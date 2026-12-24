"""Public topics of the Google AI and Grok developer forums, dated by their original posts."""

from datetime import timezone
from email.utils import parsedate_to_datetime
import re
from urllib.parse import urlsplit

from lxml import etree, html

from .catalog import is_changelog
from .discussions import FORUMS, Topic, _collect_link
from .http import CollectionError
from .items import clean
from .readers import post_text, text

ORIGIN = FORUMS["google"][0]
LATEST = ORIGIN + "/latest"
GROK = FORUMS["grok"][0]
# Category feeds kept on the Grok forum, with the parent name the forum shows.
# Support, Ideas, Account & Billing and Meta are left out: mostly personal bug
# reports, feature wishes and account issues.
GROK_CATEGORIES = {
    "announcements/11": "Announcements",
    "general/4": "Discussions",
    "guides/20": "Guides",
    "showcase/9": "Showcase",
}
_GROK_SKIP = {"Extension Verification"}  # publishers asking to verify an extension, not projects
_FOOTER = re.compile(r"<small>([1-9][0-9]*) posts? - ([1-9][0-9]*) participants?</small>")


def _number(url, origin=ORIGIN):
    match = re.fullmatch(re.escape(origin) + r"/t/[a-zA-Z0-9_%~-]+/([1-9][0-9]*)", url)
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


def _post(description, url):
    """The first post as its feed carries it, without the reply count and link Discourse adds below it."""
    body = html.fragment_fromstring(description, create_parent=True)
    for line in body.xpath("./p[small or a]"):
        words = clean(line.text_content())
        if (re.fullmatch(r"[1-9][0-9]* posts? - [1-9][0-9]* participants?", words)
                or (words == "Read full topic" and line.xpath("./a/@href") == [url])):
            line.drop_tree()
    return post_text(body)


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
            description = node.findtext("description") or ""
            topics.append(Topic(tid, title, url, stamp.astimezone(timezone.utc), cards[tid][3], category,
                                _references(description), _post(description, url)))
        if not topics:
            raise CollectionError("论坛列表与新帖订阅没有可核实的共同主题")
        # Every topic the feed showed goes back too. Only part of them is kept, and whether the list
        # turned over since the last reading can only be told from all of it.
        return topics, len(cards), sorted(seen)
    except (ValueError, TypeError, OverflowError, etree.LxmlError) as exc:
        raise CollectionError("没能核实论坛主题列表、订阅结构或时间") from exc


def _grok_category(client, path, parent, parser):
    page = f"{GROK}/c/{path}"
    root = etree.fromstring(client.get(page + ".rss", follow=False), parser)
    if (root.getroottree().docinfo.doctype or root.tag != "rss" or len(root.findall("channel")) != 1
            or root.findtext("channel/link") != page):
        raise CollectionError("论坛栏目订阅不属于预期的栏目")
    topics, seen, previous = [], 0, None
    for node in root.findall("channel/item"):
        url, title = clean(node.findtext("link")), clean(node.findtext("title"))
        tid = _number(url, GROK)
        category = clean(node.findtext("category"))
        source, = node.findall("source")
        stamp = parsedate_to_datetime(clean(node.findtext("pubDate")))
        description = node.findtext("description") or ""
        footer = _FOOTER.findall(description)
        if (not stamp.tzinfo or not title or not category or len(footer) != 1
                or node.findtext("guid") != f"{urlsplit(GROK).hostname}-topic-{tid}"
                or source.get("url") != url + ".rss" or clean(source.text) != title):
            raise CollectionError("论坛订阅的编号、原帖、标题、帖数或时间无法核实")
        if previous and stamp > previous:
            raise CollectionError("栏目订阅没有按发帖时间倒序")
        previous, seen = stamp, seen + 1
        if category in _GROK_SKIP or is_changelog(title, url, (category,)):
            continue
        name = parent if category == parent else f"{parent} / {category}"
        topics.append(Topic(tid, title, url, stamp.astimezone(timezone.utc), int(footer[0][0]) - 1, name,
                            _references(description), _post(description, url)))
    return topics, seen


def grok(client):
    """New topics in the categories worth reading. Each category feed lists its newest topics."""
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    try:
        topics, counts = {}, {}
        for path, parent in GROK_CATEGORIES.items():
            found, seen = _grok_category(client, path, parent, parser)
            for topic in found:
                if topic.id in topics:
                    raise CollectionError("同一主题出现在两个栏目")
                topics[topic.id] = topic
            counts[parent] = (seen, len(found))
        if not topics:
            raise CollectionError("四个栏目订阅里没有可核实的主题")
        return list(topics.values()), counts
    except (ValueError, TypeError, OverflowError, etree.LxmlError) as exc:
        raise CollectionError("没能核实 Grok 论坛的栏目订阅、结构或时间") from exc
