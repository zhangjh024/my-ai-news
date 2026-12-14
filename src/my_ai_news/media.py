"""Read public media homepage headlines without fetching article bodies."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from urllib.parse import urlsplit

from lxml import etree, html

from .http import CollectionError
from .items import clean
from .readers import text

VERGE = "https://www.theverge.com/"


@dataclass(frozen=True)
class Headline:
    uid: str
    title: str
    url: str
    published: str
    category: str
    kind: str


def _visible(doc, url, path, title, published):
    # A story can also appear in Most Popular. Require a visible card with
    # the full timestamp from the main listing, not an undated duplicate.
    for link in doc.xpath("//main//a[@href=$full or @href=$path]", full=url, path=path):
        if title not in (text(link), clean(link.get("aria-label"))):
            continue
        for card in link.iterancestors():
            if card.tag in ("main", "section", "body"):
                break
            times = card.xpath(".//time/@datetime")
            if times:
                if times == [published] and title in text(card):
                    return True
                break
    return False


def verge(data):
    try:
        doc = html.fromstring(data.decode("utf-8"))
        script, = doc.xpath('//script[@id="__NEXT_DATA__" and @type="application/json"]/text()')
        state = json.loads(script)
        if (state["page"] != "/resource/homepage" or doc.xpath("//head/title/text()") != ["The Verge"]
                or doc.xpath('//link[@rel="canonical"]/@href') != [VERGE.rstrip("/")]):
            raise CollectionError("没能核实 The Verge 首页")
        responses = state["props"]["pageProps"]["hydration"]["responses"]
        resource, = [r["data"]["resource"] for r in responses
                     if (r.get("data", {}).get("resource") or {}).get("__typename") == "HomepageResourceType"]
        rows = resource["posts"]["nodes"]
        if not rows:
            raise CollectionError("The Verge 首页主列表为空")
        seen, articles = set(), []
        for row in rows:
            uid, url, title = row["wpId"], row["permalink"], clean(row["title"])
            parts = urlsplit(url)
            published = row["publishedAt"]
            stamp = datetime.fromisoformat(published)
            if (type(uid) is not int or uid < 1 or uid in seen or not title or stamp.tzinfo is None
                    or not url.startswith(VERGE) or parts.query or parts.fragment
                    or str(uid) not in parts.path.split("/") or ".." in parts.path.split("/")
                    or row["site"]["isCrossCommunity"] is not False
                    or not _visible(doc, url, parts.path, title, published)):
                raise CollectionError("首页的报道编号、标题、日期或地址不一致")
            seen.add(uid)
            category = clean(row["primaryCategory"]["title"])
            if not category:
                raise CollectionError("缺少报道分类")
            if row["resourceType"] not in ("post", "quickPost") or category.casefold() in (
                    "podcasts", "podcast", "video", "videos"):
                continue
            articles.append(Headline(str(uid), title, url, stamp.astimezone(timezone.utc).isoformat(),
                                      category, row["resourceType"]))
        if not articles:
            raise CollectionError("未找到可核对的文字报道")
        return articles, len(rows)
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError, RecursionError, etree.LxmlError) as exc:
        raise CollectionError("无法核对 The Verge 首页结构") from exc
