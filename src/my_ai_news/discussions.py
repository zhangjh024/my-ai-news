"""Read public Hacker News story metadata and match links to an existing local archive."""

from dataclasses import dataclass
from datetime import date, datetime, time, timezone
import json
import sqlite3
from urllib.parse import parse_qs, quote, urlencode

from .catalog import Source
from .http import Client, CollectionError
from .items import canonical
from .report import _safe

_SEARCH = "https://hn.algolia.com/api/v1/search_by_date"
_SIZE = 60


@dataclass(frozen=True)
class Discussion:
    id: int
    created: datetime
    points: int
    comments: int
    link: str


def _params(day: date, page: int) -> dict[str, str]:
    start = int(datetime.combine(day, time.min, timezone.utc).timestamp())
    filters = f"created_at_i>={start},created_at_i<{start + 86400},points>=50"
    params = {"tags": "story", "numericFilters": filters, "hitsPerPage": str(_SIZE)}
    if page:
        params["page"] = str(page)
    return params


def _parse_story(hit, day):
    sid, stamp = hit["story_id"], hit["created_at_i"]
    points, comments = hit["points"], hit["num_comments"]
    if (any(type(n) is not int for n in (sid, stamp, points, comments))
            or sid < 1 or hit["objectID"] != str(sid) or "story" not in hit["_tags"]
            or f"story_{sid}" not in hit["_tags"] or points < 50 or comments < 0):
        raise CollectionError("主帖编号、类型或热度与查询不符")
    created = datetime.fromtimestamp(stamp, timezone.utc)
    if created.date() != day or datetime.fromisoformat(hit["created_at"]) != created:
        raise CollectionError("主帖时间与发帖日不符")
    url = hit.get("url")
    return Discussion(sid, created, points, comments, canonical(url) if url else "")


def lookup(client: Client, day: date) -> list[Discussion]:
    """Reject incomplete, overlapping, and shifting result pages."""
    posts = {}
    expected = None
    previous = None
    for page in range(5):
        params = _params(day, page)
        raw = client.get(_SEARCH + "?" + urlencode(params))
        try:
            result = json.loads(raw)
            echoed = parse_qs(result["params"])
            if any(echoed.get(k) != [v] for k, v in params.items()):
                raise CollectionError("搜索返回的范围与请求不符")
            total = result["nbHits"]
            if (result["exhaustiveNbHits"] is not True or result["hitsPerPage"] != _SIZE
                    or result["page"] != page or type(total) is not int or total <= 0
                    or result["nbPages"] != (total + _SIZE - 1) // _SIZE
                    or len(result["hits"]) != min(_SIZE, total - page * _SIZE)):
                raise CollectionError("主帖结果为空或分页不完整，没能核实当天讨论")
            if expected is not None and total != expected:
                raise CollectionError("翻页期间主帖总数变化，请稍后核对")
            expected = total
            for hit in result["hits"]:
                story = _parse_story(hit, day)
                if story.id in posts or (previous and story.created > previous):
                    raise CollectionError("主帖重复或发帖时间顺序异常")
                posts[story.id] = story
                previous = story.created
            if len(posts) == expected:
                return list(posts.values())
        except (AttributeError, TypeError, ValueError, KeyError, OverflowError, OSError, RecursionError) as exc:
            raise CollectionError("无法核对 Hacker News 主帖数据") from exc
    raise CollectionError("查询超过本次分页上限，没能核实全部主帖")


def render_discussions(db: sqlite3.Connection, sources: list[Source], day: date,
                       posts: list[Discussion], observed: datetime) -> str:
    catalog = {source.id: source for source in sources}
    groups = {}
    matches = 0
    for post in sorted(posts, key=lambda p: -p.points):
        if not post.link:
            continue
        if post.link not in groups:
            rows = db.execute("SELECT source, item FROM entries WHERE link=? ORDER BY source",
                              (post.link,)).fetchall()
            if not rows:
                continue
            groups[post.link] = rows, []
        groups[post.link][1].append(post)
        matches += 1

    stamp = observed.astimezone(timezone.utc).isoformat(timespec="seconds")
    lines = [f"# Hacker News 讨论与官网原文 · {day}", "",
             f"按 UTC 发帖日查询，截至 {stamp} 查到至少 50 分的主帖 {len(posts)} 篇。"
             f"其中 {matches} 篇直接链接到本地库里的 {len(groups)} 篇官网原文。",
             "", "按单帖分数排列。分数和评论数取自本次查询。原文可能更早发布。"
             "仅比较主帖外链，未核对正文、评论或跳转后的其他网址。"]
    for rows, stories in groups.values():
        item = json.loads(rows[0]["item"])
        source = catalog.get(rows[0]["source"])
        url = source.reader_url(item["url"]) if source else item["url"]
        link = quote(url, safe=":/#?&=%+,;@~-._")
        labels = [catalog[s].label if s in catalog else s for s in dict.fromkeys(r["source"] for r in rows)]
        published = item["published"] or "没能核实"
        lines.extend(["", f"## [{_safe(item['title'])}]({link})", "",
                      f"{_safe('、'.join(labels))} · 原文日期 {_safe(published)}", ""])
        for post in stories:
            lines.append(f"- [讨论 {post.id}](https://news.ycombinator.com/item?id={post.id})"
                         f" · {post.points} 分 · {post.comments} 条评论 · {post.created:%H:%M:%S} UTC 发帖")
    return "\n".join(lines) + "\n"
