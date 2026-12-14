"""Collect public channels in one locked database without issuing a report."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
import json
import re
import sys

from . import (discussions, forum, github_search, hf_blog, jike, media, models, papers, skills,
               terminal_bench, trending, wechat, weekly)
from .catalog import is_changelog
from .http import CollectionError, Restricted
from .items import canonical, clean
from .readers import _plain_text
from .state import DEFAULT_DIR, database, update

SAMPLE_ACCOUNTS = ("千问AI平台", "阿里技术", "机器之心", "量子位")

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
CREATE TABLE IF NOT EXISTS paper_links (
    run INTEGER PRIMARY KEY REFERENCES channel_runs(id),
    paper_id TEXT NOT NULL,
    repo TEXT NOT NULL,
    repo_id INTEGER NOT NULL,
    href TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS skill_matches (
    uid TEXT NOT NULL,
    repo TEXT NOT NULL,
    repo_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    PRIMARY KEY(uid, repo_id)
);
CREATE TABLE IF NOT EXISTS channel_entries (
    feed TEXT NOT NULL,
    uid TEXT NOT NULL,
    item TEXT NOT NULL,
    first_run INTEGER NOT NULL REFERENCES channel_runs(id),
    last_run INTEGER NOT NULL REFERENCES channel_runs(id),
    PRIMARY KEY(feed, uid)
);
"""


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


def _github(db, client, *, search_pages=None):
    if search_pages:
        day = github_search.capture(db, client, search_pages)
        rows = github_search.snapshot(db, day)
        note = f"搜索 {len(rows)} / {rows[0]['total']} 个仓库"
    else:
        day = trending.capture(db, client, datetime.now(timezone.utc))
        rows = db.execute("SELECT * FROM github_trending WHERE day=? ORDER BY rank", (day.isoformat(),)).fetchall()
        note = "日榜"
    items = []
    for row in rows:
        repo, rid = row["repo"], row["repo_id"]
        uid = f"id:{rid}" if rid else "repo:" + repo.casefold()
        metrics = dict(observed=row["observed"], repo=repo, repo_id=rid, stars=row["stars"])
        if search_pages:
            via = github_search.search_url(day, row["page"])
            metrics.update(rank=row["position"], growth=row["growth"])
        else:
            via = trending.URL
            metrics.update(rank=row["rank"], today=row["today"])
        items.append(Signal(uid, repo, f"https://github.com/{repo}",
                            summary=row["description"], via=via, metrics=metrics))
    return Batch(items, f"{day} UTC {note}，项目用途和星数真实性待核对")


def _papers(db, client, requested=None):
    day = papers.capture(db, client, requested)
    edition = db.execute("""
        SELECT * FROM paper_editions WHERE day=? ORDER BY id DESC LIMIT 1
    """, (day.isoformat(),)).fetchone()
    via = f"{papers.URL}/date/{day}" if requested else papers.URL
    items = []
    for row in db.execute("SELECT * FROM daily_papers WHERE edition=? ORDER BY position", (edition["id"],)):
        pid = row["paper_id"]
        items.append(Signal(pid, row["title"], f"{papers.URL}/{pid}", row["published"],
                            via=via, metrics={
                                "listed": day.isoformat(), "rank": row["position"], "votes": row["votes"],
                                "repo": row["repo"], "stars": row["stars"]}))
    note = f"上榜日 {day}"
    previous = edition["previous_day"]
    if previous and not db.execute("SELECT 1 FROM paper_editions WHERE day=?", (previous,)).fetchone():
        note += f"，未保存上期 {previous}"
    return Batch(items, note)


