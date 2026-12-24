"""Public Jike topic cards. Never follow user links or store profiles."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re

from lxml import etree, html

from .catalog import ROOT, is_changelog
from .http import CollectionError
from .items import clean
from .readers import text

LIST = ROOT / "docs/sources/communities/communities.md"
_TOPIC = re.compile(r"https://m\.okjike\.com/topics/([a-f0-9]{24})")


def circles(names):
    rows = [line.split("|") for line in LIST.read_text(encoding="utf-8").splitlines() if line.startswith("|")]
    selected = {}
    for name in names:
        urls = [r[2].strip() for r in rows if len(r) >= 4 and r[1].strip() == name]
        if len(urls) != 1 or not _TOPIC.fullmatch(urls[0]):
            raise CollectionError("没有唯一匹配的即刻圈子，请核对社区清单中的全名")
        selected[name] = urls[0]
    return selected


def listed() -> list[str]:
    """Every circle the community list names, in its order."""
    rows = [line.split("|") for line in LIST.read_text(encoding="utf-8").splitlines() if line.startswith("|")]
    return list(dict.fromkeys(r[1].strip() for r in rows if len(r) >= 4 and _TOPIC.fullmatch(r[2].strip())))


@dataclass(frozen=True)
class Post:
    uid: str
    excerpt: str
    published: str
    likes: int
    comments: int
    body: str


def _visible(card, keyword):
    node, = card.xpath('.//*[contains(concat(" ", normalize-space(@class), " "), $key)]',
                       key=f" {keyword} ")
    return text(node)


def _post(card, row, topic):
    uid = row["id"]
    if (row["type"] != "ORIGINAL_POST" or row["topic"]["id"] != topic["id"]
            or row["topic"]["content"] != topic["content"] or not re.fullmatch("[a-f0-9]{24}", uid)
            or row["status"] != "NORMAL" or row.get("isSuppressed")):
        raise CollectionError("即刻帖子编号、圈子或公开状态异常")
    stamp = datetime.fromisoformat(row["createdAt"])
    if stamp.tzinfo is None:
        raise CollectionError("即刻帖子时间缺少时区")
    likes, comments = row["likeCount"], row["commentCount"]
    for kind, number in (("like", likes), ("comment", comments)):
        if type(number) is not int or number < 0 or _visible(card, kind + "-count") != str(number):
            raise CollectionError("即刻可见互动计数与帖子数据不符")
    if row.get("audio") or row.get("video"):
        return uid, None
    # Compare the rendered link labels with the page, but keep the author's
    # original URLs and paragraph breaks in the archived text.
    body = row["content"]
    content = body
    for link in row["urlsInText"]:
        content = content.replace(link["originalUrl"], link["title"])
    if not content.strip():
        return uid, None
    visible = _visible(card, "text")
    if "".join(content.split()) != "".join(visible.split()):
        raise CollectionError("即刻可见正文与帖子数据不符")
    linked = row.get("linkInfo") or {}
    if linked and is_changelog(linked.get("title", ""), linked.get("linkUrl", "")):
        return uid, None
    # Topic cards have no title. Only the heading used in lists is shortened.
    excerpt = clean(content)
    if len(excerpt) > 100:
        excerpt = excerpt[:100] + "…"
    return uid, Post(uid, excerpt, stamp.astimezone(timezone.utc).isoformat(), likes, comments, body)


def listing(data, name, url):
    try:
        doc = html.fromstring(data.decode("utf-8"))
        payload, = doc.xpath('//script[@id="__NEXT_DATA__" and @type="application/json"]/text()')
        state = json.loads(payload)
        props = state["props"]["pageProps"]
        topic = props["topic"]
        heading, = doc.xpath("//h1")
        if (state["page"] != "/topics/[id]" or state["query"]["id"] != topic["id"]
                or topic["id"] != _TOPIC.fullmatch(url)[1] or topic["type"] != "TOPIC"
                or topic["isValid"] is not True or topic["content"] != name or text(heading) != name):
            raise CollectionError("即刻圈子名或编号不符")
        cards = doc.xpath("//li")
        if not cards or len(cards) != len(props["posts"]):
            raise CollectionError("即刻可见卡片为空或与页面数据数量不符")
        seen, posts = set(), []
        for card, row in zip(cards, props["posts"]):
            uid, post = _post(card, row, topic)
            if uid in seen:
                raise CollectionError("即刻帖子编号重复")
            seen.add(uid)
            if post:
                posts.append(post)
        return posts, len(cards)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, RecursionError, etree.LxmlError) as exc:
        raise CollectionError("无法核对即刻圈子页面结构") from exc
