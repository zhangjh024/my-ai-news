"""Read public discussion pages and match Hacker News links to a local archive."""

from dataclasses import dataclass
from datetime import date, datetime, time, timezone
import json
import re
import sqlite3
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from .catalog import Source
from .http import Client, CollectionError
from .items import canonical, clean
from .report import _listings, _original, _safe, _story_link, _verified_articles

_SEARCH = "https://hn.algolia.com/api/v1/search_by_date"
_SIZE = 60


@dataclass(frozen=True)
class Discussion:
    id: int
    created: datetime
    points: int
    comments: int
    link: str
    title: str = ""
    original: str = ""
    text: str = ""  # What the author wrote under the title, as HTML. Empty for a bare link.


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
    if url is not None and not isinstance(url, str):
        raise CollectionError("主帖外链格式异常")
    title, text = hit.get("title") or "", hit.get("story_text") or ""
    if not isinstance(title, str) or not isinstance(text, str):
        raise CollectionError("主帖标题或正文格式异常")
    return Discussion(sid, created, points, comments, canonical(url) if url else "", title, url or "", text)


def lookup(client: Client, day: date, *, unfinished: bool = False) -> list[Discussion]:
    """Reject incomplete, overlapping, and shifting result pages.

    A finished day always has posts above the line, so none at all is a failure. unfinished says
    the day is still running, when nothing may have reached the line yet.
    """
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
            if (unfinished and type(total) is int and total == 0 and page == 0 and result["exhaustiveNbHits"] is True
                    and result["hits"] == []):
                return []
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


def _repository(link: str, *, context: bool = False) -> tuple[str, str] | None:
    parts = urlsplit(link)
    if parts.scheme != "https" or parts.netloc.lower() != "github.com":
        return None
    match = re.fullmatch(r"/([a-zA-Z0-9-]+/[\w.-]+)(/.*)?", parts.path, re.ASCII)
    if not match or any(part in (".", "..") for part in unquote(parts.path).split("/")):
        return None
    types = (("", "项目"), (r"/issues/[1-9][0-9]*", "issue"),
             (r"/pull/[1-9][0-9]*", "PR"), (r"/releases/tag/.+", "发布"),
             (r"/blob/[^/]+/.+", "文件"))
    if context:
        types += (("/issues", "问题列表"), (r"/milestone/[1-9][0-9]*", "里程碑"),
                  ("/releases/latest", "最新版本入口"))
    for pattern, label in types:
        if re.fullmatch(pattern, match[2] or ""):
            return match[1].lower(), label
    return None


def _collect_link(groups: dict, address: str, location: str, *, context: bool = False):
    try:
        link = canonical(address)
    except (ValueError, CollectionError):
        return
    target = _repository(link, context=context)
    if target:
        repo, kind = target
        locations = groups.setdefault(repo, {}).setdefault((kind, address), [])
        if location not in locations:
            locations.append(location)


@dataclass(frozen=True)
class Topic:
    id: int
    title: str
    url: str
    created: datetime
    replies: int
    node: str
    references: list[dict[str, str]]
    body: str = ""  # The first post as text. Replies and member names are never kept.

    def __post_init__(self):
        """Every forum reader ends here. A missing slug would otherwise be saved as the address /t/None/12."""
        address = urlsplit(self.url) if isinstance(self.url, str) else None
        if (type(self.id) is not int or self.id < 1 or type(self.replies) is not int or self.replies < 0
                or not all(isinstance(value, str) and value.strip() for value in (self.title, self.node))
                or not address or address.scheme != "https" or not address.hostname
                or {"", "None", "null", "undefined"} & set(address.path.strip("/").split("/"))
                or not isinstance(self.created, datetime) or self.created.tzinfo is None):
            raise CollectionError("主题的编号、标题、栏目、地址、时间或回复数无法核实")


