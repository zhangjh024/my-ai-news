"""Recompute receipt and admission gaps from a manually verified story comparison CSV."""

from argparse import ArgumentParser
from collections import defaultdict
import csv
from datetime import timedelta
import json
from pathlib import Path

from my_ai_news.events import utc_time
from timing import percentiles


def gaps(rows):
    received = [seen - start for start, seen, _ in rows if seen]
    admitted = [chosen - start for start, _, chosen in rows if chosen]

    def hours(values):
        return percentiles([v.total_seconds() / 3600 for v in values])

    by_hour = {}
    for h in (0, 1, 3, 6, 12, 24, 48):
        limit = timedelta(hours=h)
        by_hour[str(h)] = dict(received=sum(v <= limit for v in received),
                               admitted=sum(v <= limit for v in admitted))
    return dict(total=len(rows), received=len(received), admitted=len(admitted),
                receipt_gap_hours=hours(received), selection_gap_hours=hours(admitted),
                earlier=sum(v < timedelta(0) for v in received),
                selected_before_discovery=sum(v < timedelta(0) for v in admitted),
                by_hour=by_hour)


def report(records):
    articles, first = [], []
    groups = defaultdict(list)
    clocks, materials, picks = {}, {}, set()
    for line, row in enumerate(records, 2):
        pick, other, item = row["AIHOT精选稿编号"], row["核对后编号"], row["本机出处编号"]
        group = row["同一进展归组题号"]
        if not pick or pick in picks:
            raise ValueError(f"第 {line} 行精选编号缺失或重复")
        picks.add(pick)
        times = []
        for key in ("精选稿发现", "核对后发现", "本机收到时间", "本机入选记录"):
            t = utc_time(row[key])
            if row[key] != "" and not t:
                raise ValueError(f"第 {line} 行的{key}需要带时区的时刻")
            times.append(t)
        start, checked, seen, chosen = times
        if (not start or bool(other) != bool(checked) or bool(item) != bool(seen)
                or (checked and checked > start) or (seen and not checked)
                or (chosen and (not seen or chosen < seen)) or (group and not seen)):
            raise ValueError(f"第 {line} 行缺少对应证据或时间先后矛盾")
        for key, stamp in ((pick, start), (other, checked)):
            if key and clocks.setdefault(key, stamp) != stamp:
                raise ValueError(f"第 {line} 行同一公开编号的发现时间不一致")
        if item and materials.setdefault(item, (seen, chosen)) != (seen, chosen):
            raise ValueError(f"第 {line} 行同一本机出处的时间不一致")
        articles.append((start, seen, chosen))
        first.append((checked, seen, chosen))
        if group:
            groups[group].append((checked, seen, chosen))

    if not articles:
        raise ValueError("没有可核对的精选记录")
    # A story can arrive in one article and be selected first in another.
    unique = []
    for rows in groups.values():
        starts, receipts, admissions = zip(*rows)
        unique.append((min(starts), min(receipts), min(filter(None, admissions), default=None)))
    return dict(article=gaps(articles), first_report=gaps(first), grouped=gaps(unique),
                shifted=sum(bool(b and b < a) for (a, _, _), (b, _, _) in zip(articles, first)),
                grouped_rows=sum(map(len, groups.values())))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    with args.file.open(encoding="utf-8-sig", newline="") as stream:
        try:
            print(json.dumps(report(csv.DictReader(stream)), ensure_ascii=False, indent=2))
        except (KeyError, ValueError) as exc:
            parser.error(str(exc))
