"""Compute which work is due on explicit invocation. No background processes."""

from datetime import datetime, timedelta
import sqlite3

from .catalog import Source


def slot_start(now: datetime, hour: int, interval: int) -> datetime:
    # Wall-clock slots remain aligned with the local report hour after a missed call.
    return now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=(now.hour - hour) % interval)


def due(db: sqlite3.Connection, sources: list[Source], now: datetime,
        hour: int, interval: int) -> tuple[list[Source], bool]:
    start = slot_start(now, hour, interval)
    recent = {row[0] for row in db.execute(
        "SELECT DISTINCT source FROM runs WHERE julianday(observed) >= julianday(?) "
        "AND status != 'running' AND note != '上次采集中断'", (start.isoformat(),)
    )}
    reported = db.execute("SELECT 1 FROM reports WHERE day=?", (now.date().isoformat(),)).fetchone()
    return [s for s in sources if s.id not in recent], now.hour >= hour and not reported
