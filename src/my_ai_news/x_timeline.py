"""Collect what the listed X accounts wrote themselves, one account at a time.

Kept are original posts, quotes, the author's own threads, and long or widely
liked answers to other people. Plain reposts and other answers are only counted.
"""

from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
import fcntl
import json
from pathlib import Path
import re
import sqlite3
import sys
import time

from . import fxtwitter, raw_files
from .fxtwitter import Post
from .http import CollectionError, NotFound, Restricted
from .items import clean
from .state import database, read_database
from .x_accounts import Account, shown

OUTSIDE = "x/outside-list"  # Posts a search found by other authors. No handle can contain a dash.
HOURS = 48
FARTHEST = timedelta(days=14)  # Paging back further than this has been seen to stall.
PAGES = 40
SPAN = timedelta(days=3)  # What an author adds to a thread later than this after its first post is news of its own.
LONG, LIKED = 200, 1000  # An answer to someone else is kept from this many characters or likes on.
AROUND = 500  # Characters of a quoted or answered post handed to a judge
RECENT = 7  # Days. What an older quoted post says is no longer news.
REST = 90  # Seconds to wait once when the service fails for several accounts in a row.
_FUTURE = datetime.max.replace(tzinfo=timezone.utc)
KINDS = {"original": "原创", "quote": "引用", "thread": "线程", "reply": "回复"}
SCHEMA = """
-- Every post an entry is made of, as first read in full, and the post it quotes or answers.
CREATE TABLE IF NOT EXISTS x_parts (
    feed TEXT NOT NULL,
    uid TEXT NOT NULL,
    post_id TEXT NOT NULL,
    role TEXT NOT NULL,     -- post, quoted or parent
    beside TEXT NOT NULL,   -- for the last two, the entry's own post they belong to
    author TEXT NOT NULL,
    published TEXT NOT NULL,
    text TEXT NOT NULL,
    links TEXT NOT NULL,
    whole INTEGER NOT NULL, -- 0 while only the opening of an article was read
    run INTEGER NOT NULL REFERENCES channel_runs(id),
    PRIMARY KEY(feed, uid, post_id),
    FOREIGN KEY(feed, uid) REFERENCES channel_entries(feed, uid)
);
CREATE INDEX IF NOT EXISTS x_part_posts ON x_parts(post_id);
-- Up to when an account has been read without a hole, counted from the first try on.
CREATE TABLE IF NOT EXISTS x_read (
    feed TEXT PRIMARY KEY,
    through TEXT NOT NULL
);
"""


@dataclass
class Entry:
    """Posts read this time that belong together, oldest first. The first post names the entry."""
    uid: str
    handle: str
    kind: str
    posts: list[Post]
    parent: Post | None = None
    grok: dict = field(default_factory=dict)  # What a search said about it. A hint, never a verdict.


@dataclass
class Saved:
    """What the library already holds under a feed."""
    entries: dict[str, dict] = field(default_factory=dict)  # first post -> item record
    posts: dict[str, str] = field(default_factory=dict)  # own post -> first post of its entry
    unfinished: set[str] = field(default_factory=set)  # own posts whose article was not read in full
    explained: set[str] = field(default_factory=set)  # entries that already hold the post they answer
    behind: dict[str, tuple[str, datetime]] = field(default_factory=dict)  # such posts, with author and time
    through: datetime | None = None


@dataclass
class Reading:
    feed: str
    began: datetime
    entries: list[Entry]
    note: str
    marks: dict[str, dict] = field(default_factory=dict)  # saved entries that were deleted or edited since
    complete: bool = True  # Nothing in the window is known to be missing
    joined: bool = False  # The window reaches back to where the last complete reading ended
    refused: Restricted | None = None  # Keep what was already read if an optional lookup hits a stop.


def kind_of(first: Post, count: int, own: bool) -> str:
    """own says that a post before the first one, if there is any, is by the same author."""
    if first.parent and not own:
        return "reply"
    if count > 1:
        return "thread"
    return "quote" if first.quoted_url else "original"


def saved(directory: Path, feed: str) -> Saved:
    result = Saved()
    if not (directory / "news.sqlite3").is_file():
        return result
    with read_database(directory) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='x_parts'").fetchone():
            return result
        for uid, item in db.execute("SELECT uid,item FROM channel_entries WHERE feed=?", (feed,)):
            result.entries[uid] = json.loads(item)
        for uid, post, role, author, published, whole in db.execute(
                "SELECT uid,post_id,role,author,published,whole FROM x_parts WHERE feed=?", (feed,)):
            if role == "post":
                result.posts[post] = uid
                if not whole:
                    result.unfinished.add(post)
            elif role == "parent":
                result.explained.add(uid)
                result.behind[post] = author, datetime.fromisoformat(published)
        if row := db.execute("SELECT through FROM x_read WHERE feed=?", (feed,)).fetchone():
            result.through = datetime.fromisoformat(row[0])
    return result


