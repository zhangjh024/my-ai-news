"""Local read-only reader. Share the collector's source identities and the judge's verdicts."""

from collections import Counter
from dataclasses import dataclass, replace
from functools import cached_property
from hashlib import blake2s
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import zip_longest
import json
from pathlib import Path
import re
import sqlite3
import sys
from threading import Lock, Thread
from time import monotonic
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

from . import catalog, judge, news_text, official_review, paper_prompts, paper_review, reader_zh, wechat_review
from . import community_body, community_review, event_merge, news_chrome, news_review, x_accounts, x_timeline
from . import official_body, web_digest, web_overview
from .discussions import _repository
from .events import observations, utc_time
from .http import CollectionError
from .items import canonical
from .state import read_database

STATIC = Path(__file__).with_name("reader")
# Reading and daily overview links both open the same shell. Only these files are served.
ASSETS = {"/": ("index.html", "text/html"), "/overview": ("index.html", "text/html"),
          "/overview/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/icons.svg": ("icons.svg", "image/svg+xml"), "/mark.svg": ("mark.svg", "image/svg+xml"),
          **{"/" + name: (name, "text/javascript") for name in (
              "common.js", "query.js", "controls.js", "reader.js", "detail.js", "overview.js")}}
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
    # Index the values readers can look up. JSON keys like "rank" or "prompt_version"
    # would otherwise match every paper or every screening.
    parts = [paper[key] for key in ("id", "listed", "rank", "votes", "repo", "stars", "organization")]
    if screen:
        parts.extend(screen[key] for key in ("decision", "title_zh", "summary", "quote", "reason",
                                              "significance", "model", "created_at"))
        parts.extend(screen["value_types"])
        parts.extend(screen["check_points"])
    if analysis:
        parts.extend(analysis[key] for key in ("takeaway", "background", "innovation", "model", "created_at"))
        for row in analysis["findings"] + analysis["applications"]:
            parts.extend(row.values())
        for key in ("implications", "limitations", "open_questions"):
            parts.extend(analysis[key])
    return "\n".join(str(value) for value in parts if value is not None)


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


def _feed_blocks(db, sources):
    """Only read the text stored on this exact listing, outside judgment and event inputs."""
    return {("official/" + s.id, key): json.loads(blocks)
            for s in sources if s.keep_feed_body
            for key, blocks in db.execute(
                "SELECT key,json_extract(item,'$.feed_blocks') FROM entries WHERE source=?", (s.id,))
            if blocks}


def _records(db, sources, refs=None):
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
        if refs is not None:
            refs.append(ref)
        m = judge._from_evidence(ref, heads, supplements)
        metrics = ref.item.metrics
        if m.channel == "producthunt" and ref.item.via:
            # Several launches can share a product page. Keep the board the importer checked for this one.
            metrics = dict(metrics, leaderboard=ref.item.via)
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


def _review(row, stale):
    result = {key: row[key] for key in ("judge", "source", "standard", "judged_at", "label",
                                       "role", "what", "reason", "need_more")}
    for key in ("facts", "subjects", "points_to"):
        result[key] = json.loads(row[key])
    return dict(result, stale=stale, **judge.news_details(row))


def _stamp(instant):
    value = utc_time(instant)
    # Browser imports can record several different collection times in one second.
    return value.isoformat() if value else ""


def _collection_day(seen):
    # Use the local offset at discovery, including daylight saving transitions.
    instant = utc_time(seen)
    return instant.astimezone().date().isoformat() if instant else ""


# Two path components can also be a GitHub navigation page, e.g. /topics/agents.
_GITHUB_PAGES = frozenset("""
    about apps blog codespaces collections customer-stories enterprise events explore features issues
    login marketplace notifications orgs pricing pulls readme resources search security settings
    signup site solutions sponsors topics trending users
""".split())


def _project_name(url):
    """Only the reader treats a GitHub clone address and the project page as the same link."""
    target = _repository("https:" + url[5:] if url.startswith("http://") else url)
    if not target or target[1] != "项目":
        return ""
    owner, name = target[0].split("/")
    name = name.removesuffix(".git")
    if owner in _GITHUB_PAGES or owner.strip("-") != owner or name in ("", ".", "..") or name.endswith(".git"):
        return ""
    return owner + "/" + name


def _link_key(url):
    """Match X posts by id and GitHub project pages by repository. Keep other paths and anchors intact."""
    if not url or not url.lower().startswith(("https://", "http://")):
        return ""
    try:
        url = canonical(url)
    except (CollectionError, ValueError):
        return ""
    if url.startswith(("https://github.com/", "http://github.com/")):
        if repo := _project_name(url):
            return "repo:" + repo
    post = re.fullmatch(r"https?://(?:(?:www|mobile)\.)?(?:x|twitter)\.com/(?:\w{1,15}|i/web)"
                        r"/status/([1-9][0-9]{0,19})(?:/(?:photo|video)/\d+)?(?:[?#].*)?", url)
    return "post:" + post[1] if post else url


def _project_mentions(text):
    """Only match complete repository addresses. Never make a source or a link from article text."""
    if "github.com/" not in text:
        return
    for match in re.finditer(r"https?://github\.com/[a-z0-9-]+/[\w.-]+/?"
                             r"(?=$|[\s)\]>'\"，。！？：“”、!,\x60\u4e00-\u9fff])", text, re.ASCII):
        if match.start() and re.match(r"[\w./@=-]", text[match.start() - 1], re.ASCII):
            continue
        url = match[0].removesuffix(".")
        if (key := _link_key(url)).startswith("repo:"):
            yield key, url


