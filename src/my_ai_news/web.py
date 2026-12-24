"""Local read-only reader. Share the collector's source identities and the judge's verdicts."""

from collections import Counter
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
import sys
from threading import Lock, Thread
from urllib.parse import parse_qsl, urlsplit

from . import catalog, judge, news_text, official_review, paper_prompts, paper_review, reader_zh, wechat_review
from . import community_body, community_review, event_merge, news_chrome, news_review, x_accounts, x_timeline
from . import web_v2
from .events import observations, utc_time
from .http import CollectionError
from .state import read_database

STATIC = Path(__file__).with_name("reader")
ASSETS = {"/": ("index.html", "text/html"), "/reader.js": ("reader.js", "text/javascript"),
          "/papers.js": ("papers.js", "text/javascript"), "/papers.css": ("papers.css", "text/css"),
          "/events.js": ("events.js", "text/javascript"), "/events.css": ("events.css", "text/css"),
          "/reader.css": ("reader.css", "text/css"), "/mark.svg": ("mark.svg", "image/svg+xml")}
GROUPS = {"official": "官网", "wechat": "微信公众号", "news": "新闻媒体", "x": "X",
          "code": "GitHub 与 Hugging Face", "community": "社区", "papers": "论文"}
TIERS = {"selected": "推荐", **{name: name for name in official_review.DECISIONS}}
NEWS_TIERS = {"selected": "推荐", **{name: name for name in news_review.DECISIONS}}
PAGE = 50


def _catalog_rows(folder):
    """Use the same lists as the CLI, including sources with no articles yet."""
    path = catalog.ROOT / "docs" / "sources" / folder / (folder + ".md")
    tier = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            heading = line[3:].split("：")[0]
            tier = heading if heading in ("T1", "T2", "一级", "二级", "三级") else ""
        if line.startswith("|"):
            cells = [v.strip() for v in line.strip("|").split("|")]
            if len(cells) >= 3 and not cells[0].startswith("-") and cells[0] != "名称":
                yield cells[0], cells[1].strip("<>"), cells[2] if folder == "wechat" else tier


def source_tree(sources):
    tree = {}

    def add(key, title, parent="", tier=""):
        tree[key] = dict(key=key, title=title, parent=parent, tier=tier)

    for key, title in GROUPS.items():
        add("@" + key, title)
    for source in sources:
        if source.rule:
            parent = "company/" + source.company
            add(parent, source.company, "@official")
            add("official/" + source.id, source.name, parent)
    for title, url, tier in _catalog_rows("wechat"):
        if url.startswith("https://"):
            add("wechat/" + title, title, "@wechat", tier)
    tiers = {host: tier for _, host, tier in _catalog_rows("news")}
    for site in news_text.load():
        tier = next((tiers[h.removeprefix("www.")] for h in site.hosts if h.removeprefix("www.") in tiers), "")
        add("news/" + site.id, site.name, "@news", tier)
    accounts = x_accounts.shown()
    for title, url, tier in _catalog_rows("x"):
        if match := re.fullmatch(r"https://x\.com/(\w+)/?", url):
            account = accounts.get(match[1].lower())
            add(account.feed if account else "x/" + match[1].lower(), title + " · @" + match[1], "@x", tier)
    add(x_timeline.OUTSIDE, "名单外发现", "@x")
    add("@github", "GitHub", "@code")
    add("trending", "GitHub Trending", "@github")
    add("github-search", "GitHub 搜索", "@github")
    for feed, name in (("models", "Hugging Face 热门模型"), ("hf-blog", "Hugging Face 博客")):
        add(feed, name, "@code")
    communities = {"news.ycombinator.com": "hn", "www.v2ex.com": "v2ex", "linux.do": "linuxdo",
                   "www.producthunt.com": "producthunt", "forum.cursor.com": "forum/grok",
                   "discuss.ai.google.dev": "forum/google", "community.openai.com": "forum/openai"}
    for name, url, tier in _catalog_rows("communities"):
        host = urlsplit(url).hostname
        if host in communities:
            add(communities[host], name.split("（")[0], "@community", tier)
        elif host == "m.okjike.com":
            add("@jike", "即刻", "@community", tier)
            add("jike/" + name, name, "@jike")
        elif host == "www.reddit.com":
            add("@reddit", "Reddit", "@community", tier)
            if name.startswith("r/"):
                add("reddit/" + name[2:], name, "@reddit")
    add("papers", "Hugging Face 每日论文", "@papers")
    return tree


def _judgments(directory):
    path = directory / "screened.sqlite3"
    if not path.is_file():
        return {}, {}, {}, {}
    with judge.screened(directory, create=False) as db:
        db.execute("BEGIN")
        return (judge._known(db), paper_review.reading_results(db), official_review.results(db),
                wechat_review.results(db))


