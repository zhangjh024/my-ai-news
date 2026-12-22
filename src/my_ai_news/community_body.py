"""Supplement a community post with its own text or the public article it linked to."""
from datetime import datetime, timedelta, timezone
import json
import re
from urllib.parse import urlsplit

from lxml import etree, html

from . import agent_files, article, http, items, readers, state

SCHEMA = """
CREATE TABLE IF NOT EXISTS community_bodies (
    feed TEXT NOT NULL, uid TEXT NOT NULL, base_digest TEXT NOT NULL,
    url TEXT NOT NULL, observed TEXT NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL,
    PRIMARY KEY (feed,uid,base_digest),
    FOREIGN KEY (feed,uid) REFERENCES channel_entries(feed,uid)
)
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
MAX_CHARS = 100_000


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
    if m.channel in ("hn", "reddit") and m.discussion and site in PUBLISHERS:
        return url
    return ""


def parse(m, data):
    """Never use comments as the author's claim."""
    site = _origin(m.url)
    page = html.fromstring(article.decode(data))
    if site == "news.ycombinator.com":
        canonical, = page.xpath('//link[@rel="canonical"]/@href')
        if canonical != m.url:
            raise ValueError("主帖地址不匹配")
        node, = page.xpath('//table[contains(@class,"fatitem")]//div[@class="toptext"]')
        kind = "主帖"
    elif m.channel in ("v2ex", "forum"):
        canonical, = page.xpath('//link[@rel="canonical"]/@href')
        if canonical.rstrip("/") != m.url.rstrip("/"):
            raise ValueError("主帖地址不匹配")
        title, = page.xpath("//h1")
        if items.clean(title.text_content()) != items.clean(m.title):
            raise ValueError("主帖标题发生变化")
        selector = ('//*[@id="Main"]//div[@class="cell"]/div[@class="topic_content"]'
                    if m.channel == "v2ex" else '//*[@id="post_1"]/div[@class="post"]')
        node, = page.xpath(selector)
        kind = "主帖"
    elif site == "arxiv.org" and urlsplit(m.url).path.startswith("/abs/"):
        node, = page.xpath('//blockquote[contains(@class,"abstract")]')
        kind = "摘要"
    elif site == "github.com":
        if re.fullmatch(r"/[^/]+/[^/]+/pull/\d+", urlsplit(m.url).path):
            node, = page.xpath('//*[contains(@class,"js-comment-body") and contains(@class,"markdown-body")]')[:1]
            kind = "项目说明"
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
    return kind, readers.block_text(node)


def fetch(m, client):
    if not automatic(m):
        raise ValueError("需通过浏览器核对原文")
    data = client.get(m.url, follow=False)
    try:
        return parse(m, data)
    except (UnicodeError, etree.LxmlError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise ValueError(f"无法核实正文，{exc}") from exc


def _content(text):
    if not isinstance(text, str) or not 0 < len(text.strip()) <= MAX_CHARS or "\0" in text:
        raise ValueError("正文为空或超出长度限制")
    if re.fullmatch(r"\[(?:removed|deleted|removed by reddit)\]|(?:img|dsc)[-_ ]?\d+(?:\.\w+)?|"
                    r"图片|image|video|来源|原文|source[s]?:?|https?://\S+", text.strip(), re.I):
        raise ValueError("主帖已删除、仅有链接或媒体占位符")
    return text.strip()


def store(directory, rows):
    with state.database(directory, supplement=True) as db, db:
        db.execute(SCHEMA)
        before = db.total_changes
        db.executemany("INSERT INTO community_bodies VALUES (?,?,?,?,?,?,?) "
                       "ON CONFLICT(feed,uid,base_digest) DO UPDATE SET "
                       "body=excluded.body,observed=excluded.observed "
                       "WHERE excluded.kind='即刻原文' AND excluded.body<>community_bodies.body",
                       [(m.feed, m.uid, m.digest, url, at, kind, _content(text))
                        for m, url, at, kind, text in rows])
        return db.total_changes - before


def browser_kind(m, url):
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
        if m.channel in ("reddit", "hn") and m.discussion:
            return "原文"
        if m.channel in ("forum", "v2ex", "hn") and automatic(m):
            return "主帖"
    raise ValueError("正文地址不是该条主帖或原始外链")


def import_file(directory, path, eligible):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 20_000_000:
        raise ValueError("浏览器正文文件无效")
    records = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=agent_files._unique)
    if not isinstance(records, list) or not records:
        raise ValueError("浏览器正文应为非空数组")
    seen, rows = set(), []
    for r in records:
        if not isinstance(r, dict) or set(r) != {"id", "base_digest", "url", "observed", "body"}:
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
        kind = browser_kind(m, r["url"])
        rows.append((m, r["url"], observed.isoformat(), kind, _content(r["body"])))
    return store(directory, rows)
