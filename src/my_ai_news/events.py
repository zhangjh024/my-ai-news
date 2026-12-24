"""Read-only grouping of independent observations. A match never replaces an input."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import re
import unicodedata
from urllib.parse import urlsplit

from .catalog import is_changelog, titled
from .discussions import _repository
from .gather import Signal
from .items import canonical
from .papers import paper_id
from .report import _lead, _published_day, _verified_articles


def _utc_day(value):
    if not _published_day(value):
        return ""
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo:
        stamp = stamp.astimezone(timezone.utc)
    return stamp.date().isoformat()


def utc_time(value):
    """Only explicitly zoned instants can establish discovery order."""
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def channel_for(feed):
    if feed in ("trending", "github-search"):
        return "github"
    return feed.partition("/")[0]


@dataclass(frozen=True)
class Evidence:
    feed: str
    label: str
    item: Signal
    first_seen: str
    observed: str
    original: str = ""
    headline: str = ""
    prior_observation: str = ""

    @property
    def channel(self):
        return channel_for(self.feed)

    @property
    def day(self):
        """Time basis for filtering, never overwrite the publisher's date."""
        if self.feed in ("papers", "producthunt"):
            return self.item.metrics["listed"]
        if self.channel == "github":
            # A search result's homepage URL is not a separately checked project page.
            if self.item.metrics.get("homepage") is True:
                return _utc_day(self.first_seen)
            return _utc_day(self.item.metrics["observed"])
        if self.feed in ("skills", "terminal-bench", "arena", "models"):
            return _utc_day(self.observed)
        return _utc_day(self.item.published) or _utc_day(self.first_seen)


@dataclass(frozen=True)
class Event:
    key: tuple[str, ...]
    sources: list[Evidence]

    @property
    def primary(self):
        return self.sources[0]

    @property
    def title(self):
        return self.primary.headline or self.primary.item.title

    @property
    def url(self):
        return self.primary.original or self.primary.item.url

    @property
    def known_since(self):
        stamps = [utc_time(s.prior_observation or s.first_seen) for s in self.sources]
        return min(stamps) if all(stamps) else None


