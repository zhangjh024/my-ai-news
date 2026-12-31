"""Supplement a community post with its own text or the public article it linked to."""
from datetime import datetime, timedelta, timezone
import json
import re
from urllib.parse import urlsplit

from lxml import etree, html

from . import agent_files, article, fxtwitter, http, items, readers, state

SCHEMA = """
CREATE TABLE IF NOT EXISTS community_bodies (
    feed TEXT NOT NULL, uid TEXT NOT NULL, base_digest TEXT NOT NULL,
    url TEXT NOT NULL, observed TEXT NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL,
    PRIMARY KEY (feed,uid,base_digest),
    FOREIGN KEY (feed,uid) REFERENCES channel_entries(feed,uid)
);
-- Every try at reading a body, so a failure keeps its reason and a retry has a limit.
CREATE TABLE IF NOT EXISTS community_body_attempts (
    id INTEGER PRIMARY KEY,
    feed TEXT NOT NULL, uid TEXT NOT NULL, base_digest TEXT NOT NULL,
    at TEXT NOT NULL, method TEXT NOT NULL, url TEXT NOT NULL,
    outcome TEXT NOT NULL, reason TEXT NOT NULL,
    FOREIGN KEY (feed,uid) REFERENCES channel_entries(feed,uid)
);
CREATE INDEX IF NOT EXISTS community_body_tries ON community_body_attempts(feed, uid, base_digest);
"""
# A post's external URL is untrusted. Only these public origins may be read
# automatically, without redirects. Other origins require a browser observation.
PUBLISHERS = frozenset("""
arxiv.org github.com huggingface.co cloud.google.com docs.cloud.google.com
developers.googleblog.com blog.google research.google www.anthropic.com
openai.com support.claude.com dev.meta.ai www.primeintellect.ai
www.pi.website www.reuters.com www.npr.org apnews.com www.techdirt.com
theintercept.com community.wolfram.com www.gr.inc
""".split())
FORUMS = {"forum/google": "discuss.ai.google.dev", "forum/grok": "forum.cursor.com"}
# One post on X. It is read through FxTwitter like the X channel, never from X itself.
_ON_X = re.compile(r"https://(?:www\.|mobile\.)?(?:x|twitter)\.com/\w{1,20}/status/([1-9]\d{0,19})(?:[/?#].*)?")
MAX_CHARS = 100_000
OWN = ("主帖", "即刻原文")  # Kinds of body the poster wrote. Every other kind is a page the post points to.
# How a try ended. The last two leave nothing a later try could read.
OK, BLOCKED, FAILED, UNSURE, NO_TEXT, GONE = "成功", "访问受限", "请求失败", "无法核实", "无文字", "已删除"
FINAL = (NO_TEXT, GONE)
UNAVAILABLE = (*FINAL, BLOCKED, UNSURE)
BROWSER = "需浏览器"  # Not a try. The program may not request this page by itself.
TRIES, WAIT = 3, timedelta(hours=12)  # Automatic requests for one page, and the least time between two.
WHOLE = 12_000  # A longer body is first read as an outline, then whole when the reader asks.
_HEAD, _MIDDLE, _TAIL, _PIECE, _UNIT = 5_000, 3_500, 1_500, 240, 1_000
_PLACEHOLDER = re.compile(r"\[图片\]|\[视频\]|(?:img|dsc)[-_ ]?\d+(?:\.\w+)?|https?://\S+"
                          r"|图片|image|video|来源|原文|sources?", re.I)


class Unreadable(ValueError):
    """A post or page with no text to keep. outcome says whether another try could help."""

    def __init__(self, outcome, reason):
        super().__init__(reason)
        self.outcome = outcome


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def thread(m):
    return m.discussion or m.url


def _origin(url):
    link = urlsplit(url)
    if (link.scheme != "https" or not link.hostname or link.netloc != link.hostname
            or "\\" in url or any(ch.isspace() for ch in url)):
        raise ValueError("只接受公开 HTTPS 原地址")
    return link.hostname