def latest_topics(client: Client) -> list[Topic]:
    """One anonymous V2EX snapshot. Never follow links or save user profiles."""
    from lxml import etree, html

    from .readers import post_text

    raw = client.get("https://www.v2ex.com/api/topics/latest.json")
    try:
        rows = json.loads(raw)
        if not isinstance(rows, list) or not rows:
            raise CollectionError("V2EX 最新主题为空或格式不符")
        topics = []
        seen = set()
        for row in rows:
            tid, url, stamp = row["id"], row["url"], row["created"]
            title, node, replies = clean(row["title"]), clean(row["node"]["name"]), row["replies"]
            if (type(tid) is not int or tid < 1 or tid in seen or url != f"https://www.v2ex.com/t/{tid}"
                    or type(stamp) is not int or stamp < 1 or type(replies) is not int or replies < 0
                    or not title or not node or row["deleted"] != 0):
                raise CollectionError("V2EX 的主题编号、地址、标题或计数异常")
            seen.add(tid)
            created = datetime.fromtimestamp(stamp, timezone.utc)
            if topics and created > topics[-1].created:
                raise CollectionError("V2EX 未按发帖时间排序")
            body = html.fragment_fromstring(row["content_rendered"], create_parent=True)
            groups = {}
            for link in body.xpath(".//a/@href"):
                _collect_link(groups, link, "主帖正文")
            references = [dict(repo=repo, kind=kind, url=link)
                          for repo, links in groups.items() for kind, link in links]
            topics.append(Topic(tid, title, url, created, replies, node, references, post_text(body)))
        return topics
    except (AttributeError, ValueError, KeyError, TypeError, OverflowError, OSError,
            RecursionError, etree.LxmlError) as exc:
        raise CollectionError("没能核实 V2EX 最新主题") from exc


def _render_links(lines: list[str], groups: dict) -> str:
    for repo, targets in groups.items():
        lines.extend(["", f"## `{repo}`", ""])
        for (kind, address), locations in targets.items():
            link = quote(address, safe=":/#?&=%+,;@~-._")
            lines.append(f"- [{kind}]({link}) · " + "、".join(locations))
    return "\n".join(lines) + "\n"


def thread_links(client: Client, story_id: int, *, comments_on: date | None = None) -> str:
    """Inspect one HN story page. Never follow reader-submitted links."""
    from lxml import etree, html

    if story_id < 1:
        raise CollectionError("请指定正整数主帖编号")
    base = "https://news.ycombinator.com/item?id="
    url = base + str(story_id)
    data = client.get(url)
    observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        page = html.fromstring(data.decode("utf-8"))
        top, = page.xpath('//table[@class="fatitem"]')
        post, = top.xpath('.//tr[contains(concat(" ", @class, " "), " submission ")]')
        if post.get("id") != str(story_id):
            raise CollectionError("主帖编号与请求不一致")
        headline, = post.xpath('.//*[@class="titleline"]/a[1]')
        title = clean(headline.text_content())
        score, = top.xpath(f'.//*[@id="score_{story_id}"]')
        points = re.fullmatch(r"([0-9]+) points?", clean(score.text_content()))
        stamp, = top.xpath('.//*[@class="subtext"]//*[@class="age"]/@title')
        created = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S")
        refs = top.xpath(f'.//*[@class="subtext"]//a[@href="item?id={story_id}"]')
        counts = [m[1] for a in refs if (m := re.fullmatch(r"([0-9]+) comments?", clean(a.text_content())))]
        total = int(counts[0]) if len(counts) == 1 else None
        if not title or not points or not headline.get("href"):
            raise CollectionError("缺少主帖标题、外链或热度")
    except (ValueError, etree.LxmlError) as exc:
        raise CollectionError("未能核实主帖、发帖时间或评论数") from exc

    groups = {}

    if comments_on is None:
        _collect_link(groups, headline.get("href"), "主帖外链")
        for address in top.xpath('.//*[@class="toptext"]//a/@href'):
            _collect_link(groups, address, "主帖正文")
    visible = set()
    selected = unknown = 0
    for row in page.xpath('//tr[contains(concat(" ", @class, " "), " comtr ")]'):
        texts = row.xpath('.//*[contains(concat(" ", @class, " "), " commtext ")]')
        if not texts:
            continue
        cid = row.get("id", "")
        ages = row.xpath('.//*[@class="age"][a[@href=$ref]]', ref=f"item?id={cid}")
        if (not re.fullmatch("[1-9][0-9]*", cid) or cid in visible or len(texts) != 1
                or len(ages) != 1):
            raise CollectionError("评论编号重复或无法核实出处")
        visible.add(cid)
        try:
            stamp = datetime.strptime(ages[0].get("title", ""), "%Y-%m-%dT%H:%M:%S")
        except ValueError:
            stamp = None
        if stamp is not None and stamp < created:
            stamp = None
        if comments_on is not None:
            if stamp is None:
                unknown += 1
                continue
            if stamp.date() != comments_on:
                continue
            selected += 1
        when = stamp.isoformat() if stamp else "时间没能核实"
        for address in texts[0].xpath(".//a/@href"):
            _collect_link(groups, address, f"[评论 {cid}]({base}{cid}) · {when}")

    count = sum(map(len, groups.values()))
    total_label = f"标注 {total} 条评论" if total is not None else "评论总数没能核实"
    scope = f"本页读到 {len(visible)} 条评论正文"
    if comments_on is not None:
        scope += f"。只查 {comments_on} UTC 的 {selected} 条评论"
    lines = ["# Hacker News 单帖中的 GitHub 线索", "",
             f"[{_safe(title)}]({url}) · 网页标注发帖时间 {created.isoformat()}",
             "", f"截至 {observed}，主帖 {points[1]} 分，{total_label}。"
             f"{scope}，找到 {len(groups)} 个仓库名、{count} 个不同的 GitHub 链接。"]
    if unknown:
        lines.extend(["", f"{unknown} 条评论的时间没能核实，未计入指定日期。"])
    if len(visible) != total or page.xpath('//*[@class="morelink"]'):
        lines.extend(["", "**评论只核对了当前页，没能核实是否完整。**"])
    lines.extend(["", "主帖热度只计一次。评论分数没能核实，不据此判断高赞。"
                  "仅提取页面中的链接，尚需逐一打开确认仓库、事件内容和 AI 相关性。"])
    return _render_links(lines, groups)