def observations(db, sources, snapshots=None):
    """Support the existing official archive before and after the first gather."""
    catalog = {s.id: s for s in sources if s.rule}
    verified = _verified_articles(db, catalog)
    for row in db.execute("SELECT * FROM entries WHERE eligible_news(source,item) ORDER BY rowid"):
        source = catalog.get(row["source"])
        if not source:
            continue
        record = json.loads(row["item"])
        item = Signal(row["key"], record["title"], source.reader_url(record["url"]),
                      record["published"], _lead(record), via=source.url,
                      metrics={"tags": record["tags"], "publisher": source.company,
                               "review": bool(record.get("review") or source.review_only)})
        proof = verified.get(row["link"])
        yield Evidence("official/" + source.id, source.label, item, row["first_seen"], row["last_seen"],
                       proof["url"] if proof else "", proof["title"] if proof else "")
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='channel_entries'").fetchone():
        return
    proofs = {}
    if db.execute("PRAGMA table_info(paper_links)").fetchone():
        for proof in db.execute("""
            SELECT p.*, r.observed FROM paper_links p JOIN channel_runs r ON p.run=r.id
            WHERE r.id IN (SELECT max(id) FROM channel_runs GROUP BY feed) AND r.status='ok'
        """):
            proofs[proof["paper_id"]] = proof
    matched = {}
    if db.execute("PRAGMA table_info(skill_matches)").fetchone():
        for row in db.execute("SELECT * FROM skill_matches"):
            key = (row["uid"], row["repo"])
            # Name reuse is ambiguous, even if only one ID remains on a board.
            matched[key] = (row["repo_id"], row["day"]) if key not in matched else None
    labels = {"trending": "GitHub Trending", "github-search": "GitHub 搜索",
              "hn": "Hacker News", "v2ex": "V2EX", "linuxdo": "Linux.do", "forum/google": "Google AI 开发者论坛", "forum/grok": "Grok 社区论坛",
              "producthunt": "Product Hunt", "arena": "Arena",
              "papers": "Hugging Face 每日论文",
              "hf-blog": "Hugging Face 博客", "terminal-bench": "Terminal-Bench",
              "skills": "skills.sh", "models": "Hugging Face 热门模型", "news/the-verge": "The Verge"}
    for row in db.execute("""
        SELECT e.feed, e.item, f.observed AS first_seen, l.observed, e.last_run
        FROM channel_entries e JOIN channel_runs f ON e.first_run=f.id
        JOIN channel_runs l ON e.last_run=l.id ORDER BY e.rowid
    """):
        item = Signal(**json.loads(row["item"]))
        feed = row["feed"]
        # Dropped on 2026-12-14; rows saved by older runs stay out of results.
        if feed == "weekly" or (titled(feed) and is_changelog(item.title, item.url)):
            continue
        if item.metrics.get("replaced_by"):
            continue  # Its author edited the post. The newer version is an entry of its own.
        if feed == "skills" and (match := matched.get((item.uid, item.metrics["origin"].casefold()))):
            item.metrics["same_day_rank"] = dict(repo_id=match[0], day=match[1])
        if feed.startswith("github/"):
            labels[feed] = "GitHub 项目页"
            latest = db.execute("SELECT max(id) FROM channel_runs WHERE feed=?", (feed,)).fetchone()[0]
            if row["last_run"] != latest:
                item.metrics["review"] = True
        if feed == "papers" and (proof := proofs.get(item.uid)):
            if proof["repo"] == item.metrics["repo"] and paper_id(proof["href"]) == item.uid:
                item.metrics["repo_check"] = {k: proof[k] for k in ("repo_id", "href", "observed")}
        label = labels.get(feed, feed.replace("wechat/", "公众号 · ").replace("jike/", "即刻 · ")
                           .replace("reddit/", "Reddit · r/"))
        if feed.startswith("x/"):
            label = "X · @" + (item.metrics.get("handle") or feed.removeprefix("x/"))
        prior = ""
        if snapshots:
            # A name can be reused. Only stable project or paper IDs count.
            rid = item.metrics.get("repo_id")
            key = ("repo-id", rid) if rid else ("paper", paper_id(canonical(item.url)))
            earlier = snapshots.get(key)
            first = utc_time(row["first_seen"])
            if earlier and first and earlier < first:
                prior = earlier.isoformat()
        yield Evidence(feed, label, item, row["first_seen"], row["observed"], prior_observation=prior)


def _introduced_project(ref, checked):
    item = ref.item
    links = item.metrics.get("references", ())
    if (len(links) != 1 or links[0]["kind"] != "项目" or item.metrics.get("node") == "promotions"
            or _NON_LAUNCH.search(item.title)
            or re.search(r"求助|请教|如何|踩坑|吐槽|复盘|推广|送码|抽奖|优惠", item.title)):
        return None
    name = links[0]["repo"].casefold()
    if ((name, ref.day) not in checked
            or canonical(links[0]["url"]).casefold() != "https://github.com/" + name):
        return None
    slug = name.partition("/")[2]
    if not re.search("[a-z0-9]", slug):
        return None
    pattern = r"[-_. ]+".join(re.escape(word) for word in re.split(r"[-_.]+", slug))
    if ref.feed == "forum/google":
        if re.match(r"^\[Showcase\]\s+" + pattern + r"\s*[:：]", item.title, re.I):
            return name
    elif (re.search(r"开源|发布|上线|做了|我开发", item.title)
          and re.search(r"(?<![a-z0-9._-])" + pattern + r"(?![a-z0-9._-])", item.title, re.I)):
        return name
    return None


def _sole_page(ref):
    """The one page a post points to. With several pages, or only a homepage, it names no single event."""
    pages = {canonical(url).partition("#")[0] for url in ref.item.metrics.get("links", ())}
    return pages.pop() if len(pages) == 1 else ""