def automatic(m):
    """The URL of the post or its original external link, never links found in a response."""
    url, site = m.url, _origin(m.url)
    if m.channel == "hn" and m.uid.isdecimal() and url == f"https://news.ycombinator.com/item?id={m.uid}":
        return url
    if m.channel == "v2ex" and m.uid.isdecimal() and url == f"https://www.v2ex.com/t/{m.uid}":
        return url
    if (m.feed in FORUMS and site == FORUMS[m.feed] and m.uid.isdecimal()
            and re.fullmatch(r"/t/[^/]+/" + m.uid, urlsplit(url).path)):
        return url
    if m.channel in ("hn", "reddit") and m.discussion and (site in PUBLISHERS or _ON_X.fullmatch(url)):
        return url
    return ""


def _post(nodes):
    """The one element holding the author's text. A topic can consist of a title alone."""
    if not nodes:
        raise Unreadable(NO_TEXT, "主帖只有标题，没有正文")
    node, = nodes
    return node


def parse(m, data):
    """Never use comments as the author's claim."""
    site = _origin(m.url)
    page = html.fromstring(article.decode(data))
    if site == "news.ycombinator.com":
        canonical, = page.xpath('//link[@rel="canonical"]/@href')
        if canonical != m.url:
            raise ValueError("主帖地址不匹配")
        node = _post(page.xpath('//table[contains(@class,"fatitem")]//div[@class="toptext"]'))
        kind = "主帖"
    elif m.channel in ("v2ex", "forum"):
        canonical, = page.xpath('//link[@rel="canonical"]/@href')
        if canonical.rstrip("/") != m.url.rstrip("/"):
            raise ValueError("主帖地址不匹配")
        title, = page.xpath("//h1")
        if items.clean(title.text_content()) != items.clean(m.title):
            raise ValueError("主帖标题发生变化")
        if m.channel == "v2ex":
            node = _post(page.xpath('//*[@id="Main"]//div[@class="cell"]/div[@class="topic_content"]'))
        else:
            node, = page.xpath('//*[@id="post_1"]/div[@class="post"]')
        kind = "主帖"
    elif site == "arxiv.org" and urlsplit(m.url).path.startswith("/abs/"):
        node, = page.xpath('//blockquote[contains(@class,"abstract")]')
        kind = "摘要"
    elif site == "github.com":
        if re.fullmatch(r"/[^/]+/[^/]+/pull/\d+", urlsplit(m.url).path):
            node, = page.xpath('//*[contains(@class,"js-comment-body") and contains(@class,"markdown-body")]')[:1]
            kind = "项目说明"
        elif re.fullmatch(r"/[^/]+/[^/]+/issues/\d+", urlsplit(m.url).path):
            # The opening statement. The answers below it carry the same mark-up.
            node, = page.xpath('//*[@data-testid="issue-body"]//*[@data-testid="markdown-body"]')[:1]
            kind = "原文"
        elif "/releases/tag/" in urlsplit(m.url).path:
            node, = page.xpath('//div[contains(@class,"markdown-body") and contains(@class,"my-3")]')[:1]
            kind = "项目说明"
        else:
            node, = page.xpath('//article[contains(@class,"markdown-body")]')[:1]
            kind = "README"
    elif site == "huggingface.co":
        node, = page.xpath('//main//*[contains(@class,"model-card-content") or @id="model-card"]')[:1]
        kind = "模型卡"
    elif site == "www.techdirt.com":
        # On Techdirt <article> is a comment, never the story.
        node, = page.xpath('//div[@class="postbody"][h1[@class="posttitle"]]')
        for extra in node.xpath('./*[not(self::p or self::blockquote)]|./p[@class="filed"]'):
            extra.drop_tree()
        kind = "原文"
    elif site == "community.wolfram.com":
        # The first post often embeds a notebook. Replies are plain-text HTML.
        raise ValueError("需在浏览器核对主帖内嵌的笔记本")
    else:
        doc = article.read_page(data, m.url, ("//article", "//main", "generic"))
        if (_origin(doc.url) != site or not doc.title or doc.paid or not doc.body
                or len(doc.body.strip()) < 60
                or urlsplit(doc.url).path.rstrip("/") != urlsplit(m.url).path.rstrip("/")):
            raise ValueError("无法确认公开原文或正文为空")
        return ("原文" if doc.level == article.FULL else "开头"), doc.body
    for el in node.xpath('.//aside|.//nav|.//button|.//svg|.//form|.//template|.//*[@hidden or @aria-hidden="true"]'):
        el.drop_tree()
    # A post keeps a marker where it had a picture. An article's pictures only illustrate it.
    return kind, readers.post_text(node) if kind in OWN else readers.block_text(node)