class Reader:
    """Puts the posts of one author together, asking the service for what is missing. Nothing is written here."""

    def __init__(self, api: fxtwitter.Api, account: Account, since: datetime, known: Saved, *, last_try=False):
        self.api, self.account, self.since, self.known, self.last_try = api, account, since, known, last_try
        self.posts: dict[str, Post] = {}
        self.absent: set[str] = set()  # Gone for good
        self.unsure: set[str] = set()  # Could not be read this time
        self.names = {account.handle.lower()}
        self.pages, self.reached, self.back = 0, False, _FUTURE
        self.notes: list[str] = []

    def mine(self, post: Post) -> bool:
        return post.author_id == self.account.id

    def add(self, posts) -> None:
        for post in posts:
            old = self.posts.get(post.id)
            # A repost can come without the post it answers. Keep the copy that says more.
            if old is None or (post.parent and not old.parent) or (post.whole and not old.whole):
                self.posts[post.id] = post
            if self.mine(post):
                self.names.add(post.author.lower())

    def _place(self, post: Post) -> tuple[str, str]:
        """The first post of the entry an own post belongs to, or the post missing on the way there.

        An entry runs for SPAN from its first post. Counting from there gives the same entries
        whether a thread is read at once or bit by bit.
        """
        later, first, began = [], "", None
        while True:
            uid = self.known.posts.get(post.id)
            if not uid:
                later.append(post)
                if not post.parent or post.reply_to.lower() not in self.names or post.parent in self.absent:
                    break
                uid = self.known.posts.get(post.parent)
            if uid:
                first, began = uid, datetime.fromisoformat(self.known.entries[uid]["published"])
                break
            above = self.posts.get(post.parent)
            if above is None:
                return "", post.parent
            if not self.mine(above) or int(above.id) >= int(post.id) or post.at - above.at > SPAN:
                break
            post = above
        for post in reversed(later):
            if not first or post.at - began > SPAN:
                first, began = post.id, post.at
        return first, ""

    def root(self, post: Post, asked=()) -> str:
        """Where an own post belongs, or nothing when that cannot be found out now.

        A timeline lists the first and the last posts of a thread. Ask for those in between.
        """
        asked = list(asked)
        while True:
            first, gap = self._place(post)
            if not gap or len(asked) == 4:
                return first
            # The last post normally brings its whole chain. When that is cut short, ask from where it breaks.
            target = gap if asked else post.id
            if target in asked:
                return ""
            asked.append(target)
            try:
                self.add(self.api.thread(target))
            except NotFound:
                if target == gap:
                    self.absent.add(gap)
            except Restricted:
                raise
            except CollectionError:
                return ""

    def _look(self, uid: str) -> Post | None:
        """One post by itself, or nothing when it is gone. One that cannot be read now has to be tried again."""
        try:
            return self.api.status(uid)
        except NotFound:
            return None
        except Restricted:
            raise
        except CollectionError:
            self.unsure.add(uid)
            return None

    def entries(self, wanted, *, chosen=False) -> tuple[list[Entry], list[Post]]:
        """The entries that start with the wanted posts, and the posts of those that say too little to keep.

        chosen means that someone picked these posts, so none is left out.
        """
        groups: dict[str, list[Post]] = {}
        for post in self.posts.values():
            if self.mine(post) and (uid := self._place(post)[0]) in wanted:
                groups.setdefault(uid, []).append(post)
        kept, ignored = [], []
        for uid, posts in groups.items():
            posts.sort(key=lambda p: int(p.id))
            first = posts[0] if posts[0].id == uid else None
            before = self.known.entries.get(uid)
            count = max(len(posts), before["metrics"].get("posts", 1) if before else 1)
            if before and not (first and first.parent):
                # A post its author reposted comes without the one it answers. That much is known from before.
                kind = before["metrics"]["kind"]
                kind = "thread" if count > 1 and kind in ("original", "quote") else kind
            else:
                kind = kind_of(first, count, first.reply_to.lower() in self.names)
            if kind == "reply" and not before and not chosen and not any(
                    len(p.text) >= LONG or (p.counts["likes"] or 0) >= LIKED for p in posts):
                ignored += posts
                continue
            for n, post in enumerate(posts):
                # A timeline holds an article's title and opening. The post by itself holds all of it.
                if not post.whole and (post.id not in self.known.posts or post.id in self.known.unfinished):
                    posts[n] = self._look(post.id) or post
            parent = None
            if first and first.parent and first.parent not in self.absent and uid not in self.known.explained:
                parent = self.posts.get(first.parent) or self._look(first.parent)
            kept.append(Entry(uid, self.account.handle, kind, posts, parent))
        return kept, ignored

    def _talks(self, posts) -> list[list[Post]]:
        """A page split into conversations. Of a long thread only the first and the last posts are listed."""
        talks = []
        for post in posts:
            if talks and (post.parent in {p.id for p in talks[-1]}
                          or self.mine(post) and post.reply_to.lower() in self.names):
                talks[-1].append(post)
            else:
                talks.append([post])
        return talks

    def _follow(self, replies: bool) -> tuple[str, bool]:
        """Page back until a whole page is older than the window. If that fails, says why, and whether the
        timeline simply went no further. Either way, self.back is how far it got."""
        cursor, seen, stale, silent, last = "", set(), 0, 0, None
        self.back = _FUTURE
        for number in range(1, PAGES + 1):
            try:
                posts, following = self.api.timeline(self.account.id, cursor, replies=replies)
            except Restricted:
                raise
            except CollectionError as exc:
                return f"第 {number} 页没读到（{exc}）", False
            self.pages += 1
            self.add(posts)
            fresh = {p.id for p in posts} - seen
            seen |= fresh
            own = {p.id: p.at for p in posts if p.id in fresh and self.mine(p) and not p.reposted_by}
            # How far back a page goes shows in the latest own post of each conversation. A pinned one at the very
            # top says nothing, nor does a post repeated from the page before.
            ends = [max((own[p.id] for p in talk if p.id in own), default=None)
                    for talk in self._talks(posts)[1 if number == 1 else 0:]]
            if fresh:
                # The last conversation can go on with newer posts overleaf.
                last = ends.pop() if ends else None
            settled = [at for at in ends if at]
            if settled:
                self.back = min(self.back, *settled)
                if max(own.values()) < self.since:
                    return "", True
            stale = 0 if fresh else stale + 1
            silent = 0 if own else silent + 1
            if not following or following == cursor or stale == 3:
                if self.back < self.since:
                    return "", True
                self.back = min(self.back, last or _FUTURE)
                return "连续 3 页没有新内容" if stale == 3 else "提前到头", True
            if silent == 6:
                return "连续 6 页没有本人帖", True
            cursor = following
        return f"翻了 {PAGES} 页还没到", True

    def _timeline(self, began: datetime) -> bool:
        """The timeline with replies shows the most. The plain one is a second way in when it fails."""
        problem, ended = self._follow(True)
        through = self.known.through
        if problem and self.last_try and self.back <= began - timedelta(hours=HOURS) and (
                ended or through and through < began - FARTHEST):
            # The usual window is covered, and a second try got no further. Waiting for more would never end.
            if self.back > self.since:
                gap = (f"，{max(through, self.since):%m-%d} 到 {self.back:%m-%d} 的空档补不了"
                       if through and through < self.back else "")
                self.notes.append(f"时间线最多翻到这里（{problem}）{gap}")
                self.since = self.back
            problem = ""
        if not problem:
            self.reached = True
            return True
        second, _ = self._follow(False)
        if not self.posts:
            raise CollectionError(f"两种时间线都没读到。带回复的{problem}，不带回复的{second}")
        self.reached = not second
        self.notes.append(f"带回复的时间线{problem}，"
                          + (f"不带回复的{second}" if second else "用不带回复的补齐，可能漏掉长回复"))
        return False

    def _replaces(self, new: Post, old: Post) -> bool:
        """An edit is a new post with its own number, and the old one stays readable by number.

        A wrong guess hides a post. A change that is missed only shows up as two similar entries.
        """
        return (self.mine(new) and new.id not in self.known.posts and int(new.id) > int(old.id)
                and new.at - old.at <= timedelta(hours=1) and bool(old.text)
                and (new.parent, new.quoted_url) == (old.parent, old.quoted_url)
                and re.findall(r"\d+", new.text) == re.findall(r"\d+", old.text)
                and SequenceMatcher(None, old.text, new.text).ratio() >= 0.9)

    def _recheck(self) -> dict[str, dict]:
        """Entries saved from this window that the timeline no longer lists: deleted, edited, or left out."""
        marks, left_out = {}, 0
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        # One post of a thread is enough. The timeline never lists all of them.
        shown = {self._place(p)[0] for p in self.posts.values() if self.mine(p)}
        for uid, item in self.known.entries.items():
            metrics = item["metrics"]
            if (uid in shown or metrics.get("gone") or metrics.get("replaced_by")
                    or datetime.fromisoformat(item["published"]) < self.since):
                continue
            try:
                post = self.api.status(uid)
            except NotFound:
                marks[uid] = dict(gone=stamp)
                continue
            except Restricted:
                raise
            except CollectionError:
                continue
            edited = next((p.id for p in self.posts.values() if self._replaces(p, post)), "")
            if edited:
                marks[uid] = dict(replaced_by=edited)
            else:
                self.add([post])
                left_out += metrics.get("kind") != "reply"
        if left_out:
            self.notes.append(f"时间线没列出 {left_out} 条已收过的帖子，按编号能读到，可能还漏了别的")
        return marks

    def _hidden(self, entries: list[Entry]) -> None:
        """A stranger's reply may name a missing continuation. Only its author can confirm the chain."""
        # An optional lookup should not invalidate a decision on an older entry.
        anchors = {p.id: entry for entry in entries if entry.kind != "reply" and entry.uid not in self.known.entries
                   for p in entry.posts if p.at >= self.since}
        if not anchors:
            return
        hints = {p.parent for p in self.posts.values() if not self.mine(p) and p.at >= self.since
                 and isinstance(p.reply_to, str) and p.reply_to.lower() in self.names
                 and isinstance(p.parent, str) and re.fullmatch(r"[1-9][0-9]{0,19}", p.parent)
                 and int(p.parent) < int(p.id)}
        missing = hints - self.posts.keys() - self.known.posts.keys() - self.absent - self.unsure
        # Numbers increase with posting time. Use proximity only to spend at most two lookups per account.
        earlier = list(map(int, anchors))
        nearby = []
        for number in missing:
            uid = int(number)
            if previous := max((k for k in earlier if k < uid), default=0):
                nearby.append((uid - previous, number))
        for _, number in sorted(nearby)[:2]:
            try:
                post = self.api.status(number)
            except Restricted:
                raise
            except NotFound:
                continue
            except CollectionError:
                self.notes.append("续帖线索暂时没能核实")
                break
            if not (post.id == number and self.mine(post) and post.whole and isinstance(post.parent, str)
                    and isinstance(post.reply_to, str) and post.reply_to.lower() in self.names):
                continue
            entry = anchors.get(post.parent)
            if (entry and int(post.parent) < int(post.id) and self.posts[post.parent].at <= post.at
                    and self._place(post)[0] == entry.uid):
                self.add([post])
                entry.posts.append(post)
                entry.posts.sort(key=lambda p: int(p.id))
                entry.kind = "thread"

    def read(self) -> Reading:
        """Everything the account wrote in the window."""
        began = datetime.now(timezone.utc)
        complete = self._timeline(began)
        marks = self._recheck() if complete else {}
        for number, (author, at) in self.known.behind.items():
            # A search can have saved the end of a long thread, and the post before it only to explain that end.
            if author.lower() in self.names and at >= self.since and not (
                    number in self.posts or number in self.known.posts):
                self.add(filter(None, [self._look(number)]))
        before, checked, roots = set(self.posts), set(), []
        while left := [p for p in self.posts.values()
                       if self.mine(p) and p.at >= self.since and p.id not in checked]:
            # Asking for one thread can bring up more posts, even of an entry that nothing listed belongs to.
            for post in sorted(left, key=lambda p: int(p.id), reverse=True):
                checked.add(post.id)
                if (post.text.startswith("@") or post.reposted_by) and not post.parent and (
                        post.id not in self.known.posts):
                    # An answer can be listed as if it opened a conversation, above all when its author reposted it.
                    self.add(filter(None, [self._look(post.id)]))
                    if post.id in self.unsure:
                        del self.posts[post.id]
                        continue
                roots.append(self.root(self.posts[post.id]))
        if lost := roots.count(""):
            self.notes.append(f"{lost} 条续帖没找到首帖，这次没收")
        entries, ignored = self.entries(set(roots) - {""})
        refused = None
        if complete and not self.last_try:
            try:
                self._hidden(entries)
            except Restricted as exc:
                complete, refused = False, exc
                self.notes.append(str(exc))
        recovered = sum(self.mine(p) for p in self.posts.values() if p.id not in before)
        if self.unsure:
            self.notes.append(f"{len(self.unsure)} 条帖子没能单独读到")
        complete = complete and not lost and not self.unsure
        own = [p for p in self.posts.values() if self.mine(p)]
        if own and (name := max(own, key=lambda p: int(p.id)).author).lower() != self.account.handle.lower():
            self.notes.append(f"账号现在叫 @{name}，请核对 docs/sources/x/x.md")
        note = self._summary(entries, sum(p.at >= self.since for p in ignored), recovered, marks)
        return Reading(self.account.feed, began, entries, note, marks, complete, refused=refused)

    def _summary(self, entries, ignored, recovered, marks) -> str:
        kinds = Counter(e.kind for e in entries)
        reposts = sum(bool(p.reposted_by) and not self.mine(p) and p.at >= self.since for p in self.posts.values())
        parts = [f"读 {self.pages} 页，{'' if self.reached else '没能'}回读到 {self.since:%m-%d %H:%M} UTC"]
        if entries:
            parts.append("、".join(f"{KINDS[k]} {kinds[k]}" for k in KINDS if kinds[k]))
        else:
            own = [p.at for p in self.posts.values() if self.mine(p) and not p.reposted_by]
            parts.append("没有新帖" + (f"，最近一条本人帖在 {max(own):%Y-%m-%d}" if own and not ignored else ""))
        if recovered:
            parts.append(f"补回线程续帖 {recovered} 条")
        if ignored or reposts:
            parts.append(f"没收普通回复 {ignored} 条、转发约 {reposts} 条")
        gone = sum("gone" in m for m in marks.values())
        if marks:
            parts.append(f"已收的帖子里 {gone} 条读不到了（多半已删）、{len(marks) - gone} 条被编辑后的新帖替换")
        return "，".join(parts + self.notes)


