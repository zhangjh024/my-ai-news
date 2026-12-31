"""Compare identical links from saved public AIHOT lists with an offline reader database."""

from argparse import ArgumentParser
from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime
import json
from math import ceil
from pathlib import Path
from statistics import median
from typing import NamedTuple
from urllib.parse import urlsplit

from my_ai_news import catalog, judge, web, web_overview
from my_ai_news.events import utc_time
from my_ai_news.state import read_database


class Hit(NamedTuple):
    seen: datetime
    first_poll: datetime | None
    kept: bool
    admitted: datetime | None
    timeline: tuple[datetime, ...] = ()


def timeline_polls(db):
    """A search may reread an individual post on a fixed feed without polling its timeline."""
    times = defaultdict(set)
    for feed, observed in db.execute("""
            SELECT feed,observed FROM channel_runs
            WHERE feed LIKE 'x/%' AND feed!='x/outside-list' AND status='ok'
              AND note LIKE '读 % 页，回读到 %'"""):
        if stamp := utc_time(observed):
            times[feed].add(stamp)
    return {feed: tuple(sorted(stamps)) for feed, stamps in times.items()}


def first_wait(hits, seen, published):
    """Only timed, first-arriving posts actually received on a known timeline count."""
    waits = set()
    for hit in hits:
        times = hit.timeline
        if hit.seen != seen or not times or published <= times[0] or seen not in times:
            continue
        first = times[bisect_left(times, published)]
        waits.add((first - published).total_seconds())
    return waits.pop() if len(waits) == 1 else None


def admissions(directory, library):
    with judge.screened(directory, create=False) as db:
        return web_overview.first_selections(db, library.entries)


def identity(url):
    """The same key as reader link search, excluding site roots and shared product landing pages."""
    key = web._link_key(url)
    if key.startswith(("repo:", "post:")):
        return key
    parsed = urlsplit(key)
    if not parsed.path.strip("/") or parsed.hostname in ("www.producthunt.com", "producthunt.com"):
        return ""
    return key


def index(directory, library):
    """Map source links to first observations. Quoted posts and the start time of a thread are ineligible."""
    posts = {}
    polls = {}
    admitted = admissions(directory, library)
    with read_database(directory) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "x_parts" in tables:
            for feed, uid, pid, observed in db.execute("""
                SELECT p.feed,p.uid,p.post_id,r.observed FROM x_parts p JOIN channel_runs r ON p.run=r.id
                WHERE p.role='post'"""):
                posts[judge.item_id(feed, uid), "post:" + pid] = utc_time(observed)
            polls = timeline_polls(db)
    by_url = defaultdict(dict)
    for item, entry in library.entries.items():
        row = entry.info
        for _, url in entry.source_links():
            key = identity(url)
            if not key:
                continue
            seen = (posts.get((item, key)) if row["channel"] == "x" and key.startswith("post:")
                    else utc_time(row["seen"]))
            if seen:
                at = admitted.get(item)
                # Selection of a parent thread cannot establish the availability of a later reply.
                times = polls.get(row["feed"], ()) if key.startswith("post:") else ()
                by_url[key][item] = Hit(seen, times[0] if times else None, row["label"] == "V",
                                        at if at and at >= seen else None, times)
    return by_url


def compare(documents, by_url, start, end):
    """Each public ID counts once. Keep the first snapshot's selection flag, even if a later copy changes."""
    rows, ids = [], set()
    for document in documents:
        for item in document["items"]:
            if item["id"] in ids:
                continue
            ids.add(item["id"])
            pub = utc_time(item["publishedAt"])
            if not pub or not start <= pub.astimezone().date() <= end:
                continue
            discovered = utc_time(item["discoveredAt"])
            key = identity(item["links"]["original"])
            hits = by_url.get(key, {})
            seen = min((h.seen for h in hits.values()), default=None)
            admitted = min((h.admitted for h in hits.values() if h.admitted), default=None)
            valid = bool(seen and discovered and min(seen, discovered) >= pub)
            after = key.startswith("post:") and any(
                h.seen == seen and h.first_poll and pub > h.first_poll for h in hits.values())
            wait = first_wait(hits.values(), seen, pub) if valid and after else None
            rows.append(dict(id=item["id"], poll_wait=wait, pick=item["selected"], matched=bool(hits),
                             kept=any(v.kept for v in hits.values()), post=key.startswith("post:"), after=after,
                             selected_gap=(admitted - discovered).total_seconds() if valid and admitted else None,
                             local=(seen - pub).total_seconds() if valid else None,
                             other=(discovered - pub).total_seconds() if valid else None,
                             gap=(seen - discovered).total_seconds() if valid else None))
    return rows


def percentiles(values):
    if not values:
        return None
    return dict(p50=round(median(values), 2), p90=round(sorted(values)[ceil(len(values) * .9) - 1], 2))


def summary(rows):
    valid = [r for r in rows if r["gap"] is not None]
    records = [r["selected_gap"] for r in valid if r["selected_gap"] is not None]
    # Pair each original with itself. The median receipt gap and median selection
    # gap usually come from different sets of articles and cannot be subtracted.
    elapsed = [(r["selected_gap"] - r["gap"]) / 60 for r in valid
               if r["selected_gap"] is not None and r["selected_gap"] >= r["gap"]]
    # Count evidence by a fixed deadline. Quicker processing can only help items already in our hands.
    by_hour = {str(h): dict(received=sum(r["gap"] <= h * 3600 for r in valid),
                            admitted=sum(t <= h * 3600 for t in records)) for h in (0, 1, 3, 6, 12, 24, 48)}
    return dict(total=len(rows), matched=sum(r["matched"] for r in rows), kept=sum(r["kept"] for r in rows),
                by_hour=by_hour, receipt_to_admission=dict(paired=len(elapsed), minutes=percentiles(elapsed)),
                timed=len(valid), earlier=sum(r["gap"] < 0 for r in valid),
                selection_records=len(records), selected_before_discovery=sum(t < 0 for t in records),
                selection_gap_hours=percentiles([t / 3600 for t in records]),
                hours={name: percentiles([r[name] / 3600 for r in valid]) for name in ("local", "other", "gap")})


def polling(rows):
    timed = [r for r in rows if r.get("poll_wait") is not None]
    return dict(timed=len(timed), on_first=sum(r["poll_wait"] == r["local"] for r in timed),
                wait_minutes=percentiles([r["poll_wait"] / 60 for r in timed]),
                after_poll_minutes=percentiles([(r["local"] - r["poll_wait"]) / 60 for r in timed]),
                comparison=summary(timed))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()
    directory = args.data_dir.expanduser().resolve()
    if (directory.is_relative_to(catalog.ROOT) or not (directory / "news.sqlite3").is_file()
            or not (directory / "screened.sqlite3").is_file() or args.start > args.end):
        parser.error("检查仓库外的试验副本和起止日期")
    inputs = (json.loads(p.read_text()) for p in args.files)
    rows = compare(inputs, index(directory, web.Library(directory, entries_only=True)), args.start, args.end)
    print(json.dumps(dict(all=summary(rows), selected=summary([r for r in rows if r["pick"]]),
                          x=summary([r for r in rows if r["post"]]),
                          timeline=polling(rows),
                          after_first_poll=summary([r for r in rows if r["after"]]),
                          other=summary([r for r in rows if not r["post"]]))))


if __name__ == "__main__":
    main()
