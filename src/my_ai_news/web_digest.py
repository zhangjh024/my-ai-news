"""A stand-alone copy of daily selections. No scripts, remote assets, user settings or full articles."""
from datetime import date
from html import escape
import re
from urllib.parse import parse_qsl, urlsplit

from .events import utc_time
from .http import CollectionError
from .items import canonical


def article_url(url):
    """Carry over specific HTTPS links. Leave unknown query strings and local destinations behind."""
    try:
        p = urlsplit(canonical(url))
        host = p.hostname
        if (p.scheme != "https" or not host or p.port not in (None, 443) or "\\" in url
                or any(mark in p.fragment for mark in "=?&")
                or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", host)
                or host.endswith((".localhost", ".local", ".internal", ".lan"))):
            return ""
        keys = {name for name, _ in parse_qsl(p.query, keep_blank_values=True)}
        allowed = {"mp.weixin.qq.com": {"__biz", "idx", "mid", "sn"}, "news.ycombinator.com": {"id"}}
        if keys - allowed.get(host, set()):
            if keys <= {"referrer", "mod"} or (host == "x.com" and keys <= {"a", "s", "t"}):
                p = p._replace(query="")
            else:
                return ""
        # Preserve significant trailing slashes on the article itself.
        return p._replace(path=urlsplit(url).path).geturl()
    except (CollectionError, ValueError):
        return ""


def source_date(channel, published, collected_day):
    """Date on the lead source. An event can arrive before its main source or well after it."""
    if not published:
        return ""
    try:
        stamp = utc_time(published)
        day = stamp.astimezone().date() if stamp else date.fromisoformat(published)
    except (ValueError, TypeError, OverflowError):
        return ""
    action = {"producthunt": "上榜", "papers": "论文日期", "hn": "HN 发帖",
              "x": "发帖", "reddit": "发帖", "linuxdo": "发帖"}.get(channel, "发布")
    fmt = "%m/%d" if day.isoformat()[:4] == collected_day[:4] else "%Y/%m/%d"
    return f"{action} {day.strftime(fmt)}"


def _sources(cards):
    sources = []
    seen = set()
    for card in cards:
        url = article_url(card.url)
        label = escape(card.origin or card.place)
        if url:
            key = canonical(url)
            if key in seen:
                continue
            seen.add(key)
            site = urlsplit(url).hostname.removeprefix("www.")
            if site == "github.com":
                label = "GitHub · " + escape(urlsplit(url).path.strip("/"))
            if sources:
                label += "　" + escape(card.title)
            label = f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer">{label} ↗</a>'
        sources.append(label)
    first, *others = sources
    if not others:
        return first
    return first + f'<details><summary>另有 {len(others)} 个出处</summary>{"".join(others)}</details>'


def _issue(library, day, picks, prefix=""):
    links, stories = [], []
    for n, row in enumerate(picks, 1):
        title, summary = escape(row["title"]), escape(row["summary"])
        cards = library.told[row["id"]].story.cards
        links.append(f'<li><a href="#{prefix}s{n}"><b>{n:02}</b><span>{title}</span></a></li>')
        phase = " · 待合并" if row["pending"] else ""
        if when := source_date(row.get("channel"), row.get("published"), day):
            phase += " · 主出处 · " + when
        also = ""
        if review := row.get("later_review"):
            also += f'<p>概括后复核 · {escape(review["origin"])}　{escape(review["summary"])}</p>'
        for other in row.get("also", ()):
            label = "相关进展" if other.get("related") else "另见"
            also += f'<p>{label}　{escape(other["title"])}</p>'
            if other.get("summary"):
                also += f'<p>{escape(other["summary"])}</p>'
            also += f'<footer>{_sources(library.told[other["id"]].story.cards)}</footer>'
        if prior := row.get("earlier"):
            also += f'<p>前情 {escape(prior["collected_day"])}　{escape(prior["title"])}</p>'
            also += f'<footer>{_sources(library.told[prior["id"]].story.cards)}</footer>'
        stories.append(f'''<article id="{prefix}s{n}">
<small>{n:02}　{escape(row["places"][0])}{phase}</small>
<h2>{title}</h2><p>{summary}</p>
<footer>{_sources(cards)}</footer>{also}
<a class="up" href="#{prefix or 'start'}">回到目录 ↑</a>
</article>''')
    return f'<nav aria-label="精选目录"><ol>{"".join(links)}</ol></nav>', "".join(stories)


def _document(title, caption, body, style=""):
    return f'''<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{escape(title)} · My AI News</title><style>{_CSS}{style}</style>
</head><body><main id="start">
<header><strong>My AI News</strong><span>{escape(caption)}</span></header>
{body}
</main></body></html>'''.encode()


def render(library, day, picks):
    if not picks:
        raise ValueError("这一天还没有精选")
    index, articles = _issue(library, day, picks)
    return _document(day + " 精选", day + " 入库", f'''<h1>每日精选 <small>{len(picks)} 件</small></h1>
{index}
<p class="note">按首次入库日整理，保留保存时的摘要与出处。正文链接需联网。</p>
{articles}''')