def _title(post: Post) -> str:
    """A post has no headline. Use its opening, without the addresses."""
    if post.article:
        return "【文章】" + post.article
    quoted = "引用：" + post.quoted.text if post.quoted else ""
    for text in (re.sub(r"https?://\S+", "", post.text), quoted, post.text):
        if title := clean(text)[:120]:
            return title
    return "只有图片或视频的帖子"


def _part(post, role, beside="") -> dict:
    return dict(post_id=post.id, role=role, beside=beside, author=post.author, published=post.at.isoformat(),
                text=post.text, links=json.dumps(post.links, ensure_ascii=False), whole=int(post.whole))


def batch(db, reading: Reading, observed: str):
    """Merge a reading with what is stored. The first complete text of a post stays, later ones add posts."""
    from .gather import Batch, Signal
    from .x_posts import references

    feed = reading.feed
    items, bodies, writes, absorbed = {}, {}, [], []
    saved_items = {uid: json.loads(item) for uid, item in db.execute(
        "SELECT uid,item FROM channel_entries WHERE feed=?", (feed,))}
    for entry in reading.entries:
        old, fresh = saved_items.get(entry.uid), set()
        parts = {row["post_id"]: dict(row) for row in db.execute("""
            SELECT post_id,role,beside,author,published,text,links,whole FROM x_parts WHERE feed=? AND uid=?
        """, (feed, entry.uid))}

        def put(post, role, beside=""):
            parts[post.id] = _part(post, role, beside)
            fresh.add(post.id)

        for post in entry.posts:
            have = parts.get(post.id)
            if not have or have["role"] != "post" or (post.whole and not have["whole"]):
                put(post, "post")
        if entry.parent and entry.parent.id not in parts:
            put(entry.parent, "parent", entry.uid)
        for post in entry.posts:
            if post.quoted and post.quoted.id not in parts:
                put(post.quoted, "quoted", post.id)
        writes += (parts[number] | dict(feed=feed, uid=entry.uid) for number in fresh)

        own = sorted((p for p in parts.values() if p["role"] == "post"), key=lambda p: int(p["post_id"]))
        # The Grok fallback cannot always tell that a post goes on from another one.
        absorbed += ((entry.uid, p["post_id"]) for p in own[1:]
                     if saved_items.get(p["post_id"], {"metrics": {}})["metrics"].get("entry") == "grok")
        links = list(dict.fromkeys(url for p in own for url in json.loads(p["links"])))
        kind = "thread" if len(own) > 1 and entry.kind in ("original", "quote") else entry.kind
        first = next((p for p in entry.posts if p.id == entry.uid), None)
        before = old["metrics"] if old else {}
        metrics = {k: v for k, v in before.items() if not first and k not in ("problem", "review", "opening")}
        metrics.update(handle=entry.handle, author_id=entry.posts[0].author_id, kind=kind, entry="fxtwitter",
                       posts=len(own), links=links, references=references(links))
        if grok := entry.grok or before.get("grok"):
            metrics["grok"] = grok
        if first:
            # A later reading may not list every post of a thread again.
            media = max(before.get("media") or 0, sum(p.media for p in entry.posts))
            metrics.update(first.counts, read_at=observed, lang=first.lang, media=media)
            if first.article:
                metrics["article"] = first.article
            behind = next((p for p in parts.values() if p["role"] == "parent"), None)
            whom, number = ((first.reply_to, first.parent) if first.parent else
                            (behind["author"], behind["post_id"]) if behind else ("", ""))
            if number:
                above = f"https://x.com/{whom}/status/{number}"
                metrics.update(dict(reply_to=whom, reply_url=above) if kind == "reply" else dict(continues=above))
            else:
                metrics.update({k: before[k] for k in ("continues", "reply_to", "reply_url") if k in before})
        if quoting := next((p for p in entry.posts if p.quoted_url), None):
            metrics.update(quoted_url=quoting.quoted_url, quoted_author=quoting.quoted.author if quoting.quoted else "")
        elif before.get("quoted_url"):
            metrics.update(quoted_url=before["quoted_url"], quoted_author=before.get("quoted_author", ""))
        # What is still missing follows from what is stored by now, not from this reading alone.
        problems = []
        if metrics.get("continues") and not any(p["role"] == "parent" for p in parts.values()):
            problems.append("前面的帖子读不到")
        if opening := not all(p["whole"] for p in own):
            problems.append("文章没取到全文")
        if short := sum(len(fxtwitter.SHORT.findall(p["text"])) for p in own):
            problems.append(f"{short} 条短链没展开")
        if problems:
            metrics.update(problem="，".join(problems), review=True, opening=opening)
        items[entry.uid] = Signal(
            entry.uid, _title(first) if first else old["title"], first.url if first else old["url"],
            first.at.isoformat() if first else old["published"], via="https://x.com/" + entry.handle, metrics=metrics)
        if body := "\n\n".join(p["text"] for p in own if p["text"]):
            bodies[entry.uid] = body
    for uid, mark in reading.marks.items():
        if uid in items:
            # It has grown since, so a newer version did not simply take its place.
            if "gone" in mark:
                items[uid] = replace(items[uid], metrics=items[uid].metrics | mark)
        elif uid in saved_items:
            old = Signal(**saved_items[uid])
            items[uid] = replace(old, metrics=old.metrics | mark)

    def store(db, run, kept):
        for table in ("channel_bodies", "channel_entries"):
            db.executemany(f"DELETE FROM {table} WHERE feed=? AND uid=?",
                           ((feed, number) for uid, number in absorbed if uid in kept))
        db.executemany("""
            INSERT INTO x_parts VALUES (:feed,:uid,:post_id,:role,:beside,:author,:published,:text,:links,:whole,:run)
            ON CONFLICT(feed,uid,post_id) DO UPDATE SET role=excluded.role, beside=excluded.beside,
              text=excluded.text, links=excluded.links, whole=excluded.whole, run=excluded.run
        """, (part | dict(run=run) for part in writes if part["uid"] in kept))
        if reading.refused:
            db.execute("UPDATE channel_runs SET stopped_host=? WHERE id=?", (reading.refused.host, run))
        if reading.complete and reading.joined:
            db.execute("UPDATE x_read SET through=? WHERE feed=?", (reading.began.isoformat(timespec="seconds"), feed))

    return Batch(list(items.values()), reading.note, bodies=bodies, partial=not reading.complete, store=store)