def _paper(index, m, body, metrics, info, detail):
    screen, analysis = paper_review.current(index, dict(id=m.uid, title=m.title, abstract=body))
    paper = {key: metrics.get(key) for key in ("listed", "rank", "votes", "repo", "stars", "organization")}
    paper.update(id=m.uid, decision=screen["decision"] if screen else "",
                 types=screen["value_types"] if screen else [], analyzed=bool(analysis), has_abstract=bool(body))
    # Only a read-time projection for mixed feeds. Paper value types never become generic labels.
    info.update(paper=paper, label="V" if paper["decision"] in paper_prompts.DECISIONS[:2] else "",
                more=bool(screen and screen["need_more"]), state="已判断" if screen else "待判断",
                level="摘要" if body else "标题")
    if screen:
        info["brief"] = dict(title_zh=screen["title_zh"], summary_zh=screen["summary"], model=screen["model"])
    detail.update(info, screening=screen, analysis=analysis, review=None)
    return json.dumps([paper, screen, analysis], ensure_ascii=False)


def _official(screen, info, detail):
    """Tiers stay apart from generic labels. As with papers, the label only places an article in mixed feeds."""
    decision, questions = screen["decision"], screen["check_points"]
    note = ""
    if not screen["summary"]:
        # Only the first two tiers have an introduction. Say what is missing, or why an article was left out.
        note = "要核对：" + "".join(questions) if questions else "理由：" + screen["reason"]
    info.update(official=dict(decision=decision, sections=screen["sections"], note=note), state="已判断",
                brief=dict(title_zh=screen["title_zh"], summary_zh=screen["summary"], model=screen["model"]))
    if not detail["review"] or detail["review"]["source"] != "human":
        info.update(label="V" if decision in official_review.DECISIONS[:2] else "", more=decision == "待核对")
        detail["review"] = None
    detail.update(info, screening=screen)
    return "\n".join([*screen["sections"], *questions, *(screen[key] for key in (
        "title_zh", "summary", "significance", "reason", "quote", "lead"))])


def _records(db, sources):
    """Keep paused boards out of the reader and its incremental briefs."""
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    bodies = {}
    if "channel_bodies" in tables:
        for feed, uid, body in db.execute("SELECT feed,uid,body FROM channel_bodies"):
            bodies[feed, uid] = body
    # Match judge.materials(): trim only after cutting the exported excerpt, and read a WeChat article whole.
    heads = judge.surround(db, {key: cut for key, text in bodies.items() if (cut := judge.excerpt(key[0], text))[0]})
    supplements = judge.supplements(db)
    baseline = {"official/" + feed: seen for feed, seen in db.execute(
        "SELECT source,min(observed) FROM runs WHERE status='baseline' GROUP BY source")}
    for ref in observations(db, sources):
        if ref.channel in judge.BOARDS:
            continue
        m = judge._from_evidence(ref, heads, supplements)
        metrics = ref.item.metrics
        excluded = ""
        if m.basis == "首次发现" and ref.first_seen <= baseline.get(m.feed, ""):
            excluded = "无日期的基线"
        elif m.channel == "models" and (metrics.get("group") or m.uid).casefold() != m.uid.casefold():
            excluded = "衍生模型"
        body = m.text if m.initial else bodies.get((m.feed, m.uid)) or ref.item.summary or m.text
        yield m, ref.first_seen, body, metrics, excluded
    if "news_articles" in tables:
        # news-text stores articles separately from gather. Use the exact same digest
        # as the judge, but make the entire locally saved body available for reading.
        rows = {r["key"]: r for r in db.execute("SELECT key,first_seen,body,dek,authors FROM news_articles")}
        for m in judge._news(db, "0001-01-01", "9999-12-31"):
            row = rows[m.uid]
            yield m, row["first_seen"], row["body"] or row["dek"], {
                "authors": json.loads(row["authors"]), "dek": row["dek"]}, ""


