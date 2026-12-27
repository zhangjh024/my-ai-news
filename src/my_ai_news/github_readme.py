"""Supplement selected GitHub observations with the public repository's rendered README."""

from datetime import datetime, timedelta, timezone

from . import github_search, http, readers, state, trending

SCHEMA = """
CREATE TABLE IF NOT EXISTS github_readmes (
    feed TEXT NOT NULL,
    uid TEXT NOT NULL,
    base_digest TEXT NOT NULL,
    repo TEXT NOT NULL,
    observed TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (feed, uid, base_digest)
)
"""


class _NoText(http.CollectionError):
    """The correct public repository was read, but it does not show a readable README."""


def _fetch(client, item):
    url = f"https://github.com/{item.title}"
    if (not github_search._valid_name(item.title) or item.url != url
            or not item.uid.startswith("id:") or not item.uid[3:].isdecimal()):
        raise http.CollectionError("缺少可核实的仓库编号或规范地址")
    rid, article = trending.public_readme(client.get(url, follow=False), item.title, allow_missing=True)
    if item.uid != f"id:{rid}":
        raise http.CollectionError("仓库编号与采集时不一致")
    if article is None:
        raise _NoText("仓库首页未显示 README 正文")
    for node in article.xpath(".//svg | .//button | .//template | .//*[@hidden or @aria-hidden='true']"):
        node.drop_tree()
    body = readers.block_text(article)
    if not body:
        raise _NoText("README 没有可读文字")
    return body


def due(directory, groups, window):
    """Only pause repeated misses with a verified empty page, until the next sweep or six hours."""
    since = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat(timespec="seconds")
    with state.read_database(directory) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='github_readme_empty'").fetchone():
            return groups
        held = set(map(tuple, db.execute("""
            SELECT uid, base_digest FROM github_readme_empty JOIN github_readme_failures USING (uid, base_digest)
            WHERE checked>=? AND checked>? AND attempts>=2
        """, (window, since))))
    return [g for g in groups if g[0].initial or (g[0].uid, g[0].digest) not in held]


def retry_order(directory, groups):
    """Keep cached work first. With a limit, give unread projects a turn before repeated failures."""
    with state.read_database(directory) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='github_readme_failures'").fetchone():
            return groups
        misses = {(uid, digest): n for uid, digest, n in db.execute(
            "SELECT uid, base_digest, attempts FROM github_readme_failures")}

    def priority(group):
        m = group[0]
        return -1 if m.initial else misses.get((m.uid, m.digest), 0)

    return sorted(groups, key=priority)


def collect(directory, groups, *, client=None):
    """Checkpoint each success. The digest prevents a late fetch attaching to a changed listing."""
    client = client or http.Client()
    fetched, failures, misses, empty = {}, {}, {}, {}
    for group in groups:
        m = group[0]
        if m.initial:
            continue
        key = (m.uid, m.url)
        if key in failures:
            misses[m.uid, m.digest] = empty.get(key)
            continue
        if key not in fetched:
            try:
                body = _fetch(client, m)
            except http.Restricted as exc:
                failures[key] = f"{m.title} {exc}，本轮停止访问 GitHub"
                break
            except http.CollectionError as exc:
                failures[key] = f"{m.title} {exc}"
                if isinstance(exc, _NoText):
                    empty[key] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                misses[m.uid, m.digest] = empty.get(key)
                continue
            fetched[key] = body, datetime.now(timezone.utc).isoformat(timespec="seconds")
        body, observed = fetched[key]
        with state.evidence(directory, SCHEMA) as raw:
            raw.executemany("""
                INSERT INTO github_readmes (feed,uid,base_digest,repo,observed,body)
                VALUES (?,?,?,?,?,?) ON CONFLICT(feed,uid,base_digest) DO NOTHING
            """, [(r.feed, r.uid, r.digest, r.title, observed, body) for r in group])
            if raw.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='github_readme_failures'").fetchone():
                raw.execute("DELETE FROM github_readme_failures WHERE uid=?", (m.uid,))
            if raw.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='github_readme_empty'").fetchone():
                raw.execute("DELETE FROM github_readme_empty WHERE uid=?", (m.uid,))
    if misses:
        with state.evidence(directory) as raw:
            raw.execute("""CREATE TABLE IF NOT EXISTS github_readme_failures (
                uid TEXT NOT NULL, base_digest TEXT NOT NULL, attempts INTEGER NOT NULL,
                PRIMARY KEY (uid, base_digest))""")
            raw.executemany("""INSERT INTO github_readme_failures VALUES (?,?,1)
                ON CONFLICT(uid,base_digest) DO UPDATE SET attempts=attempts+1""", misses)
            # Keep the old failures table compatible with other checkouts using the same archive.
            raw.execute("""CREATE TABLE IF NOT EXISTS github_readme_empty (
                uid TEXT NOT NULL, base_digest TEXT NOT NULL, checked TEXT NOT NULL,
                PRIMARY KEY (uid, base_digest))""")
            raw.executemany("DELETE FROM github_readme_empty WHERE uid=? AND base_digest=?", misses)
            raw.executemany("INSERT INTO github_readme_empty VALUES (?,?,?)",
                            [(*key, at) for key, at in misses.items() if at])
    return len(fetched), list(failures.values())