def v2ex_links(client: Client, story_id: int) -> str:
    """Read one public topic page, without fetching other pages or external links."""
    from lxml import etree, html

    if story_id < 1:
        raise CollectionError("请指定正整数主题编号")
    url = f"https://www.v2ex.com/t/{story_id}"
    data = client.get(url)
    observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        page = html.fromstring(data.decode("utf-8"))
        address, = page.xpath('//link[@rel="canonical"]/@href')
        entries = map(json.loads, page.xpath('//script[@type="application/ld+json"]/text()'))
        post, = (x for x in entries if isinstance(x, dict) and x.get("@type") == "DiscussionForumPosting")
        main, = page.xpath('//*[@id="Main"]')
        headline, = main.xpath(".//h1")
        title = clean(headline.text_content())
        stamp, = main.xpath('.//div[@class="header"]//span[@title]/@title')
        visible_time = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S %z")
        created = datetime.fromisoformat(post["datePublished"])
        total = post["commentCount"]
        body, = main.xpath('.//div[@class="cell"]/div[@class="topic_content"]')
        if (address != url or post["url"] != url or not title or not isinstance(post["headline"], str)
                or clean(post["headline"]) != title
                or visible_time != created or type(total) is not int or total < 0):
            raise CollectionError("V2EX 主题、发帖时间或回复数不一致")
    except (KeyError, TypeError, ValueError, etree.LxmlError) as exc:
        raise CollectionError("未能核实 V2EX 主题、发帖时间或回复数") from exc

    groups = {}

    def inspect(node, location):
        for link in node.xpath(".//a/@href"):
            _collect_link(groups, link, location, context=True)

    inspect(body, "主帖正文")
    notes = main.xpath('.//div[@class="subtle"]/div[@class="topic_content"]')
    for i, note in enumerate(notes, 1):
        inspect(note, f"附言 {i}")
    seen, floors = set(), set()
    for reply in main.xpath('.//div[@class="reply_content"]'):
        rows = reply.xpath('ancestor::div[starts-with(@id,"r_")][1]')
        if not rows:
            raise CollectionError("未能确定 V2EX 回复出处")
        rid = rows[0].get("id")
        nums = rows[0].xpath('.//span[@class="no"]')
        floor = clean(nums[0].text_content()) if len(nums) == 1 else ""
        if (not re.fullmatch("r_[1-9][0-9]*", rid) or rid in seen
                or not re.fullmatch("[1-9][0-9]*", floor) or floor in floors):
            raise CollectionError("V2EX 回复编号或楼层重复、缺失")
        seen.add(rid)
        floors.add(floor)
        if not reply.xpath(".//a[@href]"):
            continue
        try:
            stamp, = rows[0].xpath('.//span[@class="ago" and not(ancestor::div[@class="reply_content"])]/@title')
            sent = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S %z").astimezone(timezone.utc)
            when = sent.isoformat() if sent >= created else "时间没能核实"
        except (ValueError, OverflowError):
            when = "时间没能核实"
        inspect(reply, f"第 {floor} 楼 · {when}")

    count = sum(map(len, groups.values()))
    lines = ["# V2EX 单帖中的 GitHub 线索", "",
             f"[{_safe(title)}]({url}) · 发帖时间 {created.astimezone(timezone.utc).isoformat()}",
             "", f"截至 {observed}，网页标注 {total} 条回复。本页读到 {len(notes)} 条附言、"
             f"{len(seen)} 条回复正文，找到 {len(groups)} 个仓库名、{count} 个不同的 GitHub 链接。"]
    if len(seen) != total or main.xpath('.//a[contains(@class,"page_normal")]'):
        lines.extend(["", "**回复只核对了当前页，没能核实是否完整。**"])
    lines.extend(["", "只列出页面中的链接。仓库可能用于反馈或举例，需核实与主帖的关系。"
                  "里程碑不能证明版本已发布。"])
    return _render_links(lines, groups)


