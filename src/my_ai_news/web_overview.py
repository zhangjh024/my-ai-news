"""Read-only daily overview for the reader. No collectors or model clients."""

from datetime import date, timedelta
import re

from . import catalog, shortlist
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
    return dict(history=history, sources=sources, items=page["items"][:5], tree=page["tree"], counts=counts,
                latest=latest, has_db=page["has_db"],
                issues=_issues(directory, library.tree, selected) if page["has_db"] else [],
                warnings=[label for label, error in (("本机翻译缓存读取失败", library.cache_error),
                                                     ("中文提炼缓存读取失败", library.brief_error)) if error])
