"""Replay one read-only snapshot. Output contains event ids, not article bodies or browser data."""
from argparse import ArgumentParser
from collections import Counter
from datetime import date, timedelta
from itertools import combinations
import json
from pathlib import Path
from statistics import median, quantiles
from unittest.mock import patch

from my_ai_news import catalog, daily_report, event_merge, judge, web, web_overview, web_picks
from my_ai_news.events import utc_time
from my_ai_news.state import read_database


def waiting(directory, start, end):
    """First import minus post time. Do not impute the unobserved time a post passed the like threshold."""
    hours, groups = [], Counter()
    with read_database(directory) as db:
        if not db.execute("PRAGMA table_info(channel_entries)").fetchone():
            return {}
        for run, observed, published in db.execute("""
                SELECT r.id, r.observed, json_extract(e.item, '$.published')
                FROM channel_entries e JOIN channel_runs r ON r.id=e.first_run
                WHERE e.feed='linuxdo' AND r.status='ok' ORDER BY r.id"""):
            a, b = utc_time(observed), utc_time(published)
            if a and b and b <= a and start <= a.astimezone().date() <= end:
                groups[run] += 1
                hours.append((a-b).total_seconds() / 3600)
    if not hours:
        return {}
    return dict(first_by_run=groups, count=len(hours), median_hours=round(median(hours), 3),
                p90_hours=round(quantiles(hours, n=10, method="inclusive")[-1], 3) if len(hours) > 1 else None,
                at_least_18h=sum(x >= 18 for x in hours))


def previous(library, day, heat=False):
    """Frozen Dec 28 reader. Optional negative control gives one point to high-heat community singles."""
    rows = library._events(dict(start=day, end=day))["rows"]
    direct = {"official", "x", "github", "producthunt", "papers", "hf-blog", "models"}
    community = {"linuxdo", "hn", "reddit", "forum", "jike", "v2ex"}
    extra = Counter()
    ranked = []
    for r in rows:
        place = r["places"][0]
        cards = library.told[r["id"]].story.cards
        bonus = extra[place] < 2 and any(c.role == "一手" and c.channel in direct for c in cards)
        extra[place] += int(bonus)
        add = heat and r["channel"] in community and len(cards) == 1 and r["weight"] >= 1
        ranked.append((r["weight"] + bonus + add, r))
    return [r for _, r in sorted(ranked, key=lambda p: -p[0])]


def compare(library, day):
    before = previous(library, day)
    after = web_overview._picks(library, day)["digest"]
    assert len(after) == min(10, len(before))
    old = [r["id"] for r in before]
    new = [r["id"] for r in after]
    also = {r["id"]: [a["id"] for a in r["also"]] for r in after if r.get("also")}
    shown = new + [key for ids in also.values() for key in ids]
    assert len(shown) == len(set(shown))
    return dict(before=old[:10], after=new, also=also,
                heat_control=[r["id"] for r in previous(library, day, heat=True)[:10]],
                followups={r["id"]: old.index(r["root"]) + 1 for r in after
                           if r.get("relation") == "后续" and r["root"] in old})


def stress(library, day, owners, limit):
    """Compare possible pairs to later membership. Membership is an imperfect proxy for shared subject."""
    rows = previous(library, day)
    if limit:
        rows = rows[:limit]
    leads = [library.told[r["id"]].story.cards[0] for r in rows]
    signals = [web_picks._signals(r, c.original) for r, c in zip(rows, leads)]
    counts = Counter(rows=len(rows), pairs=0, same=0, linked=0, linked_same=0)
    for i, j in combinations(range(len(rows)), 2):
        a, b = owners.get(leads[i].id), owners.get(leads[j].id)
        if not a or not b or not web_picks._eligible(rows[i], rows[j]):
            continue
        counts["pairs"] += 1
        counts["same"] += a == b
        if web_picks._anchors(signals[i], signals[j]):
            counts["linked"] += 1
            counts["linked_same"] += a == b
    return counts


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--pending", type=int, help="Hide stored assignments in memory. Compare first N or 0 for all.")
    args = parser.parse_args()
    args.data_dir = args.data_dir.expanduser().resolve()
    if args.data_dir.is_relative_to(catalog.ROOT) or not all(
            (args.data_dir / f).is_file() for f in ("news.sqlite3", "screened.sqlite3")):
        parser.error("请提供仓库外的完整试验副本")
    if args.start > args.end or (args.pending is not None and args.pending < 0):
        parser.error("invalid date range or candidate count")
    days = [(args.start + timedelta(days=i)).isoformat() for i in range((args.end - args.start).days + 1)]
    if args.pending is None:
        lib = web.Library(args.data_dir)
        result = dict(views={day: compare(lib, day) for day in days},
                      board=waiting(args.data_dir, args.start, args.end),
                      notice=daily_report.board_notice(args.data_dir))
    else:
        with judge.screened(args.data_dir, create=False) as db:
            owners = dict(db.execute("SELECT item,event_id FROM event_items"))
        # Leave hard links intact. Only the in-memory view loses stored event assignments.
        with patch.object(event_merge, "_stored", return_value=({}, {})):
            lib = web.Library(args.data_dir)
        per_day = {day: stress(lib, day, owners, args.pending) for day in days}
        result = dict(daily=per_day, total=sum(per_day.values(), Counter()))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