def _on_x(post):
    """A linked X post as a reader needs it: who wrote it, its article if it has one, and what it quotes."""
    if not post.text and not (post.quoted and post.quoted.text):
        raise Unreadable(NO_TEXT, "X 帖子只有图片或视频，没有可读的文字")
    lines = [f"@{post.author} 在 X 上发帖：", post.text, "[图片或视频]" if post.media else ""]
    if post.quoted:
        lines += [f"引用 @{post.quoted.author} 的帖子：", post.quoted.text]
    return "原文" if post.whole else "开头", "\n".join(filter(None, lines))


def fetch(m, client):
    if not automatic(m):
        raise ValueError("需通过浏览器核对原文")
    if m.discussion and (post := _ON_X.fullmatch(m.url)):
        return _on_x(fxtwitter.connect().status(post[1]))
    data = client.get(m.url, follow=False)
    try:
        return parse(m, data)
    except Unreadable:
        raise
    except (UnicodeError, etree.LxmlError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise ValueError(f"无法核实正文，{exc}") from exc


def read(m, client):
    """One automatic try. Returns how it ended, why, and the kind and text when there is one."""
    try:
        kind, text = fetch(m, client)
        return OK, "", kind, _content(text)
    except Unreadable as exc:
        return exc.outcome, str(exc), "", ""
    except http.Restricted as exc:
        return BLOCKED, str(exc), "", ""
    except http.Redirect as exc:
        return UNSURE, str(exc), "", ""
    except http.CollectionError as exc:
        # A missing page stays missing. Anything else may be a bad moment.
        gone = isinstance(exc, http.NotFound) or re.match(r"HTTP (?:404|410)\b", str(exc))
        return GONE if gone else FAILED, str(exc), "", ""
    except ValueError as exc:
        return UNSURE, str(exc), "", ""


def _content(text):
    if not isinstance(text, str) or len(text.strip()) > MAX_CHARS or "\0" in text:
        raise ValueError(f"正文不是文字或超出长度限制，最多 {MAX_CHARS} 字")
    text = text.strip()
    if re.fullmatch(r"\[(?:removed|deleted|removed by reddit)\]", text, re.I):
        raise Unreadable(GONE, "主帖已删除")
    # A picture marker, a file name or a bare link says nothing the title did not.
    if not re.sub(r"[\W_]+", "", _PLACEHOLDER.sub("", text)):
        raise Unreadable(NO_TEXT, "主帖只有图片、视频或链接，没有可读的文字")
    return text


def outline(text):
    """A long body cut down to its opening, the start of evenly spaced later passages and its ending.

    Each gap is marked with its size, so a reader knows what was left out and can ask for all of it.
    Returns the text to hand over and whether anything was left out.
    """
    if len(text) <= WHOLE:
        return text, False
    units = [line[n:n + _UNIT] for line in map(str.strip, text.split("\n")) for n in range(0, len(line), _UNIT)]
    head = tail = size = 0
    # Each unit costs its line break too, or a text of very short lines would not get any shorter.
    while head < len(units) and size + len(units[head]) + 1 <= _HEAD:
        size += len(units[head]) + 1
        head += 1
    size = 0
    while tail < len(units) - head and size + len(units[-1 - tail]) + 1 <= _TAIL:
        size += len(units[-1 - tail]) + 1
        tail += 1
    middle = units[head:len(units) - tail]
    step = -(-len(middle) // (_MIDDLE // (_PIECE + 20)))
    parts, skipped, gaps = units[:head], 0, 0
    for n, unit in enumerate(middle):
        if n % step == 0:
            if skipped:
                parts.append(f"〔此处省略约 {skipped} 字〕")
                gaps += 1
            parts.append(unit[:_PIECE])
            skipped = len(unit) - len(unit[:_PIECE])
        else:
            skipped += len(unit)
    if skipped:
        parts.append(f"〔此处省略约 {skipped} 字〕")
        gaps += 1
    if not gaps:
        return text, False  # Long only for its blank lines. Nothing would be left out.
    return "\n".join(parts + units[len(units) - tail:]), True


def save(directory, bodies=(), tries=()):
    """Keep bodies and the record of each try.

    bodies hold (m, url, at, kind, text). tries hold (m, method, url, at, outcome, reason).
    """
    values = [(m.feed, m.uid, m.digest, url, at, kind, _content(text))
              for m, url, at, kind, text in bodies]
    with state.evidence(directory, SCHEMA) as db:
        before = db.total_changes
        db.executemany("INSERT INTO community_bodies VALUES (?,?,?,?,?,?,?) "
                       "ON CONFLICT(feed,uid,base_digest) DO UPDATE SET "
                       "body=excluded.body,observed=excluded.observed "
                       "WHERE excluded.kind='即刻原文' AND excluded.body<>community_bodies.body", values)
        added = db.total_changes - before
        db.executemany("INSERT INTO community_body_attempts(feed,uid,base_digest,at,method,url,outcome,reason) "
                       "VALUES (?,?,?,?,?,?,?,?)",
                       [(m.feed, m.uid, m.digest, at, method, url, outcome, reason[:200])
                        for m, method, url, at, outcome, reason in tries])
        return added


def attempts(db):
    """Failed automatic tries in a row, then when and how the latest try ended.

    Keep each post's history. A browser can also report an uncertain or final result for the URL itself:
    two posts can link to one page, and a post can change its title.
    """
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='community_body_attempts'").fetchone():
        return {}
    found = {}
    for feed, uid, digest, at, method, url, outcome, reason in db.execute(
            "SELECT feed,uid,base_digest,at,method,url,outcome,reason FROM community_body_attempts ORDER BY id"):
        keys = [(feed, uid, digest)]
        # A browser can confirm that the same URL is gone or has no text.
        # This stops automatic reads without spending an automatic attempt.
        # An ambiguous 404 delays this URL only. It neither uses up an automatic try
        # nor cancels a confirmed deletion from another post.
        if method == "自动" or outcome in (*FINAL, UNSURE):
            keys.append(("url", url))
        for key in keys:
            if method == "浏览器" and outcome == UNSURE and key in found:
                if found[key][2] in FINAL or found[key][1] > at:
                    continue
            failed = 0 if outcome == OK else found.get(key, (0,))[0] + (method == "自动")
            found[key] = (failed, at, outcome, reason)
    return found


def cooling(db, at):
    """A refusal in the browser or the collector puts the whole host on hold."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='community_body_attempts'").fetchone():
        return set()
    return {urlsplit(url).hostname for url, in db.execute(
        "SELECT url FROM community_body_attempts WHERE outcome=? AND julianday(at)>julianday(?)",
        (BLOCKED, (at - WAIT).isoformat()))}


def due(last, at, force=False):
    """Whether the program may request this page again by itself."""
    if not last or last[2] == OK:
        return True
    failed, before, outcome, _ = last
    if outcome in FINAL:
        return False
    return force or (failed < TRIES and at - datetime.fromisoformat(before) >= WAIT)


def browser_kind(m, url):
    link = urlsplit(url)
    if (url == m.url and m.channel in ("reddit", "hn") and m.discussion and link.scheme in ("http", "https")
            and link.hostname and "\\" not in url and not any(ch.isspace() for ch in url)):
        # A person's browser may read a link the program will not ask for by itself, such as plain http or a port.
        return "原文"
    site = _origin(url)
    if m.channel == "reddit" and site == "www.reddit.com":
        sub = m.feed.split("/", 1)[-1]
        prefix = f"https://www.reddit.com/r/{sub}/comments/{m.uid}/"
        if (thread(m).casefold() == prefix.casefold() and
                re.fullmatch(re.escape(prefix) + r"(?:[^/?#]+/?)?", url, flags=re.I)):
            return "主帖"
    elif m.channel == "producthunt" and m.url == "https://www.producthunt.com/products/" + m.uid.split("/")[-1]:
        # The product page may by now feature a different launch.
        slug = re.sub("[^a-z0-9]+", "-", m.title.lower()).strip("-")
        if url == m.url or (slug and re.fullmatch(re.escape(m.url + "/launches/" + slug) + r"(?:-\d+)?", url)):
            return "产品介绍"
    elif url == m.url:
        if m.channel == "linuxdo" and url == f"https://linux.do/t/topic/{m.uid}":
            return "主帖"
        if m.channel in ("forum", "v2ex", "hn") and automatic(m):
            return "主帖"
    raise ValueError("正文地址不是该条主帖或原始外链")


def import_file(directory, path, eligible):
    """What an agent read in a browser. Returns bodies added and posts reported as having none."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 20_000_000:
        raise ValueError("浏览器正文文件无效")
    records = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=agent_files._unique)
    if not isinstance(records, list) or not records:
        raise ValueError("浏览器正文应为非空数组")
    fields = {"id", "base_digest", "url", "observed", "body"}
    seen, rows, tries = set(), [], []
    for r in records:
        if not isinstance(r, dict) or not fields <= set(r) <= fields | {"unavailable", "coverage"}:
            raise ValueError("浏览器正文的字段不符")
        if not all(isinstance(x, str) for x in r.values()):
            raise ValueError("浏览器正文字段应为字符串")
        key = r["id"]
        m = eligible.get(key)
        if not m or key in seen or r["base_digest"] != m.digest:
            raise ValueError(f"{key} 不在复核范围内、素材已变或重复")
        seen.add(key)
        observed = agent_files.utc(r["observed"])
        if observed > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ValueError("读取时间在未来")
        kind, stamp, missing = browser_kind(m, r["url"]), observed.isoformat(), r.get("unavailable")
        if "coverage" in r:
            # Behind a paywall only the opening shows. A reader has to know that the rest is missing.
            if r["coverage"] != "开头" or kind != "原文" or missing is not None:
                raise ValueError(f"{key} 的 coverage 只能写开头，只用于帖子指向的外部页面")
            kind = "开头"
        if missing is None:
            try:
                rows.append((m, r["url"], stamp, kind, _content(r["body"])))
            except Unreadable as exc:
                raise ValueError(f"{key} {exc}。没有可读文字的帖子请把 body 留空，另写 unavailable") from exc
            except ValueError as exc:
                raise ValueError(f"{key} {exc}") from exc  # Which of a hundred records it was.
            tries.append((m, "浏览器", r["url"], stamp, OK, ""))
        elif r["body"] or missing not in UNAVAILABLE:
            raise ValueError(f"{key} 的 unavailable 只能是{'、'.join(UNAVAILABLE)}，同时 body 留空")
        else:
            tries.append((m, "浏览器", r["url"], stamp, missing, "浏览器核对后报告"))
    return save(directory, rows, tries), len(tries) - len(rows)
