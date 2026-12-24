"""Save what a Grok search found on X. Grok only names a post. Everything kept comes from the post itself."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import fxtwitter, raw_files
from .fxtwitter import Post
from .http import CollectionError, NotFound, Restricted
from .items import canonical
from .state import database, read_database
from .x_accounts import Account, listed
from .x_posts import _STATUS
from .x_timeline import adopt, alone, batch, Entry, OUTSIDE, Reader, Reading, Saved, saved, SCHEMA


class Refused(CollectionError):
    """The post was read and is not what the search said it was."""


@dataclass
class _Author:
    feed: str
    reader: Reader
    named: dict[str, list[dict]] = field(default_factory=dict)  # first post of an entry -> candidates in it


class _Search:
    """Reads the candidates one by one. Those by the same author are put together like that author's timeline."""

    def __init__(self, directory: Path, api: fxtwitter.Api, began: datetime):
        self.directory, self.api, self.began = directory, api, began
        self.listed = {a.id: a for a in listed().values() if a.id}
        self.former = _places(directory)
        self.known: dict[str, Saved] = {}
        self.authors: dict[str, _Author] = {}

    def _author(self, post: Post) -> _Author:
        if post.author_id not in self.authors:
            account = self.listed.get(post.author_id)
            feed = account.feed if account else self.former.get(post.author_id, OUTSIDE)
            if feed not in self.known:
                self.known[feed] = saved(self.directory, feed)
            reader = Reader(self.api, account or Account(post.author, id=post.author_id), self.began, self.known[feed])
            self.authors[post.author_id] = _Author(feed, reader)
        return self.authors[post.author_id]

    def take(self, event: dict) -> bool:
        """Read the thread of a candidate. False when the look for another branch of it failed."""
        uid = _STATUS.fullmatch(event["url"])[2]
        chain = self.api.thread(uid)
        post = next((p for p in chain if p.id == uid), None)
        if post is None:
            raise CollectionError("FxTwitter 返回的不是这条帖子")
        if post.author.lower() != event["author"].removeprefix("@").lower():
            raise Refused(f"实际作者是 @{post.author}")
        author, sure = self._author(post), True
        author.reader.add(chain)
        try:
            # An author can answer the same post twice. A thread follows only one of the two.
            author.reader.add(self.api.conversation(uid))
        except Restricted:
            raise
        except CollectionError:
            sure = False
        first = author.reader.root(author.reader.posts[uid], asked=[uid])
        if not first:
            raise CollectionError("线程前面的帖子没读到")
        author.named.setdefault(first, []).append(event)
        return sure


def _places(directory: Path) -> dict[str, str]:
    """Where the posts of each account are kept by numeric id, even if it has left the list since."""
    if not (directory / "news.sqlite3").is_file():
        return {}
    with read_database(directory) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='channel_entries'").fetchone():
            return {}
        return dict(db.execute("""SELECT DISTINCT json_extract(item,'$.metrics.author_id'),feed FROM channel_entries
                                  WHERE feed LIKE 'x/%' AND feed!=?""", (OUTSIDE,)).fetchall())


def _name(event: dict) -> str:
    return f"@{event['author'].removeprefix('@')} {event['url']}"


def _hint(entry: Entry, events: list[dict], job: str) -> dict:
    """What Grok said, and the addresses it gave that are nowhere in the posts."""
    shown = {canonical(url) for p in entry.posts for url in (*p.links, *(p.quoted.links if p.quoted else ()))}
    unseen = []
    for url in dict.fromkeys(url for event in events for url in event["links"]):
        try:
            if fxtwitter.outside(url) and canonical(url) not in shown:
                unseen.append(url)
        except (CollectionError, ValueError):
            continue
    return {key: events[0][key] for key in ("title", "what", "why", "ranks")} | dict(job=job, unseen_links=unseen)


