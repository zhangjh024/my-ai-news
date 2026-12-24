"""Read-only daily overview for the second reader. No collectors or model clients."""

from datetime import date, timedelta
from pathlib import Path
import re

from . import catalog, shortlist
from .events import utc_time
from .state import read_database

STATIC = Path(__file__).with_name("reader_v2")
ASSETS = {
    "/v2": ("index.html", "text/html"),
    "/v2/": ("index.html", "text/html"),
    "/v2/overview": ("overview.html", "text/html"),
    "/v2/overview/": ("overview.html", "text/html"),
    "/v2/icons.svg": ("icons.svg", "image/svg+xml"),
    "/v2/style.css": ("style.css", "text/css"),
    "/v2/common.js": ("common.js", "text/javascript"),
    "/v2/query.js": ("query.js", "text/javascript"),
    "/v2/controls.js": ("controls.js", "text/javascript"),
    "/v2/reader.js": ("reader.js", "text/javascript"),
    "/v2/detail.js": ("detail.js", "text/javascript"),
    "/v2/overview.js": ("overview.js", "text/javascript"),
}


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


def _issues(directory, tree, today):
    """Latest incomplete checks observed today, not a guess based on a quiet feed."""
    with read_database(directory) as db:
        # A backfill can check an older posting day today. Keep its query day for display,
        # but select checks by their actual local timestamp. Do not infer WeChat batch gaps.
        rows = shortlist._gaps(db, catalog.load(), None, "", "9999-12-31", ())
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "news_listings" in tables:
            for record in db.execute("""
                SELECT site, observed, status, note FROM news_listings
                WHERE id IN (SELECT max(id) FROM news_listings GROUP BY site)
                  AND status != 'ok'
            """):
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
        if not when or when.astimezone().date() != today or feed not in tree:
            continue
        if "note" in row:
            row["note"] = _reason(row["note"] or "")
        issues.append(dict(row, title=tree[feed]["title"]))
    return sorted(issues, key=lambda issue: issue["observed"], reverse=True)


def overview(library, directory):
    """Use the reader's source hierarchy, first-seen dates and effective verdicts."""
    today = date.today()
    history = []
    for offset in reversed(range(14)):
        day = (today - timedelta(days=offset)).isoformat()
        # Reuse feed rather than counting rows of either SQLite database. A single
        # screened article can occur in multiple sections, and judgments can expire.
        page = library.feed(dict(start=day, end=day, tab="screened"))
        events = [t.info for t in library.told.values() if t.info["collected_day"] == day]
        waiting = sum(e["pending"] for e in events)
        history.append(dict(day=day, raw=page["total"], selected=page["matched"], judged=page["judged"],
                            ready=len(events) - waiting, pending=waiting,
                            multiple=sum(e["count"] > 1 for e in events)))
    raw = library.feed(dict(start=day, end=day, tab="raw"))
    sources = [dict(key=key, name=source["title"], count=page["counts"].get(key, 0),
                    raw=raw["counts"].get(key, 0))
               for key, source in library.tree.items() if not source["parent"]]
    return dict(history=history, sources=sources, items=page["items"][:5],
                latest=page["latest"], has_db=page["has_db"],
                issues=_issues(directory, library.tree, today) if page["has_db"] else [],
                warnings=[label for label, error in (("本机翻译缓存读取失败", library.cache_error),
                                                     ("中文提炼缓存读取失败", library.brief_error)) if error])