def _identity(ref, repo_ids, ranked, checked, published=frozenset()):
    item = ref.item
    if ref.feed in ("terminal-bench", "arena"):
        return ("benchmark", item.uid)
    if ref.feed == "models":
        return ("model", item.metrics["group"])
    if ref.feed == "skills":
        name = item.metrics["origin"].casefold()
        # Require both a visible skill card naming the exact repository and
        # an unambiguous same-day GitHub ID. A site or skill name alone is not a repo.
        ids = repo_ids.get(name, set())
        previous = item.metrics.get("same_day_rank", {})
        if ("/" in name and len(ids) == 1
                and ((name, ref.day) in ranked or previous.get("repo_id") in ids)):
            return ("repo-id", str(next(iter(ids))))
    if ref.channel == "wechat":
        return ("wechat", item.uid)
    if ref.feed == "producthunt":
        # A product page lists every launch of its maker. Only the listing of a day names one of them.
        return ("entry", ref.feed, item.uid)
    if ref.feed in ("v2ex", "forum/google") and (name := _introduced_project(ref, checked)):
        ids = repo_ids[name]
        if len(ids) == 1:
            return ("repo-id", str(next(iter(ids))))
    link = canonical(ref.original or item.url)
    if ref.channel == "x" and (page := _sole_page(ref)):
        # Only join what the library already holds. A link alone does not start a group.
        target, pid = _repository(page), paper_id(page)
        ids = repo_ids.get(target[0], set()) if target and target[1] == "项目" else set()
        if len(ids) == 1:
            return ("repo-id", str(next(iter(ids))))
        key = ("paper", pid) if pid else ("url", page)
        if key in published:
            return key
    if pid := paper_id(link):
        return ("paper", pid)
    target = _repository(link)
    if target and target[1] == "项目":
        name = target[0]
        if rid := item.metrics.get("repo_id"):
            return ("repo-id", str(rid))
        ids = repo_ids.get(name, set())
        if len(ids) == 1:
            return ("repo-id", str(next(iter(ids))))
        return ("repo", name)
    if urlsplit(link).path == "/":
        # A reused homepage is not an article identifier.
        return ("entry", ref.feed, item.uid)
    return ("url", link)


def _order(ref):
    # Prefer the original publisher over a discussion or a ranking. Keep every
    # headline, link and metric on the underlying observations.
    order = {"official": 0, "hf-blog": 1, "papers": 2, "github": 3, "wechat": 4, "news": 4}
    derivative = ref.feed == "models" and ref.item.metrics["group"] != ref.item.uid
    # A post on X only points to the page it is grouped with, so it never speaks for the others.
    return (ref.channel == "x", bool(ref.item.metrics.get("review")), order.get(ref.channel, 5),
            ref.feed == "official/openai-community", derivative,
            ref.channel == "github" and ref.item.metrics.get("homepage") is not True,
            bool(ref.original and canonical(ref.original) != canonical(ref.item.url)),
            ref.feed, ref.item.uid)


def group(records, repo_ids=None):
    records = list(records)
    ids = defaultdict(set)
    ranked, checked = set(), set()
    for name, rid in repo_ids or ():
        ids[name.casefold()].add(rid)
    for ref in records:
        if ref.channel == "github" and (rid := ref.item.metrics.get("repo_id")):
            name = ref.item.metrics["repo"].casefold()
            ids[name].add(rid)
            if ref.item.metrics.get("homepage") is True:
                if not ref.item.metrics.get("review"):
                    checked.add((name, ref.day))
            elif ref.item.metrics.get("observed"):
                ranked.add((name, ref.day))
    groups = defaultdict(list)
    for ref in records:
        if ref.channel != "x":
            groups[_identity(ref, ids, ranked, checked)].append(ref)
    published = frozenset(groups)
    for ref in records:
        if ref.channel == "x":
            groups[_identity(ref, ids, ranked, checked, published)].append(ref)
    _join_paper_projects(groups, ids)
    return [Event(key, sorted(items, key=_order)) for key, items in groups.items()]