FORUMS = {
    "openai": ("https://community.openai.com", "OpenAI 开发者社区"),
    "grok": ("https://forum.cursor.com", "Grok 论坛"),
    "google": ("https://discuss.ai.google.dev", "Google AI 开发者论坛"),
}


def forum_links(client: Client, story_id: int, site: str) -> str:
    """Read the public topic page once. Post numbers can have gaps."""
    from lxml import etree, html

    if story_id < 1:
        raise CollectionError("请指定正整数主帖编号")
    if site not in FORUMS:
        raise CollectionError("未知的社区站点")
    origin, label = FORUMS[site]
    data = client.get(f"{origin}/t/{story_id}")
    observed = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def field(node, name):
        value, = node.xpath('./meta[@itemprop=$name]/@content', name=name)
        return value

    def number(node, name):
        value = field(node, name)
        if not re.fullmatch("[0-9]+", value):
            raise CollectionError("社区页面的回复数或赞数无法核实")
        return int(value)

    groups = {}
    pictures, unlinked = [], []
    try:
        page = html.fromstring(data.decode("utf-8"))
        url, = page.xpath('//link[@rel="canonical"]/@href')
        heading, = page.xpath('//h1/a[@href]')
        topic, = page.xpath('//div[@itemprop="mainEntity" or '
                            '@itemtype="http://schema.org/DiscussionForumPosting" or '
                            '@itemtype="https://schema.org/DiscussionForumPosting"]')
        question = topic.get("itemprop") == "mainEntity"
        title = clean(heading.text_content())
        path = heading.get("href")
        if (not re.fullmatch(rf"/t/[a-zA-Z0-9_%~-]+/{story_id}", path)
                or url != origin + path or not title
                or title != clean(field(topic, "name" if question else "headline"))):
            raise CollectionError("社区主题地址、编号或标题与页面不一致")
        created = datetime.fromisoformat(field(topic, "datePublished"))
        total = number(topic, "answerCount") if question else None
        rows = topic.xpath('./div[contains(concat(" ", @class, " "), " crawler-post ")]')
        if not rows or not created.tzinfo:
            raise CollectionError("社区主题缺少发帖时间或主帖")
        seen = set()
        for index, row in enumerate(rows):
            match = re.fullmatch(r"post_([1-9][0-9]*)", row.get("id", ""))
            if not match or match[1] in seen or (match[1] == "1") != (index == 0):
                raise CollectionError("社区帖子编号缺失、重复或主帖位置不一致")
            pid = match[1]
            seen.add(pid)
            body, = row.xpath('./div[@class="post"]')
            stamp, = row.xpath('./div[@class="crawler-post-meta"]//time/@datetime')
            posted = datetime.fromisoformat(stamp)
            if not posted.tzinfo:
                raise CollectionError("社区发帖时间缺少时区")
            # Some image-only replies are visible but lack answer metadata.
            # Count the reply, never fetch its image or invent votes and links.
            if (index and question and not row.get("itemprop") and not clean(body.text_content())
                    and body.xpath(".//img") and not body.xpath(".//a[@href]")):
                pictures.append(f"回复 {pid}")
                continue
            if question:
                votes = number(row if index else topic, "upvoteCount")
            else:
                counter, = row.xpath('./div[@itemprop="interactionStatistic"]'
                                     '[meta[@itemprop="interactionType" and '
                                     '(@content="http://schema.org/LikeAction" or '
                                     '@content="https://schema.org/LikeAction")]]')
                votes = number(counter, "userInteractionCount")
            if not index:
                first_post, first_votes = posted, votes
                location = f"主帖 {votes} 赞"
            elif question:
                target = field(row, "url")
                if target != f"{url}/{pid}":
                    raise CollectionError("社区回复地址与楼号不一致")
                location = f"[回复 {pid} · {votes} 赞]({target})"
            else:
                location = f"回复 {pid} · {votes} 赞"
            for address in body.xpath(".//a/@href"):
                _collect_link(groups, address, location, context=True)
            texts = body.xpath(".//text()[not(ancestor::a or ancestor::script or ancestor::style)]")
            if any(re.search(r"(?<![\w.-])github\.com/[a-z0-9-]+/[\w.-]+", t, re.I | re.ASCII) for t in texts):
                unlinked.append(f"回复 {pid}" if index else "主帖")
    except (ValueError, OverflowError, etree.LxmlError) as exc:
        raise CollectionError(f"没能核实{label}的公开帖子结构") from exc

    count = sum(map(len, groups.values()))
    posted_at = f"发帖时间 {first_post.astimezone(timezone.utc).isoformat()}"
    if created != first_post:
        posted_at += f" · 主题创建 {created.astimezone(timezone.utc).isoformat()}"
    lines = [f"# {label}单帖中的 GitHub 线索", "",
             f"[{_safe(title)}]({url}) · {posted_at} · 主帖 {first_votes} 赞",
             "", f"截至 {observed}，本页读到 {len(rows) - 1} 条回复，"
             f"从超链接识别到 {len(groups)} 个仓库名、{count} 个不同的 GitHub 链接。"]
    if len(rows) - 1 != total or page.xpath('//*[@rel="next"]'):
        lines.extend(["", "**回复只核对了当前页，没能核实是否完整。**"])
    if pictures:
        lines.extend(["", "、".join(pictures) + " 只有图片，未读取图片，没能核实赞数。"])
    if unlinked:
        lines.extend(["", "以下位置有未加链接的 GitHub 文字地址，未计数，请在原帖核对 · " + "、".join(unlinked)])
    lines.extend(["", "赞数属于发言。正文中出现的链接可能只是举例，项目与发布状态仍需核实。"])
    return _render_links(lines, groups)


