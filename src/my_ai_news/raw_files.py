"""Responses exactly as a site sent them, kept as files for a while.

The databases hold what was parsed. These files let a changed parser read the
last two weeks again without asking the site a second time. They live next to
the collection database and are never part of it.
"""

from datetime import date, timedelta
import gzip
from hashlib import sha256
import json
from pathlib import Path
import shutil

KEEP_DAYS = 14


def root_of(db, *parts: str) -> Path | None:
    """The raw folder beside the collection database, or None for a database in memory."""
    path = db.execute("PRAGMA database_list").fetchone()[2]
    return Path(path).parent.joinpath("raw", *parts) if path else None


class Keep:
    """One folder per run: <root>/<UTC day>/<kind>-<time>/001.gz … plus index.json."""

    def __init__(self, root: Path | None, day: date, kind: str):
        self.root, self.day, self.kind = root, day, kind
        self.folder: Path | None = None
        self.index: list[dict] = []

    def save(self, data: bytes, observed: str, **meta) -> None:
        if self.root is None:
            return
        if self.folder is None:
            base = self.root / self.day.isoformat() / f"{self.kind}-{observed[11:19].replace(':', '')}"
            folder, n = base, 1
            while folder.exists():
                n += 1
                folder = base.with_name(f"{base.name}-{n}")
            folder.mkdir(parents=True)
            self.folder = folder
        name = f"{len(self.index) + 1:03d}.gz"
        (self.folder / name).write_bytes(gzip.compress(data, mtime=0))
        self.index.append(dict(file=name, observed=observed, bytes=len(data), sha256=sha256(data).hexdigest(), **meta))
        (self.folder / "index.json").write_text(json.dumps(self.index, ensure_ascii=False, indent=1), encoding="utf-8")


def prune(root: Path | None, today: date, keep_days: int = KEEP_DAYS) -> None:
    """Remove day folders older than the last `keep_days` days. Anything not named by a date is left alone."""
    if root is None or not root.is_dir():
        return
    for folder in root.iterdir():
        try:
            day = date.fromisoformat(folder.name)
        except ValueError:
            continue
        if folder.is_dir() and day <= today - timedelta(days=keep_days):
            shutil.rmtree(folder)


def read(folder: Path) -> list[tuple[dict, bytes]]:
    """Every saved response of one run, in order, checked against its recorded digest."""
    entries = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    out = []
    for entry in entries:
        data = gzip.decompress((folder / entry["file"]).read_bytes())
        if sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError(f"{folder / entry['file']} 和记录的校验值不一致")
        out.append((entry, data))
    return out