def _join_paper_projects(groups, ids):
    """Only a dedicated project for this paper, not a library reused in papers."""
    papers = defaultdict(list)
    for key, refs in groups.items():
        for ref in refs:
            if ref.feed == "papers" and (repo := ref.item.metrics.get("repo")):
                papers[repo.casefold()].append((key, ref))
    for name, entries in papers.items():
        if len(entries) != 1:
            continue
        key, paper = entries[0]
        proof = paper.item.metrics.get("repo_check")
        if not proof or ids[name] != {proof["repo_id"]}:
            continue
        repo_key = ("repo-id", str(proof["repo_id"]))
        # A post that links to the repository follows it, whatever its own date.
        project = [r for r in groups.get(repo_key, []) if r.channel != "x"]
        slug = name.split("/")[-1]
        if not re.match(re.escape(slug) + r"\s*[:：]", paper.item.title, re.I):
            continue
        # The new-project search covers seven days. Reject older or unrelated
        # reposts, issues and other events that merely use this repository.
        if not any(r.feed == "github-search" for r in project):
            continue
        if any(abs((date.fromisoformat(r.day) - date.fromisoformat(paper.day)).days) >= 7
               for r in project):
            continue
        if not all(r.item.metrics["repo"].casefold() == name if r.channel == "github"
                   else r.feed == "hn" and r.item.title.casefold() == slug for r in project):
            continue
        groups[key].extend(groups.pop(repo_key))


_DASHES = str.maketrans("‐‑‒–—−", "------")
_NAME = r"[A-Za-z][A-Za-z0-9]*(?:[-.][A-Za-z0-9]+)*(?: (?:[0-9][A-Za-z0-9.-]*|[A-Z][A-Za-z0-9-]*)){0,2}"
_ANNOUNCEMENT = re.compile(
    rf"^(?i:introducing|announcing|launching) (?P<english>{_NAME})(?: with |$)"
    rf"|(?<![A-Za-z0-9.-])(?P<before>{_NAME})\s*(?:预览版|正式版|全新|正式|震撼|首发|重磅)*"
    rf"(?:发布$|上线(?=$|[\u4e00-\u9fff]+(?:AI)?平台)|开源$)"
    rf"|(?:发布|上线|开源)[\u4e00-\u9fff ]*?(?P<after>{_NAME})$"
)
_NON_LAUNCH = re.compile(
    r"评测|实测|对比|价格|降价|涨价|解读|猜测|传闻|泄[漏露]|预告|即将|将发布|教程|发布会|报告|[?？]"
    r"|system card|model card|benchmark|evaluation|safety|pricing|(?<![a-z])review|rumou?r|coming soon", re.I)


def _launch(ref):
    """Only an explicit release of a distinctive product, not a name mention."""
    if ref.channel not in ("official", "wechat") or ref.item.metrics.get("review"):
        return None
    title = unicodedata.normalize("NFKC", ref.item.title).translate(_DASHES)
    if not _published_day(ref.item.published) or _NON_LAUNCH.search(title):
        return None
    # Keep a secondary announcement in its own source title, not as a bridge
    # between releases. Ignore a leading exclamation such as 重磅！
    first = re.split(r"[,:!|;。]", re.sub(r"^(?:重磅|刚刚)!\s*", "", title), maxsplit=1)[0].strip()
    match = _ANNOUNCEMENT.search(first)
    if not match:
        return None
    product = next(v for v in match.groups() if v)
    product = re.sub(r" (?i:preview)$", "", product)
    if not (re.search(r"[0-9]", product) or re.search(r"[a-z][A-Z][a-z]", product)):
        return None
    if re.search(r"预览|preview", first, re.I):
        phase = "preview"
    elif re.search(r"内测|公测|测试版|beta|alpha\b", first, re.I):
        return None
    elif "开源" in first:
        phase = "open-source"
    else:
        phase = "launch"
    return product.casefold(), phase


def _same_release(events):
    # Never use a shared launch phrase to bypass the redirect checks for
    # publishers. An official forum cross-post must repeat the original lead.
    feeds = [r.feed for e in events for r in e.sources]
    if len(feeds) != len(set(feeds)):
        return False
    originals = [e.primary for e in events if e.primary.channel == "official"]
    if len(originals) <= 1:
        return True
    if {r.feed for r in originals} != {"official/openai-news", "official/openai-community"}:
        return False
    leads = sorted((r.item.summary for r in originals), key=len)
    return len(leads[0]) >= 40 and leads[0].endswith(".") and leads[1].startswith(leads[0])


def _instant(value):
    if not _published_day(value) or not re.search(r"T\d\d:\d\d:\d\d", value):
        return None
    return utc_time(value)


