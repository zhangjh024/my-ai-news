"""Read attribution signals on the public blog index, without inferring ownership."""

from dataclasses import dataclass
from datetime import date
import json
import re

from lxml import etree, html

from .catalog import is_changelog
from .http import Client, CollectionError
from .readers import listing_date, text
from .report import _safe

_SITE = "https://huggingface.co"
_PATH = re.compile(r"/blog/(?:[\w-][\w.-]*/)?[\w-][\w.-]*", re.ASCII)


@dataclass(frozen=True)
class Article:
    title: str
    url: str
    day: str
    byline: str
    all_hf: bool


def _byline(row, card) -> tuple[str, bool]:
    authors = row.get("authorsData") or []
    names = [a.get("name") for a in authors]
    # The card displays only the first few avatars. Require all visible
    # identifiers to agree before looking at the remaining authors.
    visible = card.xpath(".//*[@title]/@title")
    if (not visible or names[:4] != visible or not all(names)
            or len(set(names)) != len(names)):
        return "署名未核实", False
    if len(authors) == 1 and authors[0].get("type") == "org":
        return "机构署名 · " + names[0], False
    if (type(row.get("numCoauthors")) is not int or row["numCoauthors"] != len(authors) - 1
            or any(a.get("type") != "user" or type(a.get("isHf")) is not bool for a in authors)):
        return "作者标记未核实", False
    count = sum(a["isHf"] for a in authors)
    mixed = " · 混合署名" if 0 < count < len(authors) else ""
    return f"有 HF 标记的作者 {count} / {len(authors)}{mixed}", count == len(authors)


def _list(data: bytes) -> list[Article]:
    doc = html.fromstring(data.decode("utf-8"))
    section, = doc.xpath('//*[@data-target="Articles"]')
    index = json.loads(section.get("data-props"))
    rows = index["allBlogs"]
    cards = section.xpath(".//a[.//h2]")
    if (index["url"] != "/blog" or index["pageIndex"] != 0 or index["lang"] != "en"
            or index["query"] or not rows or len(rows) != len(cards)
            or len(rows) != min(index["numTotalItems"], index["numItemsPerPage"])):
        raise CollectionError("博客首页范围或卡片数量不符")
    seen, posts = set(), []
    for card, row in zip(cards, rows, strict=True):
        path = row["url"]
        heading, = card.xpath(".//h2")
        stamp, = card.xpath(".//span[@class='whitespace-nowrap']")
        day = date.fromisoformat(listing_date(text(stamp))).isoformat()
        title = text(heading)
        if (not _PATH.fullmatch(path) or path in seen or path != card.get("href")
                or not title or title != row["title"] or day != row["publishedAt"][:10]):
            raise CollectionError("博客卡片重复或与网页里的文章信息不符")
        seen.add(path)
        if row.get("isHFChangelog") or is_changelog(title, path, row.get("tags") or ()):
            continue
        posts.append(Article(title, _SITE + path, day, *_byline(row, card)))
    return posts


def articles(client: Client) -> list[Article]:
    raw = client.get(_SITE + "/blog")
    try:
        return _list(raw)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError, etree.LxmlError) as exc:
        raise CollectionError("博客主列表的标题、日期或署名结构没能核实") from exc


def check(client: Client) -> str:
    lines = []
    for post in articles(client):
        lines.extend([f"- [{_safe(post.title)}]({post.url})", f"  - {post.day} · {_safe(post.byline)}"])
    return "\n".join(["# Hugging Face 博客署名核对", "",
                      "只看英文首页主列表。HF 标记来自网页的 isHf，不能据此认定机构正式发稿。",
                      "机构卡片可能代表多位作者。结果仅供复核，不进入日报。", "", *lines]) + "\n"