def plain(text: str) -> str:
    """Without brackets that would make a post's own words look like the headings below."""
    return re.sub(r"【(?=(?:引用|回复的是) @\w+ 的帖子(?:，原帖没有单独收录)?】|接着自己更早的帖子】)", "[", text)


def contexts(db, room=lambda key: 0) -> dict[tuple[str, str], str]:
    """What an entry quotes or answers. Someone else wrote it, so the author is always named.

    A recent quoted post that is no entry itself is marked. Its news can only be judged here, so it may use
    all the room that the entry's own text leaves free. When several entries quote it, the first one stands for it.
    """
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='x_parts'").fetchone():
        return {}
    found: dict[tuple[str, str], list[str]] = {}
    for feed, uid, role, author, text, own, alone in db.execute("""
            SELECT p.feed,p.uid,p.role,p.author,p.text,p.author=o.author,
                   p.role='quoted' AND julianday(q.published)-julianday(p.published)<=?
                   AND NOT EXISTS (
                       SELECT 1 FROM x_parts h JOIN channel_entries e ON e.feed=h.feed AND e.uid=h.uid
                       WHERE h.post_id=p.post_id AND json_extract(e.item,'$.metrics.replaced_by') IS NULL
                       AND (h.role='post' OR h.role='quoted' AND CAST(h.beside AS INTEGER)<CAST(p.beside AS INTEGER)))
            FROM x_parts p
            JOIN x_parts o ON o.feed=p.feed AND o.uid=p.uid AND o.post_id=p.uid
            LEFT JOIN x_parts q ON q.feed=p.feed AND q.uid=p.uid AND q.post_id=p.beside
            WHERE p.role!='post' AND p.text!='' ORDER BY p.role,p.post_id""", (RECENT,)):
        posts = found.setdefault((feed, uid), [])
        if len(posts) == 2:
            continue
        title = f"引用 @{author} 的帖子" if role == "quoted" else "接着自己更早的帖子" if own else f"回复的是 @{author} 的帖子"
        most = AROUND
        if alone:
            title += "，原帖没有单独收录"
            most = max(AROUND, room((feed, uid)) - sum(len(p) + 2 for p in posts) - len(title) - 5)
        text = text if len(text) <= most else text[:most].rstrip() + "…"
        posts.append(f"【{title}】{plain(text)}")
    return {key: "\n\n".join(posts) for key, posts in found.items()}


