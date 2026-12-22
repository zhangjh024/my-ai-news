"""Shared checks for files an agent wrote after reading a page in the user's browser.

The program never requests these sites. It refuses a whole file on any doubt,
so a misread page is recorded as a gap instead of half-stored.
"""

from datetime import datetime, timezone
import json
from pathlib import Path

from .http import CollectionError
from .items import clean

MAX_BYTES = 2_000_000


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("字段重复")
    return data


def read(path: Path, fields: set[str], label: str) -> dict:
    """A JSON object with exactly these top-level fields."""
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_BYTES:
            raise ValueError("不是普通文件，或超过 2 MB")
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
        if not isinstance(data, dict) or set(data) != fields:
            raise ValueError("文件的字段和约定不符")
        return data
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        raise CollectionError(f"{label} 文件没能通过校验：{exc}") from exc


def utc(value) -> datetime:
    if not isinstance(value, str):
        raise ValueError("时间不是文字")
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("时间缺少时区")
    return stamp.astimezone(timezone.utc)


def count(value, least=0) -> int:
    if type(value) is not int or value < least:
        raise ValueError("计数不是合理的整数")
    return value


def text(value, limit=300) -> str:
    if not isinstance(value, str) or not clean(value) or len(value) > limit:
        raise ValueError("文字为空、不是文字或过长")
    return clean(value)


def words(value, most=20) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) > most or not all(isinstance(v, str) for v in value):
        raise ValueError("标签不是文字列表")
    return tuple(clean(v) for v in value if clean(v))


def checked(label: str, check):
    """Run the per-site checks, reporting any failure as one refused file."""
    try:
        return check()
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise CollectionError(f"{label} 文件没能通过校验：{exc}") from exc
