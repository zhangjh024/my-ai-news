"""Public topics of the Google AI and Grok developer forums, dated by their original posts."""

from dataclasses import replace
from datetime import timezone
from email.utils import parsedate_to_datetime
import json
import re
from urllib.parse import urlsplit

from lxml import etree, html

from .catalog import is_changelog
from .discussions import FORUMS, Topic, _collect_link
from .http import CollectionError
from .items import clean
from .readers import post_text

ORIGIN = FORUMS["google"][0]
# Most new topics on the Google forum ask for help with one account, one bill or one error. What many people run
# into gathers likes, so only the ranking of the last seven days is read, and only the topics over this line kept.
# The forum counts the likes of a whole topic, replies included. Few first posts get that many of their own.
MIN_LIKES = 20
_WEEK = "per_page=50&period=weekly"
HOT = f"{ORIGIN}/top?{_WEEK}"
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


def _number(url, origin):
    match = re.fullmatch(re.escape(origin) + r"/t/[a-zA-Z0-9_%~-]+/([1-9][0-9]*)", url)
    if not match:
        raise CollectionError("论坛主题地址或编号异常")
    return int(match[1])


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


def _entries(client, address, page):
    """What a feed lists, once it is known to be the feed of that page and nothing else."""
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    root = etree.fromstring(client.get(address, follow=False), parser)
    if (root.getroottree().docinfo.doctype or root.tag != "rss" or len(root.findall("channel")) != 1
            or root.findtext("channel/link") != page):
        raise CollectionError("论坛订阅不属于预期的列表")
    return root.findall("channel/item")


def _topic(node, origin):
    """One feed entry, once its number, address, title, time and post count hold together."""
    url, title = clean(node.findtext("link")), clean(node.findtext("title"))
    tid = _number(url, origin)
    category = clean(node.findtext("category"))
    source, = node.findall("source")
    stamp = parsedate_to_datetime(clean(node.findtext("pubDate")))
    description = node.findtext("description") or ""
    footer = _FOOTER.findall(description)
    if (not stamp.tzinfo or not title or not category or len(footer) != 1
            or node.findtext("guid") != f"{urlsplit(origin).hostname}-topic-{tid}"
            or source.get("url") != url + ".rss" or clean(source.text) != title):
        raise CollectionError("论坛订阅的编号、原帖、标题、帖数或时间无法核实")
    return Topic(tid, title, url, stamp.astimezone(timezone.utc), int(footer[0][0]) - 1, category,
                 _references(description), _post(description, url))


def _likes(data):
    """How many likes each topic of the weekly ranking has."""
    ranking = json.loads(data)["topic_list"]
    likes = {row["id"]: row["like_count"] for row in ranking["topics"]}
    if (ranking["for_period"] != "weekly" or not likes or len(likes) != len(ranking["topics"])
            or not all(type(n) is int and n >= 0 for pair in likes.items() for n in pair)):
        raise CollectionError("论坛热门榜是空的、不是近 7 天的，或者编号和赞数无法核实")
    return likes


def hot(client):
    """Google topics over the line, the likes of everything ranked, and the numbers of those that could not be read.

    The ranking has the likes and its feed has the posts. A topic stays there for a week, so one that the feed
    lacks or garbles is handed back by number. It must not keep the others out for just as long.
    """
    try:
        likes = _likes(client.get(f"{ORIGIN}/top.json?{_WEEK}", follow=False))
        wanted = {tid for tid, count in likes.items() if count >= MIN_LIKES}
        topics = {}
        for node in _entries(client, f"{ORIGIN}/top.rss?{_WEEK}", HOT) if wanted else ():
            try:
                topic = _topic(node, ORIGIN)
            except (CollectionError, ValueError, TypeError, OverflowError, etree.LxmlError):
                continue
            if topic.id in topics:
                raise CollectionError("同一主题在热门榜的订阅里出现两次")
            if topic.id in wanted:
                topics[topic.id] = topic
        return list(topics.values()), likes, sorted(wanted - topics.keys())
    except (KeyError, ValueError, TypeError, OverflowError, etree.LxmlError) as exc:
        raise CollectionError("没能核实论坛的周热门榜或它的订阅") from exc


def _grok_category(client, path, parent):
    page = f"{GROK}/c/{path}"
    nodes = _entries(client, page + ".rss", page)
    topics, previous = [], None
    for node in nodes:
        topic = _topic(node, GROK)
        if previous and topic.created > previous:
            raise CollectionError("栏目订阅没有按发帖时间倒序")
        previous = topic.created
        if topic.node in _GROK_SKIP or is_changelog(topic.title, topic.url, (topic.node,)):
            continue
        topics.append(topic if topic.node == parent else replace(topic, node=f"{parent} / {topic.node}"))
    return topics, len(nodes)


def grok(client):
    """New topics in the categories worth reading. Each category feed lists its newest topics."""
    try:
        topics, counts = {}, {}
        for path, parent in GROK_CATEGORIES.items():
            found, seen = _grok_category(client, path, parent)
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
