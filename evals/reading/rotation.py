"""Replay the wait to the next X timeline check on a local copy, without scheduling or fetching."""

from argparse import ArgumentParser
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path

from my_ai_news import catalog, judge, web
from my_ai_news.events import utc_time
from my_ai_news.state import read_database
from timing import percentiles, timeline_polls


def observations(db, split):
    """Keep accounts with a complete poll in the preceding day, even when none of them posted."""
    polls = timeline_polls(db)
    feeds = {f for f, times in polls.items() if any(split - timedelta(days=1) <= t < split for t in times)}
    # First original post only. Never promote a reply if the thread started earlier or by a search.
    seen = set()
    rows = []
    for feed, uid, published, observed in db.execute("""
            SELECT p.feed,p.uid,p.published,r.observed
            FROM x_parts p JOIN channel_runs r ON p.run=r.id
            WHERE p.role='post' AND p.feed!='x/outside-list' ORDER BY p.published,p.post_id"""):
        if feed not in feeds or (feed, uid) in seen:
            continue
        seen.add((feed, uid))
        post, received = utc_time(published), utc_time(observed)
        if post and received and post <= received and received in polls[feed]:
            rows.append((judge.item_id(feed, uid), feed, post, received))
    return feeds, rows


def intervals(feeds, counts, fast):
    """Every 3h account takes four extra daily checks, paid for by two 12h accounts."""
    if not 0 <= fast <= len(feeds) // 3:
        raise ValueError("加快的账号数应在 0 到固定账号数的三分之一之间")
    order = sorted(feeds, key=lambda f: (-counts[f], f))
    slow = len(order) - 2 * fast
    return {f: (3, 0) if i < fast else (6, 0) if i < slow else (12, (i - slow) % 2 * 6)
            for i, f in enumerate(order)}


def replay(feeds, rows, selected, start, split, end, fast):
    """All slots in UTC. Only historical arrivals can affect the intervals, never future labels."""
    counts = Counter(f for _, f, p, a in rows if start <= p <= a < split)
    plan = intervals(feeds, counts, fast)
    records = []
    for item, feed, post, arrived in rows:
        if not split <= post < end:
            continue
        seconds = (post - split).total_seconds()
        hours, phase = plan[feed]
        waits = dict(observed=(arrived - post).total_seconds(), uniform=-seconds % 21600,
                     shifted=(10800 - seconds) % 21600, activity=(phase * 3600 - seconds) % (hours * 3600))
        records.append((item in selected, waits))

    def report(group):
        def stats(values):
            return dict(minutes=percentiles([s / 60 for s in values]),
                        over_six_hours=sum(s > 21600 for s in values), within_hour=sum(s <= 3600 for s in values))
        return dict(threads=len(group), **{key: stats([r[key] for r in group])
                                          for key in ("observed", "uniform", "shifted", "activity")})

    return dict(accounts=len(feeds), fast=fast, history=sum(counts.values()),
                checks_per_day=sum(24 // hours for hours, _ in plan.values()),
                all=report([w for _, w in records]), selected=report([w for kept, w in records if kept]))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    for flag in ("--start", "--split", "--end"):
        parser.add_argument(flag, type=date.fromisoformat, required=True)
    parser.add_argument("--fast", type=int, required=True)
    args = parser.parse_args()
    folder = args.data_dir.expanduser().resolve()
    if (folder.is_relative_to(catalog.ROOT) or not (folder / "news.sqlite3").is_file()
            or not (folder / "screened.sqlite3").is_file() or not args.start < args.split <= args.end):
        parser.error("请给仓库外的完整副本、历史起日、回放起日和包含在内的末日")
    start, split, end = (datetime.combine(d, time.min, timezone.utc) for d in (args.start, args.split, args.end))
    with read_database(folder) as db:
        feeds, rows = observations(db, split)
    if not feeds:
        parser.error("回放前一天没有完整的固定账号轮询记录")
    selected = {k for k, e in web.Library(folder, entries_only=True).entries.items() if e.info["label"] == "V"}
    try:
        result = replay(feeds, rows, selected, start, split, end + timedelta(days=1), args.fast)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