def save(directory: Path, job: str, events: list[dict], *, skip=()) -> bool:
    """Read every candidate again, then store it. True when each was either stored in full or turned down."""
    refused, unread, unsure, stopped, failures = [], [], [], "", 0
    stored, fresh, repeated = [], [], 0
    # A search costs quota. Its results must not be turned away because the accounts are being read right now.
    with alone(directory, wait=3600):
        adopt(directory, listed().values())
        began = datetime.now(timezone.utc)
        root = directory / "raw" / "x"
        search = _Search(directory, fxtwitter.connect(raw_files.Keep(root, began.date(), "found"), skip), began)
        for event in events:
            if stopped:
                unread.append(f"{_name(event)} 没有请求，{stopped}")
                continue
            try:
                if not search.take(event):
                    unsure.append(f"{_name(event)} 已存，没查到作者有没有另接续帖")
                failures = 0
            except Restricted as exc:
                stopped = str(exc)
                unread.append(f"{_name(event)} {exc}")
            except NotFound:
                refused.append(f"{_name(event)} 没有这条帖子，可能已删除或编号不对")
            except Refused as exc:
                refused.append(f"{_name(event)} {exc}")
            except CollectionError as exc:
                unread.append(f"{_name(event)} {exc}")
                failures += 1
                if failures == 3:
                    stopped = "FxTwitter 连续读不到"
        readings: dict[str, Reading] = {}
        for author in search.authors.values():
            try:
                entries, _ = author.reader.entries(author.named, chosen=True)
            except Restricted as exc:
                unread += (f"{_name(event)} {exc}" for named in author.named.values() for event in named)
                author.named = {}
                continue
            for entry in entries:
                entry.grok = _hint(entry, author.named[entry.uid], job)
            if author.reader.unsure:
                unsure.append(f"@{author.reader.account.handle} 已存，有文章全文或被回复的帖子没读到")
            if entries:
                note = f"Grok 搜索任务 {job} 找到，正文由 FxTwitter 重读"
                readings.setdefault(author.feed, Reading(author.feed, began, [], note)).entries += entries
        for feed, reading in readings.items():
            kept, new = _store(directory, reading, job)
            for author in (a for a in search.authors.values() if a.feed == feed):
                for uid, named in author.named.items():
                    if uid in kept:
                        stored.append((feed, uid))
                        repeated += len(named) - 1
                    else:
                        unread += (f"{_name(event)} 读到了，没能入库" for event in named)
            fresh += ((feed, uid) for uid in new)
        raw_files.prune(root, began.date())
    print(f"候选 {len(events)} 条，存了 {len(stored)} 条"
          + (f"，另有 {repeated} 条和它们是同一个线程" if repeated else "")
          + f"。新入库 {len(fresh)} 条，其中名单外 {sum(feed == OUTSIDE for feed, _ in fresh)} 条，"
          f"已在库里 {len(stored) - len(fresh)} 条。拒收 {len(refused)} 条，没读到 {len(unread)} 条")
    for title, rows in (("拒收", refused), ("没读到", unread), ("没查全", unsure)):
        for row in rows:
            print(f"  {title} {row}")
    return not unread and not unsure


def _store(directory: Path, reading: Reading, job: str) -> tuple[set[str], set[str]]:
    """Returns the entries that are in the library now, and those of them that were not there before."""
    from .gather import collect_feed, prepare

    observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with database(directory, wait=1800) as db:
        prepare(db)
        db.executescript(SCHEMA)
        # Named after the job, this is not taken for a reading of the account or for a search of one day.
        if not collect_feed(db, reading.feed, lambda: batch(db, reading, observed), day=f"Grok 任务 {job}"):
            return set(), set()
        run = db.execute("SELECT max(id) FROM channel_runs WHERE feed=?", (reading.feed,)).fetchone()[0]
        rows = db.execute("SELECT uid,first_run FROM channel_entries WHERE last_run=?", (run,)).fetchall()
        return {uid for uid, _ in rows}, {uid for uid, first in rows if first == run}
