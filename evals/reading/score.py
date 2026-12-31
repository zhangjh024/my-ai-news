"""Make a shuffled, unlabelled reading test from a snapshot. Score only complete judgements."""

from argparse import ArgumentParser
from collections import Counter
from datetime import date, timedelta
from hashlib import blake2s
import json
from math import log2
from pathlib import Path

from my_ai_news import catalog, web, web_overview
from my_ai_news.events import utc_time


def card(row):
    if row.get("event") is True:
        return row["title"], row["summary"]
    brief = row.get("brief") or {}
    title = row.get("community_title") or brief.get("title_zh") or row.get("zh_title") or row["title"]
    return title, brief.get("summary_zh") or row.get("preview") or ""


def collect(library, directory, start, end, *, wide=False):
    """Compare equal first-screen budgets. The original list is per article, including cross-day updates."""
    stories = {c.id: t.info["id"] for t in library.told.values() for c in t.story.cards}
    for n in range((end - start).days + 1):
        day = (start + timedelta(days=n)).isoformat()
        overview = web_overview.overview(library, directory, day)
        rows = library.feed(dict(tab="events", start=day, end=day))["items"]
        for name, values in (("articles", overview["items"]), ("events", rows[:10]),
                             ("digest", overview.get("digest", [])), ("tools", overview.get("tools", [])),
                             ("recent", overview.get("recent", []))):
            yield day, name, [(stories.get(row["id"], row["id"]) if name == "articles" else row["id"],
                               *card(row)) for row in values]
        if wide:
            # Match renderRecent before reducing each card to the anonymous question.
            top = overview["digest"][:5]
            shown = {r["id"] for r in top}
            shown.update(r["root"] for r in top if r.get("root"))
            shown.update(a["id"] for r in top for a in r.get("also", ()))
            extra = [r for r in overview["recent"] if r["id"] not in shown][:3]
            yield day, "wide", [(r["id"], *card(r)) for r in top + extra]


def visits(directories, *, all_events=False, members=None):
    """Score actual saved copies, including empty days. Never rewind a later library by filtering dates."""
    for path in directories:
        for name in ("capture.json", "news.sqlite3", "screened.sqlite3"):
            if not (path / name).is_file():
                raise ValueError(f"缺少 {path / name}")
        stamp = utc_time(json.loads((path / "capture.json").read_text()).get("done"))
        if not stamp:
            raise ValueError("快照结束时间须有时区")
        when = stamp.astimezone()
        day = when.date()
        library = web.Library(path)
        if any((utc_time(e.info["seen"]) or stamp) > stamp for e in library.entries.values()) or any(
                at > stamp for at in library.selected_at.values()):
            raise ValueError(f"{path} 有晚于保存时间的入库或入选记录")
        depth = 10 if all_events or members is not None else 5
        choices = ("articles", "digest", "recent", "wide") if members is not None else ("articles", "events", "digest")
        groups = collect(library, path, day, day, wide=members is not None)
        lists = {name: rows[:depth] for _, name, rows in groups if name in choices}
        if members is not None:
            # A provisional story can become a different event between visits.
            ids = {event for rows in lists.values() for event, _, _ in rows}
            members[when.isoformat()] = {
                event: [c.id for c in library.told[event].story.cards] if event in library.told else [event]
                for event in ids}
            for name, rows in lists.items():
                yield when.isoformat(), name, rows
            continue
        if all_events:
            # The normal feed is paginated. Include the entire folded list, even on quiet days.
            pool = library._events(dict(start=day.isoformat(), end=day.isoformat()))["rows"]
            lists["pool"] = [(r["id"], *card(r)) for r in pool]
        home = lists["digest"][:5]
        # A visit that was "today" when saved is now a historical date in the reader.
        if not lists["articles"]:
            yesterday = (day - timedelta(days=1)).isoformat()
            prior = web_overview._picks(library, yesterday)["digest"]
            home = [(r["id"], *card(r)) for r in prior[:5]]
        for name, rows in dict(lists, home=home).items():
            yield when.isoformat(), name, rows


def highlights(path):
    """Use one published lead and its three highlights, not the hot list or all selected articles."""
    report = json.loads(path.read_text())["report"]
    lead, = [row for section in report["sections"] for row in section["items"]
             if row["title"] == report["lead"]["title"]]
    if len(report["highlights"]) != 3:
        raise ValueError(f"{path.name} 看点数量与评测口径不符")
    values = [lead, *report["highlights"]]
    return report["date"], "aihot", [(r["id"], r["title"], r.get("summary", "")) for r in values]


