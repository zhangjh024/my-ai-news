"""Supplement selected GitHub observations with the public repository's rendered README."""

from datetime import datetime, timezone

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


def _fetch(client, item):
    url = f"https://github.com/{item.title}"
    if (not github_search._valid_name(item.title) or item.url != url
            or not item.uid.startswith("id:") or not item.uid[3:].isdecimal()):
        raise http.CollectionError("缺少可核实的仓库编号或规范地址")
    rid, article = trending.public_readme(client.get(url, follow=False), item.title)
    if item.uid != f"id:{rid}":
        raise http.CollectionError("仓库编号与采集时不一致")
    for node in article.xpath(".//svg | .//button | .//template | .//*[@hidden or @aria-hidden='true']"):
        node.drop_tree()
    body = readers.block_text(article)
    if not body:
        raise http.CollectionError("README 没有可读文字")
    return body


def collect(directory, groups, *, client=None):
    """Checkpoint each success. The digest prevents a late fetch attaching to a changed listing."""
    client = client or http.Client()
    fetched, failures = {}, {}
    for group in groups:
        m = group[0]
        if m.initial:
            continue
        key = (m.uid, m.url)
        if key in failures:
            continue
        if key not in fetched:
            try:
                body = _fetch(client, m)
            except http.Restricted as exc:
                failures[key] = f"{m.title} {exc}，本轮停止访问 GitHub"
                break
            except http.CollectionError as exc:
                failures[key] = f"{m.title} {exc}"
                continue
            fetched[key] = body, datetime.now(timezone.utc).isoformat(timespec="seconds")
        body, observed = fetched[key]
        # The page is read already. Whoever is writing the library is let finish, as when post bodies are saved.
        with state.database(directory, supplement=True, wait=600) as raw, raw:
            raw.execute(SCHEMA)
            raw.executemany("""
                INSERT INTO github_readmes (feed,uid,base_digest,repo,observed,body)
                VALUES (?,?,?,?,?,?) ON CONFLICT(feed,uid,base_digest) DO NOTHING
            """, [(r.feed, r.uid, r.digest, r.title, observed, body) for r in group])
    return len(fetched), list(failures.values())