def _attach_media(events):
    """Match an attributed release at the same instant, never a follow-up."""
    launches = defaultdict(list)
    days = defaultdict(list)
    for event in events:
        ref = event.primary
        if ref.channel != "official" or not (launch := _launch(ref)) or launch[1] != "launch":
            continue
        publisher = ref.item.metrics.get("publisher")
        if publisher and (stamp := _instant(ref.item.published)):
            launches[stamp].append((event, publisher.casefold(), launch[0]))
            days[(*launch, ref.day)].append(event.key)
    matches = defaultdict(list)
    for event in events:
        ref = event.primary
        if ref.channel != "news" or ref.item.metrics.get("kind") != "post":
            continue
        title = unicodedata.normalize("NFKC", ref.item.title).translate(_DASHES).casefold()
        if _NON_LAUNCH.search(title) or re.search(r"\b(?:price|cost|test|comparison|preview|beta|leak)\b", title):
            continue
        found = []
        for original, publisher, product in launches.get(_instant(ref.item.published), ()):
            company, name = re.escape(publisher), re.escape(product)
            if re.match(rf"^{company} (?:announces|launches|releases|introduces) {name}(?:$|[,:]| with )"
                        rf"|^{company} says {name} now (?:natively )?(?:can|supports|understands|offers)\b", title):
                found.append(original.key)
        if len(found) == 1:
            matches[found[0]].append(event)
    combined, used = [], set()
    for original in events:
        articles = matches.get(original.key, [])
        if not articles:
            continue
        identity = (*_launch(original.primary), original.primary.day)
        if len(days[identity]) == 1 and _same_release([original, *articles]):
            refs = [r for e in (original, *articles) for r in e.sources]
            combined.append(Event(("release", *identity), sorted(refs, key=_order)))
            used.update(e.key for e in (original, *articles))
    return [e for e in events if e.key not in used] + combined


def combine_releases(events):
    """A release can have several original URLs. A common topic is insufficient."""
    candidates = defaultdict(list)
    for event in events:
        ref = event.primary
        if launch := _launch(ref):
            candidates[(*launch, ref.day)].append(event)
    # Two WeChat publishers can share a calendar day in Beijing but not UTC.
    # Compare only within that channel on the second pass, without chaining.
    combined, used = [], set()

    def merge(local=False):
        for key, matches in candidates.items():
            if len(matches) < 2 or not _same_release(matches):
                continue
            if not local and all(e.primary.channel == "wechat" for e in matches):
                continue
            refs = [r for e in matches for r in e.sources]
            combined.append(Event(("release", *key), sorted(refs, key=_order)))
            used.update(e.key for e in matches)

    merge()
    candidates.clear()
    for event in events:
        ref = event.primary
        if event.key not in used and ref.channel == "wechat" and (launch := _launch(ref)):
            candidates[(*launch, ref.item.published[:10])].append(event)
    merge(local=True)
    return _attach_media([e for e in events if e.key not in used] + combined)


def from_archive(db, sources):
    # Detect name reuse even if the older repository is outside the selected window.
    ids = []
    snapshots = {}
    if db.execute("PRAGMA table_info(skill_matches)").fetchone():
        ids.extend(db.execute("SELECT DISTINCT repo,repo_id FROM skill_matches"))
    for table in ("github_search", "github_trending"):
        if "repo_id" in {r[1] for r in db.execute(f"PRAGMA table_info({table})")}:
            for repo, rid, observed in db.execute(f"""
                SELECT repo, repo_id, min(observed) FROM {table}
                WHERE repo_id IS NOT NULL GROUP BY repo, repo_id
            """):
                ids.append((repo, rid))
                if stamp := utc_time(observed):
                    key = ("repo-id", rid)
                    snapshots[key] = min(stamp, snapshots.get(key, stamp))
    if db.execute("PRAGMA table_info(daily_papers)").fetchone():
        for pid, observed in db.execute("""
            SELECT p.paper_id, min(e.observed) FROM daily_papers p
            JOIN paper_editions e ON p.edition=e.id GROUP BY p.paper_id
        """):
            if stamp := utc_time(observed):
                snapshots["paper", pid] = stamp
    return combine_releases(group(observations(db, sources, snapshots), ids))