def _preview(excerpt, level, dek):
    """Some publishers put an entire article in the feed's description field."""
    text = " ".join((dek or excerpt).split())
    limit = 420 if dek or level == "导语" else 200
    if len(text) <= limit:
        return text
    ends = list(re.finditer(r"[。！？]|[.!?](?=\s)", text[:limit]))
    if ends and ends[-1].end() >= 60:
        return text[:ends[-1].end()]
    last_space = text.rfind(" ", limit * 2 // 3, limit)
    return text[:last_space if last_space > 0 else limit].rstrip() + "…"


def _review(row, stale):
    result = {key: row[key] for key in ("judge", "source", "standard", "judged_at", "label",
                                       "role", "what", "reason", "need_more")}
    for key in ("facts", "subjects", "points_to"):
        result[key] = json.loads(row[key])
    return dict(result, stale=stale, **judge.news_details(row))


def _stamp(instant):
    value = utc_time(instant)
    return value.isoformat(timespec="seconds") if value else ""


def _collection_day(seen):
    # Use the local offset at discovery, including daylight saving transitions.
    instant = utc_time(seen)
    return instant.astimezone().date().isoformat() if instant else ""


@dataclass
class Entry:
    info: dict
    detail: dict
    path: list[str]
    text: str
    collected: str
    published: str
    original: str = ""  # Shared by the listings of one screened article.

    def places(self, seen):
        """Where to count this entry. One result is one row, however many columns list the article."""
        keys = ["", *self.path]
        if self.original:
            keys = [key for key in keys if (self.original, key) not in seen]
            seen.update((self.original, key) for key in keys)
        return keys

    def sort_key(self, order):
        day = self.info["day"]
        if order == "collected":
            return self.collected
        if order in ("newest", "oldest"):
            return day or ("9999-12-31" if order == "oldest" else ""), self.published
        # Within a collection day, prefer valuable, complete and more recent stories.
        top = (self.info.get("official", {}).get("decision") == "重点关注"
               or self.info.get("news_decision") == "重点关注")
        return (self.info["collected_day"], self.info["label"] == "V", top, self.info["level"] == "全文",
                not self.info["more"], day, self.published, self.collected)


@dataclass
class Told:
    """An event of the second pass, ready to be listed and searched like an entry."""
    info: dict
    story: event_merge.Story
    paths: set
    text: str
    collected: str
    published: str

    def sort_key(self, order):
        if order == "collected":
            return self.collected
        if order in ("newest", "oldest"):
            return self.info["day"] or ("9999-12-31" if order == "oldest" else ""), self.published
        return self.info["collected_day"], self.info["weight"], self.published, self.collected


class Library:
    """An in-memory index of one snapshot. No database locks while the user reads."""

    def __init__(self, directory):
        sources = catalog.load()
        self.tree = source_tree(sources)
        self.entries = {}
        self.cache_error = ""
        try:
            self.translations = reader_zh.read_cache(directory)
        except (OSError, ValueError) as exc:
            self.translations = {}
            self.cache_error = f"无法读取中文缓存，暂用原文。{exc}"
        self.brief_error = ""
        try:
            briefs = reader_zh.read_briefs(directory)
        except (OSError, ValueError) as exc:
            briefs = {}
            self.brief_error = f"无法读取中文提炼，暂用已有译文或原文。{exc}"
        self.version = judge.standard()
        self.latest = ""
        self.has_db = (directory / "news.sqlite3").is_file()
        self.has_body_reviews = False
        self.x_runs = {}
        self.told = {}
        if not self.has_db:
            return
        known, paper_index, screens, whole = _judgments(directory)
        listing = {}
        with read_database(directory) as db:
            officials = official_review.reading_results(db, sources, screens) if screens else {}
            tries, picked = community_body.attempts(db), community_review.sampled(directory)
            posts, self.x_runs = x_timeline.details(db), x_timeline.standing(db)
            chrome = news_chrome.metadata(db)
            news_reviews = news_chrome.readings(db)
            for m, seen, body, metrics, excluded in _records(db, sources):
                if m.feed not in self.tree:
                    # An archived account or subreddit can outlive its catalog entry.
                    parent = "@" + m.channel
                    if parent not in self.tree:
                        parent = "@community" if m.channel in judge.COMMUNITY else "@code"
                    self.tree[m.feed] = dict(key=m.feed, title=m.origin, parent=parent, tier="")
                path = [m.feed]
                while (parent := self.tree[path[-1]]["parent"]):
                    path.append(parent)
                history = known.get((m.feed, m.uid), [])
                row, stale = judge.current(known, m, self.version) if m.feed != "papers" else (None, False)
                effective = judge._settled(row, stale)
                review = _review(row, stale) if row else None
                if row and row["id"] in whole:
                    # Only a reading of the whole article keeps the sentence its verdict rests on.
                    review.update(quote=whole[row["id"]]["quote"], whole=True)
                label = row["label"] if effective else ""
                state = "已判断" if label else excluded or ("待重判" if history else "待判断")
                origin = self.tree[m.feed]["title"] if m.channel == "x" else m.origin
                if m.feed == x_timeline.OUTSIDE:
                    origin = "@" + metrics["handle"]
                day = m.day if excluded != "无日期的基线" else ""
                # Jike has no separate headline. Its short index label is only a fallback.
                title = body if m.channel == "jike" and body else m.title
                if m.channel == "x" and not metrics.get("article"):
                    # Neither has an X post. Its opening stands in, without the addresses.
                    title = _preview(re.sub(r"https?://\S+", "", body), m.level, "") or title
                info = dict(id=m.id, title=title, feed=m.feed, channel=m.channel, origin=origin,
                            collected_day=_collection_day(seen), seen=seen, published=m.published,
                            day=day, basis=m.basis, level=m.level, label=label, state=state,
                            more=bool(effective and row["need_more"]), heat=m.heat)
                excerpt = title if m.channel == "x" else m.initial.text if m.initial else body
                if m.channel == "wechat" and "\n" in body:
                    first, rest = body.split("\n", 1)
                    if first.startswith(m.feed.partition("/")[2] + " ") and re.search(r"\d{4}-\d\d-\d\d", first):
                        excerpt = rest
                # Translate the saved lead before visually clipping it to one line.
                dek = metrics.pop("dek", "") if m.channel == "news" else ""
                info["preview"] = _preview(excerpt, m.level, dek) if excerpt != title else ""
                for field, _, translated in reader_zh.translate_fields(info, self.translations):
                    if translated:
                        info["zh_" + field] = translated
                detail = dict(info, url=m.url, body=body, has_lead=bool(dek),
                              discussion=m.discussion, review=review, fields=metrics, note=m.note)
                if m.channel == "news":
                    if effective and review.get("decision"):
                        info["news_decision"] = detail["news_decision"] = review["decision"]
                    if source := chrome.get(m.uid):
                        detail["chrome"] = source
                        if source["title_zh"]:
                            info["zh_title"] = detail["zh_title"] = source["title_zh"]
                    if effective and not stale and row["source"] != "human":
                        read = news_reviews.get((m.uid, news_chrome.version(m, row)))
                        if read:
                            detail["news_review"] = read
                            if read["access"] == "读到文末":
                                decision = read["decision"]
                                info["news_decision"] = detail["news_decision"] = decision
                                info["label"] = detail["label"] = {"待核对": "?", "略过": "L"}.get(decision, "V")
                                info["more"] = detail["more"] = decision == "待核对"
                if m.channel == "x":
                    info["post"] = x_timeline.badge(metrics)
                    detail["post"] = posts.get((m.feed, m.uid))
                if m.readme_at:
                    detail.update(readme_at=m.readme_at, description=m.initial.text)
                if m.body_at:
                    detail.update(body_kind=m.body_kind, body_source=m.body_source, body_at=m.body_at)
                if m.channel in judge.COMMUNITY_REVIEW:
                    place = community_review.standing(known, m, self.version, tries,
                                                      wanted=(m.feed, m.uid) in picked)
                    info["reading"] = detail["reading"] = place.stage
                    if place.stage in (*community_review.UNREAD, "待复核", "已复核"):
                        # These wanted more than the first pass read. Until a body is read, the first pass stands.
                        # A long post read as an outline has no first pass, and waits here for its whole text.
                        reviewed = place.stage == "已复核"
                        if place.first:
                            info["initial_label"] = detail["initial_label"] = place.first["label"]
                        info["body_reviewed"] = detail["body_reviewed"] = reviewed
                        info["has_body"] = bool(m.body_at)
                        if place.problem:
                            info["body_problem"] = detail["body_problem"] = place.problem
                            detail["body_problem_detail"] = place.detail
                        if reviewed:
                            detail["initial_review"] = _review(place.first, False)
                        self.has_body_reviews = True
                    if place.unverified:
                        self.has_body_reviews = info["unverified"] = detail["unverified"] = True
                    if effective and "community_title" in row.keys() and row["community_title"]:
                        info["community_title"] = detail["community_title"] = row["community_title"]
                if m.feed in ("trending", "github-search") and not m.note and effective and row["source"] == "model":
                    first, outdated = judge.current(known, m.initial or m, self.version)
                    if first and not outdated and first["label"] in ("V", "?"):
                        info["initial_label"] = detail["initial_label"] = first["label"]
                        reviewed = bool(m.initial and row["material"] == m.digest)
                        info["readme_reviewed"] = detail["readme_reviewed"] = reviewed
                        if reviewed:
                            detail["initial_review"] = _review(first, False)
                            if "category" in first.keys() and first["category"]:
                                info["initial_category"] = detail["initial_category"] = first["category"]
                brief = briefs.get(m.id)
                if brief and brief["digest"] != reader_zh.brief_digest(detail):
                    brief = None
                # A WeChat brief comes from the whole article. Elsewhere the title written with the judgment wins.
                written = None if brief and m.channel == "wechat" else judge.titled(history, m)
                brief_text = original = ""
                if m.feed == "papers":
                    brief_text = _paper(paper_index, m, body, metrics, info, detail)
                elif (m.feed, m.uid) in officials:
                    listing[m.id], screen = officials[m.feed, m.uid]
                    original, brief_text = screen["link"], _official(screen, info, detail)
                elif (m.channel == "github" and effective and row["source"] == "model"
                        and "title_zh" in row.keys() and row["title_zh"]):
                    # The title and summary belong to this exact effective judgment, not a second cache.
                    display = dict(title_zh=row["title_zh"], summary_zh=row["what"], model=row["judge"])
                    info["brief"] = detail["brief"] = display
                    info["category"] = detail["category"] = row["category"]
                    brief_text = row["title_zh"] + "\n" + row["category"]
                elif written:
                    info["brief"] = detail["brief"] = written
                    brief_text = written["title_zh"] + "\n" + written["summary_zh"]
                elif brief:
                    display = {k: brief[k] for k in ("title_zh", "summary_zh", "model")}
                    if brief.get("kind") in ("书目信息", "提示词索引"):
                        display["kind"] = brief["kind"]
                    info["brief"] = detail["brief"] = display
                    brief_text = brief["title_zh"] + "\n" + brief["summary_zh"]
                text = "\n".join((m.title, origin, body, info["preview"], info.get("zh_title", ""),
                                  info.get("community_title", ""),
                                  info.get("zh_preview", ""), row["what"] if effective else "",
                                  row["reason"] if effective else "", brief_text,
                                  " ".join(review.get("check_points", [])) if effective else "",
                                  detail.get("news_review", {}).get("summary", ""),
                                  detail.get("news_review", {}).get("analysis", ""))).casefold()
                collected = _stamp(seen)
                self.latest = max(self.latest, collected)
                published = _stamp(m.published) if m.basis in ("发表", "发帖") else ""
                self.entries[m.id] = Entry(info, detail, path, text, collected, published, original)
        # Whichever listing comes first stands for the article. Prefer the one that was screened.
        self.entries = dict(sorted(self.entries.items(), key=lambda pair: listing.get(pair[0], 0)))
        self._tell(directory)

    def _tell(self, directory):
        """Events of the second pass. A selected item no run has placed yet stands alone, so none goes missing."""
        with judge.screened(directory, create=False) as db:
            stories = event_merge.stories(db, event_merge.cards(self))
        kin = Counter(story.parent for story in stories.values() if story.parent)
        for key, story in stories.items():
            entries = [self.entries[card.id] for card in story.cards]
            lead, first = entries[0], min(entries, key=lambda e: e.collected or "9")
            info = dict(id="event:" + key, event=True, title=story.title, summary=story.summary, count=len(entries),
                        places=list(dict.fromkeys(card.place for card in story.cards)),
                        origin=lead.info["origin"], channel=lead.info["channel"], feed=lead.info["feed"],
                        collected_day=first.info["collected_day"], seen=first.info["seen"],
                        published=lead.info["published"], day=min(card.day for card in story.cards),
                        weight=event_merge.weight(story.cards), top=any(card.top for card in story.cards),
                        pending=story.pending, parent="event:" + story.parent if story.parent else "",
                        relation=story.relation, related=kin[key], made=story.source)
            text = "\n".join((story.title.casefold(), story.summary.casefold(), *(entry.text for entry in entries)))
            self.told[info["id"]] = Told(info, story, {key for entry in entries for key in ("", *entry.path)}, text,
                                         first.collected, min((e.published for e in entries if e.published), default=""))
            if len(entries) > 1 or story.parent or kin[key]:
                for entry in entries:
                    entry.detail["event"] = dict(id=info["id"], title=story.title, count=len(entries),
                                                 related=kin[key], relation=story.relation)

    def _events(self, params):
        """Events in place of items. A related event folds under the one it is about when both are listed."""
        source, order = params.get("source", ""), params.get("order", "smart")
        terms = params.get("q", "").casefold().split()
        start, end = params.get("start", ""), params.get("end", "")
        offset = max(0, int(params.get("offset", 0)))
        counts, hits = Counter(), []
        kind = params.get("event_kind")
        for told in self.told.values():
            day = told.info["collected_day"]
            if (start and day < start) or (end and (not day or day > end)) or not all(q in told.text for q in terms):
                continue
            # Filter before counting, folding related events and taking a page.
            if ((kind == "multiple" and told.info["count"] < 2)
                    or (kind == "pending" and not told.info["pending"])
                    or (kind == "ready" and told.info["pending"])
                    or (kind == "top" and not told.info["top"])):
                continue
            counts.update(told.paths)
            if source in told.paths:
                hits.append(told)
        listed = {told.info["id"] for told in hits}
        flat = params.get("related") == "flat"
        beside = {}
        for told in hits:
            if told.info["parent"] in listed:
                beside.setdefault(told.info["parent"], []).append(told)
        rows = []
        for told in sorted((t for t in hits if t.info["parent"] not in listed), key=lambda t: t.sort_key(order),
                           reverse=order != "oldest"):
            near = sorted(beside.get(told.info["id"], ()), key=lambda t: (-t.info["weight"], t.info["id"]))
            rows.append(dict(told.info, shown=len(near), nested=False))
            if flat:
                rows.extend(dict(t.info, shown=0, nested=True) for t in near)
        return dict(counts=counts, rows=rows, offset=offset, waiting=sum(t.info["pending"] for t in hits),
                    several=sum(t.info["count"] > 1 for t in hits), items=sum(t.info["count"] for t in hits))

    def event(self, key):
        """One event with every source it has, and the events that stand beside it."""
        told = self.told.get(key)
        if not told:
            return None
        members = []
        for card, adds, basis in told.story.members:
            entry = self.entries[card.id]
            members.append(dict(id=card.id, origin=entry.info["origin"], channel=card.channel, feed=card.feed,
                                role=card.role, title=card.title, original=card.original, summary=card.summary,
                                adds=adds, joined=basis, url=card.url, discussion=entry.detail.get("discussion", ""),
                                published=card.published, basis=entry.info["basis"], day=card.day, seen=card.seen,
                                heat=card.heat, top=card.top, level=entry.info["level"]))
        near = sorted((t.info for t in self.told.values() if t.info["parent"] == key),
                      key=lambda info: (-info["weight"], info["id"]))
        above = self.told.get(told.info["parent"])
        return dict(told.info, url=told.story.lead.url, members=members, near=near,
                    above=above.info if above else None)

    def _within(self, key, group):
        while key and key != group:
            key = self.tree.get(key, {}).get("parent")
        return key == group

    def feed(self, params):
        source = params.get("source", "")
        if source in ("@papers", "papers"):
            return self._papers(params)
        if params.get("tab") == "events":
            # The other tabs keep their own counts, so switching back shows what the numbers promised.
            result = self.feed({**params, "tab": "screened", "offset": 0, "label": "", "readme": "", "review": ""})
            told = self._events(params)
            rows, offset = told.pop("rows"), told.pop("offset")
            result.update(counts=told.pop("counts"), matched=len(rows), items=rows[offset:offset + PAGE],
                          tab="events", events=told, tree=result["tree"] if not offset else [])
            return result
        # News and company sites each have their own set of tiers.
        official = self._within(source, "@official")
        news = self._within(source, "@news")
        tiers = TIERS if official else NEWS_TIERS if news else None
        if tiers and params.get("tab") not in ("screened", "raw"):
            result = self.feed({**params, "tab": "screened"})
            return result if result["judged"] else self.feed({**params, "tab": "raw"})
        terms = params.get("q", "").casefold().split()
        start, end = params.get("start", ""), params.get("end", "")
        level = params.get("level", "")
        screened = params.get("tab") == "screened"
        readme = params.get("readme") if screened else None
        comparison = readme or (params.get("review") if screened else None)
        # A comparison can include rejected or unresolved projects. Ordinary views open on V.
        label = params.get("label") if screened else None
        if tiers:
            label = label if label in tiers else "selected"
            # Other channels have no tiers. The sidebar still counts what opening them would show.
            wanted = {"V", *(official_review.DECISIONS[:2] if label == "selected" else [label])}
        else:
            if label != "all" and label not in judge.LABELS:
                label = "all" if comparison in ("all", "changed", "removed", "pending", "done", "failed",
                                                "unverified") else "V"
            wanted = judge.LABELS if label == "all" else {label}
        order = params.get("order", "smart")
        offset = max(0, int(params.get("offset", 0)))
        counts, labels, hits, seen = Counter(), Counter(), [], set()
        total = judged = 0
        for entry in self.entries.values():
            info = entry.info
            if params.get("briefs") == "1" and "brief" not in info:
                continue
            day = info["collected_day"]
            if (start and day < start) or (end and (not day or day > end)):
                continue
            if (level and info["level"] != level) or not all(q in entry.text for q in terms):
                continue
            if params.get("more") and not info["more"]:
                continue
            # Count the raw tab before applying any result-only filters.
            places = ["", *entry.path]
            raw_match = not params.get("state") or params["state"] == info["state"]
            if source in places and raw_match:
                total += 1
            if comparison == "unverified":
                # Read as far as it can be and still not told apart, with or without a second reading.
                if not info.get("unverified"):
                    continue
            elif comparison:
                first = info.get("initial_label")
                reviewed = info.get("readme_reviewed" if readme else "body_reviewed")
                if reviewed is None:
                    continue
                changed = reviewed and first != info["label"]
                recategorized = (reviewed and first == info["label"] == "V" and info.get("initial_category")
                                 and info["initial_category"] != info.get("category"))
                if not {"all": True, "done": reviewed, "pending": not reviewed, "changed": changed,
                        "category": recategorized, "failed": info.get("reading") == "正文未取得",
                        "added": changed and info["label"] == "V",
                        "removed": changed and first == "V"}.get(comparison):
                    continue
            tag = info["label"]
            if official and "@official" in places:
                tag = info["official"]["decision"] if "official" in info else ""
            if news and "@news" in places and tag:
                # Manual and legacy decisions have only a general label.
                tag = info.get("news_decision") or ("普通收录" if tag == "V" else "待核对" if tag == "?" else "略过")
            once = entry.places(seen)
            if source in once and tag:
                judged += 1
                labels[tag] += 1
            if screened:
                places = once
            if (tag not in wanted) if screened else not raw_match:
                continue
            counts.update(places)
            if source in places:
                hits.append(entry)
        if tiers:
            labels["selected"] = sum(labels[name] for name in official_review.DECISIONS[:2])
        hits.sort(key=lambda entry: entry.sort_key(order), reverse=order != "oldest")
        items = []
        for entry in hits[offset:offset + PAGE]:
            info = dict(entry.info, published_utc=entry.published)
            if screened:
                info["raw_preview"] = info["preview"]
                review = entry.detail["review"]
                info["preview"] = (review["what"] or review["reason"] if review
                                   else info["brief"]["summary_zh"] or info["official"]["note"])
                if entry.detail.get("news_review", {}).get("access") == "读到文末":
                    info["preview"] = entry.detail["news_review"]["summary"]
            items.append(info)
        extra = dict(tiers=tiers, tab="screened" if screened else "raw") if tiers else {}
        if self._within(source, "@x") and (collection := self._collection(source)):
            extra["collection"] = collection
        return dict(extra, tree=list(self.tree.values()) if not offset else [], counts=counts, total=total,
                    judged=judged, labels=labels, names=judge.LABELS, matched=len(hits), label=label,
                    screened_count=judged if label == "all" else labels[label],
                    events_count=len(self._events(params)["rows"]),
                    items=items, has_db=self.has_db, latest=self.latest, cache_error=self.cache_error,
                    brief_error=self.brief_error, has_body_reviews=self.has_body_reviews)

    def _collection(self, source):
        """How the last reading of X went, so that an unread account does not pass for a silent one."""
        runs = {feed: run for feed, run in self.x_runs.items() if source in ("@x", feed)}
        read = [run for run in runs.values() if run]
        if not read:
            return None
        whole = [run for run in read if run["status"] == "ok"]
        problems = [dict(name=self.tree[feed]["title"], note=run["note"] if run else "还没有采过")
                    for feed, run in runs.items() if not run or run["status"] != "ok"]
        busy = sum(run["accepted"] > 0 for run in whole)
        text = f"{busy} 个账号有收录，{len(whole) - busy} 个没有新帖" if source == "@x" else whole[0]["note"] if whole else ""
        return dict(at=max(run["observed"] for run in read), text=text, problems=problems)

    def _papers(self, params):
        terms = params.get("q", "").casefold().split()
        offset = max(0, int(params.get("offset", 0)))
        entries = [e for e in self.entries.values() if "paper" in e.info]
        days = sorted({e.info["day"] for e in entries}, reverse=True)
        day = params.get("paper_day") or (days[0] if days else "")
        matches = [e for e in entries if (day == "all" or e.info["day"] == day)
                   and all(q in e.text for q in terms)]
        decisions = paper_prompts.DECISIONS
        labels = Counter(e.info["paper"]["decision"] for e in matches)
        judged = len(matches) - labels.pop("", 0)
        labels["selected"] = sum(labels[d] for d in decisions[:2])
        labels["all"] = judged
        tab = params.get("tab")
        if tab not in ("screened", "raw"):
            tab = "screened" if judged else "raw"
        label = params.get("label")
        if label not in (*decisions, "all", "selected"):
            label = "selected"
        kind = params.get("paper_type", "")
        kinds = Counter()
        hits = []
        for entry in matches:
            paper = entry.info["paper"]
            decision = paper["decision"]
            if tab == "screened":
                if not decision or not (label == "all" or label == decision or
                                        (label == "selected" and decision in decisions[:2])):
                    continue
                kinds.update(paper["types"])
                if kind in paper_prompts.TYPES and kind not in paper["types"]:
                    continue
            hits.append(entry)

        def sort_key(entry):
            p = entry.info["paper"]
            if tab == "raw":
                return -(p["rank"] or 0),
            return -decisions.index(p["decision"]), p["votes"] or 0, -(p["rank"] or 0)

        hits.sort(key=sort_key, reverse=True)
        hits.sort(key=lambda e: e.info["day"], reverse=True)
        counts, seen = Counter(), set()
        for entry in self.entries.values():
            if "paper" not in entry.info and (tab == "raw" or entry.info["label"] == "V") and all(
                    q in entry.text for q in terms):
                counts.update(["", *entry.path] if tab == "raw" else entry.places(seen))
        counts["@papers"] = counts["papers"] = len(hits)
        counts[""] += len(hits)
        return dict(tree=list(self.tree.values()) if not offset else [], counts=counts, total=len(matches),
                    papers=dict(days=days, day=day, types=kinds, tab=tab), labels=labels, names={},
                    judged=judged, screened_count=labels["selected"], label=label, matched=len(hits),
                    items=[e.info for e in hits[offset:offset + PAGE]], has_db=self.has_db, latest=self.latest,
                    cache_error=self.cache_error, brief_error=self.brief_error, has_body_reviews=self.has_body_reviews)


class Reader(ThreadingHTTPServer):
    def __init__(self, directory, port, *, translate=False):
        self.directory = directory
        self.lock = Lock()
        self.signature = None
        self.translate = translate
        self.worker = None
        super().__init__(("127.0.0.1", port), Handler)

    def _prepare(self, pending):
        try:
            reader_zh.populate(self.directory, pending)
        except (OSError, ValueError, RuntimeError, CollectionError) as exc:
            print(f"无法更新中文缓存，仍可浏览原文。{exc}", file=sys.stderr)

    def library(self, refresh=False):
        with self.lock:
            paths = [self.directory / (db + ext) for db in ("news.sqlite3", "screened.sqlite3")
                     for ext in ("", "-wal")] + [judge.DOC, self.directory / reader_zh.CACHE,
                                                self.directory / reader_zh.BRIEFS]
            signature = tuple(p.stat().st_mtime_ns if p.exists() else None for p in paths)
            if refresh or self.signature != signature:
                self.index = Library(self.directory)
                self.signature = signature
                if (self.translate and reader_zh.MODEL.is_dir() and not self.index.cache_error
                        and not (self.worker and self.worker.is_alive())):
                    pending = reader_zh.pending(self.index.entries.values(), self.index.translations)
                    if pending:
                        self.worker = Thread(target=self._prepare, args=(pending,), daemon=True)
                        self.worker.start()
            return self.index


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Titles and search terms are local reading history.

    def send(self, status, mime, data):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        try:
            self.get()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def get(self):
        allowed = {f"{host}:{self.server.server_port}" for host in ("127.0.0.1", "localhost")}
        if self.headers.get("Host") not in allowed:
            return self.send(403, "text/plain", b"Forbidden")
        url = urlsplit(self.path)
        if url.path in ASSETS:
            name, mime = ASSETS[url.path]
            return self.send(200, mime, (STATIC / name).read_bytes())
        if url.path in web_v2.ASSETS:
            name, mime = web_v2.ASSETS[url.path]
            return self.send(200, mime, (web_v2.STATIC / name).read_bytes())
        if url.path not in ("/api/feed", "/api/item", "/api/v2/overview"):
            return self.send(404, "text/plain", b"Not found")
        if self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
            return self.send(403, "text/plain", b"Forbidden")
        try:
            params = dict(parse_qsl(url.query, max_num_fields=20))
            library = self.server.library(params.get("refresh") == "1")
            if url.path == "/api/feed":
                result = library.feed(params)
            elif url.path == "/api/v2/overview":
                result = web_v2.overview(library, self.server.directory)
            else:
                key = params.get("id", "")
                item = library.entries.get(key)
                result = library.event(key) if key.startswith("event:") else item.detail if item else None
                if result is None:
                    return self.send(404, "text/plain", "条目已变化，请刷新列表".encode())
            data = json.dumps(result, ensure_ascii=False).encode()
        except (OSError, sqlite3.Error, ValueError, CollectionError) as exc:
            return self.send(400, "text/plain", f"无法读取本地数据：{exc}".encode())
        self.send(200, "application/json", data)


def serve(directory, port, *, translate=True):
    if not 0 <= port <= 65535:
        raise ValueError("端口应在 0 到 65535 之间")
    with Reader(directory, port, translate=translate) as server:
        print(f"My AI News · http://127.0.0.1:{server.server_port}/  （按 Ctrl+C 停止）", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