@dataclass
class Entry:
    info: dict
    detail: dict
    path: list[str]
    text: str
    collected: str
    published: str
    original: str = ""  # Shared by the listings of one screened article.
    identity: tuple = ()  # Exact matches in one story only. A human split always wins.
    listing_text: str | None = None  # Search text before including the optional article in a feed.

    def source_links(self):
        """Quoted posts and replies by other authors are context, not this entry's sources."""
        yield "url", self.detail["url"]
        if self.info["channel"] == "producthunt" and (current := self.detail["fields"].get("listed_url")):
            yield "url", current
        yield "discussion", self.detail["discussion"]
        for post in (self.detail.get("post") or {}).get("posts", ()):
            yield "post", post["url"]

    def projects(self):
        """Project pages from saved links only. Prefer the page to its clone URL."""
        def preference(url):
            return (urlsplit(url).path.rstrip("/").lower().endswith(".git"), "#" in url)

        found = {}
        for ref in self.detail["fields"].get("references", ()):
            if ref.get("kind") != "项目" or not ref.get("repo") or not ref.get("url"):
                continue
            url, repo = ref["url"], ref["repo"].lower().removesuffix(".git")
            link = _link_key(url)
            if link != "repo:" + repo or link in (_link_key(self.detail["url"]),
                                                  _link_key(self.detail["discussion"])):
                continue
            if repo not in found or preference(url) < preference(found[repo]["url"]):
                found[repo] = {"repo": repo, "url": url}
        # X sometimes expands an author's link to HTTP, which the collector leaves out of references.
        if self.info["channel"] == "x":
            for url in self.detail["fields"].get("links", ()):
                if not isinstance(url, str) or not re.fullmatch(r"http://github\.com/[\w.-]+/[\w.-]+/?", url, re.ASCII):
                    continue
                if repo := _project_name(url.rstrip("/")):
                    found.setdefault(repo, {"repo": repo, "url": "https:" + url[5:]})
        return list(found.values())

    def news_citations(self):
        """Only links chosen by the current News V2 judgment, apart from the article's own address."""
        if self.info.get("channel") != "news" or self.info.get("label") != "V":
            return {}
        review = self.detail.get("review") or {}
        if (review.get("standard") != judge.NEWS_STANDARD or review.get("stale")
                or review.get("role") not in ("转述", "讨论")):
            return {}
        return {link: url for url in review.get("points_to", ()) if (link := _link_key(url))}

    def project_mention(self, target):
        if target.startswith("repo:"):
            return next((url for key, url in _project_mentions(self.text) if key == target), None)

    def link_match(self, target, query, projects):
        for kind, url in self.source_links():
            if _link_key(url) == target:
                return dict(kind=kind, url=url)
        for project in projects:
            if "repo:" + project["repo"] == target:
                return dict(kind="project", url=project["url"])
        if citation := self.news_citations().get(target):
            return dict(kind="citation", url=citation)
        if query.casefold() in self.text or self.project_mention(target):
            return dict(kind="mention")

    def places(self, seen, *, collapse=False):
        """Where to count this entry. One result is one row, however many columns list the article."""
        keys = ["", *self.path]
        if self.original:
            keys = [key for key in keys if (self.original, key) not in seen]
            seen.update((self.original, key) for key in keys)
        if collapse and self.identity and "" in keys:
            # Only fold the mixed list. Within a channel keep the distinct observations
            # (for example, the search and Trending descriptions of a shared repository).
            if self.identity in seen:
                keys.remove("")
            seen.add(self.identity)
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
    late_at: str = ""  # Local time of a first selection after the collection day, if known.

    def sort_key(self, order):
        if order == "collected":
            return self.collected
        if order in ("newest", "oldest"):
            return self.info["day"] or ("9999-12-31" if order == "oldest" else ""), self.published
        day = self.info.get("late_at", "")[:10] or self.info.get("added_day", self.info["collected_day"])
        return day, self.info["weight"], self.published, self.collected


def _same_translation(entry, previous, current):
    # Only the title and preview can use this cache. Compare against the actual inputs, since a
    # screened Chinese title or a browser translation may override what the cache supplied.
    return all(previous.get(reader_zh.fingerprint(source)) == translated
               for _, source, translated in reader_zh.translate_fields(entry.info, current))