def about(feed: str, metrics: dict) -> dict[str, str]:
    """Who wrote an entry and what it consists of. The list is read now, so a changed note counts at once."""
    if "handle" not in metrics:
        return {}
    account = next((a for a in shown().values() if a.feed == feed), None)
    who = "，".join(filter(None, (account.tier, account.name, account.note))) if account else "不在名单里"
    what = [KINDS.get(metrics.get("kind"), "帖子") + (f"，共 {metrics['posts']} 帖" if metrics.get("posts", 1) > 1 else "")]
    if metrics.get("reply_to"):
        what.append("回复 @" + metrics["reply_to"])
    if metrics.get("continues"):
        what.append("接着自己更早的帖子写")
    if metrics.get("quoted_author"):
        what.append("引用 @" + metrics["quoted_author"])
    if metrics.get("media"):
        what.append(f"带 {metrics['media']} 张图片或视频，没有读")
    return dict(account=f"@{metrics['handle']}，{who}", post="，".join(what))


def details(db) -> dict[tuple[str, str], dict]:
    """Entries post by post, each with what it quotes, for reading on the page."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='x_parts'").fetchone():
        return {}
    found: dict[tuple[str, str], dict] = {}
    quoted = {}
    for feed, uid, number, role, beside, author, published, text in db.execute(
            "SELECT feed,uid,post_id,role,beside,author,published,text FROM x_parts ORDER BY length(post_id),post_id"):
        entry = found.setdefault((feed, uid), dict(posts=[], parent=None))
        part = dict(author=author, url=f"https://x.com/{author}/status/{number}", published=published, text=text)
        if role == "post":
            entry["posts"].append(part | {"quoted": quoted.setdefault((feed, uid, number), [])})
        elif role == "parent":
            entry["parent"] = part
        else:
            quoted.setdefault((feed, uid, beside), []).append(part)
    return found


def badge(metrics: dict) -> str:
    """What an entry is, short enough for a list."""
    kind, quoted, count = metrics.get("kind"), metrics.get("quoted_author"), metrics.get("posts", 1)
    if kind not in KINDS:
        return ""
    whom = {"reply": metrics.get("reply_to"), "quote": quoted}.get(kind)
    parts = [KINDS[kind] + " @" + whom if whom else "文章" if metrics.get("article") else KINDS[kind]]
    if count > 1:
        parts.append(f"{count} 帖")
    if metrics.get("continues"):
        parts.append("接旧帖")
    if quoted and kind != "quote":
        parts.append("引用 @" + quoted)
    return " · ".join(parts)


def standing(db) -> dict[str, dict | None]:
    """The latest reading of each listed account. Nothing at all before the first one."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='x_read'").fetchone():
        return {}
    runs = {r["feed"]: dict(r) for r in db.execute("""
        SELECT feed,observed,status,accepted,note FROM channel_runs
        WHERE id IN (SELECT max(id) FROM channel_runs WHERE feed LIKE 'x/%' AND query_day='' GROUP BY feed)
    """)}
    return {account.feed: runs.get(account.feed) for account in shown().values()}


