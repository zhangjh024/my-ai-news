"""Read-only inspection of event identities, priorities and their source links."""

from collections import Counter
from datetime import date, timedelta
import json
import re

from .events import _utc_day, channel_for, from_archive, utc_time
from .priority import LEVELS, assess


def _basis(ref):
    if ref.feed in ("papers", "producthunt"):
        return "上榜"
    if ref.channel in ("github", "models"):
        return "观察"
    if ref.channel in ("hn", "v2ex", "reddit", "linuxdo", "jike", "forum", "x"):
        return "发帖"
    return "发表" if _utc_day(ref.item.published) else "首次发现"


def _in_window(ref, start, end):
    if not start <= ref.day <= end:
        return False
    # First observation can date a discovery, but cannot make an article
    # from a known earlier month current. Do not invent a publication day.
    month = ref.item.published
    if _basis(ref) == "首次发现" and re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", month):
        return start[:7] <= month <= end[:7]
    return True


def _match(event):
    if len(event.sources) == 1:
        return "单条"
    kind = event.key[0]
    if kind == "release":
        if any(s.channel == "news" for s in event.sources):
            return "同一发布，媒体与官网的发布方、产品和发布时间一致"
        return "同日同产品同发布阶段，独立报道"
    if kind == "url" and any(r.original for r in event.sources):
        return "已核实跳转和原文"
    if kind == "paper" and any(s.channel == "github" for s in event.sources):
        return "已核对论文编号与 GitHub README 双向链接"
    if kind == "repo-id" and any(s.channel in ("v2ex", "forum") for s in event.sources):
        return "同日项目介绍，已核对仓库名、原帖链接和项目编号"
    return {"repo": "同一仓库全名", "repo-id": "同一仓库，按编号归组",
            "paper": "同一论文编号", "model": "已核实量化关系",
            "wechat": "同一公众号文章标识"}.get(kind, "相同原文地址")


def _rank(choice):
    """Compare votes or replies only among peers, after relevance and date."""
    ref = choice.event.primary
    metrics = ref.item.metrics
    measure = {"hn": "points", "reddit": "points", "linuxdo": "likes", "producthunt": "votes", "v2ex": "comments", "jike": "comments", "forum": "comments",
               "papers": "votes"}.get(ref.channel)
    rank = -metrics[measure] if measure else metrics.get("rank", 0)
    background = choice.level == "review" and (
        _basis(ref) == "首次发现" or ref.channel == "models")
    return (tuple(LEVELS).index(choice.level), -len({s.channel for s in choice.event.sources}),
            background, -date.fromisoformat(ref.day).toordinal(), ref.feed, rank, choice.event.key)


def _evidence(ref):
    item = ref.item
    return {"channel": ref.channel, "feed": ref.feed, "label": ref.label, "uid": item.uid,
            "title": item.title, "url": item.url, "via": item.via, "published": item.published,
            "description": item.summary if ref.channel == "github" else "",
            "observed": ref.observed, "first_seen": ref.first_seen,
            "prior_observation": ref.prior_observation, "metrics": item.metrics}


def _row(choice):
    event = choice.event
    known = event.known_since
    return {"key": event.key, "match": _match(event), "level": choice.level,
            "reason": choice.reason, "title": event.title, "url": event.url,
            "known_since": known.isoformat() if known else "",
            "day": event.primary.day, "date_basis": _basis(event.primary),
            "sources": [_evidence(r) for r in event.sources]}


def _wechat_gaps(events, start, end):
    """Check the whole retained batch, even when only a subset was selected."""
    batches, edges = {}, set()
    for event in events:
        for ref in event.sources:
            if ref.channel != "wechat" or not start <= ref.day <= end:
                continue
            m = ref.item.metrics
            if not all(m.get(k) for k in ("account", "mid", "idx")):
                continue
            key = ref.feed, ref.day, m["account"], m["mid"]
            batches.setdefault(key, {})[m["idx"]] = ref.observed
            if m.get("window_edge"):
                edges.add(key)
    for key, entries in sorted(batches.items()):
        feed, day, _, mid = key
        numbers = sorted(entries)
        # The feed's own limit can only remove the leading articles of its last push.
        first = numbers[0] if key in edges else 1
        if numbers != list(range(first, numbers[-1] + 1)):
            listed = "、".join(map(str, numbers))
            yield dict(feed=feed, day=day, observed=max(entries.values()), status="partial",
                       note=f"推送 {mid} 本地只保留序号 {listed}，可能缺篇或已按规则排除")