class Library:
    """An in-memory index of one snapshot. No database locks while the user reads."""

    def __init__(self, directory, *, entries_only=False, previous=None, raw_marker=None, refresh=False):
        """Processing commands only need entries. Skip search text and event links for them."""
        self.revision = uuid4().hex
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
        self.selected_at = {}
        self.reassigned = set()
        self.event_links = {}
        self.raw_marker = raw_marker = None if entries_only else raw_marker
        if not self.has_db:
            return
        known, paper_index, screens, whole = _judgments(directory)
        # A model batch or the collection log can change without altering most cards.
        comparable = bool(not refresh and raw_marker and previous and previous.has_db
                          and previous.raw_marker and previous.sources == sources)
        reuse = comparable and previous.raw_marker == raw_marker
        picked = community_review.sampled(directory)
        listing = {}
        with read_database(directory) as db:
            if reuse and previous.screens == screens:
                officials = previous.officials
            else:
                officials = official_review.reading_results(db, sources, screens) if screens else {}
            pages = official_body.known(db) if not entries_only and any(
                row["basis"] == official_review.PAGE for _, row in officials.values()) else {}
            feed_blocks = {} if entries_only else _feed_blocks(db, sources)
            tries = community_body.attempts(db)
            posts, self.x_runs = x_timeline.details(db), x_timeline.standing(db)
            chrome = news_chrome.metadata(db)
            news_reviews = news_chrome.readings(db)
            changed, reuse_entries = set(), False
            if raw_marker:
                self.sources, self.known = sources, known
                self.screens, self.officials = screens, officials
                self.presentation = (self.tree.copy(), self.version)
                self.briefs = briefs
                self.supplements = {"papers": paper_index, "official": (officials, pages, feed_blocks), "wechat": whole,
                                    "community": (picked, tries), "x": posts, "news": (chrome, news_reviews)}
                reuse_entries = comparable and previous.presentation == self.presentation
                if reuse_entries:
                    changed = {k for k, v in self.supplements.items() if previous.supplements[k] != v}
                    if "community" in changed:
                        changed.update(judge.COMMUNITY_REVIEW)
            # A new verdict does not change any raw material, repository aliases or paper links.
            # Cache one snapshot only for the long-lived reader, never in command-line reviews.
            refs = None if entries_only else []
            if reuse:
                records = self.records = previous.records
                self.gathered = previous.gathered
            else:
                records = _records(db, sources, refs)
                if raw_marker:
                    records = self.records = list(records)
                    self.gathered = event_merge.gathered_keys(refs)
            # Check all raw fields, including heat and full text outside the model's excerpt.
            same_translations = reuse_entries and previous.translations == self.translations
            prior = {r[0].id: r for r in previous.records} if reuse_entries and not reuse else {}
            for i, record in enumerate(records):
                m, seen, body, metrics, excluded = record
                if m.feed not in self.tree:
                    # An archived account or subreddit can outlive its catalog entry.
                    parent = "@" + m.channel
                    if parent not in self.tree:
                        parent = "@community" if m.channel in judge.COMMUNITY else "@code"
                    self.tree[m.feed] = dict(key=m.feed, title=m.origin, parent=parent, tier="")
                key = m.feed, m.uid
                history = known.get(key, [])
                old = previous.entries.get(m.id) if previous else None
                if (reuse_entries and old and m.channel not in changed and history == previous.known.get(key, [])
                        and (reuse or record == prior.get(m.id)) and previous.briefs.get(m.id) == briefs.get(m.id)
                        and (same_translations or _same_translation(old, previous.translations, self.translations))):
                    if not reuse:
                        records[i] = prior[m.id]
                    # Event membership can change independently of the card. Never mutate a
                    # response that another request might still be rendering.
                    entry = self.entries[m.id] = replace(old, identity=())
                    if "event" in entry.detail:
                        entry.detail = entry.detail.copy()
                        del entry.detail["event"]
                    self.latest = max(self.latest, old.collected)
                    if key in officials:
                        listing[m.id] = officials[key][0]
                    if "body_reviewed" in old.info or old.info.get("unverified"):
                        self.has_body_reviews = True
                    continue
                path = [m.feed]
                while (parent := self.tree[path[-1]]["parent"]):
                    path.append(parent)
                row, stale = judge.current(known, m, self.version) if m.feed != "papers" else (None, False)
                # A new lead or body is awaiting its own verdict. Keep the earlier selection
                # only for the same headline and URL. A replacement story is never carried over.
                provisional = (m.channel == "news" and stale and row and row["standard"] == judge.NEWS_STANDARD
                               and row["source"] == "model" and row["label"] == "V"
                               and row["title"] == m.title and row["url"] == m.url
                               and m.level in {"标题": ("导语", "开头", "全文"),
                                               "导语": ("开头", "全文")}.get(row["level"], ()))
                effective = judge._settled(row, stale) or provisional
                review = _review(row, stale) if row else None
                if row and row["id"] in whole:
                    # Only a reading of the whole article keeps the sentence its verdict rests on.
                    review.update(quote=whole[row["id"]]["quote"], whole=True)
                label = row["label"] if effective else ""
                state = "已判断" if label else excluded or ("待重判" if history else "待判断")
                if provisional:
                    state = "待复核"
                origin = self.tree[m.feed]["title"] if m.channel == "x" else m.origin
                if m.feed == x_timeline.OUTSIDE:
                    origin = "@" + metrics["handle"]
                day = m.day if excluded != "无日期的基线" else ""
                # Jike has no separate headline. Its short index label is only a fallback.
                title = body if m.channel == "jike" and body else m.title
                if m.channel == "x" and not metrics.get("article"):
                    # Neither has an X post. Its opening stands in, without the addresses.
                    title = reader_zh.preview(re.sub(r"https?://\S+", "", body), m.level) or title
                info = dict(id=m.id, title=title, feed=m.feed, channel=m.channel, origin=origin,
                            collected_day=_collection_day(seen), seen=seen, published=m.published,
                            day=day, basis=m.basis, level=m.level, label=label, state=state,
                            more=bool(effective and row["need_more"]), heat=m.heat)
                excerpt = title if m.channel == "x" else m.initial.text if m.initial else body
                # Translate the saved lead before visually clipping it to one line.
                dek = ""
                if m.channel == "news":
                    metrics = metrics.copy()
                    dek = metrics.pop("dek", "")
                info["preview"] = reader_zh.preview(excerpt, m.level, dek, feed=m.feed, title=title)
                for field, _, translated in reader_zh.translate_fields(info, self.translations):
                    if translated:
                        info["zh_" + field] = translated
                # Compare the body and the search index independently.
                if old and body == old.detail["body"]:
                    body = old.detail["body"]
                detail = dict(info, url=m.url, body=body, has_lead=bool(dek),
                              discussion=m.discussion, review=review, fields=metrics, note=m.note)
                if m.channel == "news":
                    if effective and review.get("decision"):
                        info["news_decision"] = detail["news_decision"] = review["decision"]
                    if source := chrome.get(m.uid):
                        detail["chrome"] = source
                        if source["title_zh"]:
                            info["zh_title"] = detail["zh_title"] = source["title_zh"]
                    if effective and row["source"] != "human":
                        read = news_reviews.get((m.uid, news_chrome.version(row)))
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
                    if first and not outdated and (first["label"] in ("V", "?")
                                                   or (m.initial and first["label"] == "O")):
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
                if provisional and (heading := judge._title(row)):
                    written = dict(title_zh=heading, summary_zh=row["what"] or row["reason"], model=row["judge"])
                brief_text = original = ""
                if m.feed == "papers":
                    brief_text = _paper(paper_index, m, body, metrics, info, detail)
                elif (m.feed, m.uid) in officials:
                    listing[m.id], screen = officials[m.feed, m.uid]
                    original, brief_text = screen["link"], _official(screen, info, detail)
                    # Keep the listing and its digest intact. Only show the page behind this verdict.
                    page = pages.get((original, screen["material"]))
                    if screen["basis"] == official_review.PAGE and page and page["outcome"] == official_body.OK:
                        detail.update(official_body=page["body"], official_at=page["at"])
                        brief_text += "\n" + page["body"]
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
                text = ""
                listing_text = None
                if not entries_only:
                    text = "\n".join((m.title, origin, body, info["preview"], info.get("zh_title", ""),
                                      info.get("community_title", ""),
                                      info.get("zh_preview", ""), row["what"] if effective else "",
                                      row["reason"] if effective else "", brief_text,
                                      " ".join(review.get("check_points", [])) if effective else "",
                                      detail.get("news_review", {}).get("summary", ""),
                                      detail.get("news_review", {}).get("analysis", ""))).casefold()
                    if key in feed_blocks and "official_body" not in detail:
                        detail["feed_blocks"] = feed_blocks[key]
                        listing_text = text
                        text += "\n" + "\n".join(t for _, t in feed_blocks[key]).casefold()
                    if old and text == old.text:
                        text = old.text
                collected = _stamp(seen)
                self.latest = max(self.latest, collected)
                published = _stamp(m.published) if m.basis in ("发表", "发帖") else ""
                self.entries[m.id] = Entry(info, detail, path, text, collected, published, original,
                                           listing_text=listing_text)
        # Whichever listing comes first stands for the article. Prefer the one that was screened.
        self.entries = dict(sorted(self.entries.items(), key=lambda pair: listing.get(pair[0], 0)))
        if not entries_only:
            self._tell(directory, self.gathered if raw_marker else event_merge.gathered_keys(refs))

    def same_pages(self, previous):
        # Dict equality alone ignores insertion order, which breaks ties in stable sorts.
        return all(a == b and list(a) == list(b) for a, b in (
            (self.tree, previous.tree), (self.entries, previous.entries), (self.told, previous.told)))

    def _tell(self, directory, gathered):
        """Project the selected items immediately, including those waiting for the six-hour pass."""
        found = event_merge.cards(self)
        keys = event_merge.identity_keys(gathered, found) if found else {}
        with judge.screened(directory, create=False) as db:
            db.execute("BEGIN")
            stories = event_merge.stories(db, found, keys)
            if found:
                self.selected_at = web_overview.first_selections(db, self.entries)
                self.reassigned = event_merge.reassigned_editions(db, stories)
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'").fetchone():
                self.event_links = {f"event:{old}": f"event:{new}" for old, new in db.execute(
                    "SELECT id, merged_into FROM events WHERE merged_into IS NOT NULL")}
        # The root exposes the folded family. An intermediate update exposes its direct replies too.
        self.neighbors = {}
        for story in stories.values():
            if story.parent:
                for target in {story.parent, story.root}:
                    self.neighbors.setdefault("event:" + target, []).append("event:" + story.id)
        for key, story in stories.items():
            related = len(self.neighbors.get("event:" + key, ()))
            entries = [self.entries[card.id] for card in story.cards]
            dated = [c for c in story.cards if c.id not in self.reassigned]
            anchors = [self.entries[c.id] for c in dated]
            lead, first = entries[0], min(anchors, key=lambda e: e.collected or "9")
            info = dict(id="event:" + key, event=True, title=story.title, summary=story.summary, count=len(entries),
                        places=list(dict.fromkeys(card.place for card in story.cards)),
                        origin=lead.info["origin"], channel=lead.info["channel"], feed=lead.info["feed"],
                        collected_day=first.info["collected_day"], seen=first.info["seen"],
                        published=lead.info["published"], day=min(card.day for card in dated),
                        weight=event_merge.weight(story.cards), top=any(card.top for card in story.cards),
                        pending=story.pending, parent="event:" + story.parent if story.parent else "",
                        root="event:" + story.root if story.root else "",
                        relation=story.relation, related=related, made=story.source)
            if lead.info["channel"] == "github" and (repo := lead.detail["fields"].get("repo")):
                info["repository"] = repo
            if story.later_reviews:
                latest = max((c for c in story.cards if c.id in story.later_reviews),
                             key=lambda c: utc_time(c.supplemented_at))
                info["later_review"] = dict(id=latest.id, origin=latest.origin, summary=latest.summary,
                                            collected_day=latest.collected_day)
            text = "\n".join((story.title, story.summary)).casefold()
            admission = web_overview.first_admission(self, story)
            local = admission.astimezone().isoformat() if admission else ""
            day = info["collected_day"]
            late_at = local if day and day < local[:10] else ""
            self.told[info["id"]] = Told(info, story, {key for entry in entries for key in ("", *entry.path)}, text,
                                         first.collected, min((e.published for e in anchors if e.published), default=""),
                                         late_at)
            for card in story.cards:
                if len(entries) > 1 and card.id in keys:
                    self.entries[card.id].identity = (story.id, keys[card.id])
                if "event:i" + card.id != info["id"]:
                    self.event_links["event:i" + card.id] = info["id"]
            if len(entries) > 1 or story.parent or related:
                for entry in entries:
                    # The previous page can still own the same detail for a formerly single item.
                    event = dict(id=info["id"], title=story.title, count=len(entries),
                                 related=related, relation=story.relation)
                    entry.detail = dict(entry.detail, event=event)

    @cached_property
    def _links(self):
        """Build only for readers who search by link. Quotes and reply parents are context."""
        owners = {c.id: key for key, t in self.told.items() for c in t.story.cards}
        links = {}
        for key, entry in self.entries.items():
            ids = (key, owners[key]) if key in owners else (key,)
            for _, url in entry.source_links():
                if link := _link_key(url):
                    links.setdefault(url if link == url else link, []).extend(ids)
            for project in entry.projects():
                links.setdefault(("project", "repo:" + project["repo"]), []).extend(ids)
            for link in entry.news_citations():
                links.setdefault(("citation", link), []).extend(ids)
        return links

    @cached_property
    def _mentioned_projects(self):
        """Scan text only on the first project search. Keep literal matches ahead of aliases."""
        owners = {c.id: key for key, t in self.told.items() for c in t.story.cards}
        mentions = {}
        for key, entry in self.entries.items():
            for link, _ in _project_mentions(entry.text):
                mentions.setdefault(link, []).append((key, owners.get(key)))
        return mentions

    def _other_copies(self, story):
        """Compare saved external text within this event, without assuming the page itself changed."""
        def words(body):
            return (m[0] for m in re.finditer(r"\S+", body))

        pages = {}
        for card in story.cards:
            entry = self.entries[card.id]
            d = entry.detail
            if not entry.identity or not d.get("body") or d["body"] == d.get("title"):
                continue
            if d["channel"] == "github" and d.get("readme_at"):
                kind, at = "README", d["readme_at"]
            elif (d["channel"] in ("hn", "reddit") and d.get("body_source") == d["url"]
                  and d.get("body_kind") in ("原文", "README", "项目说明", "模型卡")):
                kind, at = d["body_kind"], d.get("body_at")
            else:
                continue
            try:
                link = canonical(d["url"])  # Keep anchors and query parameters even for GitHub projects.
            except (CollectionError, ValueError):
                continue
            if stamp := utc_time(at):
                pages.setdefault((entry.identity, link, kind), []).append((stamp, card.id, at, d["body"]))
        result = {}
        for group in pages.values():
            if len(group) < 2:
                continue
            copies = sorted(group, reverse=True)
            for stamp, key, _, body in copies:
                for when, other, saved, text in copies:
                    if when == stamp or text == body or body.isspace() or text.isspace():
                        continue
                    if any(a != b for a, b in zip_longest(words(body), words(text))):
                        result[key] = dict(id=other, at=saved)
                        break
        return result

    def item(self, key, query=""):
        """Point to a separate reading of the same page without borrowing its text or verdict."""
        entry = self.entries.get(key)
        if not entry:
            return None
        detail = entry.detail
        target = _link_key(query.strip()) if len(query.split()) == 1 else ""
        if target and (citation := entry.news_citations().get(target)):
            detail = dict(detail, cited_url=citation)
        elif target and (mention := entry.project_mention(target)):
            # Only for locating the text. Do not change the shared entry or create another link.
            detail = dict(detail, project_mention=mention)
        event = detail.get("event")
        if event and entry.identity:
            other = self._other_copies(self.told[event["id"]].story).get(key)
            if other:
                return dict(detail, other_reading=other)
        official = detail["channel"] == "official" and not detail.get("official_body")
        waiting = detail["channel"] in ("hn", "reddit") and detail.get("reading") in community_review.UNREAD
        if event and (official or waiting):
            # Stay within the event to respect manual splits.
            cards = self.told[event["id"]].story.cards
            others = (self.entries[c.id].detail for c in cards)
        elif waiting and detail["label"] == "?":
            # An undecided post has no event. It can still point to a reviewed news article.
            others = (e.detail for e in self.entries.values() if "news_review" in e.detail)
        else:
            return detail
        link = _link_key(detail["url"])
        if (not link.startswith("https://") or not urlsplit(link).path.strip("/")
                or link == _link_key(detail["discussion"])):
            return detail
        best = None
        for page in others:
            if official:
                kind = page.get("body_kind")
                if (page["channel"] not in ("hn", "reddit") or kind not in ("原文", "开头")
                        or not page.get("body") or page["body"] == page["title"]
                        or _link_key(page.get("body_source")) != link):
                    continue
            elif page["channel"] == "news" and page.get("news_review", {}).get("access") == "读到文末":
                kind = "新闻复核"
            else:
                continue
            if _link_key(page["url"]) != link:
                continue
            rank = (kind != "开头", page.get("body_at", ""), page["id"])
            if not best or rank > best[0]:
                best = rank, dict(id=page["id"], origin=page["origin"], kind=kind)
        return dict(detail, other_reading=best[1]) if best else detail

    def _query(self, params):
        query = params.get("q", "").strip()
        terms = query.casefold().split()
        link = _link_key(query) if len(terms) == 1 else ""
        if not link:
            return terms, {}
        # Primary links precede cited pages and linked repositories, then ordinary text mentions.
        priority = dict.fromkeys(self._links.get(("project", link), ()), 1)
        priority.update(dict.fromkeys(self._links.get(("citation", link), ()), 1))
        priority.update(dict.fromkeys(self._links.get(link, ()), 2))
        if link.startswith("repo:"):
            # An alternate spelling in a parent story must not hide a literal match in a follow-up.
            for key, event in self._mentioned_projects.get(link, ()):
                level = 0 if terms[0] in self.entries[key].text else -1
                priority.setdefault(key, level)
                if event:
                    priority[event] = max(level, priority.get(event, -1))
        return terms, priority

    def _additions(self, told, start, end):
        """Later collection days only. A subsequent addition must not hide a previous day's."""
        first = told.info["collected_day"]
        if not first or told.info["count"] < 2 or (end and end <= first):
            return []
        return [self.entries[c.id] for c in told.story.cards
                if c.collected_day > first and c.collected_day >= start and (not end or c.collected_day <= end)]

    def _firsthand(self, told):
        return [self.entries[c.id] for c, _, _ in told.story.members if c.role == "一手"]

    def _events(self, params, *, count_only=False):
        """Events in place of items. A related event folds under the one it is about when both are listed."""
        source, order = params.get("source", ""), params.get("order", "smart")
        terms, priority = self._query(params)
        start, end = params.get("start", ""), params.get("end", "")
        offset = max(0, int(params.get("offset", 0)))
        counts, hits = Counter(), []
        kind = params.get("event_kind")
        firsthand = 0
        for told in self.told.values():
            day = told.info["collected_day"]
            if kind == "late":
                if not told.late_at:
                    continue
                day = told.late_at[:10]
                told = replace(told, info=dict(told.info, late_at=told.late_at))
            if kind != "updates" and ((start and day < start) or (end and (not day or day > end))):
                continue
            # A query can find one word in the joint title and another in any of its sources.
            # Reuse the text indexed for each entry instead of copying every full article here.
            if terms and told.info["id"] not in priority and not all(
                    q in told.text or any(q in self.entries[card.id].text for card, _, _ in told.story.members)
                    for q in terms):
                continue
            # A passing mention deep in a feed article should not displace a match on the listing.
            if terms and order == "smart" and told.info["id"] not in priority:
                members = [self.entries[c.id] for c, _, _ in told.story.members]
                if any(e.listing_text is not None for e in members) and not all(
                        q in told.text or any(q in (e.listing_text or e.text) for e in members) for q in terms):
                    priority[told.info["id"]] = -2
            if kind == "updates":
                additions = self._additions(told, start, end)
                if not additions:
                    continue
                if not count_only:
                    counts.update({key for e in additions for key in ("", *e.path)})
                if source:
                    additions = [e for e in additions if source in e.path]
                if additions:
                    latest = max(additions, key=lambda e: e.collected)
                    info = dict(told.info, added_count=len(additions), added_seen=latest.info["seen"],
                                added_day=latest.info["collected_day"])
                    hits.append(replace(told, info=info, collected=latest.collected))
                continue
            if kind == "firsthand":
                # A repost must not borrow another source's role in the same event.
                originals = self._firsthand(told)
                if not count_only:
                    counts.update({key for e in originals for key in ("", *e.path)})
                matches = sum(source in e.path for e in originals) if source else len(originals)
                if matches:
                    firsthand += matches
                    hits.append(told)
                continue
            # Filter before counting, folding related events and taking a page.
            if ((kind == "multiple" and told.info["count"] < 2)
                    or (kind == "pending" and not told.info["pending"])
                    or (kind == "ready" and told.info["pending"])
                    or (kind == "top" and not told.info["top"])):
                continue
            if not count_only:
                counts.update(told.paths)
            if source in told.paths:
                hits.append(told)
        listed = {told.info["id"] for told in hits}
        # Keep a stronger match visible even when its root also mentions the link.
        nested = {t.info["id"] for t in hits if t.info["root"] in listed and
                  priority.get(t.info["id"], 0) <= priority.get(t.info["root"], 0)}
        flat = params.get("related") == "flat"
        if count_only:
            return len(hits) if flat else len(hits) - len(nested)
        beside = {}
        for told in hits:
            if told.info["id"] in nested:
                beside.setdefault(told.info["root"], []).append(told)
        rows = []
        roots = sorted((t for t in hits if t.info["id"] not in nested), key=lambda t: t.sort_key(order),
                       reverse=order != "oldest")
        if priority:
            roots.sort(key=lambda t: -priority.get(t.info["id"], 0))
        for told in roots:
            near = sorted(beside.get(told.info["id"], ()), key=lambda t: (-t.info["weight"], t.info["id"]))
            rows.append(dict(told.info, shown=len(near), nested=False))
            if flat:
                rows.extend(dict(t.info, shown=0, nested=True) for t in near)
        result = dict(counts=counts, rows=rows, offset=offset, waiting=sum(t.info["pending"] for t in hits),
                      several=sum(t.info["count"] > 1 for t in hits), items=sum(t.info["count"] for t in hits))
        if kind == "updates":
            result["additions"] = sum(t.info["added_count"] for t in hits)
        if kind == "firsthand":
            result["firsthand"] = firsthand
        return result

    def _related(self, told):
        # A bare date doesn't move with the reader's timezone. Let the browser
        # compare the earliest calendar date with the earliest zoned instant.
        dates = {}
        for card in told.story.cards:
            entry = self.entries[card.id]
            value = entry.published or card.day
            kind = bool(entry.published)
            if value and (kind not in dates or value < dates[kind]["value"]):
                dates[kind] = dict(value=value, basis=entry.info["basis"] if entry.info["day"] else "入库")
        return dict(told.info, source_dates=list(dates.values()))

    def _mark_terms(self, told, members, query):
        """Only point to sources when the event title and summary leave some words unexplained."""
        terms = set(query.casefold().split())
        missing = {word for word in terms if word not in told.text}
        if not missing:
            return
        hits = [{word for word in terms if word in self.entries[m["id"]].text} for m in members]
        if missing.difference(*hits):  # A linked event need not match the current search.
            return
        complete = terms in hits
        for member, found in zip(members, hits):
            if found == terms:
                member["term_match"] = "all"
            elif not complete and found & missing:
                member["term_match"] = "some"

    def event(self, key, params=None):
        """One event with every source it has, and the events that stand beside it."""
        # Old bookmarks can point to a pending item or a chain of merged events.
        seen = set()
        while key in self.event_links:
            if key in seen:
                return None
            seen.add(key)
            key = self.event_links[key]
        told = self.told.get(key)
        if not told:
            return None
        added = set()
        if params and params.get("event_kind") == "updates":
            source = params.get("source")
            added = {e.info["id"] for e in self._additions(told, params.get("start", ""), params.get("end", ""))
                     if not source or source in e.path}
        query = (params or {}).get("q", "").strip()
        target = _link_key(query) if len(query.split()) == 1 else ""
        copies = self._other_copies(told.story) if told.info["count"] > 1 else {}
        members = []
        for card, adds, basis in told.story.members:
            entry = self.entries[card.id]
            members.append(dict(id=card.id, origin=entry.info["origin"], channel=card.channel, feed=card.feed,
                                role=card.role, title=card.title, original=card.original, summary=card.summary,
                                adds=adds, joined=basis, url=card.url, discussion=entry.detail.get("discussion", ""),
                                published=card.published, basis=entry.info["basis"], day=card.day, seen=card.seen,
                                heat=card.heat, top=card.top, level=entry.info["level"]))
            if card.id in told.story.provisional:
                members[-1]["pending"] = True
            if card.id in told.story.after_summary:
                members[-1]["after_summary"] = True
            if card.id in told.story.later_reviews:
                members[-1]["later_review"] = True
            if card.id in copies:
                members[-1]["copy_at"] = entry.detail.get("readme_at") or entry.detail["body_at"]
            if card.channel == "news":
                # Initial material and the later browser reading have different scopes.
                members[-1].update(more=entry.info["more"],
                                   news_access=entry.detail.get("news_review", {}).get("access", ""))
            if card.channel == "producthunt":
                for field in ("leaderboard", "listed_url"):
                    if url := entry.detail["fields"].get(field):
                        members[-1][field] = url
            if projects := entry.projects():
                members[-1]["projects"] = projects
            if target and (match := entry.link_match(target, query, projects)):
                members[-1]["link_match"] = match
            if card.id in added:
                members[-1]["added"] = True
        if query and not target and len(members) > 1:
            self._mark_terms(told, members, query)
        focus = added
        # A search keeps its usual source order, including the positions of link matches.
        if not query and params and params.get("event_kind") == "firsthand" and params.get("source"):
            focus = {e.info["id"] for e in self._firsthand(told) if params["source"] in e.path}
        if focus:
            # Keep the lead first, then the matches in their usual order.
            members[1:] = sorted(members[1:], key=lambda m: m["id"] not in focus)
            if not added and members[0]["id"] not in focus:
                members[1]["firsthand_match"] = True
        near = sorted((self._related(self.told[n]) for n in self.neighbors.get(key, ())),
                      key=lambda info: (-info["weight"], info["id"]))
        above = self.told.get(told.info["parent"])
        return dict(told.info, url=told.story.lead.url, members=members, near=near, synthesized=told.story.synthesized,
                    above=self._related(above) if above else None)

    def _within(self, key, group):
        while key and key != group:
            key = self.tree.get(key, {}).get("parent")
        return key == group

    def _event_page(self, params, page):
        """Use the same event filters and pagination for every source, including papers."""
        told = self._events(params)
        rows, offset = told.pop("rows"), told.pop("offset")
        return dict(page, tab="events", counts=told.pop("counts"), matched=len(rows),
                    events=told, events_count=len(rows), items=rows[offset:offset + PAGE])

    def feed(self, params):
        source = params.get("source", "")
        events = params.get("tab") == "events"
        if source in ("@papers", "papers"):
            if not events:
                return self._papers(params)
            # Switching to either other tab opens the latest HF edition. Its counts
            # cannot be inferred from the events' collection dates.
            page = self._papers(dict(params, paper_day="", paper_collected="", paper_type="", label="", tab="screened"))
            page["paper_edition"] = page.pop("papers")["day"]
            return self._event_page(params, page)
        # News and company sites each have their own set of tiers.
        official = self._within(source, "@official")
        news = self._within(source, "@news")
        tiers = TIERS if official else NEWS_TIERS if news else None
        if tiers and not events and params.get("tab") not in ("screened", "raw"):
            result = self.feed({**params, "tab": "screened"})
            return result if result["judged"] else self.feed({**params, "tab": "raw"})
        terms, priority = self._query(params)
        start, end = params.get("start", ""), params.get("end", "")
        level = params.get("level", "")
        screened = params.get("tab") == "screened"
        readme = params.get("readme") if screened else None
        comparison = readme or (params.get("review") if screened else None)
        # A comparison can include rejected or unresolved projects. Ordinary views open on V.
        label = params.get("label") if screened else None
        if news and label == "待核对":
            tiers = TIERS  # A full-text review or legacy verdict can leave this tier, even with news V2.
        if tiers:
            label = label if label in tiers else "selected"
            # Other channels have no tiers. The sidebar still counts what opening them would show.
            wanted = {"V", *(official_review.DECISIONS[:2] if label == "selected" else [label])}
        else:
            if label != "all" and label not in judge.LABELS:
                label = "all" if comparison in ("all", "changed", "removed", "pending", "done", "failed",
                                                "unverified") else "V"
            wanted = {*judge.LABELS, *official_review.DECISIONS, *paper_prompts.DECISIONS} if label == "all" else {label}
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
            if (level and info["level"] != level) or (
                    terms and info["id"] not in priority and not all(q in entry.text for q in terms)):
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
            if not tag and info["state"] == "已判断":
                # Include screened-out papers and official articles in "all" and progress, in their own tiers.
                tag = (info.get("official") or info.get("paper") or {}).get("decision", "")
            if official and "@official" in places:
                tag = info["official"]["decision"] if "official" in info else ""
            if news and "@news" in places and tag:
                # Manual and legacy decisions have only a general label.
                tag = info.get("news_decision") or ("普通收录" if tag == "V" else "待核对" if tag == "?" else "略过")
            # Keep raw data, judgment audits and individual source filters exhaustive.
            once = entry.places(seen, collapse=not comparison and label in ("V", "selected"))
            if source in once and tag:
                judged += 1
                labels[tag] += 1
            if events:
                continue  # Only the tab totals are needed. Sort and paginate the events once, below.
            if screened:
                places = once
            if (tag not in wanted) if screened else not raw_match:
                continue
            counts.update(places)
            if source in places:
                if (terms and order == "smart" and entry.listing_text is not None
                        and not all(q in entry.listing_text for q in terms)):
                    priority.setdefault(info["id"], -2)
                hits.append(entry)
        if tiers:
            labels["selected"] = sum(labels[name] for name in official_review.DECISIONS[:2])
            if news and labels["待核对"]:
                tiers = TIERS
        hits.sort(key=lambda entry: entry.sort_key(order), reverse=order != "oldest")
        if priority:
            hits.sort(key=lambda entry: -priority.get(entry.info["id"], 0))
        items = []
        for entry in hits[offset:offset + PAGE]:
            info = dict(entry.info, published_utc=entry.published)
            if screened:
                info["raw_preview"] = info["preview"]
                review = entry.detail["review"]
                info["preview"] = (review["what"] or review["reason"] if review
                                   else info["brief"]["summary_zh"] or info.get("official", {}).get("note")
                                   or entry.detail["screening"]["reason"])
                if entry.detail.get("news_review", {}).get("access") == "读到文末":
                    info["preview"] = entry.detail["news_review"]["summary"]
            items.append(info)
        extra = dict(tiers=tiers, tab="screened" if screened else "raw") if tiers else {}
        if self._within(source, "@x") and (collection := self._collection(source)):
            extra["collection"] = collection
        if not events:
            extra["events_count"] = self._events(params, count_only=True)
        page = dict(extra, tree=list(self.tree.values()) if not offset else [], counts=counts, total=total,
                    judged=judged, labels=labels, names=judge.LABELS, matched=len(hits), label=label,
                    screened_count=judged if label == "all" else labels[label],
                    items=items, has_db=self.has_db, latest=self.latest, cache_error=self.cache_error,
                    brief_error=self.brief_error, has_body_reviews=self.has_body_reviews)
        return self._event_page(params, page) if events else page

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
        terms, priority = self._query(params)
        offset = max(0, int(params.get("offset", 0)))
        entries = [e for e in self.entries.values() if "paper" in e.info]
        days = sorted({e.info["day"] for e in entries}, reverse=True)
        # A single day in the daily overview can include additions to several earlier HF editions.
        collected = "" if params.get("paper_day") else params.get("paper_collected", "")
        if collected:
            day = ""
            entries = [e for e in entries if e.info["collected_day"] == collected]
        else:
            day = params.get("paper_day") or (days[0] if days else "")
            if day != "all":
                entries = [e for e in entries if e.info["day"] == day]
        matches = [e for e in entries if e.info["id"] in priority or all(q in e.text for q in terms)]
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
        hits.sort(key=lambda e: (priority.get(e.info["id"], 0), e.info["day"]), reverse=True)
        counts, seen = Counter(), set()
        for entry in self.entries.values():
            if "paper" not in entry.info and (tab == "raw" or entry.info["label"] == "V") and (
                    entry.info["id"] in priority or all(q in entry.text for q in terms)):
                counts.update(["", *entry.path] if tab == "raw" else entry.places(seen))
        counts["@papers"] = counts["papers"] = len(hits)
        counts[""] += len(hits)
        edition = dict(days=days, day=day, types=kinds, tab=tab)
        if collected:
            edition["collected"] = collected
        return dict(tree=list(self.tree.values()) if not offset else [], counts=counts, total=len(matches),
                    papers=edition, labels=labels, names={},
                    judged=judged, screened_count=labels["selected"], label=label, matched=len(hits),
                    items=[e.info for e in hits[offset:offset + PAGE]], has_db=self.has_db, latest=self.latest,
                    cache_error=self.cache_error, brief_error=self.brief_error, has_body_reviews=self.has_body_reviews)