def _window(now: datetime, hours: int | None, through: datetime | None) -> tuple[datetime, bool]:
    """Where to start, and whether that leaves no hole. The default goes back to the last complete reading."""
    since = now - timedelta(hours=hours or HOURS)
    if hours is None and through:
        since = min(since, through)
    since = max(since, now - FARTHEST)
    return since, through is None or since <= through or since == now - FARTHEST


@contextmanager
def alone(directory: Path, *, wait: int = 0):
    """One reading of X at a time. The library itself stays open to other commands meanwhile.

    wait is how many seconds to let another one finish first.
    """
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / ".x.lock").open("a") as lock:
        for left in range(wait, -1, -1):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as exc:
                if not left:
                    raise OSError("已有 X 采集在运行") from exc
                if left == wait:
                    print("另一个 X 采集在运行，等它结束再存", file=sys.stderr, flush=True)
                time.sleep(1)
        yield


class _Run:
    def __init__(self, directory, api, hours):
        self.directory, self.api, self.hours = directory, api, hours
        self.failures, self.rested, self.stopped = 0, False, ""

    def _read(self, account, last_try) -> tuple[Reading | CollectionError, datetime | None]:
        """What was read, or why nothing was, and from when on it was asked for."""
        if self.stopped:
            return CollectionError(self.stopped), None
        if not account.id:
            return CollectionError("没有数字 ID，请先运行 ./news x-accounts --fill"), None
        since = None
        try:
            known = saved(self.directory, account.feed)
            since, joined = _window(datetime.now(timezone.utc), self.hours, known.through)
            reading = replace(Reader(self.api, account, since, known, last_try=last_try).read(), joined=joined)
            if reading.refused:
                self.stopped = str(reading.refused)
            # A second try starts a few minutes later than the first one. That is no gap.
            if joined and known.through and since - known.through > timedelta(hours=1):
                reading.note += (f"，{known.through:%Y-%m-%d} 到 {since:%Y-%m-%d} 的空档补不了"
                                 f"（最多补 {FARTHEST.days} 天）")
        except Restricted as exc:
            self.stopped = str(exc)
            return exc, since
        except (CollectionError, sqlite3.OperationalError) as exc:
            self.failures += 1
            return exc if isinstance(exc, CollectionError) else CollectionError(f"读不了采集库：{exc}"), since
        self.failures = 0
        return reading, since

    def account(self, account, *, last_try=False) -> str:
        """Read and store one account. Returns the status recorded for it."""
        from .gather import collect_feed, prepare

        result, since = self._read(account, last_try)
        observed = datetime.now(timezone.utc).isoformat(timespec="seconds")

        def give():
            if isinstance(result, CollectionError):
                raise result
            return batch(db, result, observed)

        # The reading took a while. Let whatever holds the library finish first.
        with database(self.directory, wait=1800) as db:
            prepare(db)
            db.executescript(SCHEMA)
            if since:
                # Until a reading is complete, the next one has to reach back to where the first one began.
                with db:
                    db.execute("INSERT OR IGNORE INTO x_read VALUES (?, ?)",
                               (account.feed, since.isoformat(timespec="seconds")))
            collect_feed(db, account.feed, give)
            status, accepted = db.execute("SELECT status,accepted FROM channel_runs WHERE feed=? "
                                          "ORDER BY id DESC LIMIT 1", (account.feed,)).fetchone()
        if self.failures == 3 and not self.stopped:
            if self.rested:
                self.stopped = "FxTwitter 连续读不到，这个账号本轮没有请求"
            else:
                print(f"连续 3 个账号没读到，暂停 {REST} 秒再试", file=sys.stderr, flush=True)
                time.sleep(REST)
                self.rested, self.failures = True, 0
        return "empty" if status == "ok" and not accepted else status


