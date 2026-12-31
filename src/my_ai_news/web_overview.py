"""Read-only daily overview for the reader. No collectors or model clients."""

from collections import Counter, defaultdict
from datetime import date, timedelta
import re

from . import catalog, daily_report, judge, shortlist, web_digest, web_picks
from .events import utc_time
from .state import read_database


def _reason(note):
    """Summarize known errors without passing on signed URLs, paths or raw exceptions."""
    if "归档按日期查询报错" in note:
        return "按日期查询归档失败，改从最近的帖子中补采"
    if code := re.search(r"\bHTTP (\d{3})\b", note):
        return code[0]
    if re.search("超时|timed? ?out", note, re.I):
        return "请求超时"
    if "访问受限" in note:
        return "访问受限"
    return ""


def _issues(directory, tree, day):
    """Incomplete checks at the end of the selected local day, grouped by query day."""
    with read_database(directory) as db:
        rows = shortlist._gaps(db, catalog.load(), None, "", "9999-12-31", (), observed_on=day.isoformat())
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "news_listings" in tables:
            for record in db.execute("""
                SELECT site, observed, status, note FROM news_listings
                WHERE id IN (SELECT max(id) FROM news_listings WHERE date(observed, 'localtime') = ? GROUP BY site)
                  AND status != 'ok'
            """, (day.isoformat(),)):
                rows.append(dict(feed="news/" + record["site"], observed=record["observed"],
                                 status=record["status"], note=record["note"]))
        if "news_chrome_progress" in tables:
            for record in db.execute("""
                SELECT site, section, at FROM news_chrome_progress WHERE state != 'done'
            """):
                # The cursor is private working state. An unfinished section isn't a site failure.
                rows.append(dict(feed="news/" + record["site"], observed=record["at"],
                                 status="paused", section=record["section"]))

    issues = []
    for row in rows:
        when = utc_time(row["observed"])
        feed = row["feed"]
        if not when or when.astimezone().date() != day or feed not in tree:
            continue
        if "note" in row:
            row["note"] = _reason(row["note"] or "")
        issues.append(dict(row, title=tree[feed]["title"]))
    return sorted(issues, key=lambda issue: issue["observed"], reverse=True)


def first_selections(db, entries):
    """Earliest surviving positive record per currently selected item. Not a history of past screen views."""
    original = defaultdict(list)
    start = {}
    times = {}

    def keep(key, stamp):
        seen, at = start.get(key), utc_time(stamp)
        if seen and at and seen <= at and (key not in times or at < times[key]):
            times[key] = at

    for key, entry in entries.items():
        if entry.info["label"] != "V":
            continue
        start[key] = utc_time(entry.info["seen"])
        if entry.original:
            original[entry.original].append(key)
        # A legacy "?" can be selected for the first time by a completed browser reading.
        if entry.info.get("channel") == "news" and (review := entry.detail.get("news_review")):
            if review["access"] == "读到文末":
                keep(key, review["at"])

    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "judgments" in tables:
        for feed, uid, at in db.execute("""
            SELECT j.feed,j.uid,coalesce(i.at,j.judged_at) FROM judgments j
            LEFT JOIN imports i ON i.id=j.import_id WHERE j.label='V'"""):
            keep(judge.item_id(feed, uid), at)
    if "paper_screenings" in tables:
        for key, at in db.execute("""
            SELECT paper_id,created_at FROM paper_screenings WHERE decision IN ('重点关注','普通收录')"""):
            keep(judge.item_id("papers", key), at)
    if "official_screenings" in tables:
        for url, at in db.execute("""
            SELECT link,created_at FROM official_screenings WHERE decision IN ('重点关注','普通收录')"""):
            for key in original.get(url, ()):
                keep(key, at)
    return times


def first_admission(library, story):
    """The earliest known admission of this event, not a later review or an old edition of a moved URL."""
    return min((library.selected_at[c.id] for c in story.cards
                if c.id not in library.reassigned and c.id in library.selected_at), default=None)


def _picks(library, day):
    """Reorder the reader's folded events for this page only. Never change an event or a verdict."""
    rows = library._events(dict(start=day, end=day, related="flat"))["rows"]
    updates = web_picks.followups(rows)
    # In these feeds a first-hand card can identify a release or its author.
    # A newspaper's original reporting and a firsthand account of using a tool are different signals.
    direct = {"official", "x", "github", "producthunt", "papers", "hf-blog", "models"}
    extra = Counter()
    ranked = []
    tools = []
    recent = []
    for row in rows:
        if row["nested"]:
            continue
        place = row["places"][0]
        story = library.told[row["id"]].story
        cards = story.cards
        # Adding another source or revising a headline should not put an old event back at the top.
        first = first_admission(library, story)
        if first:
            recent.append((first, row))
        score = row["weight"]
        if extra[place] < 2 and any(c.role == "一手" and c.channel in direct for c in cards):
            score += 1
            extra[place] += 1
        # A well-sourced development may outrank its original report. Use its own
        # weight, never the sum of both stories or a bonus borrowed from the parent.
        update = updates.get(row["id"])
        if update and update["weight"] > score:
            ranked.append((update["weight"], dict(update, nested=False)))
        else:
            ranked.append((score, row))
        if len(tools) < 5 and row["channel"] in ("github", "producthunt"):
            tools.append(row)
    # Break ties in the original order. Do not cap the number of stories from any one channel.
    ranked.sort(key=lambda pair: -pair[0])
    recent.sort(key=lambda pair: pair[0], reverse=True)
    ordered = web_picks.developments(library, [row for _, row in ranked])
    return dict(digest=web_picks.digest(library, ordered[:20]), tools=tools,
                recent=[dict(row, selected_at=at.isoformat()) for at, row in recent[:10]])