class Reader(ThreadingHTTPServer):
    def __init__(self, directory, port, *, translate=False):
        self.directory = directory
        self.lock = Lock()
        self.signature = None
        self.raw_after = 0.0
        self.index = None
        self.translate = translate
        self.worker = None
        super().__init__(("127.0.0.1", port), Handler)

    def _prepare(self, pending):
        try:
            reader_zh.populate(self.directory, pending)
        except (OSError, ValueError, RuntimeError, CollectionError) as exc:
            print(f"无法更新中文缓存，仍可浏览原文。{exc}", file=sys.stderr)

    @staticmethod
    def _signature(path):
        try:
            stat = path.stat()
        except FileNotFoundError:  # SQLite may remove its WAL between two reads.
            return None
        return stat.st_ino, stat.st_size, stat.st_mtime_ns

    def marker(self, *, automatic=False):
        """Coalesce raw writes during long collections. A selection or event always wakes readers."""
        paths = [self.directory / (db + ext) for db in ("news.sqlite3", "screened.sqlite3")
                 for ext in ("", "-wal")] + [judge.DOC, self.directory / reader_zh.CACHE,
                                             self.directory / reader_zh.BRIEFS]
        signature = tuple(self._signature(p) for p in paths)
        # The first two file stamps are just raw data. Keep the two parts separate so a
        # still-running network request cannot delay a newly committed judgment.
        raw, selected = (blake2s(repr(part).encode(), digest_size=12).hexdigest()
                         for part in (signature[:2], signature[2:]))
        previous = self.signature
        if automatic and previous and previous.startswith(selected) and monotonic() < self.raw_after:
            return previous
        return selected + "." + raw

    def library(self, refresh=False):
        with self.lock:
            signature = self.marker()
            if refresh or self.signature != signature:
                fresh = Library(self.directory, previous=self.index, raw_marker=signature.split(".")[1], refresh=refresh)
                # Tie the marker to this snapshot, never to a write that raced the rebuild.
                fresh.marker = signature
                # An unchanged refresh in another tab must not interrupt pagination.
                if self.index is not None and fresh.same_pages(self.index):
                    fresh.revision = self.index.revision
                self.index = fresh
                self.raw_after = monotonic() + 12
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

    def send(self, status, mime, data, *, filename=""):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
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
        if url.path == "/sample.html":
            sample = catalog.ROOT / "docs" / "sample.html"
            if not sample.is_file():
                return self.send(404, "text/plain", b"Not found")
            return self.send(200, "text/html", sample.read_bytes(), filename="my-ai-news-sample.html")
        if url.path in ASSETS:
            name, mime = ASSETS[url.path]
            return self.send(200, mime, (STATIC / name).read_bytes())
        if url.path not in ("/api/feed", "/api/item", "/api/overview", "/api/revision"):
            return self.send(404, "text/plain", b"Not found")
        if self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
            return self.send(403, "text/plain", b"Forbidden")
        try:
            if url.path == "/api/revision":
                marker = self.server.marker(automatic=True)
                return self.send(200, "application/json", json.dumps({"marker": marker}).encode())
            params = dict(parse_qsl(url.query, max_num_fields=20))
            library = self.server.library(params.get("refresh") == "1")
            if url.path == "/api/feed":
                result = library.feed(params)
                # Reclassification can change page boundaries without changing the size or newest timestamp.
                result["revision"] = library.revision
                result["marker"] = library.marker
            elif url.path == "/api/overview":
                result = web_overview.overview(library, self.server.directory, params.get("date", ""))
                if params.get("download") == "1":
                    day = result["history"][-1]["day"]
                    content = web_digest.render(library, day, result["digest"])
                    return self.send(200, "text/html", content, filename=f"my-ai-news-{day}.html")
                week = result["history"][-7:]
                if params.get("download") == "week":
                    filename = f"my-ai-news-{week[0]['day']}-{week[-1]['day']}.html"
                    return self.send(200, "text/html", web_overview.weekly_digest(library, result), filename=filename)
                result["download"] = bool(result["digest"])
                if result["download"] and any(r["pending"] or r["ready"] for r in week[:-1]):
                    result["week_start"] = week[0]["day"]
                result["marker"] = library.marker
            else:
                key = params.get("id", "")
                result = (library.event(key, params) if key.startswith("event:")
                          else library.item(key, params.get("q", "")))
                if result is None:
                    return self.send(404, "text/plain", "条目已变化，请刷新列表".encode())
            data = json.dumps(result, ensure_ascii=False).encode()
        except (OSError, sqlite3.Error, ValueError, CollectionError) as exc:
            return self.send(400, "text/plain", f"无法读取本地数据：{exc}".encode())
        self.send(200, "application/json", data)


def serve(directory, port, *, translate=True, start_raw=False):
    if not 0 <= port <= 65535:
        raise ValueError("端口应在 0 到 65535 之间")
    with Reader(directory, port, translate=translate) as server:
        query = "?tab=raw&days=all" if start_raw else ""
        print(f"My AI News · http://127.0.0.1:{server.server_port}/{query}  （按 Ctrl+C 停止）", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
