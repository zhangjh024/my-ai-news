"""Compute which work is due on explicit invocation. No background processes."""

from datetime import datetime, timedelta, timezone
from itertools import pairwise
from pathlib import Path
import sqlite3

from .catalog import Source
from .report import file_differs, published_draft, report_path, saved_copy


def slot_start(now: datetime, hour: int, interval: int) -> datetime:
    # Wall-clock slots remain aligned with the local report hour after a missed call.
    start = now.replace(minute=0, second=0, microsecond=0, fold=0) - timedelta(hours=(now.hour - hour) % interval)
    if start.tzinfo is None:
        # Resolve the offset at the slot boundary, not at invocation. Local
        # timestamp() maps a missing hour forward and uses the first repeated hour.
        return datetime.fromtimestamp(start.timestamp(), timezone.utc)
    return start


def missed_checks(db: sqlite3.Connection, directory: Path, sources: list[Source],
                  now: datetime, hour: int, interval: int) -> str:
    """Detail the last local cycle and summarize older gaps since the previous edition."""
    last = db.execute("""
        SELECT through_run, written FROM reports ORDER BY through_run DESC, written DESC LIMIT 1
    """).fetchone()
    draft = published_draft(db, directory)
    if draft and (not last or (draft["through_run"], draft["written"]) > tuple(last)):
        last = draft
    cutoff = datetime.fromisoformat(last["written"]).astimezone(timezone.utc) if last else None
    active = {s.id for s in sources if s.rule}
    attempts = [(datetime.fromisoformat(stamp).astimezone(timezone.utc), sid)
                for sid, stamp in db.execute("""
                    SELECT source, observed FROM runs
                    WHERE id>? OR id IN (SELECT min(id) FROM runs GROUP BY source)
                """, (last["through_run"] if last else 0,)) if sid in active]
    if not attempts:
        return ""
    attempts.sort(reverse=True)
    days = 1
    if cutoff:
        since = max(cutoff, attempts[-1][0]).astimezone(now.tzinfo)
        days = max(1, (now.date() - since.date()).days + 1)
    # Resolve both ends separately. A skipped spring hour has no duration,
    # and both occurrences of a repeated hour belong to one wall-clock slot.
    recent = slot_start(now - timedelta(days=1), hour, interval).astimezone(timezone.utc)
    edges = (slot_start(now - timedelta(hours=h), hour, interval).astimezone(timezone.utc)
             for h in range(24 * days, -1, -interval))
    known = set()
    earlier = 0
    first_gap = ""
    gaps = []
    for start, end in pairwise(edges):
        if start >= end or (cutoff and start <= cutoff):
            continue
        # Consume each attempt once, including recorded failures. A newly
        # observed source is expected only from the next slot onwards.
        while attempts and attempts[-1][0] < start:
            known.add(attempts.pop()[1])
        missing = known.copy()
        while attempts and attempts[-1][0] < end:
            sid = attempts.pop()[1]
            known.add(sid)
            missing.discard(sid)
        if not missing:
            continue
        names = f"（{'、'.join(sorted(missing))}）" if len(missing) <= 4 else ""
        info = f"{start.astimezone(now.tzinfo):%m-%d %H:%M} 起 {len(missing)} 个来源无采集记录{names}"
        if start < recent:
            earlier += 1
            first_gap = first_gap or info
        else:
            gaps.append(info)
    if earlier:
        gaps.append(f"本期更早有 {earlier} 个时段缺少检查，最早为 {first_gap}")
    if not gaps:
        return ""
    scope = "本期" if earlier else "最近一天"
    return f"按本次每 {interval} 小时的设置回看{scope}，短列表可能漏收 · " + "。".join(gaps)


def stopped_hosts(db: sqlite3.Connection, now: datetime, hour: int, interval: int) -> set[str]:
    # A read-only preview may be using a database from before access stops
    # were recorded. Only the next writer will initialize that table.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='access_stops'").fetchone():
        return set()
    start = slot_start(now, hour, interval)
    return {row[0] for row in db.execute("""
        SELECT DISTINCT host FROM access_stops JOIN runs ON runs.id=access_stops.run
        WHERE julianday(observed) >= julianday(?)
    """, (start.isoformat(),))}


