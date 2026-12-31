"""Collect public channels in one locked database without issuing a report."""

from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
import json
import os
import re
import sys
from threading import Lock
from urllib.parse import urlsplit

from . import (discussions, forum, github_search, hf_blog, jike, linuxdo, media, models, papers,
               producthunt, reddit, redlisten, trending, wechat, x_accounts, x_posts, x_timeline)
from .catalog import is_changelog, titled
from .http import CollectionError, Restricted
from .items import canonical, clean
from .readers import MEDIA, _plain_text, post_from_html
from .state import DEFAULT_DIR, database, read_ahead, update

# Keep the official change log and its delivery checkpoints independent. These
# tables are created only by gather, not when opening an old archive for reading.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS channel_runs (
    id INTEGER PRIMARY KEY,
    feed TEXT NOT NULL,
    observed TEXT NOT NULL,
    status TEXT NOT NULL,
    accepted INTEGER NOT NULL,
    note TEXT NOT NULL,
    stopped_host TEXT NOT NULL,
    query_day TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS channel_history ON channel_runs(feed, id);
-- The address of a list and everything it showed in one reading, kept or not, where a reading keeps only
-- part of it. Whether such a list turned over between two readings is told from this, not from what was kept.
CREATE TABLE IF NOT EXISTS channel_windows (
    run INTEGER PRIMARY KEY REFERENCES channel_runs(id),
    ids TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_links (
    run INTEGER PRIMARY KEY REFERENCES channel_runs(id),
    paper_id TEXT NOT NULL,
    repo TEXT NOT NULL,
    repo_id INTEGER NOT NULL,
    href TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS channel_entries (
    feed TEXT NOT NULL,
    uid TEXT NOT NULL,
    item TEXT NOT NULL,
    first_run INTEGER NOT NULL REFERENCES channel_runs(id),
    last_run INTEGER NOT NULL REFERENCES channel_runs(id),
    PRIMARY KEY(feed, uid)
);
-- Full text kept outside the item records, which every shortlist reads.
-- run is the collection that first saw this exact text.
CREATE TABLE IF NOT EXISTS channel_bodies (
    feed TEXT NOT NULL,
    uid TEXT NOT NULL,
    body TEXT NOT NULL,
    run INTEGER NOT NULL REFERENCES channel_runs(id),
    PRIMARY KEY(feed, uid),
    FOREIGN KEY(feed, uid) REFERENCES channel_entries(feed, uid)
);
-- A stretch of time a reading cannot vouch for, although the reading itself went well:
-- a list that shares nothing with the one read before, or an archive that ends early.
CREATE TABLE IF NOT EXISTS channel_gaps (
    id INTEGER PRIMARY KEY,
    feed TEXT NOT NULL,
    kind TEXT NOT NULL,
    since TEXT NOT NULL,
    until TEXT NOT NULL,
    observed TEXT NOT NULL,
    note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS channel_gap_feeds ON channel_gaps(feed, id);
-- What a board showed in one reading, row by row. An entry holds only the newest numbers of the rows that
-- were kept. Here every reading stays, also of rows that never became an entry, so two readings can be
-- compared later. metrics is a JSON object of what the board said about the row then.
CREATE TABLE IF NOT EXISTS channel_readings (
    run INTEGER NOT NULL REFERENCES channel_runs(id),
    feed TEXT NOT NULL,
    uid TEXT NOT NULL,
    rank INTEGER,
    metrics TEXT NOT NULL,
    PRIMARY KEY(run, uid)
);
CREATE INDEX IF NOT EXISTS channel_reading_rows ON channel_readings(feed, uid, run);
"""
# Sources that only show what is current. Nothing older can be asked for, so two readings
# that share no entry may have missed what came and went in between.
_CURRENT_ONLY = ("v2ex", "forum/", "jike/", "wechat/", "hf-blog", "news/", "linuxdo")
# Boards whose every reading is kept row by row in channel_readings. GitHub and the papers have
# snapshot tables of their own, and a Product Hunt day is an entry of its own.
_EVERY_READING = ("models",)
TURNOVER, LAG, NO_EDITION = "列表断档", "归档滞后", "论文缺期"
NOTHING = "没有读到帖子"
SHORT_SEARCH = "搜索覆盖不完整"
ARCHIVE_SLACK = timedelta(hours=6)  # Nine boards together rarely go this long without a post.
EDITIONS = 14  # Earlier paper editions read in one run at most.
DEEPEST = 60  # How many editions back a run looks for one that was never stored. Looking costs no request.


@dataclass(frozen=True)
class Signal:
    uid: str
    title: str
    url: str
    published: str = ""
    summary: str = ""
    via: str = ""
    metrics: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Batch:
    items: list[Signal]
    note: str = ""
    paper_link: tuple[str, str, int, str] | None = None
    bodies: dict[str, str] = field(default_factory=dict)  # uid -> full text
    partial: bool = False  # What was read is kept, but something is known to be missing.
    # Called with the run and the kept uids, to save a channel's own details in the same transaction.
    store: Callable[..., None] | None = None
    latest: datetime | None = None  # The newest moment an archive had anything for, kept or not.
    # The address of the list and everything it showed, kept or not, for a reading that keeps only part of it.
    window: tuple[str, ...] = ()
    # Every row a board showed, as (uid, rank, what it said about the row), when that is more than the items.
    board: tuple[tuple[str, int | None, dict], ...] = ()


def _github(db, client, *, search_pages=None, refresh=None):
    partial = reused = False
    if search_pages:
        if refresh:
            day, found, reused = github_search.refresh(db, client, search_pages, refresh)
            partial = not github_search.complete(found)
        else:
            day = github_search.capture(db, client, search_pages)
            found = github_search.snapshot(db, day)
        # Only pass on what is new today or rising fast.
        fresh, rising = github_search.highlights(found)
        chosen = {row["repo_id"] for row in fresh + rising}
        rows = [row for row in found if row["repo_id"] in chosen]
        proven = github_search.given_away(db, day)
        if refresh:
            proven.update(github_search.one_hand(found))
        suspect = {**proven, **github_search.batches(found)}
        source = "搜索接口" if found[-1]["source"] == "api" else "网页搜索"
        note = (f"搜索 {len(found)} / {found[-1]['total']} 个仓库（{source}），"
                f"今天第一次出现 {len(fresh)} 个，涨得快 {len(rising)} 个")
        if marked := sum(row["repo_id"] in suspect for row in rows):
            note += f"，其中疑似成批刷量 {marked} 个"
        # A repository is passed on only once. One recognized later would keep the verdict of its first day.
        late = {f"id:{rid}": batch for rid, batch in proven.items() if rid not in chosen and db.execute(
            "SELECT 1 FROM channel_entries WHERE feed='github-search' AND uid=? "
            "AND json_type(item,'$.metrics.batch') IS NULL", (f"id:{rid}",)).fetchone()}
        if late:
            note += f"，另给已入库的 {len(late)} 个补上刷量标记"
        # After days without a snapshot the capture also asked for the creation days that left the window meanwhile.
        span = github_search.window(found)
        if span > github_search.DAYS:
            note += f"，断档后把建库日期的范围往前多查了 {span - github_search.DAYS} 天"
        if refresh:
            note += "，复用本轮已取全的搜索" if reused else "，本轮重新搜索"
            if partial:
                note += f"，{SHORT_SEARCH}，仅补入新仓库"
        elif not github_search.complete(found):
            # A normal retry would just reopen this same daily snapshot.
            note += f"，{SHORT_SEARCH}，定时任务保留当天首份快照"
        # A just-completed search can include pages saved before another round.
        # Compare each page's observation, including when reopening the daily snapshot.
        seen = dict(db.execute("""SELECT uid, coalesce(json_extract(item, '$.metrics.observed'), '')
                                  FROM channel_entries WHERE feed='github-search'
                                  AND uid IN (SELECT value FROM json_each(?))""",
                               (json.dumps([f"id:{rid}" for rid in chosen]),)))
        rows = [r for r in rows if (uid := f"id:{r['repo_id']}") not in seen
                or (not partial and seen[uid] < r["observed"])
                or (not partial and not reused and seen[uid] == r["observed"])]
    else:
        day = trending.capture(db, client, datetime.now(timezone.utc))
        rows = db.execute("SELECT * FROM github_trending WHERE day=? ORDER BY rank", (day.isoformat(),)).fetchall()
        days = trending.days_listed(db, day)
        gone = sum(not row["listed"] for row in rows)
        note = f"日榜，当天第 {max(row['readings'] for row in rows)} 次读取"
        if gone:
            note += f"，{gone} 个仓库今天上过榜、现在已不在榜上，仍保留"
    items = []
    for row in rows:
        repo, rid = row["repo"], row["repo_id"]
        uid = f"id:{rid}" if rid else "repo:" + repo.casefold()
        # A day's first sighting dates the entry. The numbers are from the last time the board listed it.
        metrics = dict(observed=(row["seen"] or row["observed"]) if not search_pages else row["observed"],
                       repo=repo, repo_id=rid, stars=row["stars"])
        if search_pages:
            via = github_search.search_url(day, row["page"] if row["source"] == "page" else 1, span)
            metrics.update(rank=row["position"], growth=row["growth"], fresh=bool(row["fresh"]),
                           created=row["created"])
            if batch := suspect.get(rid):
                metrics["batch"] = batch.stored()
            details = dict(forks=row["forks"], language=row["language"], topics=json.loads(row["topics"] or "[]"),
                           license=row["license"], owner_type=row["owner_type"], homepage=row["homepage"],
                           pushed=row["pushed"], size=row["size"], open_issues=row["open_issues"])
        else:
            via = trending.URL
            # days counts the UTC days the repository has been on the board, however often a day was read.
            metrics.update(today=row["today"], days=days.get(rid, 1), on_board=bool(row["listed"]))
            if row["listed"]:
                metrics["rank"] = row["rank"]
            details = dict(language=row["language"], forks=row["forks"])
        # Empty fields are left out rather than stored as blanks.
        metrics.update({key: value for key, value in details.items() if value not in (None, "", [])})
        items.append(Signal(uid, repo, f"https://github.com/{repo}",
                            summary=row["description"], via=via, metrics=metrics))
    return Batch(items, f"{day} UTC {note}，项目用途和星数真实性待核对",
                 partial=partial, store=_mark(late) if search_pages and late else None)


def _mark(late):
    def store(db, run, kept):
        db.executemany("UPDATE channel_entries SET item=json_set(item,'$.metrics.batch',json(?)) "
                       "WHERE feed='github-search' AND uid=?",
                       [(json.dumps(batch.stored()), uid) for uid, batch in late.items()])
    return store


def _papers(db, client, requested=None):
    day = papers.capture(db, client, requested)
    edition = db.execute("""
        SELECT * FROM paper_editions WHERE day=? ORDER BY id DESC LIMIT 1
    """, (day.isoformat(),)).fetchone()
    via = f"{papers.URL}/date/{day}" if requested else papers.URL
    items = []
    for row in db.execute("""
        SELECT * FROM daily_papers JOIN paper_metadata USING(edition, paper_id)
        WHERE edition=? ORDER BY position
    """, (edition["id"],)):
        pid = row["paper_id"]
        items.append(Signal(pid, row["title"], f"{papers.URL}/{pid}", row["published"],
                            summary=row["abstract"], via=via, metrics={
                                "listed": day.isoformat(), "rank": row["position"], "votes": row["votes"],
                                "organization": row["organization"], "authors": json.loads(row["authors"]),
                                "repo": row["repo"], "stars": row["stars"]}))
    note = f"上榜日 {day}"
    if missing := sum(not item.summary for item in items):
        note += f"，{missing} 篇缺原始摘要"
    previous = edition["previous_day"]
    if previous and not db.execute("SELECT 1 FROM paper_editions WHERE day=?", (previous,)).fetchone():
        note += f"，未保存上期 {previous}"
    return Batch(items, note)


def _community_project(db, client, repo):
    """Only resolve a repository root actually observed in a public post."""
    url = f"https://github.com/{repo}"
    for feed, raw in db.execute("""
        SELECT feed,item FROM channel_entries WHERE feed IN ('hn','v2ex','forum/google','forum/grok')
    """):
        item = json.loads(raw)
        links = ([item["url"]] if feed == "hn" else
                 [r["url"] for r in item["metrics"]["references"] if r["kind"] == "项目"])
        if any(canonical(link).casefold() == url.casefold() for link in links):
            break
    else:
        raise CollectionError("本地社区主帖没有这个项目的直接链接")
    rid, description = trending.project(client.get(url, follow=False), repo)
    previous = {r[0] for r in db.execute("""
        SELECT json_extract(item,'$.metrics.repo_id') FROM channel_entries
        WHERE (feed IN ('trending','github-search') OR feed LIKE 'github/%')
        AND json_extract(item,'$.metrics.repo')=? COLLATE NOCASE
    """, (repo,)) if r[0]}
    if previous and previous != {rid}:
        raise CollectionError("项目全名对应的仓库编号发生变化，暂不关联")
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    item = Signal(f"id:{rid}", repo, url, summary=description,
                  metrics=dict(repo=repo, repo_id=rid, observed=stamp, homepage=True))
    return Batch([item], "已核对主帖中的公开仓库及简介，未下载或运行代码")


def _paper_repo(db, client, pid):
    row = db.execute("""
        SELECT json_extract(item,'$.metrics.repo') FROM channel_entries WHERE feed='papers' AND uid=?
    """, (pid,)).fetchone()
    if not row or not row[0] or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", row[0]):
        raise CollectionError("本地论文没有可核对的仓库")
    repo = row[0]
    matches = list(db.execute("""
        SELECT json_extract(item,'$.metrics.repo_id') FROM channel_entries
        WHERE feed='github-search' AND json_extract(item,'$.metrics.repo')=? COLLATE NOCASE
    """, (repo,)))
    if len(matches) != 1 or not matches[0][0] or repo.split("/")[1] in (".", ".."):
        raise CollectionError("未在本地新建仓库搜索结果中找到唯一编号")
    rid = matches[0][0]
    if db.execute("""
        SELECT 1 FROM channel_entries WHERE feed='papers' AND uid<>?
        AND json_extract(item,'$.metrics.repo')=? COLLATE NOCASE
    """, (pid, repo)).fetchone():
        raise CollectionError("多篇论文使用同一仓库，分开保留")
    data = client.get(f"https://github.com/{repo}", follow=False)
    href = papers.readme_paper(data, repo, rid, pid)
    return Batch([], f"已核实 {repo} 的 README 指回论文 {pid}", (pid, repo, rid, href))


def _wechat(db, client, feed, url):
    index = wechat.parse_index(client.get(url))
    items, bodies = [], {}
    gaps = 0
    kept = []
    for mid in sorted(index.batches, key=index.times.get, reverse=True):
        articles = index.batches[mid]
        gap, cut = wechat.check_batch(index, mid)
        gaps += gap
        if cut and not gap:
            kept = sorted(articles)
        for idx, post in sorted(articles.items()):
            uid = f"{index.account}:{mid}:{idx}"
            lead = _plain_text(post.description)
            metrics = dict(account=index.account, mid=mid, idx=idx, name=index.heading)
            if cut and not gap:
                # Later checks must not mistake the feed's own limit for missing articles.
                metrics["window_edge"] = True
            items.append(Signal(uid, post.title, post.url, index.times[mid].isoformat(),
                                "" if lead == post.title else lead[:280], via=url, metrics=metrics))
            if post.body:
                bodies[uid] = post.body

    note = f"{len(index.batches)} 批，正文取自订阅，没能和微信原文核对"
    if missing := len(items) - len(bodies):
        note += f"，{missing} 篇订阅里没有正文"
    if kept:
        note += f"，最早一批只剩第 {'、'.join(map(str, kept))} 篇，前面的已超出订阅保留的篇数"
    if gaps:
        note += f"，其中 {gaps} 批有缺号"
    previous = {r[0] for r in db.execute("""
        SELECT uid FROM channel_entries WHERE feed=? AND last_run=(
            SELECT max(id) FROM channel_runs WHERE feed=? AND status='ok')
    """, (feed, feed))}
    if previous and not previous.intersection(item.uid for item in items):
        if any(key.rsplit(":", 2)[0] != index.account for key in previous):
            raise CollectionError("订阅的公众号标识变化，请核对账号")
        note += "，与上次订阅没有重合，可能漏收"
    return Batch(items, note, bodies=bodies)


def _hn(client, day):
    # The day that is still running may have nothing above the line yet. That is an answer, not a failure.
    found = discussions.lookup(client, day, unfinished=day >= datetime.now(timezone.utc).date())
    items, bodies = [], {}
    for story in found:
        thread = f"https://news.ycombinator.com/item?id={story.id}"
        items.append(Signal(str(story.id), clean(story.title), story.original or thread,
                            story.created.isoformat(), via=thread,
                            metrics=dict(points=story.points, comments=story.comments)))
        # Only what the author wrote under the title. Comments are never read.
        if text := post_from_html(story.text):
            bodies[str(story.id)] = text
    return Batch(items, f"UTC 发帖日 {day}，读取时至少 50 分，{len(bodies)} 帖带作者正文，未访问主帖外链", bodies=bodies)


def _reddit_batch(db, name, found, scope):
    if not found:
        raise CollectionError(NOTHING + "，请核对 subreddit 名称，或稍后再试")
    items, bodies = [], {}
    for p in found:
        if p.score < reddit.MIN_SCORE:
            continue
        # A different listing may have less text or omit the original link.
        old = db.execute("SELECT item, body FROM channel_entries LEFT JOIN channel_bodies USING(feed,uid) "
                         "WHERE feed=? AND uid=?", ("reddit/" + name, p.id)).fetchone()
        url = p.link or (json.loads(old["item"])["url"] if old else p.thread)
        items.append(Signal(p.id, p.title, url, p.created.isoformat(), via=p.thread,
                            metrics=dict(points=p.score, comments=p.comments, subreddit=name)))
        prior = (old["body"] or "") if old else ""
        if p.text and not (prior and (p.text in MEDIA or prior.startswith(p.text))):
            bodies[p.id] = p.text
    return Batch(items, f"{scope}，读取时至少 {reddit.MIN_SCORE} 分的 {len(items)} 帖，"
                        f"保存 {len(bodies)} 帖的主帖正文，不保存用户名。未访问 Reddit 和帖子外链", bodies=bodies,
                 latest=max(p.created for p in found))


def _weekly_reddit(db, client, name):
    calls, count = client.requests, client.items
    found = client.week(name)
    return _reddit_batch(db, name, found, f"Redlisten 近 7 天周榜，{client.requests - calls} 次请求，"
                                          f"返回 {client.items - count} 条")


def _linuxdo(path):
    reading = linuxdo.load(path, datetime.now(timezone.utc))
    items = [Signal(str(t.id), t.title, t.url, t.created.isoformat(), via=linuxdo.SOURCE,
                    metrics=dict(likes=t.likes, comments=t.replies, views=t.views,
                                 category=t.category, tags=list(t.tags)))
             for t in reading.topics if t.likes >= linuxdo.MIN_LIKES]
    seen = reading.observed.isoformat(timespec="minutes")
    return Batch(items, f"浏览器读取于 {seen}，当天热门 {reading.pages} 页共 {reading.seen} 个主题，"
                        f"文件里 {len(reading.topics)} 个，点赞不少于 {linuxdo.MIN_LIKES} 的 {len(items)} 个。"
                        "由 agent 在本机 Chrome 读取后导入，程序没有访问 linux.do")


def _producthunt(db, path):
    board = producthunt.load(path, datetime.now(timezone.utc))
    day = board.day.isoformat()
    items = [Signal(f"{day}/{l.slug}", l.name, l.url, day, l.tagline, via=producthunt.source(board.day),
                    metrics=dict(listed=day, rank=l.rank, votes=l.votes, comments=l.comments, tags=list(l.topics)))
             for l in board.launches]
    # A product can move to another slug between the first reading and tomorrow's recheck.
    # Only a unique, otherwise identical position on this same board establishes a rename.
    previous = [Signal(**json.loads(row[0])) for row in db.execute(
        "SELECT item FROM channel_entries WHERE feed='producthunt' AND uid GLOB ?", (day + "/*",))]

    def position(item):
        return (item.metrics.get("rank"), item.title, item.summary, tuple(item.metrics.get("tags", ())))

    old = {position(item): item for item in previous}
    counts = Counter(map(position, previous))
    current = Counter(map(position, items))
    known = {item.uid for item in previous}
    present = {item.uid for item in items}
    for i, item in enumerate(items):
        key = position(item)
        if (item.uid not in known and item.summary and counts[key] == current[key] == 1
                and old[key].uid not in present):
            # The original URL belongs to the evidence digest and any already verified launch body.
            items[i] = replace(item, uid=old[key].uid, url=old[key].url,
                               metrics=dict(item.metrics, listed_url=item.url))
    after = f"之后又读了 {len(board.below)} 名，最高 {max(votes for _, votes in board.below)} 票"
    seen = board.observed.isoformat(timespec="minutes")
    return Batch(items, f"太平洋时间 {day} 的全部发布榜，浏览器读取于 {seen}，票数不少于 {producthunt.MIN_VOTES} 的 "
                        f"{len(items)} 项，{after}。由 agent 在本机 Chrome 读取后导入，程序没有访问 producthunt.com")


def _topics(topics, note):
    """The first post arrives with the list, so it is kept without another request."""
    items = [Signal(str(t.id), t.title, t.url, t.created.isoformat(), via=t.url,
                    metrics=dict(comments=t.replies, node=t.node,
                                 references=[r for r in t.references if not is_changelog("", r["url"])]))
             for t in topics]
    bodies = {str(t.id): t.body for t in topics if t.body}
    return Batch(items, f"{note}。保存 {len(bodies)} 帖的主帖正文，不保存回复和用户名", bodies=bodies)


def _v2ex(client):
    return _topics(discussions.latest_topics(client), "仅最新主题窗口，可能漏收。不打开外链")


def _google_forum(client):
    topics, likes, unread = forum.hot(client)
    note = f"近 7 天热门榜 {len(likes)} 帖，整个主题至少 {forum.MIN_LIKES} 赞的 {len(topics) + len(unread)} 帖，按发帖时间取日"
    if unread:
        note += "。在榜单的订阅里核对不上、没有收：" + "、".join(f"{forum.ORIGIN}/t/{tid}" for tid in unread)
    batch = _topics(topics, note)
    items = [replace(item, metrics=dict(likes=likes[int(item.uid)], **item.metrics)) for item in batch.items]
    return replace(batch, items=items, partial=bool(unread), window=(forum.HOT, *map(str, likes)))


def _grok_forum(client):
    topics, counts = forum.grok(client)
    parts = "、".join(f"{name} {kept}/{seen}" for name, (seen, kept) in counts.items())
    return _topics(topics, f"栏目订阅中留下的主题数/订阅条数：{parts}。按发帖时间取日，每个栏目只读订阅里最新的一批。"
                           "不收 Support、Ideas、Account & Billing、Meta 和扩展认证申请")


def _hf_blog(client):
    posts = hf_blog.articles(client)
    items = [Signal(post.url, post.title, post.url, post.day,
                    metrics=dict(byline=post.byline, all_hf=post.all_hf)) for post in posts]
    marked = sum(p.all_hf for p in posts)
    return Batch(items, f"{marked} 篇作者均有 HF 标记，不能由此认定机构正式发稿")


def _jike(client, name, url):
    posts, total = jike.listing(client.get(url), name, url)
    items = [Signal(p.uid, p.excerpt, "https://m.okjike.com/originalPosts/" + p.uid,
                    p.published, via=url, metrics=dict(likes=p.likes, comments=p.comments))
             for p in posts]
    return Batch(items, f"首页 {total} 张卡片，保留入选帖子的完整文字，非连续时间线，可能漏收",
                 bodies={p.uid: p.body for p in posts})


def _news(client):
    articles, total = media.verge(client.get(media.VERGE))
    items = [Signal(a.uid, a.title, a.url, a.published, via=media.VERGE,
                    metrics=dict(tags=[a.category], kind=a.kind)) for a in articles]
    return Batch(items, f"首页主列表 {total} 项，只取公开标题、日期、分类和链接，未读取正文")


def _models(client):
    listed, chosen = models.reading(client, [1, 2, 3])
    items = [Signal(m.name, m.name, m.url, via=models.LIST,
                    metrics=dict(rank=m.rank, group=m.group, relation=m.relation)) for m in chosen]
    return Batch(items, f"仅核对前三项公开模型卡片和关系树，未下载权重。首页 {len(listed)} 行的名次和读数另存",
                 board=tuple((row.name, row.rank, row.numbers()) for row in listed))


def _begin(db, feed, observed, day=None):
    return db.execute("""
        INSERT INTO channel_runs(feed, observed, status, accepted, note, stopped_host, query_day)
        VALUES (?, ?, 'running', 0, '', '', ?)
    """, (feed, observed, str(day or ""))).lastrowid


def note_gap(db, feed, kind, since, until, observed, note):
    db.execute("INSERT INTO channel_gaps (feed, kind, since, until, observed, note) VALUES (?,?,?,?,?,?)",
               (feed, kind, since, until, observed, note))


def _section(feed, item):
    """Lists that one feed is made of, each with its own turnover. The Grok forum is read as four categories."""
    return item["metrics"].get("node", "").split(" / ")[0] if feed == "forum/grok" else ""


def _turnover(db, feed, run, items, window=()):
    """Whether this reading shares nothing with the last good one, per list. Returns (since, list name) pairs.

    Only sources that show what is current can lose something this way. A reading of one named day
    or edition is no such list. A reading that keeps only part of what the list showed is compared by
    all the list showed: what it kept changes from one reading to the next even when the list hardly moved.
    """
    if not feed.startswith(_CURRENT_ONLY):
        return []
    last = db.execute("""
        SELECT id, observed FROM channel_runs WHERE feed=? AND status='ok' AND query_day='' AND id<>?
        ORDER BY id DESC LIMIT 1
    """, (feed, run)).fetchone()
    if not last:
        return []
    if window:
        row = db.execute("SELECT ids FROM channel_windows WHERE run=?", (last["id"],)).fetchone()
        shown = json.loads(row[0]) if row else [""]
        # When the reading before kept no list, or was of another one, there is nothing sound to compare with.
        return [(last["observed"], "")] if shown[0] == window[0] and not set(shown[1:]) & set(window[1:]) else []
    before, now = {}, {}
    for uid, raw in db.execute("SELECT uid, item FROM channel_entries WHERE feed=? AND last_run=?", (feed, last["id"])):
        before.setdefault(_section(feed, json.loads(raw)), set()).add(uid)
    for item in items:
        now.setdefault(_section(feed, asdict(item)), set()).add(item.uid)
    return [(last["observed"], name) for name, uids in sorted(now.items())
            if before.get(name) and not uids & before[name]]


def _record(db, feed, observed, batch, *, run=None):
    accepted, seen = [], set()
    for item in batch.items:
        if not item.uid or not item.title.strip() or item.uid in seen:
            raise CollectionError("条目编号重复或缺少标题、编号")
        seen.add(item.uid)
        canonical(item.url)
        if item.via:
            canonical(item.via)
        if not titled(feed) or not is_changelog(item.title, item.url):
            accepted.append((feed, item.uid, json.dumps(asdict(item), ensure_ascii=False)))
    note = batch.note
    if len(seen) > len(accepted):
        note += f" 排除更新日志或版本说明 {len(seen) - len(accepted)} 条"
    shown = ()
    if feed in _EVERY_READING:
        # A board is kept as it stood: every row it listed, with what this reading said.
        shown = batch.board
        if not all(uid for uid, _, _ in shown) or len({uid for uid, _, _ in shown}) != len(shown):
            raise CollectionError("榜单读数缺条目编号或编号重复")
    with db:
        if run is None:
            run = _begin(db, feed, observed)
        kept = {uid for _, uid, _ in accepted}
        for since, name in _turnover(db, feed, run, [item for item in batch.items if item.uid in kept],
                                     batch.window):
            where = f"{name} 栏目" if name else "这次"
            if "没有重合" not in note:
                note += f"，{where}和上次读到的列表没有重合，中间可能有没看到的"
            note_gap(db, feed, TURNOVER, since, observed, observed,
                     f"{where}读到的列表和上次没有一条相同，{since} 到 {observed} 之间可能有没看到的条目")
        db.execute("UPDATE channel_runs SET status=?, accepted=?, note=? WHERE id=?",
                   ("partial" if batch.partial else "ok", len(accepted), note, run))
        if batch.window:
            # Only the newest is ever compared with.
            db.execute("DELETE FROM channel_windows WHERE run IN (SELECT id FROM channel_runs WHERE feed=?)", (feed,))
            db.execute("INSERT INTO channel_windows VALUES (?, ?)", (run, json.dumps(batch.window)))
        if batch.paper_link:
            db.execute("INSERT INTO paper_links VALUES (?, ?, ?, ?, ?)", (run, *batch.paper_link))
        db.executemany("""
            INSERT INTO channel_entries VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(feed,uid) DO UPDATE SET item=excluded.item, last_run=excluded.last_run
        """, ((*row, run, run) for row in accepted))
        db.executemany("""
            INSERT INTO channel_bodies VALUES (?, ?, ?, ?)
            ON CONFLICT(feed,uid) DO UPDATE SET body=excluded.body, run=excluded.run
            WHERE body IS NOT excluded.body
        """, ((feed, uid, body, run) for uid, body in batch.bodies.items() if uid in kept))
        if batch.store:
            batch.store(db, run, kept)
        # A rank that is not a whole number stays in the metrics only.
        db.executemany("INSERT INTO channel_readings VALUES (?, ?, ?, ?, ?)", (
            (run, feed, uid, rank if type(rank) is int else None, json.dumps(numbers, ensure_ascii=False))
            for uid, rank, numbers in shown))
        first = db.execute("SELECT count(*) FROM channel_entries WHERE first_run=?", (run,)).fetchone()[0]
    if batch.paper_link:
        return note
    return f"保留 {len(accepted)}，本入口首次入库 {first}。{note}"


def collect_feed(db, feed, read, *, day=None):
    observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with db:
        run = _begin(db, feed, observed, day)
    label = f"{feed} {day}" if day else feed
    try:
        batch = read()
        detail = _record(db, feed, observed, batch, run=run)
    except (CollectionError, ValueError, OverflowError, OSError) as exc:
        host = exc.host if isinstance(exc, Restricted) else ""
        with db:
            db.execute("""
                UPDATE channel_runs SET status='error', note=?, stopped_host=? WHERE id=?
            """, (str(exc), host, run))
        print(f"{label} 没能核实。{exc}", file=sys.stderr, flush=True)
        return False
    if batch.partial:
        print(f"{label} 没有读全。{detail}", file=sys.stderr, flush=True)
        return False
    print(f"{feed} {detail}", flush=True)
    return True


def prepare(db):
    """Create the channel tables, and close runs that an interrupted task left open."""
    db.executescript(_SCHEMA)
    with db:
        if "query_day" not in {r[1] for r in db.execute("PRAGMA table_info(channel_runs)")}:
            db.execute("ALTER TABLE channel_runs ADD COLUMN query_day TEXT NOT NULL DEFAULT ''")
        db.execute("UPDATE channel_runs SET status='error', note='上次采集中断' WHERE status='running'")


def _missed(db, feed, today, back):
    """Days before the ones a run always reads that were never read, up to a week ago.

    A day counts as read only when it was read after it had ended: a reading made while the day was
    still going on saw part of it. Days before the first successful one are left alone, or a new
    library would start with a backlog.
    """
    done = {row[0] for row in db.execute(
        "SELECT query_day FROM channel_runs WHERE feed=? AND status='ok' AND query_day<>'' "
        "AND substr(observed, 1, 10) > query_day", (feed,))}
    days = [today - timedelta(days=n) for n in range(back + 1, 8)]
    return [day for day in days if done and min(done) < day.isoformat() and day.isoformat() not in done]


def _archive_lag(db, day, reached, silent):
    """Say so when the Reddit archive ends well before the day it was asked for does.

    Posts arrive in the archive some time after they are written. A day that looks complete can
    still grow, which is why several days are read again. This only puts the delay on record.
    reached holds the newest post of each board that answered, silent says one answered with nothing.
    """
    end = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(days=1)
    if not reached and silent:
        since, text = (end - timedelta(days=1)), f"归档里还没有 {day} 的帖子"
    elif len(reached) > 1 and end - max(reached) > ARCHIVE_SLACK:
        # One quiet board proves nothing. Several that all stop at the same hour do.
        since, text = max(reached), f"归档里 {day} 最晚的帖子在 {max(reached):%H:%M} UTC，之后的还没有收录"
    else:
        return
    observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with db:
        note_gap(db, "reddit", LAG, since.isoformat(timespec="seconds"), end.isoformat(timespec="seconds"),
                 observed, text + "，之后几天回查时会补上")
    print(f"reddit {text}，归档可能滞后或停更，之后几天回查时会补上", file=sys.stderr, flush=True)


def _earlier_editions(db, client, day, least):
    """Read the editions before this one again, following the dates the site itself gives.

    Papers are added to an edition for days, and days without an edition are simply not in the chain.
    The first `least` editions are read again whatever is stored. Beyond them the walk goes on through
    what is stored, which costs no request, and reads only the holes: editions that were never stored
    although an older one was, as a stopped machine or a failed page leaves them. What lies before the
    oldest stored edition is history and is not fetched. True when nothing is left unread.
    """
    def before(edition):
        row = db.execute("SELECT previous_day FROM paper_editions WHERE day=? ORDER BY id DESC LIMIT 1",
                         (str(edition),)).fetchone()
        return date.fromisoformat(row[0]) if row and row[0] else None

    def stored(edition):
        return db.execute("SELECT 1 FROM paper_editions WHERE day=?", (str(edition),)).fetchone()

    def older(edition):
        return db.execute("SELECT 1 FROM paper_editions WHERE day<?", (str(edition),)).fetchone()

    def hole(edition):
        return not stored(edition) and older(edition)

    if day is None:
        return False  # The latest edition could not be read, so there is no chain to follow.
    ok, read, depth = True, 0, 0
    wanted = before(day)
    while wanted and read < EDITIONS and depth < DEEPEST:
        following = None
        if depth < least or hole(wanted):
            new = not stored(wanted)
            read += 1
            if not collect_feed(db, "papers", lambda: _papers(db, client, wanted), day=wanted):
                ok = False
                if new:
                    # Only this page says which edition came before it. The walk goes on from the newest
                    # edition in the library that is older, so one page that stays unreadable does not
                    # hide every hole behind it. What lies between the two cannot be known this time.
                    row = db.execute("SELECT max(day) FROM paper_editions WHERE day<?", (str(wanted),)).fetchone()
                    following = date.fromisoformat(row[0]) if row[0] else None
                    observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    with db:
                        note_gap(db, "papers", NO_EDITION, str(wanted), str(wanted), observed,
                                 f"{wanted} 这一期没读到，它和 {following or '更早'} 之间还有没有别的期次这次查不了")
                    if following is None:
                        break
        elif not older(wanted):
            break  # The oldest edition in the library. Nothing behind it is owed.
        depth += 1
        wanted = following or before(wanted)
    if wanted and read == EDITIONS and hole(wanted):
        observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with db:
            note_gap(db, "papers", NO_EDITION, str(wanted), str(wanted), observed,
                     f"一次最多回查 {EDITIONS} 期，{wanted} 及更早的期次还没有保存")
        print(f"papers 一次最多回查 {EDITIONS} 期，{wanted} 及更早的期次留到下次", file=sys.stderr, flush=True)
        ok = False
    return ok


class _OfficialSites:
    """Separate network clients across hosts. Share rate limits and any refusal within one host."""
    browser = False

    def __init__(self, skipped):
        self.skipped = set(skipped or ())
        self.hosts = {}
        self.lock = Lock()

    def get(self, url, **kwargs):
        from .http import Client

        host = urlsplit(url).hostname
        with self.lock:
            if host not in self.hosts:
                client = Client(official=True)
                client.skip_hosts(self.skipped, explicit=True)
                self.hosts[host] = client, Lock()
            client, lock = self.hosts[host]
        with lock:
            return client.get(url, **kwargs)


def gather(args, sources, channels):
    from .http import Client

    channels = set(args.channel or channels)
    active = {s.id: s for s in sources if s.rule}
    if args.source and ("official" not in channels or set(args.source) - active.keys()):
        raise ValueError("--source 只用于已接入的官网来源，请核对来源和渠道")
    if args.account and "wechat" not in channels:
        raise ValueError("--account 只用于 wechat 渠道")
    if args.forum and "forum" not in channels:
        raise ValueError("--forum 只用于 forum 渠道")
    if args.circle and "jike" not in channels:
        raise ValueError("--circle 只用于 jike 渠道")
    # Grok answers for named accounts and one day. Without it, the whole list is read through FxTwitter.
    grok = bool(args.x_task or args.x_build or args.x_bot)
    if "x" in channels:
        if args.x_task and (args.x_handle or args.x_date):
            raise ValueError("已有 X 任务请勿重新指定账号或日期")
        if args.x_task and args.x_build:
            raise ValueError("已有 X 任务只用 --x-task 导入，不能同时提交给 Build")
        if grok and not args.x_task and not args.x_handle:
            raise ValueError("--x-build 和 --x-bot 要用 --x-handle 点名账号")
        if grok and args.x_hours is not None:
            raise ValueError("--x-hours 只用于默认的 FxTwitter 入口，Grok 用 --x-date 指定一天")
        if not grok and (args.x_date or args.x_timeout is not None):
            raise ValueError("--x-date 和 --x-timeout 只用于 Grok 入口，FxTwitter 用 --x-hours 指定回读多久")
        if args.x_hours is not None and not 1 <= args.x_hours <= 336:
            raise ValueError("--x-hours 限 1 到 336 小时")
        if args.x_timeout is not None and not 1 <= args.x_timeout <= 3600:
            raise ValueError("--x-timeout 限 1 到 3600 秒")
        listed = [] if grok else x_accounts.chosen(args.x_handle)
    elif grok or args.x_handle or args.x_date or args.x_timeout is not None or args.x_hours is not None:
        raise ValueError("--x-* 选项需要指定 --channel x")
    if args.check_repo is not None and ("github" not in (args.channel or ())
            or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", args.check_repo)
            or args.check_repo.split("/")[1] in (".", "..")
            or is_changelog(args.check_repo, "https://github.com/" + args.check_repo)):
        raise ValueError("--check-repo 需要明确指定 github 渠道和要核对的仓库全名")
    today = datetime.now(timezone.utc).date()
    hn_days = list(dict.fromkeys(args.hn_date or ()))
    if hn_days and ("hn" not in channels or max(hn_days) > today):
        raise ValueError("--hn-date 只用于 hn 渠道，不能查未来的发帖日")
    if args.reddit_date and ("reddit" not in channels or args.reddit_date >= today):
        raise ValueError("--reddit-date 只用于 reddit 渠道，只能查已结束的发帖日")
    if args.reddit_back is not None and ("reddit" not in channels or args.reddit_date):
        raise ValueError("--reddit-back 只用于 reddit 渠道，不能和 --reddit-date 一起用")
    if args.reddit_source and "reddit" not in channels:
        raise ValueError("--reddit-source 只用于 reddit 渠道")
    dated = args.reddit_date or args.reddit_back
    if dated and args.reddit_source == "redlisten":
        raise ValueError("Redlisten 只读周榜，不能和 --reddit-date 或 --reddit-back 一起用")
    if args.github and "github" not in channels:
        raise ValueError("--github 只用于 github 渠道")
    if args.github_refresh is not None and ("github" not in channels or "search" not in (args.github or ("search",))
                                            or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", args.github_refresh)):
        raise ValueError("--github-refresh 只用于 GitHub 搜索，轮次名用 1 到 64 个小写字母、数字、短横线或下划线")
    if args.all_prompts and "official" not in channels:
        raise ValueError("--all-prompts 只用于官网采集")
    if args.papers_back is not None and ("papers" not in channels or args.papers_date):
        raise ValueError("--papers-back 只用于 papers 渠道，不能和 --papers-date 一起用")
    if args.subreddit and "reddit" not in channels:
        raise ValueError("--subreddit 只用于 reddit 渠道")
    forums = reddit.subreddits(args.subreddit or ()) if "reddit" in channels else []
    if "reddit" in (args.channel or ()) and not forums:
        raise ValueError("社区清单里还没有 subreddit，请用 --subreddit 指定")
    for name, file in (("linuxdo", args.linuxdo_file), ("producthunt", args.producthunt_file)):
        if bool(file) != (name in channels):
            raise ValueError(f"{name} 渠道要和 --{name}-file 一起用，文件由 agent 在浏览器里读取后写出")
    if args.papers_date and ("papers" not in channels or args.papers_date > today):
        raise ValueError("--papers-date 只用于 papers 渠道，不能查未来的上榜日")
    if args.check_paper_repo is not None and (
            not re.fullmatch(r"[0-9]{4}\.[0-9]{4,5}", args.check_paper_repo)
            or not set(args.channel or ()) & {"github", "papers"}):
        raise ValueError("--check-paper-repo 需要论文编号和明确指定的 github 或 papers 渠道")
    feeds = {}
    if "wechat" in channels:
        feeds = wechat.subscriptions(args.account) if args.account else wechat.default_subscriptions()
    circles = jike.circles(args.circle or ("AI探索站",)) if "jike" in channels else {}
    parallel = (channels == {"official"} and not args.browser
                and os.environ.get("MY_AI_NEWS_OFFICIAL_PARALLEL") == "1")
    client = _OfficialSites(args.skip_host) if parallel else Client(browser=args.browser, official=True)
    if args.skip_host and not parallel:
        client.skip_hosts(set(args.skip_host), explicit=True)
    # Never hold the shared archive lock while waiting on an external agent.
    if grok:
        task, rows = x_posts.prepare(args, args.data_dir or DEFAULT_DIR)
    ok = True
    with database(args.data_dir or DEFAULT_DIR) as db:
        prepare(db)
        if "official" in channels:
            selected = [s for s in active.values() if not args.source or s.id in args.source]

            def now():
                return datetime.now(timezone.utc).isoformat(timespec="seconds")

            results = (read_ahead(db, selected, client, now, all_prompts=args.all_prompts) if parallel else
                       ((source, update(db, source, client, now(), all_prompts=args.all_prompts)) for source in selected))
            for source, result in results:
                failed = result.status in ("error", "partial")
                label = "没能核实" if failed else "首次建基线" if result.status == "baseline" else "检查完成"
                print(f"official/{source.id} {label}，保留 {result.count}，新增 {result.new}。{result.note}",
                      file=sys.stderr if failed else sys.stdout, flush=True)
                ok &= not failed
        if "github" in channels:
            if "trending" in (args.github or ("trending",)):
                ok &= collect_feed(db, "trending", lambda: _github(db, client))
            if "search" in (args.github or ("search",)):
                ok &= collect_feed(db, "github-search", lambda: _github(
                    db, client, search_pages=args.github_pages, refresh=args.github_refresh))
        for url, name in feeds.items():
            feed = f"wechat/{name}"
            ok &= collect_feed(db, feed, lambda: _wechat(db, client, feed, url))
        if grok:
            for handle in task.handles:
                feed = x_accounts.listed()[handle.lower()].feed
                ok &= collect_feed(db, feed, lambda: x_posts.batch(db, task, handle, rows), day=task.day)
        if "hn" in channels:
            for day in hn_days or [*(today - timedelta(days=n) for n in (1, 2)), *_missed(db, "hn", today, 2)]:
                ok &= collect_feed(db, "hn", lambda: _hn(client, day), day=day)
        if "reddit" in channels and not forums:
            print("reddit 社区清单里还没有 subreddit，本次跳过", flush=True)
        elif forums and not dated and args.reddit_source != "arctic-shift":
            weekly = redlisten.Client(args.skip_host or ())
            for name in forums:
                ok &= collect_feed(db, "reddit/" + name, lambda: _weekly_reddit(db, weekly, name))
            print(weekly.usage(), flush=True)
        elif forums:
            back = args.reddit_back or 3
            wanted = [(name, day) for name in forums for day in ([args.reddit_date] if args.reddit_date else [
                *(today - timedelta(days=n) for n in range(1, back + 1)),
                *_missed(db, "reddit/" + name, today, back)])]
            down, reached, silent = False, {}, set()

            def read_reddit():
                nonlocal down
                try:
                    found = reddit.posts(client, name, day)
                    batch = _reddit_batch(db, name, found, f"Arctic Shift UTC 发帖日 {day}，当天 {len(found)} 帖")
                except reddit.Outage:
                    down = True
                    raise
                except CollectionError as exc:
                    if str(exc).startswith(NOTHING):
                        silent.add(day)
                    raise
                reached.setdefault(day, []).append(batch.latest)
                return batch

            for n, (name, day) in enumerate(wanted, 1):
                ok &= collect_feed(db, "reddit/" + name, read_reddit, day=day)
                if down:
                    print(f"reddit 归档服务出错，剩下 {len(wanted) - n} 次读取这次不再请求，"
                          "最近 7 天没读到的日子下次运行会补", file=sys.stderr, flush=True)
                    break
            if forums and not args.reddit_date and not down:
                newest = today - timedelta(days=1)
                _archive_lag(db, newest, reached.get(newest, ()), newest in silent)
        if "linuxdo" in channels:
            ok &= collect_feed(db, "linuxdo", lambda: _linuxdo(args.linuxdo_file))
        if "producthunt" in channels:
            ok &= collect_feed(db, "producthunt", lambda: _producthunt(db, args.producthunt_file))
        if "v2ex" in channels:
            ok &= collect_feed(db, "v2ex", lambda: _v2ex(client))
        if "forum" in channels:
            for site in args.forum or ("google", "grok"):
                read = (lambda: _google_forum(client)) if site == "google" else (lambda: _grok_forum(client))
                ok &= collect_feed(db, "forum/" + site, read)
        if name := args.check_repo:
            ok &= collect_feed(db, "github/" + name.casefold(), lambda: _community_project(db, client, name))
        for name, url in circles.items():
            ok &= collect_feed(db, "jike/" + name, lambda: _jike(client, name, url))
        if "papers" in channels:
            def read_papers():
                batch = _papers(db, client, args.papers_date)
                # The homepage can lag behind an explicit backfill. Review this exact edition.
                args.collected_papers_day = date.fromisoformat(batch.items[0].metrics["listed"])
                return batch

            ok &= collect_feed(db, "papers", read_papers, day=args.papers_date)
            if args.papers_back:
                ok &= _earlier_editions(db, client, getattr(args, "collected_papers_day", None), args.papers_back)
        if pid := args.check_paper_repo:
            ok &= collect_feed(db, "papers/" + pid, lambda: _paper_repo(db, client, pid))
        if "hf-blog" in channels:
            ok &= collect_feed(db, "hf-blog", lambda: _hf_blog(client))
        if "news" in channels:
            ok &= collect_feed(db, "news/the-verge", lambda: _news(client))
        if "models" in channels:
            ok &= collect_feed(db, "models", lambda: _models(client))
    if "x" in channels and not grok:
        # Reading the list takes minutes. Each account is stored on its own, outside the lock held above.
        ok &= x_timeline.collect(args.data_dir or DEFAULT_DIR, listed, hours=args.x_hours, skip=args.skip_host)
    return int(not ok)
