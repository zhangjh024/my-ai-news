"""Parse listed public feeds by account, batch and article. Never request originals."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import re
from typing import NamedTuple
from urllib.parse import parse_qs, quote, urlsplit

from lxml import etree

from .catalog import ROOT
from .http import Client, CollectionError
from .items import clean
from .readers import paragraphs
from .report import _safe

LIST = ROOT / "docs/sources/wechat/wechat.md"
TIERS = ("一级", "二级", "按篇过滤")
# Accounts that are mostly off-topic wait until articles can be judged one by one.
DEFAULT_TIERS = ("一级", "二级")
_FEED = re.compile(r"https://wechat2rss\.(?:bestblogs\.dev|xlab\.app)/feed/[a-f0-9]{40}\.xml")
_BEIJING = timezone(timedelta(hours=8))
_CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
# Both services end every copied article with their own link back to WeChat.
_TRAILER = "跳转微信打开"


def subscription(name: str, catalog: str) -> str:
    rows = [line.split("|") for line in catalog.splitlines() if line.startswith("|")]
    matches = [r[2].strip() for r in rows if len(r) >= 4 and r[1].strip() == name]
    if not name or len(matches) != 1 or not _FEED.fullmatch(matches[0]):
        raise CollectionError("清单中没有唯一的公开订阅，请核对公众号全名和地址")
    return matches[0]


def subscriptions(names) -> dict[str, str]:
    """Use the first listed name for aliases of the same feed, even across calls."""
    catalog = LIST.read_text(encoding="utf-8")
    wanted = {subscription(name, catalog) for name in names}
    selected = {}
    for line in catalog.splitlines():
        row = line.split("|")
        if line.startswith("|") and len(row) >= 4 and row[2].strip() in wanted:
            selected.setdefault(row[2].strip(), row[1].strip())
    return selected


def official_accounts() -> set[str]:
    """The marked section of the source list, not a guess based on subscription priority."""
    names, official = set(), False
    for line in LIST.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            official = bool(re.match(r"^### 官方号(?:$|[ （(])", line))
        elif official and line.startswith("|"):
            cells = [v.strip() for v in line.split("|")]
            if len(cells) >= 4 and cells[1] and _FEED.fullmatch(cells[2]):
                names.add(cells[1])
    return names


def default_subscriptions() -> dict[str, str]:
    """Accounts the list marks for regular collection, in list order."""
    selected, names, problems = {}, {}, []
    for number, line in enumerate(LIST.read_text(encoding="utf-8").splitlines(), 1):
        row = [cell.strip() for cell in line.split("|")]
        if not line.startswith("|") or len(row) < 4 or not row[2].startswith("http"):
            continue
        name, url, tier = row[1:4]
        if (not name or not _FEED.fullmatch(url) or tier not in TIERS
                or names.setdefault(name, url) != url):
            problems.append(f"第 {number} 行")
        elif tier in DEFAULT_TIERS:
            selected.setdefault(url, name)
    if problems:
        raise CollectionError("公众号清单这几行的名称、订阅地址或分级有误，请核对：" + "、".join(problems))
    if not selected:
        raise CollectionError("公众号清单里没有分级为一级或二级的号")
    return selected


class Post(NamedTuple):
    title: str
    url: str
    description: str
    body: str  # as copied by the feed service, not checked against WeChat


@dataclass(frozen=True)
class Index:
    heading: str
    account: str
    batches: dict[str, dict[int, Post]]
    times: dict[str, datetime]
    tail: str = ""  # push of the last listed article


def check_batch(index: Index, mid: str) -> tuple[bool, bool]:
    """Return (gap, cut) for one push.

    The services list the newest articles first and keep a fixed number, so the
    last listed push can lose its leading articles. That alone is not a gap.
    """
    numbers = sorted(index.batches[mid])
    # Only the oldest push can be cut off; in an out-of-order feed the last one is not it.
    oldest = index.times[mid] == min(index.times.values())
    cut = mid == index.tail and oldest and numbers[0] > 1
    start = numbers[0] if cut else 1
    return numbers != list(range(start, numbers[-1] + 1)), cut


def _article(url: str) -> tuple[str, str, int]:
    parts = urlsplit(url)
    params = parse_qs(parts.query, keep_blank_values=True, max_num_fields=32)
    if (parts.scheme != "https" or parts.netloc != "mp.weixin.qq.com" or parts.path != "/s"
            or any(len(params.get(k, [])) != 1 for k in ("__biz", "mid", "idx"))
            or not params["__biz"][0].strip() or not re.fullmatch(r"[1-9][0-9]*", params["mid"][0])
            or not re.fullmatch(r"[1-9][0-9]*", params["idx"][0])):
        raise CollectionError("没能核实微信文章的账号、推送批次或序号")
    return params["__biz"][0], params["mid"][0], int(params["idx"][0])


def _body(entry) -> str:
    lines = paragraphs(entry.findtext(_CONTENT) or "").split("\n")
    if lines[-1] == _TRAILER:
        lines.pop()
    return "\n".join(lines)


def parse_index(data: bytes) -> Index:
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    try:
        root = etree.fromstring(data, parser)
    except etree.XMLSyntaxError as exc:
        raise CollectionError("公开订阅不是完整的 XML") from exc
    if root.getroottree().docinfo.doctype or root.tag != "rss" or len(root.findall("channel")) != 1:
        raise CollectionError("公开订阅结构异常")
    heading = clean(root.findtext("channel/title"))
    entries = root.findall("channel/item")
    if not heading or not entries:
        raise CollectionError("公开订阅缺少名称或文章")

    account = tail = ""
    batches: dict[str, dict[int, Post]] = {}
    times: dict[str, datetime] = {}
    for entry in entries:
        url = clean(entry.findtext("link"))
        title = clean(entry.findtext("title"))
        try:
            biz, mid, idx = _article(url)
            stamp = parsedate_to_datetime(clean(entry.findtext("pubDate")))
            if stamp.tzinfo is None:
                raise ValueError
            published = stamp.astimezone(_BEIJING)
        except (ValueError, TypeError, OverflowError) as exc:
            raise CollectionError("文章地址或发布时间异常，没能核实") from exc
        if not title or (account and biz != account):
            raise CollectionError("文章缺少标题或订阅混入不同公众号")
        account = biz
        batch = batches.setdefault(mid, {})
        if idx in batch or times.setdefault(mid, published) != published:
            raise CollectionError("同一推送中序号重复或时间不一致")
        description = clean(entry.findtext("description"))
        batch[idx] = Post(title, url, description, _body(entry))
        tail = mid
    return Index(heading, account, batches, times, tail)


def inspect(name: str, data: bytes) -> str:
    index = parse_index(data)
    heading, batches, times = index.heading, index.batches, index.times
    entries = [post for batch in batches.values() for post in batch.values()]
    titles = Counter(post.title for post in entries)
    pairs = Counter((p.title, p.description) for p in entries if p.description and p.description != p.title)

    lines = [f"# 公众号公开订阅 · {_safe(heading)}", "",
             f"清单名称为「{_safe(name)}」。订阅列出 {len(batches)} 批，共 {len(entries)} 篇。",
             "", "按订阅标注的北京时间排列，同批按原文序号排列。没能核实微信正文和每批是否收齐。"]
    if len(titles) < len(entries):
        lines.append(f"本次有 {len(titles)} 个不同标题。同标题或订阅说明相同不能证明正文相同，逐篇保留。")
    for mid in sorted(batches, key=times.get, reverse=True):
        articles = batches[mid]
        lines.extend(["", f"## {times[mid]:%Y-%m-%d %H:%M} · {len(articles)} 篇", ""])
        gap, cut = check_batch(index, mid)
        if gap:
            lines.extend(["**序号有缺号，本批可能不完整。**", ""])
        elif cut:
            kept = "、".join(map(str, sorted(articles)))
            lines.extend([f"**订阅里最早的一批，只剩第 {kept} 篇，前面的已超出订阅保留的篇数。**", ""])
        for idx, post in sorted(articles.items()):
            link = quote(post.url, safe=":/#?&=%+,;@~-._")
            note = ""
            if pairs[post.title, post.description] > 1:
                note = f" · {pairs[post.title, post.description]} 篇的标题和订阅说明相同"
            elif titles[post.title] > 1:
                note = f" · {titles[post.title]} 篇同标题"
            lines.append(f"- 第 {idx} 篇 · [{_safe(post.title)}]({link}){note}")
    return "\n".join(lines) + "\n"


def check(client: Client, name: str) -> str:
    url = subscription(name, LIST.read_text(encoding="utf-8"))
    return inspect(name, client.get(url))
