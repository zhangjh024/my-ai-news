"""Read public X posts through the FxTwitter API, without signing in to X.

A free service run by volunteers, with no promise to stay up. Its answers are
checked before use, so a changed format is reported instead of being guessed at.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import re
from urllib.parse import quote, urlsplit

from .http import CollectionError, NotFound
from .items import canonical

HOST = "api.fxtwitter.com"
API = f"https://{HOST}/2/"
COUNTS = ("likes", "reposts", "quotes", "replies", "views", "bookmarks")
SHORT = re.compile(r"https?://t\.co/\w+")
_X = {"x.com", "twitter.com", "mobile.twitter.com", "pic.x.com", "pic.twitter.com"}
_ARTICLE_LINK = re.compile(r"https?://(?:x|twitter)\.com/i/article/\d+")
_PREFIX = {"header-one": "# ", "header-two": "## ", "header-three": "### ", "blockquote": "> ",
           "unordered-list-item": "- ", "ordered-list-item": "1. "}


@dataclass(frozen=True)
class Post:
    id: str
    author: str
    author_id: str
    at: datetime
    text: str
    url: str
    parent: str = ""  # The post this one answers, and who wrote it.
    reply_to: str = ""
    reposted_by: str = ""  # Numeric id. The time stays that of the original post.
    counts: dict = field(default_factory=dict)
    links: tuple[str, ...] = ()  # Expanded, outside X, in reading order
    quoted: "Post | None" = None
    quoted_url: str = ""
    article: str = ""  # Title of an attached X Article
    whole: bool = True  # False while an article shows only its opening lines
    media: int = 0
    lang: str = ""


def outside(url: str) -> bool:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.") not in _X


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _article(row) -> tuple[str, list[str], bool]:
    """The article as plain text. A timeline leaves the paragraphs out and keeps two opening lines."""
    content = row.get("content") or {}
    entities = {str(e["key"]): e["value"] for e in content.get("entityMap") or ()}
    lines, links = [], []
    for block in content.get("blocks") or ():
        text = block["text"]
        for span in block.get("entityRanges") or ():
            data = entities.get(str(span["key"]), {}).get("data") or {}
            if isinstance(data.get("url"), str):
                links.append(data["url"])
            if isinstance(data.get("markdown"), str):
                text += "\n" + data["markdown"]
        if text.strip():
            lines.append(_PREFIX.get(block["type"], "") + text.strip())
    whole = bool(lines)
    return "\n\n".join(lines) if whole else (row.get("preview_text") or "").strip(), links, whole


def _links(row, more) -> tuple[str, ...]:
    """Every outside address of a post. The facets hold the full form of each short link."""
    found = {}
    facets = [f.get("replacement") or f.get("original") or "" for f in row["raw_text"]["facets"] if f["type"] == "url"]
    for url in [*facets, *more, (row.get("card") or {}).get("url") or ""]:
        try:
            if re.match(r"https?://", url) and not SHORT.fullmatch(url) and outside(url):
                found.setdefault(canonical(url).removeprefix("http://").removeprefix("https://"), url)
        except (CollectionError, ValueError):
            continue
    return tuple(found.values())


def parse(row) -> Post:
    """One status of the API. Raises when a field this program relies on is missing or has changed."""
    author, uid = row["author"], row["id"]
    if row["type"] != "status" or not re.fullmatch(r"[1-9][0-9]{0,19}", uid):
        raise ValueError("帖子编号或类型异常")
    if not re.fullmatch(r"[1-9][0-9]{0,19}", author["id"]) or not re.fullmatch(r"\w{1,20}", author["screen_name"]):
        raise ValueError("作者编号或用户名异常")
    text, title, whole, more = row["text"], "", True, []
    if not isinstance(text, str) or type(row["created_timestamp"]) is not int:
        raise ValueError("正文或时间异常")
    if article := row.get("article"):
        title = " ".join((article.get("title") or "").split()) or "没有标题的文章"
        body, more, whole = _article(article)
        # The post itself is only the article's address.
        text = "\n\n".join(filter(None, (_ARTICLE_LINK.sub("", text).strip(), f"【文章】{title}", body)))
    if poll := row.get("poll"):
        text += "\n\n【投票】" + " / ".join(choice["label"] for choice in poll["choices"])
    links = _links(row, more)
    answered, by, quote = row.get("replying_to") or {}, row.get("reposted_by") or {}, row.get("quote") or {}
    quoted = parse(quote) if quote.get("type") == "status" else None
    return Post(
        uid, author["screen_name"], author["id"], datetime.fromtimestamp(row["created_timestamp"], timezone.utc),
        text.strip(), f"https://x.com/{author['screen_name']}/status/{uid}",
        parent=answered.get("status") or "", reply_to=answered.get("screen_name") or "",
        reposted_by=by.get("id") or "", counts={key: _count(row.get(key)) for key in COUNTS}, links=links,
        quoted=quoted, quoted_url=quoted.url if quoted else quote.get("url") or "",
        article=title, whole=whole, media=len((row.get("media") or {}).get("all") or ()),
        lang=row.get("lang") or "")


class Api:
    """keep, when given, stores every answer exactly as it was received."""

    def __init__(self, client, keep=None):
        self.client, self.keep = client, keep

    def _get(self, path: str, read):
        url = API + path
        data = self.client.get(url)
        if self.keep:
            self.keep.save(data, datetime.now(timezone.utc).isoformat(timespec="seconds"), url=url)
        try:
            answer = json.loads(data)
            if answer["code"] != 200:
                raise (NotFound if answer["code"] in (401, 404) else CollectionError)(f"FxTwitter 返回 {answer['code']}")
            return read(answer)
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError, RecursionError) as exc:
            raise CollectionError(f"FxTwitter 返回的格式和预期不符：{exc}") from exc

    def profile(self, who: str) -> tuple[str, str]:
        """Numeric id and present handle, by handle or by id:number."""
        return self._get("profile/" + who, lambda a: (a["user"]["id"], a["user"]["screen_name"]))

    def timeline(self, number: str, cursor: str = "", *, replies: bool = True) -> tuple[list[Post], str]:
        query = "&".join(filter(None, ("with_replies=1" if replies else "",
                                       "cursor=" + quote(cursor, safe="") if cursor else "")))
        return self._get(f"profile/id:{number}/statuses" + ("?" + query if query else ""), lambda a: (
            [parse(row) for row in a["results"] if row["type"] == "status"], a["cursor"]["bottom"] or ""))

    def status(self, uid: str) -> Post:
        def read(answer):
            if answer["status"]["type"] == "tombstone":
                raise NotFound("帖子已不可用")
            return parse(answer["status"])
        return self._get("status/" + uid, read)

    def thread(self, uid: str) -> list[Post]:
        """The chain a post belongs to. Unavailable posts are left out, so check it for gaps."""
        def read(answer):
            if answer["status"]["type"] == "tombstone":
                raise NotFound("帖子已不可用")
            rows = [*(answer.get("thread") or ()), answer["status"]]
            return list({row["id"]: parse(row) for row in rows if row["type"] == "status"}.values())
        return self._get("thread/" + uid, read)

    def conversation(self, uid: str) -> list[Post]:
        """The newest answers under a post, by anyone. Its author may have gone on in more than one place."""
        return self._get(f"conversation/{uid}?ranking_mode=recency", lambda a: [
            parse(row) for row in a.get("replies") or () if row["type"] == "status"])


def connect(keep=None, skip=()) -> Api:
    """A patient client: the service often fails for a few seconds and then answers."""
    from .http import Client

    client = Client(timeout=45, waits=(2, 4, 8, 16), patience=120, absent=(401, 404),
                    agent="public-post-reader/1.0")
    if skip:
        client.skip_hosts(set(skip), explicit=True)
    return Api(client, keep)