def adopt(directory: Path, accounts) -> None:
    """File what a search found earlier under its author, now that the author is on the list."""
    feeds = {a.id: a.feed for a in accounts if a.id}
    if not (directory / "news.sqlite3").is_file():
        return
    with read_database(directory) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='x_parts'").fetchone():
            return
        found = [(feeds[number], uid) for uid, number in db.execute(
            "SELECT uid,json_extract(item,'$.metrics.author_id') FROM channel_entries WHERE feed=?", (OUTSIDE,))
            if number in feeds]
    if not found:
        return
    with database(directory, wait=1800) as db, db:
        for feed, uid in found:
            db.execute("INSERT OR IGNORE INTO channel_entries SELECT ?,uid,item,first_run,last_run "
                       "FROM channel_entries WHERE feed=? AND uid=?", (feed, OUTSIDE, uid))
            for table in ("x_parts", "channel_bodies"):
                db.execute(f"UPDATE OR REPLACE {table} SET feed=? WHERE feed=? AND uid=?", (feed, OUTSIDE, uid))
            db.execute("DELETE FROM channel_entries WHERE feed=? AND uid=?", (OUTSIDE, uid))
    print(f"以前搜到的 {len(found)} 条帖子，作者现在在名单里，已归到对应账号", flush=True)