def _gaps(db, sources, channels, start, end, events, *, observed_on=None):
    """Last attempts, independent of which items survived the filter."""
    known = {s.id for s in sources if s.rule}
    # Only the overview limits attempts to one local day. Filter before max(id)
    # so a later retry cannot erase a failure from a previous day's overview.
    params = {"observed_on": observed_on}
    rows = [("official/" + r["source"], "", r) for r in db.execute("""
        SELECT source, observed, status, note FROM runs
        WHERE id IN (SELECT max(id) FROM runs
                     WHERE :observed_on IS NULL OR date(observed, 'localtime') = :observed_on GROUP BY source)
    """, params) if r["source"] in known]
    columns = {r[1] for r in db.execute("PRAGMA table_info(channel_runs)")}
    if columns:
        # Earlier archives had no day field. Opening one here must not migrate it.
        scope = "feed, query_day" if "query_day" in columns else "feed"
        for r in db.execute(f"""
            SELECT * FROM channel_runs
            WHERE id IN (SELECT max(id) FROM channel_runs
                         WHERE :observed_on IS NULL OR date(observed, 'localtime') = :observed_on GROUP BY {scope})
        """, params):
            day = r["query_day"] if "query_day" in columns else ""
            if not day or start <= day <= end:
                rows.append((r["feed"], day, r))
    gaps = []
    seen = set()
    for feed, day, row in sorted(rows):
        name = channel_for(feed)
        seen.add(name)
        if (channels and name not in channels) or row["status"] in ("ok", "baseline"):
            continue
        gaps.append(dict(feed=feed, day=day, observed=row["observed"], status=row["status"],
                         note=row["note"] or "采集尚未完成"))
    for name in sorted(set(channels or ()) - seen):
        gaps.append(dict(feed=name, day="", observed="", status="missing", note="没有对应的采集记录"))
    if not channels or "wechat" in channels:
        gaps.extend(_wechat_gaps(events, start, end))
    return gaps


def select(db, sources, today, *, since=None, new_since=None, level="selected",
           cross_platform=False, channels=None, limit=None):
    start = since or today - timedelta(days=6)
    cutoff = utc_time(new_since)
    if new_since is not None and not cutoff:
        raise ValueError("--new-since 需要带时区的 ISO 时间")
    if start > today or (cutoff and cutoff.date() > today):
        raise ValueError("不能从未来开始筛选")
    if limit is not None and limit < 1:
        raise ValueError("--limit 必须为正整数")
    choices = []
    events = from_archive(db, sources)
    for choice in assess(events):
        event = choice.event
        if not _in_window(event.primary, start.isoformat(), today.isoformat()):
            continue
        platforms = {r.channel for r in event.sources}
        if (cross_platform and len(platforms) < 2) or (channels and platforms.isdisjoint(channels)):
            continue
        if cutoff:
            known = event.known_since
            if not known or known < cutoff or known.date() > today:
                continue
        choices.append(choice)
    counts = Counter(c.level for c in choices)
    allowed = {"selected": {"priority", "keep"}, "all": set(LEVELS)}.get(level, {level})
    hits = sorted((c for c in choices if c.level in allowed), key=_rank)
    return {"since": str(start), "through": str(today), "new_since": cutoff.isoformat() if cutoff else "",
            "events": len(choices),
            "observations": sum(len(c.event.sources) for c in choices),
            "gaps": _gaps(db, sources, channels, start.isoformat(), today.isoformat(), events),
            "counts": {k: counts[k] for k in LEVELS}, "matched": len(hits),
            "items": [_row(c) for c in hits[:limit]]}


def render(result, *, as_json=False):
    if as_json:
        return json.dumps(result, ensure_ascii=False, indent=2)
    counts = "，".join(f"{LEVELS[k]} {n}" for k, n in result["counts"].items())
    scope = f"范围 {result['since']} 至 {result['through']} UTC，按主出处取日。"
    if result["new_since"]:
        scope += f"仅看本地从 {result['new_since']} 起首次见到的组，可能包含旧文。"
    else:
        scope += "含历史样本，不代表本期新增。"
    lines = [scope,
             f"{result['observations']} 条出处，归为 {result['events']} 组。{counts}。",
             f"筛选匹配 {result['matched']} 组，显示 {len(result['items'])} 组。"]
    for gap in result["gaps"]:
        label = " ".join(filter(None, [gap["feed"], gap["day"], gap["observed"]]))
        lines.append(f"采集缺口  {label} · {gap['note']}")
    for item in result["items"]:
        lines.append(f"\n[{LEVELS[item['level']]}] {item['date_basis']} {item['day']}  {item['title']}")
        lines.append(f"  {item['reason']} · {item['match']}")
        for source in item["sources"]:
            title = f" · {source['title']}" if source["title"] != item["title"] else ""
            lines.append(f"  {source['label']}{title}  {source['url']}")
            if source["description"]:
                lines.append(f"    仓库简介  {source['description']}")
            if source["via"] and source["via"] != source["url"] and source["channel"] in ("hn", "reddit"):
                lines.append(f"    讨论帖  {source['via']}")
            if proof := source["metrics"].get("repo_check"):
                lines.append(f"    仓库 README 所列论文  {proof['href']}")
    # Titles and URLs are untrusted terminal input.
    return re.sub(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", "", "\n".join(lines))