def due(db: sqlite3.Connection | None, sources: list[Source], now: datetime,
        hour: int, interval: int) -> tuple[list[Source], bool, dict[str, str]]:
    if db is None:
        return sources, now.hour >= hour, {}
    start = slot_start(now, hour, interval)
    # After a clock correction, a future success cannot stand in for today's
    # check. Keep earlier results in this slot and never discard a restriction.
    # An interrupted attempt has no result and can be resumed.
    recent = {row["source"]: row for row in db.execute("""
        SELECT source, status, note FROM runs
        WHERE id IN (
            SELECT max(id) FROM runs
            WHERE status NOT IN ('baseline','ok') OR julianday(observed) <= julianday(?)
            GROUP BY source
        )
          AND julianday(observed) >= julianday(?)
          AND status != 'running' AND note != '上次采集中断'
    """, (now.astimezone(timezone.utc).isoformat(), start.isoformat()))}
    failures = {s.id: recent[s.id]["note"] for s in sources
                if s.id in recent and recent[s.id]["status"] in ("error", "partial")}
    reported = db.execute("SELECT 1 FROM reports WHERE day=?", (now.date().isoformat(),)).fetchone()
    return [s for s in sources if s.id not in recent], now.hour >= hour and not reported, failures


def preview(db: sqlite3.Connection | None, directory: Path, sources: list[Source],
            now: datetime, hour: int, interval: int) -> str:
    pending, write, failures = due(db, sources, now, hour, interval)
    # Normal execution holds the writer lock and marks interrupted work.
    # A reader cannot tell a crashed writer from one still fetching a page.
    running = {r[0] for r in db.execute("SELECT source FROM runs WHERE status='running'")} if db else set()
    unfinished = [s.id for s in pending if s.id in running]
    todo = [s.id for s in pending if s.id not in running]
    completed = len(sources) - len(pending) - len(failures)
    start = slot_start(now, hour, interval)
    if now.tzinfo is None:
        start = start.astimezone()
    lines = [f"只读预检 · {directory}",
             f"本时段从 {start:%Y-%m-%d %H:%M %z} 开始，间隔 {interval} 小时，每天 {hour:02d}:00 出报。"]
    if db is None:
        lines.append("尚无采集库，首次成功时只建基线。")
    else:
        if gaps := missed_checks(db, directory, sources, now, hour, interval):
            lines.append(gaps)
        if stopped := stopped_hosts(db, now, hour, interval):
            lines.append("本时段遇到访问限制，将跳过这些域名的请求 · " + "、".join(sorted(stopped)))
        future = {r[0] for r in db.execute("""
            SELECT source FROM runs WHERE id IN (SELECT max(id) FROM runs GROUP BY source)
            AND julianday(observed) > julianday(?)
        """, (now.astimezone(timezone.utc).isoformat(),))}
        affected = [s.id for s in sources if s.id in future]
        if affected:
            lines.append("最近记录的时间在未来，请核对时钟。未来的成功记录不算本时段已查 · " + "、".join(affected))
    lines.append(f"已接入 {len(sources)} 个，本时段成功 {completed} 个，失败或部分失败 {len(failures)} 个，"
                 f"尚未完成 {len(unfinished)} 个，待采集 {len(todo)} 个。")
    if todo:
        lines.append("待采集 · " + "、".join(todo))
    if unfinished:
        lines.append("尚未完成 · " + "、".join(unfinished) + "。可能正在运行，中断后可续查。")
    for sid, reason in failures.items():
        lines.append(f"本时段不重试 · {sid} · {reason}")
    day = now.date()
    path = directory / report_path(day)
    if now.hour < hour:
        lines.append("未到出报时间，本次不出报。")
    elif write:
        if db is not None and published_draft(db, directory, day) is not None:
            lines.append(f"今日日报与草稿一致，待补登记 · {path}")
        elif path.exists() or path.is_symlink():
            lines.append(f"今日未登记出报，但已有同名文件，需核对内容 · {path}")
        else:
            lines.append(f"今日待出报 · {path}")
    elif not path.exists() and not path.is_symlink():
        state = "文件缺失，待补回" if saved_copy(db, day) is not None else "文件缺失且没有副本"
        lines.append(f"今日已出报，{state} · {path}")
    elif file_differs(db, directory, day):
        lines.append(f"今日已出报，现有文件与出报副本不一致 · {path}")
    else:
        lines.append(f"今日已出报 · {path}")
    return "\n".join(lines)