def repository_evidence(db: sqlite3.Connection) -> dict[str, list[str]]:
    """Read one consistent snapshot, including archives created before the other collectors."""
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    evidence, ids = {}, {}
    for table, label in (("github_trending", "日榜"), ("github_search", "新仓库搜索")):
        if table not in tables:
            continue
        columns = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        column = "repo_id" if "repo_id" in columns else "NULL"
        for repo, day, first, last in db.execute(
                f"SELECT lower(repo), min(day), min({column}), max({column}) FROM {table} GROUP BY lower(repo)"):
            evidence.setdefault(repo, []).append(f"{label}首次记录 {day}")
            if first is not None:
                ids.setdefault(repo, set()).update((first, last))
    if {"daily_papers", "paper_editions"} <= tables:
        for repo, day, paper, published in db.execute("""
            SELECT lower(p.repo), e.day, p.paper_id, p.published
            FROM daily_papers p JOIN paper_editions e ON p.edition=e.id
            WHERE p.repo != '' AND e.id IN (SELECT max(id) FROM paper_editions GROUP BY day)
            ORDER BY e.day, p.position
        """):
            evidence.setdefault(repo, []).append(f"论文 {paper} · 发表 {published} · 上榜 {day}")
    for repo, known in ids.items():
        if len(known) > 1:
            evidence[repo] = ["本地同名记录对应多个仓库编号，没能核实是否为同一项目。"]
    return evidence