def collect(directory: Path, accounts: list[Account], *, hours: int | None = None, skip=()) -> bool:
    """Read the accounts in turn and store each as soon as it is read. True when every one was read in full."""
    started = time.monotonic()
    with alone(directory):
        adopt(directory, accounts)
        today = datetime.now(timezone.utc).date()
        root = directory / "raw" / "x"
        api = fxtwitter.connect(raw_files.Keep(root, today, "timelines"), skip)
        run = _Run(directory, api, hours)
        results = {account.feed: run.account(account) for account in accounts}
        again = [a for a in accounts if a.id and results[a.feed] in ("error", "partial")]
        if again and not run.stopped:
            print(f"再试一次没读全的 {len(again)} 个账号", flush=True)
            results.update((account.feed, run.account(account, last_try=True)) for account in again)
        raw_files.prune(root, today)
    counts = Counter(results.values())
    print(f"X 共 {len(accounts)} 个账号，{counts['ok']} 个有收录，{counts['empty']} 个没有新帖，"
          f"{counts['partial']} 个不完整，{counts['error']} 个失败。"
          f"请求 {api.client.sent} 次，其中重试 {api.client.retried} 次，用时 {(time.monotonic() - started) / 60:.1f} 分钟",
          flush=True)
    return not counts["partial"] and not counts["error"]
