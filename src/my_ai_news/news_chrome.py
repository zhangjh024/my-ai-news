"""Browser handoff for the six publishers. Neither CLI client nor network is needed here."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sqlite3
import tomllib
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from . import agent_files, article, judge, news_text, state
from .catalog import ROOT

CONFIG = ROOT / "config/news-chrome.toml"
SITES = ("bloomberg", "reuters", "wsj", "ft", "nyt", "wapo")
PATHS = {
    "bloomberg": r"/(?:news|opinion|features|graphics)/.*20\d\d[-/].+",
    "reuters": r"/.+-20\d\d-\d\d-\d\d/?",
    "wsj": r"/.+(?:-[a-z0-9]{8}|/[0-9a-f-]{36})/?",
    "ft": r"/content/[0-9a-f-]{25,}/?",
    "nyt": (r"/(?:(?:athletic/\d+/)?20\d\d/\d\d/\d\d/.+|video/.+\.html|"
            r"interactive/20\d\d/\d\d/\d\d/(?:[a-z0-9_-]+/)+[a-z0-9_-]+\.html)"),
    "wapo": r"/.*20\d\d/\d\d/\d\d/.+",
}
# Higher quality date evidence wins. A date without a clock never acquires a made-up time.
BASIS = {"": 0, "relative": 1, "archive": 2, "listing": 3, "feed": 4, "article": 5}
ACCESS = {"": 0, "正文未核实": 1, "仅开头": 2, "读到文末": 3}
SCHEMA = """
CREATE TABLE IF NOT EXISTS news_chrome (
    key TEXT PRIMARY KEY REFERENCES news_articles(key),
    sources TEXT NOT NULL, seen TEXT NOT NULL, basis TEXT NOT NULL, marker TEXT NOT NULL,
    title_zh TEXT NOT NULL, access TEXT NOT NULL, evidence TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS news_chrome_progress (
    site TEXT NOT NULL, section TEXT NOT NULL, through TEXT NOT NULL, state TEXT NOT NULL,
    cursor TEXT NOT NULL, at TEXT NOT NULL, resume_from TEXT NOT NULL DEFAULT '', PRIMARY KEY(site, section)
);
CREATE TABLE IF NOT EXISTS news_chrome_reviews (
    key TEXT NOT NULL REFERENCES news_articles(key), version TEXT NOT NULL,
    access TEXT NOT NULL, evidence TEXT NOT NULL, decision TEXT NOT NULL,
    summary TEXT NOT NULL, analysis TEXT NOT NULL, at TEXT NOT NULL,
    PRIMARY KEY(key, version)
);
"""


def sites():
    return {s.id: s for s in news_text.load() if s.id in SITES}


def entries():
    with CONFIG.open("rb") as f:
        sections = tomllib.load(f)
    if set(sections) != set(SITES) or set(sites()) != set(SITES):
        raise ValueError("请核对新闻和 Chrome 补采配置中的六家媒体")
    for name, pages in sections.items():
        if not pages or not all(p.startswith("/") and not p.startswith("//") for p in pages.values()):
            raise ValueError(f"{name} 栏目地址无效")
    return sections


def script(site, section):
    if section not in entries()[site]:
        raise ValueError("请选择 plan 中的本站栏目。搜索结果只能用于查漏")
    extract = (ROOT / "scripts/news-chrome.js").read_text(encoding="utf-8")
    host = json.dumps(sites()[site].hosts[0])
    return (f"(() => {{\n  if (location.hostname !== {host}) throw Error('请核对媒体标签页');\n"
            f"  return (\n{extract}\n)({json.dumps(section)});\n}})()")


def exists(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def setup(db):
    db.executescript(news_text.SCHEMA + SCHEMA)


def read_file(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 16_000_000:
        raise ValueError(f"{path} 需要不超过 16 MB 的普通 JSON 文件")
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=agent_files._unique)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"{path} 无法解析 JSON：{exc}") from exc


def fields(data, required, optional=()):
    if not isinstance(data, dict) or not set(required) <= data.keys() <= set(required) | set(optional):
        raise ValueError(f"请核对字段，需要 {', '.join(required)}，不接收正文或额外字段")


def string(value, limit=300):
    return "" if value == "" else agent_files.text(value, limit)


def _url(site, value, *, source=False):
    url = agent_files.text(value, 2048)
    parts = urlsplit(url)
    allowed = set(site.hosts)
    if source and site.id == "nyt":
        allowed.add("rss.nytimes.com")
    if (parts.scheme != "https" or parts.netloc.lower() not in allowed or "\\" in url or
            re.search(r"[\s\x00-\x1f]|(?:^|/)\.{1,2}(?:/|$)|%(?:2e|2f|5c)", url, re.I)):
        raise ValueError(f"{site.id} 只接收本站 https 地址")
    if not source and not re.fullmatch(PATHS[site.id], parts.path, re.I):
        raise ValueError(f"{site.id} 需要原文链接，不能用栏目或搜索结果：{parts.path[:100]}")
    # Do not store tokens, tracking parameters or URL fragments.
    params = [(k, v) for k, v in parse_qsl(parts.query)
              if source and ((k in ("page", "p", "offset") and v.isdigit()) or (k, v) == ("format", "rss"))]
    return urlunsplit(("https", parts.hostname, parts.path, urlencode(params), ""))


def _published(value, basis, marker, seen, site):
    if not isinstance(value, str) or not isinstance(basis, str) or basis not in BASIS or bool(basis) != bool(value):
        raise ValueError("时间与依据必须同时提供，无法核实时两项留空")
    if not value:
        return ""
    if re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        day = date.fromisoformat(value)
    else:
        instant = agent_files.utc(value)
        if instant > seen + timedelta(minutes=5):
            raise ValueError("原站时间晚于采集时间")
        day = instant.date()
        value = instant.isoformat()
    if day > seen.date() + timedelta(days=1):
        raise ValueError("原站日期晚于采集日期")
    if basis == "relative":
        m = re.fullmatch(r"(\d+)\s*(hr|hour|min|minute)s? ago", marker, re.I)
        if not m or len(value) != 10:
            raise ValueError("相对时间缺少原站标记")
        delta = timedelta(hours=1) if m[2].lower().startswith("h") else timedelta(minutes=1)
        if any((seen - delta * (int(m[1]) + n)).astimezone(_zone(site)).date() != day for n in (-1, 1)):
            raise ValueError("相对时间与日期不符或跨日，请核对原文")
    return value


@dataclass
class Candidate:
    site: str
    url: str
    title: str
    seen: str
    published: str = ""
    basis: str = ""
    marker: str = ""
    lead: str = ""
    title_zh: str = ""
    access: str = ""
    evidence: str = ""
    sources: list = field(default_factory=list)

    @property
    def key(self):
        return article.article_key(self.url)

    @property
    def id(self):
        return judge.item_id("news/" + self.site, self.key)

    def merge(self, other):
        # Keep complementary data across multiple listings of the same story.
        # An invisible layout change must not retire a valid screening and its body review.
        def visible(text):
            return article.SPACE_MARK.sub("", text)

        if other.seen > self.seen:
            if visible(other.title) != visible(self.title):
                self.title, self.title_zh = other.title, other.title_zh
            self.seen = other.seen
        if self.title == other.title and other.title_zh and (not self.title_zh or self.seen == other.seen):
            self.title_zh = other.title_zh
        if len(visible(other.lead)) > len(visible(self.lead)):
            self.lead = other.lead
        if _rank(other.published, other.basis) > _rank(self.published, self.basis):
            self.published, self.basis, self.marker = other.published, other.basis, other.marker
        if ACCESS[other.access] > ACCESS[self.access]:
            self.access, self.evidence = other.access, other.evidence
        for origin in other.sources:
            if origin not in self.sources:
                self.sources.append(origin)


def _rank(value, basis):
    return (len(value) > 10, BASIS[basis])


def _page(page, catalog, now):
    fields(page, ("site", "source", "section", "seen", "items"))
    site = catalog.get(agent_files.text(page["site"]))
    if not site:
        raise ValueError("只支持六家配置内的新闻媒体")
    origin = _url(site, page["source"], source=True)
    section = agent_files.text(page["section"], 150)
    seen = agent_files.utc(page["seen"])
    if seen > now + timedelta(minutes=5):
        raise ValueError("采集时间不能在未来")
    if not isinstance(page["items"], list) or not page["items"]:
        raise ValueError("没有文章，请检查栏目或验证状态，不能当作成功")
    for i, item in enumerate(page["items"], 1):
        try:
            fields(item, ("url", "title"), ("lead", "title_zh", "published", "basis", "marker", "access", "evidence"))
            url = _url(site, item["url"])
            title = agent_files.text(item["title"], 600)
            lead = string(item.get("lead", ""), 800)
            marker = string(item.get("marker", ""), 60)
            basis = item.get("basis", "")
            published = _published(item.get("published", ""), basis, marker, seen, site.id)
            access = string(item.get("access", ""))
            evidence = string(item.get("evidence", ""))
            if access not in ACCESS or bool(access) != bool(evidence):
                raise ValueError("抽读状态和文末依据或失败原因必须同时提供")
            yield Candidate(site.id, url, title, seen.isoformat(), published, basis, marker,
                            lead if lead != title else "", string(item.get("title_zh", "")),
                            access, evidence, [[section, origin]])
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"{site.id} {section} 第 {i} 条：{exc}") from exc


def load_files(paths, now):
    sites_cache = sites()
    merged = {}
    count = 0
    for path in paths:
        pages = read_file(path)
        if not isinstance(pages, list):
            pages = [pages]
        if not pages:
            raise ValueError(f"{path} 是空文件")
        for page in pages:
            for row in _page(page, sites_cache, now):
                count += 1
                if row.key in merged:
                    merged[row.key].merge(row)
                else:
                    merged[row.key] = row
    if len({x.id for x in merged.values()}) != len(merged):
        raise ValueError("候选编号冲突，请分开导入")
    return list(merged.values()), count


def _nyt_feed_only(sources):
    return all(urlsplit(origin).hostname == "rss.nytimes.com" for _, origin in sources)


def _store(db, item):
    key = item.key
    article_changed = False
    prior = db.execute("SELECT * FROM news_articles WHERE key=?", (key,)).fetchone()
    meta = db.execute("SELECT * FROM news_chrome WHERE key=?", (key,)).fetchone()
    if not prior:
        # An official feed may be the only source, or just supply a date for a browser listing.
        feed_only = item.site == "nyt" and _nyt_feed_only(item.sources)
        news_text._save(db, news_text.Record(
            key, item.site, item.url, "订阅摘要" if feed_only else "本机 Chrome", article.level_of(0, dek=item.lead),
            item.title, method="" if feed_only else "chrome-list", dek=item.lead, published=item.published,
            section=item.sources[0][0]), item.seen)
    else:
        if prior["site"] != item.site:
            raise ValueError("库内原文归属与本次媒体不一致")
        # Never replace a body, initial discovery, original URL or Techmeme context with a listing.
        merged = Candidate(item.site, prior["url"], prior["title"],
                           meta["seen"] if meta else prior["read_at"], prior["published"],
                           meta["basis"] if meta else ("feed" if prior["published"] else ""),
                           meta["marker"] if meta else "", prior["dek"], meta["title_zh"] if meta else "",
                           meta["access"] if meta else "", meta["evidence"] if meta else "",
                           json.loads(meta["sources"]) if meta else [])
        merged.merge(item)
        item = merged
        if prior["level"] in (article.FULL, article.OPENING) or prior["body"]:
            if item.title != prior["title"]:
                item.title_zh = ""
            item.title = prior["title"]
            level = prior["level"]
        else:
            level = article.level_of(0, dek=item.lead)
        changes = (item.title, item.lead, item.published, level)
        if changes != (prior["title"], prior["dek"], prior["published"], prior["level"]):
            article_changed = True
            db.execute("""UPDATE news_articles SET title=?, dek=?, published=?, level=?,
                          read_at=MAX(read_at,?) WHERE key=?""", (*changes, item.seen, key))
    data = (json.dumps(item.sources, ensure_ascii=False), item.seen, item.basis, item.marker,
            item.title_zh, item.access, item.evidence)
    if meta and data == tuple(meta)[1:]:
        return "merged" if article_changed else "unchanged"
    db.execute("""INSERT INTO news_chrome VALUES (?,?,?,?,?,?,?,?)
                  ON CONFLICT(key) DO UPDATE SET sources=excluded.sources, seen=excluded.seen,
                  basis=excluded.basis, marker=excluded.marker, title_zh=excluded.title_zh,
                  access=excluded.access, evidence=excluded.evidence""", (key, *data))
    return "merged" if prior else "added"


def add_feed_info(db, site, records):
    """If Chrome found a story first, a later RSS item may still supply the missing lead/time."""
    if not records or not exists(db, "news_chrome"):
        return
    for rec in records:
        meta = db.execute("SELECT * FROM news_chrome WHERE key=?", (rec.key,)).fetchone()
        if not meta:
            continue
        # A feed refresh mustn't turn a day-old title back into the current title.
        _store(db, Candidate(site.id, rec.url, rec.title, meta["seen"], rec.published,
                             "feed" if rec.published else "", lead=rec.dek,
                             sources=[["官方订阅", site.listing]]))


def _zone(site):
    return ZoneInfo({"ft": "Europe/London", "reuters": "UTC"}.get(site, "America/New_York"))


def _known_articles(db, rows):
    """A previously verified publication date can supply a missing date on another listing."""
    known = set()
    if not exists(db, "news_articles"):
        return known
    has_meta = exists(db, "news_chrome")
    for item in rows:
        prior = db.execute("SELECT published FROM news_articles WHERE key=? AND site=?",
                           (item.key, item.site)).fetchone()
        if not prior:
            continue
        known.add(item.key)
        if not prior[0]:
            continue
        meta = (db.execute("SELECT basis, marker FROM news_chrome WHERE key=?", (item.key,)).fetchone()
                if has_meta else None)
        basis, marker = meta or ("feed", "")
        if _rank(prior[0], basis) > _rank(item.published, item.basis):
            item.published, item.basis, item.marker = prior[0], basis, marker
    return known


def selection(rows, pick, since, until):
    keys = {c.id for c in rows}
    if pick is not None:
        missing = pick - keys
        if not pick or missing:
            raise ValueError(f"请核对选择的候选编号，选择为空或有未知编号：{sorted(missing)[:5]}")
    eligible, excluded = [], {}
    for c in rows:
        if pick is not None and c.id not in pick:
            excluded[c.id] = "未选"
            continue
        if not c.published:
            excluded[c.id] = "日期待核"
            continue
        day = (date.fromisoformat(c.published) if len(c.published) == 10
               else agent_files.utc(c.published).astimezone(_zone(c.site)).date())
        if (since and day < since) or (until and day > until):
            excluded[c.id] = "范围外"
        else:
            eligible.append(c)
    return eligible, excluded


def ingest(db, rows, *, dry_run=False):
    setup(db)
    counts = Counter()
    with db:
        for row in rows:
            if not row.published:
                raise ValueError("未核实日期不能入库")
            counts[_store(db, row)] += 1
        if dry_run:
            db.rollback()
    return dict(counts)


def _readonly(directory):
    if not (directory / "news.sqlite3").is_file():
        return sqlite3.connect(":memory:")
    return sqlite3.connect((directory / "news.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)


def _progress(db):
    if not exists(db, "news_chrome_progress"):
        return {}
    return {(x["site"], x["section"]): dict(x) for x in db.execute("SELECT * FROM news_chrome_progress")}


def mark(db, site, section, status, cursor, through, now, since=None):
    if section not in (*entries()[site], "search"):
        raise ValueError("请用 plan 中的栏目编号")
    today = now.astimezone(_zone(site)).date()
    prev = _progress(db).get((site, section), {})
    resume = ""
    if status == "done":
        if not through or through > today or since or cursor:
            raise ValueError("完成栏目需要 --until，且不能晚于当地今天")
    elif not cursor or through:
        raise ValueError("暂停请用 --cursor 记录位置，不能推进完成日期")
    else:
        if since and since > today:
            raise ValueError("补采起点不能在未来")
        resume = (since.isoformat() if since else prev.get("resume_from") or
                  prev.get("through") or (today - timedelta(days=1)).isoformat())
    setup(db)
    with db:
        if "resume_from" not in {r[1] for r in db.execute("PRAGMA table_info(news_chrome_progress)")}:
            db.execute("ALTER TABLE news_chrome_progress ADD COLUMN resume_from TEXT NOT NULL DEFAULT ''")
        db.execute("""INSERT INTO news_chrome_progress VALUES (?,?,?,?,?,?,?)
                      ON CONFLICT(site,section) DO UPDATE SET
                      through=MAX(through,excluded.through), state=excluded.state,
                      cursor=excluded.cursor, at=excluded.at, resume_from=excluded.resume_from""",
                   (site, section, through.isoformat() if through else "", status,
                    string(cursor, 500), now.isoformat(), resume))


def plan(db, selected, since, until, now):
    catalog = sites()
    checkpoints = _progress(db)
    tasks = []
    for site, sections in entries().items():
        if site not in selected:
            continue
        end = until or now.astimezone(_zone(site)).date()
        for section, path in [*sections.items(), ("search", "")]:
            prev = checkpoints.get((site, section), {})
            # Repeat the last covered day so mid-day checkpoints never skip late additions.
            resume = prev.get("resume_from") or prev.get("through")
            start = since or (date.fromisoformat(resume) if resume else end - timedelta(days=1))
            if start > end:
                if since:
                    raise ValueError(f"{site} 起始日不能晚于结束日")
                start = end
            host = catalog[site].hosts[0]
            if section == "search":
                q = f"site:{host.removeprefix('www.')} (AI OR Nvidia OR OpenAI) after:{start-timedelta(days=1)} before:{end+timedelta(days=1)}"
                urls = ["https://news.google.com/search?" + urlencode({"q": q})]
            else:
                days = range((end - start).days + 1) if "{day}" in path else range(1)
                urls = [f"https://{host}" + path.format(day=(end - timedelta(days=i)).strftime("%Y/%m/%d"))
                        for i in days]
            tasks.append(dict(site=site, section=section, since=start.isoformat(), until=end.isoformat(),
                              zone=str(_zone(site)), urls=urls, last=prev.get("state", ""), cursor=prev.get("cursor", "")))
    return tasks


def status(db, selected):
    info = []
    for site in selected:
        count = db.execute("SELECT COUNT(*) FROM news_articles WHERE site=?", (site,)).fetchone()[0] if exists(db, "news_articles") else 0
        chrome = 0
        if exists(db, "news_chrome"):
            if site == "nyt":
                # The same handoff table accepts feed-only imports. Count pages only once actually listed.
                chrome = sum(not _nyt_feed_only(json.loads(sources)) for sources, in db.execute(
                    "SELECT sources FROM news_chrome JOIN news_articles USING(key) WHERE site=?", (site,)))
            else:
                chrome = db.execute("SELECT count(*) FROM news_chrome JOIN news_articles USING(key) WHERE site=?",
                                    (site,)).fetchone()[0]
        info.append(dict(site=site, total=count, chrome=chrome))
    return dict(sites=info, progress=[v for (s, _), v in _progress(db).items() if s in selected])


def version(row):
    """The reading belongs to the judged snapshot, even while a longer text is pending."""
    return f"{row['id']}-{row['material']}"


def readings(db):
    if not exists(db, "news_chrome_reviews"):
        return {}
    return {(r["key"], r["version"]): dict(r) for r in db.execute("SELECT * FROM news_chrome_reviews")}


def metadata(db):
    if not exists(db, "news_chrome"):
        return {}
    return {r["key"]: {**dict(r), "sources": json.loads(r["sources"])}
            for r in db.execute("SELECT * FROM news_chrome")}


def queue(db, directory, selected, since=None, until=None, retry=False):
    """Only an in-force, non-human first pass can become a reading task."""
    if not exists(db, "news_articles"):
        return []
    with judge.screened(directory, create=False) as sdb:
        known = judge._known(sdb, feeds=[f"news/{site}" for site in selected])
    done, standard = readings(db), judge.standard()
    tasks = []
    for item in judge._news(db, str(since or date.min), str(until or date.max)):
        site = item.feed.partition("/")[2]
        if site not in selected:
            continue
        row, stale = judge.current(known, item, standard)
        if not row or stale or row["source"] == "human" or row["label"] not in ("V", "?"):
            continue
        details = judge.news_details(row)
        if details and not row["need_more"]:
            continue
        token = version(row)
        saved = done.get((item.uid, token))
        if saved and not (retry and saved["access"] in ("仅开头", "正文未核实")):
            continue
        task = "待核对" if row["need_more"] or row["label"] == "?" else "判断是否重点"
        if details.get("decision") == "重点关注":
            task = "重点关注"
        tasks.append(dict(id=item.id, site=site, version=token, url=item.url, title=item.title, day=item.day,
                          lead=item.text, task=task, label=row["label"], reason=row["reason"],
                          title_zh=judge._title(row), what=row["what"], **details))
    priority = {"重点关注": 2, "待核对": 1, "判断是否重点": 0}
    return sorted(tasks, key=lambda t: (priority[t["task"]], t["day"], t["id"]), reverse=True)


def review(db, directory, data, now):
    if not isinstance(data, list) or not data:
        raise ValueError("复核文件需要非空数组")
    tasks = {t["id"]: t for t in queue(db, directory, SITES, retry=True)}
    records = {}
    for r in data:
        fields(r, ("id", "version", "url", "access", "evidence", "decision", "summary", "analysis"))
        task = tasks.get(agent_files.text(r["id"]))
        if not task or task["version"] != r["version"] or task["url"] != r["url"] or r["id"] in records:
            raise ValueError("复核编号重复、初筛或链接已变化、已处理或无需复核，请重新执行 queue")
        access, decision = string(r["access"]), string(r["decision"])
        evidence = agent_files.text(r["evidence"], 300)
        summary, analysis = string(r["summary"], 500), string(r["analysis"], 1500)
        if decision not in ("重点关注", "普通收录", "待核对", "略过"):
            raise ValueError("复核分档无效")
        if access == "未打开":
            if task["task"] != "判断是否重点" or decision != "普通收录" or summary or analysis:
                raise ValueError("只有无需再核对的普通收录可以不打开原文")
        elif access in ("仅开头", "正文未核实"):
            if decision != "待核对" or analysis or (access == "正文未核实" and summary):
                raise ValueError("原文不全时只记录可见范围和原因，保留初筛，不生成深度分析")
        elif access != "读到文末" or not summary or (decision == "重点关注" and not analysis):
            raise ValueError("请提供实际可读范围、读完后的概括和重点解读")
        records[r["id"]] = (article.article_key(task["url"]), task["version"], access, evidence,
                            decision, summary, analysis, now.isoformat())
    setup(db)
    with db:
        db.executemany("""INSERT INTO news_chrome_reviews VALUES (?,?,?,?,?,?,?,?)
                          ON CONFLICT(key,version) DO UPDATE SET access=excluded.access,
                          evidence=excluded.evidence, decision=excluded.decision, summary=excluded.summary,
                          analysis=excluded.analysis, at=excluded.at""", records.values())
    return {"reviewed": len(records)}


def _show(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(args):
    from contextlib import closing
    now = datetime.now(timezone.utc)
    directory = args.data_dir or state.DEFAULT_DIR
    selected = args.site or SITES
    op = args.action
    if op == "script":
        print(script(args.site, args.section))
        return 0
    if op == "screen":
        from . import judge_run
        print(judge_run.execute(directory, since=args.since, channels=["news"], client=args.client,
                                limit=args.limit, news_sites=selected))
        return 0
    if op in ("plan", "queue", "status"):
        with closing(_readonly(directory)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            if op == "plan":
                root = directory / "news-chrome"
                _show(dict(guide="docs/sources/news/chrome.md", script="scripts/news-chrome.js",
                           directory=str(root), pending_files=sorted(str(p) for p in root.glob("run-*/pending.json")
                                                                     if p.is_file() and not p.is_symlink()),
                           tasks=plan(db, selected, args.since, args.until, now)))
            elif op == "queue":
                _show(queue(db, directory, selected, args.since, args.until, args.retry))
            else:
                _show(status(db, selected))
    elif op in ("preview", "import"):
        rows, count = load_files(args.files, now)
        pick = None
        if op == "import" and args.pick:
            pick = set(args.pick.read_text(encoding="utf-8-sig").split())
        if args.since and args.until and args.since > args.until:
            raise ValueError("起始日不能晚于结束日")
        with closing(_readonly(directory)) as db:
            db.execute("BEGIN")
            known = _known_articles(db, rows)
        eligible, excluded = selection(rows, pick, args.since, args.until)
        info = dict(input=count, unique=len(rows), eligible=len(eligible), excluded=dict(Counter(excluded.values())))
        if op == "preview":
            _show(dict(**info, items=[dict(id=c.id, site=c.site, url=c.url, title=c.title, lead=c.lead,
                                           published=c.published, basis=c.basis, known=c.key in known,
                                           skip=excluded.get(c.id, "")) for c in rows]))
        else:
            if not eligible:
                raise ValueError(f"没有可入库的条目：{info}")
            if args.dry_run:
                with closing(_readonly(directory)) as source, closing(sqlite3.connect(":memory:")) as db:
                    db.row_factory = sqlite3.Row
                    source.backup(db)
                    result = ingest(db, eligible, dry_run=True)
            else:
                with state.database(directory, supplement=(directory / "news.sqlite3").exists(), wait=10) as db:
                    result = ingest(db, eligible)
            _show(dict(**info, dry_run=args.dry_run, results=result,
                       pending=[x.id for x in rows if excluded.get(x.id) == "日期待核"]))
    elif op == "mark":
        with state.database(directory, supplement=(directory / "news.sqlite3").exists(), wait=10) as db:
            mark(db, args.site, args.section, args.state, args.cursor, args.until, now, args.since)
            _show(_progress(db)[args.site, args.section])
    elif op == "review":
        data = read_file(args.file)
        with state.database(directory, supplement=True, wait=10) as db:
            _show(review(db, directory, data, now))
    return 0