def _community_project(db, client, repo):
    """Only resolve a repository root actually observed in a public post."""
    url = f"https://github.com/{repo}"
    for feed, raw in db.execute("""
        SELECT feed,item FROM channel_entries WHERE feed IN ('hn','v2ex','forum/google')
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
    items = []
    gaps = 0
    kept = []
    for mid in sorted(index.batches, key=index.times.get, reverse=True):
        articles = index.batches[mid]
        gap, cut = wechat.check_batch(index, mid)
        gaps += gap
        if cut and not gap:
            kept = sorted(articles)
        for idx, (title, link, description) in sorted(articles.items()):
            uid = f"{index.account}:{mid}:{idx}"
            lead = _plain_text(description)
            metrics = dict(account=index.account, mid=mid, idx=idx, name=index.heading)
            if cut and not gap:
                # Later checks must not mistake the feed's own limit for missing articles.
                metrics["window_edge"] = True
            items.append(Signal(uid, title, link, index.times[mid].isoformat(),
                                "" if lead == title else lead[:280], via=url, metrics=metrics))

    note = f"{len(index.batches)} 批，仅读取订阅，正文没能核实"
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
    return Batch(items, note)


def _hn(client, day):
    posts = discussions.lookup(client, day)
    items = []
    for post in posts:
        thread = f"https://news.ycombinator.com/item?id={post.id}"
        items.append(Signal(str(post.id), clean(post.title), post.original or thread,
                            post.created.isoformat(), via=thread,
                            metrics=dict(points=post.points, comments=post.comments)))
    return Batch(items, f"UTC 发帖日 {day}，读取时至少 50 分，未访问主帖外链")


def _topics(topics):
    return [Signal(str(t.id), t.title, t.url, t.created.isoformat(), via=t.url,
                   metrics=dict(comments=t.replies, node=t.node,
                                references=[r for r in t.references if not is_changelog("", r["url"])]))
            for t in topics]


def _v2ex(client):
    items = _topics(discussions.latest_topics(client))
    return Batch(items, "仅最新主题窗口，可能漏收。只记录主帖里的 GitHub 链接，不打开外链")


def _google_forum(client):
    topics, cards, posts = forum.latest(client)
    return Batch(_topics(topics), f"活动页 {cards} 个主题，新帖订阅 {posts} 个，仅取两处能对上的主帖，"
                                  "按发帖时间取日，可能漏收")


def _hf_blog(client):
    posts = hf_blog.articles(client)
    items = [Signal(post.url, post.title, post.url, post.day,
                    metrics=dict(byline=post.byline, all_hf=post.all_hf)) for post in posts]
    marked = sum(p.all_hf for p in posts)
    return Batch(items, f"{marked} 篇作者均有 HF 标记，不能由此认定机构正式发稿")


def _jike(client, name, url):
    posts, total = jike.listing(client.get(url), name, url)
    items = [Signal(p.uid, p.excerpt, "https://m.okjike.com/originalPosts/" + p.uid,
                    p.published, via=url, metrics=dict(likes=p.likes, comments=p.comments, excerpt=True))
             for p in posts]
    return Batch(items, f"首页 {total} 张卡片，只取文字线索，非连续时间线，可能漏收")


def _news(client):
    articles, total = media.verge(client.get(media.VERGE))
    items = [Signal(a.uid, a.title, a.url, a.published, via=media.VERGE,
                    metrics=dict(tags=[a.category], kind=a.kind)) for a in articles]
    return Batch(items, f"首页主列表 {total} 项，只取公开标题、日期、分类和链接，未读取正文")


def _weekly(client):
    issue = weekly.current(client.get(weekly.INDEX, follow=False))
    links, total = weekly.tools(client.get(issue.url, follow=False), issue)
    items = [Signal(f"{issue.number}:{repo}", name, url, issue.month, via=issue.url,
                    metrics=dict(issue=issue.number, repo=repo, position=position))
             for repo, (position, name, url) in links.items()]
    return Batch(items, f"第 {issue.number} 期工具栏共 {total} 项，仅取直达 GitHub 的项目，"
                        "未访问所列仓库，AI 用途待核对")


def _skills(client):
    listings, shown, through = skills.listing(client)
    items = []
    for rank, url in shown.items():
        row = listings[rank - 1]
        source = row["source"]
        uid = source.casefold() + "/" + row["skillId"]
        items.append(Signal(uid, row["name"], url, via=skills.URL,
                            metrics=dict(rank=rank, origin=source, installs=row["installs"])))
    return Batch(items, f"仅取有详情链接的卡片，折叠 {through - len(shown)} 项、"
                        f"仅页面数据 {len(listings) - through} 项未收。安装统计窗口待核实")


def _bench(client):
    version, rows = terminal_bench.scores(client)
    items = []
    for rank, model, agent, rate, release in rows:
        uid = json.dumps([version, model, agent], ensure_ascii=False)
        items.append(Signal(uid, f"{model} · {agent}", terminal_bench.URL,
                            metrics=dict(version=version, model=model, agent=agent,
                                         rank=int(rank), rate=rate, release=release)))
    return Batch(items, f"Terminal-Bench {version}，发布日期不代表首次上榜时间")


def _models(client):
    chosen = models.sample(client, [1, 2, 3])
    items = [Signal(m.name, m.name, m.url, via=models.LIST,
                    metrics=dict(rank=m.rank, group=m.group, relation=m.relation)) for m in chosen]
    return Batch(items, "仅核对前三项公开模型卡片和关系树，未下载权重")


def _begin(db, feed, observed, day=None):
    return db.execute("""
        INSERT INTO channel_runs(feed, observed, status, accepted, note, stopped_host, query_day)
        VALUES (?, ?, 'running', 0, '', '', ?)
    """, (feed, observed, day.isoformat() if day else "")).lastrowid


def _remember_skill_matches(db):
    """Preserve a witnessed overlap before the next snapshot replaces either side."""
    ranked = {}
    for repo, rid, day in db.execute("""
        SELECT lower(json_extract(item,'$.metrics.repo')), json_extract(item,'$.metrics.repo_id'),
               date(json_extract(item,'$.metrics.observed'))
        FROM channel_entries WHERE feed IN ('trending','github-search')
    """):
        if rid and repo and day:
            ranked.setdefault((repo, day), set()).add(rid)
    if not ranked:
        return
    rows = []
    for uid, repo, day in db.execute("""
        SELECT s.uid, lower(json_extract(s.item,'$.metrics.origin')), date(r.observed)
        FROM channel_entries s
        JOIN channel_runs r ON r.id=s.last_run
        WHERE s.feed='skills' AND r.status='ok'
    """):
        ids = ranked.get((repo, day))
        if ids and len(ids) == 1:
            rows.append((uid, repo, next(iter(ids)), day))
    db.executemany("""
        INSERT INTO skill_matches(uid,repo,repo_id,day) VALUES (?,?,?,?)
        ON CONFLICT(uid,repo_id) DO NOTHING
    """, rows)


def _record(db, feed, observed, batch, *, run=None):
    accepted, seen = [], set()
    for item in batch.items:
        if not item.uid or not item.title.strip() or item.uid in seen:
            raise CollectionError("条目编号重复或缺少标题、编号")
        seen.add(item.uid)
        canonical(item.url)
        if item.via:
            canonical(item.via)
        if not is_changelog(item.title, item.url):
            accepted.append((feed, item.uid, json.dumps(asdict(item), ensure_ascii=False)))
    note = batch.note
    if len(seen) > len(accepted):
        note += f" 排除更新日志或版本说明 {len(seen) - len(accepted)} 条"
    with db:
        if run is None:
            run = _begin(db, feed, observed)
        db.execute("UPDATE channel_runs SET status='ok', accepted=?, note=? WHERE id=?",
                   (len(accepted), note, run))
        if batch.paper_link:
            db.execute("INSERT INTO paper_links VALUES (?, ?, ?, ?, ?)", (run, *batch.paper_link))
        if feed in ("skills", "trending", "github-search"):
            _remember_skill_matches(db)
        db.executemany("""
            INSERT INTO channel_entries VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(feed,uid) DO UPDATE SET item=excluded.item, last_run=excluded.last_run
        """, ((*row, run, run) for row in accepted))
        first = db.execute("SELECT count(*) FROM channel_entries WHERE first_run=?", (run,)).fetchone()[0]
    if batch.paper_link:
        return note
    return f"保留 {len(accepted)}，本入口首次入库 {first}。{note}"


def collect_feed(db, feed, read, *, day=None):
    observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with db:
        run = _begin(db, feed, observed, day)
    try:
        detail = _record(db, feed, observed, read(), run=run)
    except (CollectionError, ValueError, OverflowError, OSError) as exc:
        host = exc.host if isinstance(exc, Restricted) else ""
        with db:
            db.execute("""
                UPDATE channel_runs SET status='error', note=?, stopped_host=? WHERE id=?
            """, (str(exc), host, run))
        label = f"{feed} {day}" if day else feed
        print(f"{label} 没能核实。{exc}", file=sys.stderr, flush=True)
        return False
    print(f"{feed} {detail}", flush=True)
    return True


def gather(args, sources, channels):
    from .http import Client

    channels = set(args.channel or channels)
    active = {s.id: s for s in sources if s.rule}
    if args.source and ("official" not in channels or set(args.source) - active.keys()):
        raise ValueError("--source 只用于已接入的官网来源，请核对来源和渠道")
    if args.account and "wechat" not in channels:
        raise ValueError("--account 只用于 wechat 渠道")
    if args.circle and "jike" not in channels:
        raise ValueError("--circle 只用于 jike 渠道")
    if args.check_repo is not None and ("github" not in (args.channel or ())
            or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", args.check_repo)
            or args.check_repo.split("/")[1] in (".", "..")
            or is_changelog(args.check_repo, "https://github.com/" + args.check_repo)):
        raise ValueError("--check-repo 需要明确指定 github 渠道和要核对的仓库全名")
    today = datetime.now(timezone.utc).date()
    if args.hn_date and ("hn" not in channels or args.hn_date > today):
        raise ValueError("--hn-date 只用于 hn 渠道，不能查未来的发帖日")
    if args.papers_date and ("papers" not in channels or args.papers_date > today):
        raise ValueError("--papers-date 只用于 papers 渠道，不能查未来的上榜日")
    if args.check_paper_repo is not None and (
            not re.fullmatch(r"[0-9]{4}\.[0-9]{4,5}", args.check_paper_repo)
            or not set(args.channel or ()) & {"github", "papers"}):
        raise ValueError("--check-paper-repo 需要论文编号和明确指定的 github 或 papers 渠道")
    feeds = wechat.subscriptions(args.account or SAMPLE_ACCOUNTS) if "wechat" in channels else {}
    circles = jike.circles(args.circle or ("AI探索站",)) if "jike" in channels else {}
    client = Client(browser=args.browser, official=True)
    if args.skip_host:
        client.skip_hosts(set(args.skip_host), explicit=True)
    ok = True
    with database(args.data_dir or DEFAULT_DIR) as db:
        db.executescript(_SCHEMA)
        with db:
            if "query_day" not in {r[1] for r in db.execute("PRAGMA table_info(channel_runs)")}:
                db.execute("ALTER TABLE channel_runs ADD COLUMN query_day TEXT NOT NULL DEFAULT ''")
            db.execute("UPDATE channel_runs SET status='error', note='上次采集中断' WHERE status='running'")
        if "official" in channels:
            for sid, source in active.items():
                if args.source and sid not in args.source:
                    continue
                observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
                result = update(db, source, client, observed)
                failed = result.status in ("error", "partial")
                label = "没能核实" if failed else "首次建基线" if result.status == "baseline" else "检查完成"
                print(f"official/{sid} {label}，保留 {result.count}，新增 {result.new}。{result.note}",
                      file=sys.stderr if failed else sys.stdout, flush=True)
                ok &= not failed
        if "github" in channels:
            ok &= collect_feed(db, "trending", lambda: _github(db, client))
            ok &= collect_feed(db, "github-search", lambda: _github(db, client, search_pages=args.github_pages))
        for url, name in feeds.items():
            feed = f"wechat/{name}"
            ok &= collect_feed(db, feed, lambda: _wechat(db, client, feed, url))
        if "hn" in channels:
            days = [args.hn_date] if args.hn_date else [today - timedelta(days=n) for n in (1, 2)]
            for day in days:
                ok &= collect_feed(db, "hn", lambda: _hn(client, day), day=day)
        if "v2ex" in channels:
            ok &= collect_feed(db, "v2ex", lambda: _v2ex(client))
        if "forum" in channels:
            ok &= collect_feed(db, "forum/google", lambda: _google_forum(client))
        if name := args.check_repo:
            ok &= collect_feed(db, "github/" + name.casefold(), lambda: _community_project(db, client, name))
        for name, url in circles.items():
            ok &= collect_feed(db, "jike/" + name, lambda: _jike(client, name, url))
        if "papers" in channels:
            ok &= collect_feed(db, "papers", lambda: _papers(db, client, args.papers_date), day=args.papers_date)
        if pid := args.check_paper_repo:
            ok &= collect_feed(db, "papers/" + pid, lambda: _paper_repo(db, client, pid))
        if "hf-blog" in channels:
            ok &= collect_feed(db, "hf-blog", lambda: _hf_blog(client))
        if "news" in channels:
            ok &= collect_feed(db, "news/the-verge", lambda: _news(client))
        if "weekly" in channels:
            ok &= collect_feed(db, "weekly", lambda: _weekly(client))
        if "skills" in channels:
            ok &= collect_feed(db, "skills", lambda: _skills(client))
        if "terminal-bench" in channels:
            ok &= collect_feed(db, "terminal-bench", lambda: _bench(client))
        if "models" in channels:
            ok &= collect_feed(db, "models", lambda: _models(client))
    return int(not ok)