def identifier(question):
    content = {k: question[k] for k in ("title", "summary")}
    return blake2s(json.dumps(content, sort_keys=True).encode(), digest_size=10).hexdigest()


def packet(lists):
    """Use the same question for identical text. The answer key stays separate from the task."""
    questions, key = {}, {}
    for day, name, values in lists:
        group = key.setdefault(day, {})
        if name in group:
            raise ValueError(f"{day} 的 {name} 有两份输入")
        group[name] = []
        for event, title, summary in values:
            question = dict(title=title, summary=summary)
            qid = identifier(question)
            if questions.setdefault(qid, question) != question:
                raise ValueError("两道题使用了同一个编号")
            group[name].append([qid, event])
    tasks = [dict(id=qid, **questions[qid], grade=None, same="") for qid in sorted(questions)]
    return tasks, key


def score(rows, grades, limit):
    """A repeated event still takes a slot. Only its first occurrence can earn credit."""
    seen, aliases, points = set(), set(), []
    repeats = 0
    for qid, event in rows[:limit]:
        grade, alias = grades[qid]
        ids = event if isinstance(event, frozenset) else (event,)
        duplicate = not seen.isdisjoint(ids) or alias in aliases
        repeats += duplicate
        points.append(0 if duplicate else grade)
        seen.update(ids)
        if alias:
            aliases.add(alias)
    return dict(slots=len(points), repeats=repeats,
                useful=sum(g >= 2 for g in points), major=points.count(3), points=sum(points))


def coverage(pool, rows, grades, limit):
    """A shorter article can surface an important event without conveying why it matters."""
    topics = {event: ("same", grades[q][1]) if grades[q][1] else ("id", event)
              for q, event in pool}
    major = {topics[event] for q, event in pool if grades[q][0] == 3}
    found = {topics.get(event) for _, event in rows[:limit]} & major
    return dict(available=len(major), found=len(found), missed=len(major - found))


def ranking(pool, rows, grades, limit):
    """Credit a progress item at its first position. The ideal can use its strongest write-up."""
    def topic(q, event):
        alias = grades[q][1]
        return ("same", alias) if alias else ("id", event)

    def discounted(values):
        return sum(gain / log2(i + 2) for i, gain in enumerate(values[:limit]))

    values = (0, 0, 1, 3)
    best = {}
    for q, event in pool:
        k = topic(q, event)
        best[k] = max(best.get(k, 0), values[grades[q][0]])
    actual, seen = [], set()
    for q, event in rows[:limit]:
        k = topic(q, event)
        actual.append(0 if k in seen else values[grades[q][0]])
        seen.add(k)
    ideal = discounted(sorted(best.values(), reverse=True))
    return dict(gain=discounted(actual), ideal=ideal, unscored=int(not ideal))


def with_ratios(group):
    """Aggregate raw gains before dividing. An empty pool provides no ordering evidence."""
    return {name: (dict(row, ndcg=round(row["gain"] / row["ideal"], 4) if row["ideal"] else None)
                   if "ideal" in row else row)
            for name, row in group.items()}


def revisits(key, grades, members):
    """Count only first exposures, resetting on the local date saved in each snapshot."""
    if set(key) != set(members):
        raise ValueError("回访与事件出处的时间不一致")
    days = {}
    for stamp in sorted(key, key=utc_time):
        sample = key[stamp]
        today = days.setdefault(stamp[:10], {})
        picks, recent = sample["digest"], sample["recent"]
        top = picks[:5]
        wide = sample.get("wide")
        if wide is None:  # Older answer keys did not record linked stories.
            shown = {event for _, event in top}
            wide = top + [row for row in recent if row[1] not in shown][:3]
        paths = (("articles", 5, sample["articles"]), ("digest", 5, top), ("recent", 5, recent),
                 ("switch", 5, recent if today else top), ("digest", 8, picks), ("wide", 8, wide),
                 ("digest", 10, picks), ("recent", 10, recent))
        for name, size, rows in paths:
            page = []
            for qid, event in rows[:size]:
                sources = {("item", item) for item in members[stamp][event]}
                page.append((qid, frozenset({("event", event)} | sources)))
            today.setdefault((name, size), []).append(page)
    result = {}
    for day, paths in days.items():
        result[day] = {}
        for (name, size), pages in paths.items():
            capacity = size * len(pages)
            rows = [row for page in pages for row in page]
            result[day][f"{name}@{size}"] = dict(views=len(pages), capacity=capacity, empty=pages.count([]),
                                                **score(rows, grades, capacity))
    return result


