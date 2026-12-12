"""Compute which work is due on explicit invocation. No background processes."""

from datetime import datetime, timedelta, timezone
import sqlite3

from .catalog import Source


def slot_start(now: datetime, hour: int, interval: int) -> datetime:
    # Wall-clock slots remain aligned with the local report hour after a missed call.
    start = now.replace(minute=0, second=0, microsecond=0, fold=0) - timedelta(hours=(now.hour - hour) % interval)
    if start.tzinfo is None:
        # Resolve the offset at the slot boundary, not at invocation. Local
        # timestamp() maps a missing hour forward and uses the first repeated hour.
        return datetime.fromtimestamp(start.timestamp(), timezone.utc)
    return start


def due(db: sqlite3.Connection, sources: list[Source], now: datetime,
        hour: int, interval: int) -> tuple[list[Source], bool, dict[str, str]]:
    start = slot_start(now, hour, interval)
    # A completed error consumes its slot, but stays visible until recovery.
    # An interrupted attempt has no result and can be resumed.
    recent = {row["source"]: row for row in db.execute("""
        SELECT source, status, note FROM runs
        WHERE id IN (SELECT max(id) FROM runs GROUP BY source)
          AND julianday(observed) >= julianday(?)
          AND status != 'running' AND note != '上次采集中断'
    """, (start.isoformat(),))}
    failures = {s.id: recent[s.id]["note"] for s in sources
                if s.id in recent and recent[s.id]["status"] in ("error", "partial")}
    reported = db.execute("SELECT 1 FROM reports WHERE day=?", (now.date().isoformat(),)).fetchone()
    return [s for s in sources if s.id not in recent], now.hour >= hour and not reported, failures