def weekly_digest(library, result):
    """Reuse the open day and take older issues from the same library snapshot on demand."""
    history = result["history"][-7:]
    issues = [(r["day"], _picks(library, r["day"])["digest"]) for r in history[:-1]]
    issues.append((history[-1]["day"], result["digest"]))
    return web_digest.render_week(library, issues)


def overview(library, directory, requested=""):
    """Use the reader's source hierarchy, first-seen dates and effective verdicts."""
    today = date.today()
    try:
        selected = date.fromisoformat(requested) if requested else today
    except ValueError:
        raise ValueError("概览日期应为有效的 YYYY-MM-DD 日期") from None
    if requested and (requested != selected.isoformat() or selected.toordinal() < 14):
        raise ValueError("概览日期应为有效的 YYYY-MM-DD 日期")
    if selected > today:
        raise ValueError("概览日期不能晚于今天")
    history = []
    for offset in reversed(range(14)):
        day = (selected - timedelta(days=offset)).isoformat()
        # Reuse feed rather than counting rows of either SQLite database. A single
        # screened article can occur in multiple sections, and judgments can expire.
        page = library.feed(dict(start=day, end=day, tab="screened"))
        events = [t.info for t in library.told.values() if t.info["collected_day"] == day]
        waiting = sum(e["pending"] for e in events)
        history.append(dict(day=day, raw=page["total"], selected=page["matched"], judged=page["judged"],
                            ready=len(events) - waiting, pending=waiting,
                            multiple=sum(e["count"] > 1 for e in events)))
    raw = library.feed(dict(start=day, end=day, tab="raw", order="collected"))
    counts = page["counts"].copy()
    sources = []
    for key, source in library.tree.items():
        if source["parent"]:
            continue
        row = dict(key=key, name=source["title"], count=page["counts"].get(key, 0), raw=raw["counts"].get(key, 0))
        if key == "@official" and row["raw"]:
            # Older generic verdicts appear in the mixed list, but opening this row shows official tiers.
            scoped = library.feed(dict(start=day, end=day, tab="screened", source=key))
            if scoped["matched"] != row["count"]:
                row.update(mixed_count=row["count"], count=scoped["matched"])
            for node in counts.keys() | scoped["counts"].keys():
                if library._within(node, key):
                    counts[node] = scoped["counts"].get(node, 0)
        sources.append(row)
    latest = page["latest"] if selected == today else (raw["items"][0]["seen"] if raw["items"] else "")
    # A quiet morning can still offer yesterday's reading. Keep all counts and date filters on today.
    yesterday = []
    if selected == today and not page["matched"] and history[-2]["selected"]:
        yesterday = _picks(library, history[-2]["day"])["digest"][:5]
    # The links in today's articles can also belong to earlier events. Count the exact list we open.
    additions = library._events(dict(start=day, end=day, event_kind="updates", related="flat"),
                                count_only=True) if page["matched"] else 0
    # Even a day with no new arrivals may have its first approvals of earlier stories.
    late = sum(t.late_at[:10] == day for t in library.told.values())
    picks = _picks(library, day)
    primary = {}
    for row in [*picks["digest"], *picks["recent"], *picks["tools"], *yesterday]:
        key = row["id"]
        if key not in primary:
            lead = library.told[key].story.cards[0]
            primary[key] = dict(url=web_digest.article_url(lead.url),
                                date=web_digest.source_date(lead.channel, lead.published, row["collected_day"]))
    notice = daily_report.board_notice(directory) if selected == today else ""
    return dict(history=history, sources=sources, items=page["items"][:5], tree=page["tree"], counts=counts,
                board_notice=notice,
                yesterday=yesterday, additions=additions, late=late,
                latest=latest, has_db=page["has_db"], primary=primary, **picks,
                issues=_issues(directory, library.tree, selected) if page["has_db"] else [],
                warnings=[label for label, error in (("本机翻译缓存读取失败", library.cache_error),
                                                     ("中文提炼缓存读取失败", library.brief_error)) if error])