def report(key, tasks, members=None):
    grades = {}
    for task in tasks:
        qid = task["id"]
        grade = task["grade"]
        if identifier(task) != qid:
            raise ValueError(f"{qid} 题目内容发生变化，请重新取样")
        if qid in grades or type(grade) is not int or not 0 <= grade <= 3:
            raise ValueError(f"{qid} 重复或未按 0 至 3 分评价")
        grades[qid] = grade, task.get("same", "").strip()
    required = {qid for group in key.values() for rows in group.values() for qid, _ in rows}
    if required != set(grades):
        raise ValueError("评价的题目与这次取样不一致")
    if members is not None:
        return revisits(key, grades, members)
    result = {}
    for day, group in key.items():
        result[day] = {}
        if "pool" in group:
            # A follow-up can lead the digest even when the feed folds it under its parent.
            listed = {event for _, event in group["pool"]}
            pool = group["pool"] + [r for r in group.get("digest", ()) if r[1] not in listed]
        for name, rows in group.items():
            if name == "pool":
                continue
            if "pool" in group and name in ("articles", "events", "digest"):
                for limit in ((5,) if name == "articles" else (5, 10)):
                    result[day][f"{name}@coverage{limit}"] = coverage(pool, rows, grades, limit)
                    if name != "articles":
                        result[day][f"{name}@order{limit}"] = ranking(pool, rows, grades, limit)
            if "home" in group:
                filled = min(len(rows), 5)
                result[day][f"{name}@visit"] = dict(
                    views=1, capacity=5, empty=int(not filled), short=int(0 < filled < 5),
                    preview=int(name == "home" and not group["articles"] and filled > 0),
                    **score(rows, grades, 5))
            for limit in (1, 3, 4, 5, 10):
                if len(rows) >= limit:
                    result[day][f"{name}@{limit}"] = score(rows, grades, limit)
    return result


def folder(value):
    p = Path(value).expanduser().resolve()
    if p.is_relative_to(catalog.ROOT):
        raise ValueError("请使用仓库外的目录")
    return p


def main():
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="action")
    make = commands.add_parser("prepare")
    make.add_argument("--data-dir", type=folder, required=True)
    make.add_argument("--start", type=date.fromisoformat, required=True)
    make.add_argument("--end", type=date.fromisoformat, required=True)
    make.add_argument("--daily", nargs="+", type=Path, default=[])
    make.add_argument("--output", type=folder, required=True)
    samples = commands.add_parser("snapshots")
    samples.add_argument("--data-dir", type=folder, nargs="+", required=True)
    samples.add_argument("--output", type=folder, required=True)
    scope = samples.add_mutually_exclusive_group()
    scope.add_argument("--all-events", action="store_true", help="另评当天全部可见事件，统计前五和前十漏掉的重大消息")
    scope.add_argument("--returns", action="store_true", help="比较同一天多次打开时能看到的不同进展")
    check = commands.add_parser("score")
    check.add_argument("folder", type=folder)
    args = parser.parse_args()
    members = None
    if args.action == "prepare":
        if args.start > args.end or not all((args.data_dir / f).is_file() for f in ("news.sqlite3", "screened.sqlite3")):
            parser.error("检查起止日期和试验副本")
        groups = list(collect(web.Library(args.data_dir), args.data_dir, args.start, args.end))
        for path in args.daily:
            day, name, rows = highlights(path)
            if args.start.isoformat() <= day <= args.end.isoformat():
                groups.append((day, name, rows))
    elif args.action == "snapshots":
        members = {} if args.returns else None
        groups = visits(args.data_dir, all_events=args.all_events, members=members)
    if args.action != "score":
        tasks, key = packet(groups)
        args.output.mkdir(mode=0o700, parents=True)
        (args.output / "key.json").write_text(json.dumps(key, indent=2))
        if members is not None:
            (args.output / "members.json").write_text(json.dumps(members, indent=2))
        (args.output / "tasks.jsonl").write_text("".join(json.dumps(t, ensure_ascii=False) + "\n" for t in tasks))
        print(len(tasks), "题")
    else:
        key = json.loads((args.folder / "key.json").read_text())
        tasks = [json.loads(line) for line in (args.folder / "tasks.jsonl").read_text().splitlines()]
        totals = {}
        links = args.folder / "members.json"
        members = json.loads(links.read_text()) if links.exists() else None
        for day, group in sorted(report(key, tasks, members).items()):
            print(day, json.dumps(with_ratios(group)))
            for name, metrics in group.items():
                totals.setdefault(name, Counter()).update(metrics)
        print("total", json.dumps(with_ratios(totals)))


if __name__ == "__main__":
    main()