def render_repositories(archive: dict[str, list[str]] | None, day: date,
                        posts: list[Discussion], observed: datetime) -> str:
    groups = {}
    matched = 0
    for post in sorted(posts, key=lambda p: -p.points):
        target = _repository(post.link)
        if target:
            repo, kind = target
            groups.setdefault(repo, []).append((kind, post))

    body = []
    names = 0
    for repo, stories in groups.items():
        evidence = archive.get(repo) if archive is not None else []
        if evidence is None:
            continue
        names += 1
        matched += len(stories)
        body.extend(["", f"## `{repo}`", ""])
        if evidence:
            body.extend([*("- " + _safe(note) for note in evidence), ""])
        for kind, post in stories:
            title = _safe(post.title) or f"讨论 {post.id}"
            original = quote(post.original or post.link, safe=":/#?&=%+,;@~-._")
            body.append(f"- [{title}](https://news.ycombinator.com/item?id={post.id}) · [{kind}]({original})"
                        f" · {post.points} 分 · {post.comments} 条评论 · {post.created:%H:%M:%S} UTC 发帖")
    stamp = observed.astimezone(timezone.utc).isoformat(timespec="seconds")
    if archive is None:
        title = "Hacker News 主帖的 GitHub 链接"
        summary = f"其中 {matched} 篇主帖直接链接到 {names} 个仓库名下的项目或事件。"
        scope = "仅按主帖外链识别，未比对本地快照"
    else:
        title = "Hacker News 与本地仓库线索"
        summary = f"其中 {matched} 篇主帖的外链匹配本地快照中的 {names} 个仓库名。"
        scope = "仅按完整仓库名跨日比对"
    lines = [f"# {title} · {day}", "",
             f"按 UTC 发帖日查询，截至 {stamp} 查到至少 50 分的主帖 {len(posts)} 篇。"
             f"{summary}", "",
             f"{scope}，未打开外链、正文或评论。仓库归属、AI 相关性和热度真实性仍需核实。"
             "发帖时间不代表事件发生时间。"]
    return "\n".join(lines + body) + "\n"


def render_text_posts(day: date, posts: list[Discussion], observed: datetime) -> str:
    """Surface threads omitted by outbound-link matching. No requests for comments."""
    candidates = sorted((p for p in posts if not p.link), key=lambda p: -p.points)
    stamp = observed.astimezone(timezone.utc).isoformat(timespec="seconds")
    lines = [f"# Hacker News 无主帖外链的讨论 · {day}", "",
             f"按 UTC 发帖日查询，截至 {stamp} 查到至少 50 分的主帖 {len(posts)} 篇。"
             f"其中 {len(candidates)} 篇未提供主帖外链。", "",
             "正文和评论中仍可能有链接。仅列出可单独核对的讨论，未打开帖子，未筛选 AI 相关性。"]
    for post in candidates:
        title = _safe(post.title) or "标题没能核实"
        lines.extend(["", f"- [{title}](https://news.ycombinator.com/item?id={post.id})",
                      f"  - {post.points} 分 · {post.comments} 条评论 · {post.created:%H:%M:%S} UTC 发帖",
                      f"  - `./news thread --id {post.id}`"])
    return "\n".join(lines) + "\n"


def render_discussions(db: sqlite3.Connection, sources: list[Source], day: date,
                       posts: list[Discussion], observed: datetime) -> str:
    catalog = {source.id: source for source in sources}
    verified = _verified_articles(db, catalog)
    groups = {}
    matches = 0
    for post in sorted(posts, key=lambda p: -p.points):
        if not post.link:
            continue
        link = _story_link(post.link, verified)
        if link not in groups:
            rows = _listings(db, link, verified)
            if not rows:
                continue
            groups[link] = rows, []
        groups[link][1].append(post)
        matches += 1

    stamp = observed.astimezone(timezone.utc).isoformat(timespec="seconds")
    lines = [f"# Hacker News 讨论与官网原文 · {day}", "",
             f"按 UTC 发帖日查询，截至 {stamp} 查到至少 50 分的主帖 {len(posts)} 篇。"
             f"其中 {matches} 篇直接链接到本地库里的 {len(groups)} 篇官网原文。",
             "", "按单帖分数排列。分数和评论数取自本次查询。原文可能更早发布。"
             "仅比较主帖外链，未核对正文、评论或跳转后的其他网址。"]
    if groups.keys() & verified.keys():
        lines.append("同一原文的两个出处沿用官网采集时的核对结果，讨论帖分别列出。")
    for key, (rows, stories) in groups.items():
        item = _original(json.loads(rows[0]["item"]), key, verified)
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