def render_week(library, issues):
    """Every calendar date has a slot. Never substitute a preview from a different day."""
    headings, chapters = [], []
    total = 0
    for stamp, picks in reversed(issues):
        d = date.fromisoformat(stamp)
        day, label = d.isoformat(), d.strftime("%m/%d")
        if not picks:
            headings.append(f'<li class="note"><b>{label}</b><span>当日暂无精选</span></li>')
            continue
        total += len(picks)
        prefix = "d" + day
        index, articles = _issue(library, day, picks, prefix)
        first = escape(picks[0]["title"])
        headings.append(f'''<li><a href="#{prefix}" aria-label="{day} 全部精选"><b>{label}</b></a>
<a href="#{prefix}s1"><span>{first}</span></a></li>''')
        chapters.append(f'''<section id="{prefix}">
<header><h2>{day} <small>{len(picks)} 件</small></h2><a href="#start">七天目录 ↑</a></header>
{index}{articles}</section>''')
    if not total:
        raise ValueError("这七天还没有精选")
    span = f"{issues[0][0]} 至 {issues[-1][0]}"
    return _document(span + " 七天精选", "按入库日整理", f'''<h1>七天精选 <small>{total} 件</small></h1>
<p class="intro">{escape(span)}　点日期看当天精选，点标题看头条。</p>
<nav aria-label="七天目录" class="week"><ol>{"".join(headings)}</ol></nav>
<p class="note">各日最多十件。内容以保存时为准。打开原文需联网。</p>
{"".join(chapters)}''', _WEEK)


_WEEK = """
.week li { display: grid; grid-template-columns: 3.3rem 1fr; gap: .65rem; align-items: baseline }
.week li.note { margin: 0; padding: .82rem 0 }
.week b { padding-bottom: .08rem; border-bottom: 1px solid var(--accent) }
.intro { color: var(--sub); font-size: .88rem; margin: 0 0 1.1rem }
section { scroll-margin-top: 1rem; padding-bottom: 1rem }
section header { border: 0; flex-wrap: wrap; align-items: center; padding: 1rem 0 .6rem }
section header a { font-size: .85rem }
@media print { section + section { break-before: page } section header a { display: none } }
"""


_CSS = """
:root { color-scheme: light dark; --paper: #fcfbf7; --ink: #192629; --sub: #586766;
  --accent: #006b59; --line: #d8dfdc; --stripe: #edf4ee }
@media (prefers-color-scheme: dark) {
  :root { --paper: #131918; --ink: #ebf1ef; --sub: #adbdb9; --accent: #80dec9; --line: #35413d; --stripe: #23322d }
}
* { box-sizing: border-box }
body { margin: 0; background: var(--paper); color: var(--ink); font: 16px/1.8 system-ui, sans-serif; overflow-wrap: anywhere }
main { max-width: 52rem; margin: auto; padding: 1.5rem clamp(1rem,4vw,2.8rem) 4rem }
header, h1, nav a { display: flex; gap: 1rem; align-items: baseline }
header { justify-content: space-between; border-bottom: 2px solid var(--ink); padding-bottom: .6rem }
strong { font-size: 1.13rem; letter-spacing: -.025em }
small, b { color: var(--accent); font: 600 .88rem/1.5 ui-monospace, monospace }
header span, .note, .up { color: var(--sub); font-size: .85rem }
h1 { font-size: 1.8rem; margin: 1rem 0 .5rem }
h2 { font-size: clamp(1.18rem,3vw,1.55rem); line-height: 1.5; margin: .5rem 0 }
ol { padding: 0; list-style: none; margin: 0 }
li, article { border-top: 1px solid var(--line) }
a { color: var(--accent); text-decoration: none; text-underline-offset: .2em }
a:hover, a:focus-visible { text-decoration: underline }
nav a { padding: .77rem 0; color: inherit; font-weight: 540; line-height: 1.5 }
nav b { flex: none }
nav a:hover { color: var(--accent) }
article { position: relative; padding: 1.6rem 0 2rem; scroll-margin-top: .5rem }
article small { display: inline-block; max-width: calc(100% - 5.5rem); vertical-align: top }
article:target small { background: var(--stripe); box-shadow: 0 0 0 .3rem var(--stripe) }
article p { margin: .8rem 0 }
footer { font-size: .9rem; line-height: 1.6 }
footer a { display: block; padding: .5rem 0 }
details a { border-top: 1px solid var(--line) }
summary { cursor: pointer; padding: .5rem 0; color: var(--sub) }
.up { position: absolute; top: 1.65rem; right: 0 }
.note { margin: 1rem 0 2rem }
@media print {
  :root { color-scheme: light; --ink: #101616; --accent: #175d53; --paper: white; --sub: #333; --line: #ccc }
  nav, .up { display: none }
  main { padding: 0 }
  article { break-inside: avoid }
}
"""
