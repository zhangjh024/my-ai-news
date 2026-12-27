"""Optional Chrome reader for the opening posts of screened Linux.do topics only."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import sleep

from . import board_browser, catalog, community_body, community_review, daily, daily_queue, judge


def _paused(directory):
    with daily.book(directory, create=False) as db:
        return (db.execute("SELECT 1 FROM todos WHERE key IN ('linuxdo','community-bodies') AND state='blocked'")
                .fetchone() is not None or "linux.do" in daily.resting(db, datetime.now(timezone.utc)))


def _eligible(directory, detail):
    """A task file cannot introduce a URL or override a previous decision or site pause."""
    path = directory / "daily-community-bodies.json"
    if (not directory.is_absolute() or detail.get("file") != str(path) or path.is_symlink()
            or not path.is_file() or path.stat().st_size > 20_000_000):
        raise board_browser.Unavailable("需要日常运行生成的社区正文清单")
    records = json.loads(path.read_text(encoding="utf-8"))
    wanted = {r["id"]: r for r in records
              if r["channel"] == "linuxdo" and r["reason"] == community_body.BROWSER}
    if not wanted or _paused(directory):
        return []
    now = datetime.now(timezone.utc)
    tries, cooling = community_review._tries(directory, now)
    if "linux.do" in cooling:
        return []
    rows = community_review._snapshot(directory, judge._window(now, None), {"linuxdo"}, also=wanted)
    with judge.screened(directory, create=False) as db:
        posts = community_review._plan(db, rows, judge.standard(), False, tries)
    return [m for m, s in posts if m.feed == "linuxdo" and m.id in wanted and s.stage in community_review.UNREAD
            and s.problem == community_body.BROWSER and re.fullmatch(r"[1-9]\d{0,14}", m.uid)
            and m.url == f"https://linux.do/t/topic/{m.uid}" == wanted[m.id]["url"]
            and m.digest == wanted[m.id]["base_digest"] and m.title == wanted[m.id]["title"]]


def _record(directory, material, reading, path):
    """Keep the existing importer. Never turn a parse error into a missing or deleted post."""
    text = reading.get("body", "")
    if (reading.get("title") != material.title or not text.strip() or len(text) > community_body.MAX_CHARS
            or not reading.get("observed")):
        reason = ("主帖页面不存在或不公开，HTTP " + str(reading["missing"]) if reading.get("missing") else
                  "主帖标题或正文无法核实，留待浏览器核对")
        attempt = (material, "浏览器", material.url, community_body.now(), community_body.UNSURE, reason)
        community_body.save(directory, tries=[attempt])
        return False
    record = dict(id=material.id, base_digest=material.digest, url=material.url, body=text,
                  observed=reading["observed"])
    try:
        community_body._content(text)
    except community_body.Unreadable as exc:
        record.update(body="", unavailable=exc.outcome)
    path.write_text(json.dumps([record], ensure_ascii=False), encoding="utf-8")
    added, _ = community_body.import_file(directory, path, {material.id: material})
    return bool(added)


def collect(executable, task, ready):
    directory = Path(task["data_dir"])
    posts = _eligible(directory, task["detail"])
    if not posts:
        return
    script = (catalog.ROOT / "scripts/chrome-boards/linuxdo-post.js").read_text(encoding="utf-8")
    added = False
    try:
        with TemporaryDirectory(dir=directory) as tmp, board_browser.connect(executable) as client:
            for index, material in enumerate(posts):
                if index:
                    sleep(2)
                if _paused(directory):
                    break
                try:
                    page = client.open(material.url)
                    status = ready(page)
                    reading = status if status.get("missing") else page.read(script)
                    if reading.get("incomplete"):
                        ready(page)  # A challenge appeared while waiting for the post.
                    added |= _record(directory, material, reading, Path(tmp) / "post.json")
                    page.close()
                except board_browser.Stopped as exc:
                    daily.note_todo(directory, "linuxdo", block=True, page=material.url, note=str(exc))
                    raise
    finally:
        if added:
            with daily.book(directory) as db, db:
                daily_queue.enqueue(db, "linuxdo-review", daily.stamp(datetime.now(timezone.utc)))
