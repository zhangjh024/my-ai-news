"""One catalog drives the CLI and the human-readable source list."""

from dataclasses import dataclass
import json
from pathlib import Path
import re
import tomllib
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config/official-sites.toml"
LIST = ROOT / "docs/sources/official-sites/official-sites.md"

# Historical databases retain IDs, not the former source names. Never reuse
# these IDs for a new listing or its history would inherit old checkpoints.
RETIRED_LOGS = frozenset({
    "openai-changelog", "chatgpt-releases", "openai-api", "claude-changelog",
    "claude-platform", "claude-code", "gemini-api", "google-enterprise",
    "gemini-apps", "antigravity-changelog", "deepseek-changelog", "muse-code",
    "grok-releases", "grok-api", "cursor-changelog",
})
_LOG_NAME = re.compile(r"(?<![a-z])(?:change[\s_-]*logs?|release[\s_-]+notes?)(?![a-z])"
                       r"|更新日志|变更日志|版本说明|发布说明", re.I)


def titled(feed: str) -> bool:
    """Whether a title can label an entry as a change log. A paper only mentions one, and a post on X has no title."""
    return feed != "papers" and not feed.startswith("x/")


def is_changelog(title: str, url: str, tags=()) -> bool:
    """Explicit labels and log routes only. A version number is not a log."""
    if _LOG_NAME.search(title) or any(_LOG_NAME.fullmatch(tag.strip()) for tag in tags):
        return True
    parts = urlsplit(url)
    path = unquote(parts.path).casefold().strip("/")
    if parts.hostname == "platform.claude.com" and re.match(
            r"docs/[^/]+/release-notes/system-prompts(?:/|$)", path):
        return False
    if parts.hostname == "api-docs.deepseek.com" and path in ("updates", "zh-cn/updates"):
        return True
    segments = path.split("/")
    return any(_LOG_NAME.fullmatch(segment) for segment in segments) or bool(
        _LOG_NAME.search(segments[-1]))


@dataclass(frozen=True)
class Selectors:
    rows: str
    title: str
    href: str = ""
    date: str = ""
    summary: str = ""
    tags: str = ""
    next: str = ""
    prefix: str = ""
    uid: str = ""
    current_page: str = ""  # When present, next names a page number for ?page=N.


@dataclass(frozen=True)
class Source:
    id: str
    company: str
    name: str
    url: str
    access: str = "直接请求"
    feed: str = ""
    listing_url: str = ""
    browser_section: str = ""
    notes: str = ""
    rule: str = ""
    article_lead: str = ""
    lead_feed: str = ""  # Enrich existing cards only. Never a listing or a pagination source.
    deferred: str = ""
    prefer_https: bool = False
    track_details: bool = False
    require_tags: bool = False
    review_only: bool = False
    exclude: tuple[str, ...] = ()
    include: tuple[str, ...] = ()
    include_words: tuple[str, ...] = ()  # Also keep entries without an included tag that mention these.
    selectors: Selectors | None = None
    keep_feed_body: bool = False

    @property
    def label(self) -> str:
        return f"{self.company} · {self.name}"

    @property
    def filters(self) -> str:
        """Recorded with each check, so that relaxed rules do not turn old articles into news."""
        return json.dumps([self.require_tags, *map(sorted, (self.include, self.include_words, self.exclude))],
                          ensure_ascii=False)

    def reader_url(self, url: str) -> str:
        """Only upgrade links on a verified site, leaving stored IDs untouched."""
        if (self.prefer_https and url.startswith("http://")
                and urlsplit(url).netloc == urlsplit(self.url).netloc):
            return url.replace("http:", "https:", 1)
        return url


def load(path: Path = CONFIG) -> list[Source]:
    with path.open("rb") as f:
        data = tomllib.load(f)
    if set(data) != {"source"} or not isinstance(data["source"], list) or not data["source"]:
        raise ValueError("需要非空的 [[source]] 清单")
    sources = []
    seen = set()
    for row in data["source"]:
        if not isinstance(row, dict):
            raise ValueError("信源条目必须是表")
        for key in ("include", "exclude", "include_words"):
            if key in row:
                if not isinstance(row[key], list) or not all(isinstance(x, str) and x.strip() for x in row[key]):
                    raise ValueError(f"{key} 需要标签列表")
                row[key] = tuple(row[key])
        try:
            if "selectors" in row:
                if not isinstance(row["selectors"], dict) or not all(
                    isinstance(v, str) and v.strip() for v in row["selectors"].values()
                ):
                    raise ValueError("选择器需要非空表达式")
                row["selectors"] = Selectors(**row["selectors"])
            source = Source(**row)
        except TypeError as exc:
            raise ValueError(f"信源配置字段错误：{exc}") from exc
        flags = {"require_tags", "review_only", "prefer_https", "track_details", "keep_feed_body"}
        if not all(isinstance(v, str) and v.strip() for k, v in row.items()
                   if k not in flags | {"include", "exclude", "include_words", "selectors"}):
            raise ValueError(f"字段值无效：{source.id}")
        if not all(isinstance(getattr(source, name), bool) for name in flags):
            raise ValueError(f"布尔配置无效：{source.id}")
        if source.rule and source.deferred:
            raise ValueError(f"不能同时启用和暂缓：{source.id}")
        if source.include_words and not source.include:
            raise ValueError(f"关键词只能补充指定分类：{source.id}")
        if source.track_details and source.rule != "feed":
            raise ValueError(f"正文比对需要订阅：{source.id}")
        if source.keep_feed_body and (source.rule != "feed" or
                                      urlsplit(source.feed).netloc != urlsplit(source.url).netloc):
            raise ValueError(f"保留文章正文需要同站的订阅：{source.id}")
        if source.lead_feed and (source.rule != "html" or source.feed or
                                 urlsplit(source.lead_feed).netloc != urlsplit(source.url).netloc):
            raise ValueError(f"补导语的订阅必须与网页同站，不能用作采集入口：{source.id}")
        if source.article_lead and (source.article_lead not in ("google-research", "claude-articles") or
                                    source.rule != "feed" or
                                    urlsplit(source.feed).netloc != urlsplit(source.url).netloc):
            raise ValueError(f"文章导语需要同站的博客订阅：{source.id}")
        listings = ("html", "openai-signals", "cursor-blog", "anchored-log")
        if (source.rule in listings) != bool(source.selectors):
            raise ValueError(f"HTML 规则需要选择器：{source.id}")
        if source.rule in listings and not source.selectors.href:
            raise ValueError(f"HTML 规则缺少文章链接：{source.id}")
        if source.selectors and source.selectors.current_page and not source.selectors.next:
            raise ValueError(f"页码规则需要下一页选择器：{source.id}")
        if source.listing_url and (source.rule != "html" or
                                   urlsplit(source.listing_url).netloc != urlsplit(source.url).netloc):
            raise ValueError(f"需要同站的列表页：{source.id}")
        if source.browser_section and (source.rule != "html" or
                                       not re.fullmatch(r"[a-z][a-z0-9-]+", source.browser_section)):
            raise ValueError(f"需要动态栏目的 HTML 标签名：{source.id}")
        if (source.rule not in ("", "feed", "anthropic", *listings, "prompts",
                                "meta-research", "meta-blog", "openai-library")
                or (source.rule == "feed" and not source.feed)):
            raise ValueError(f"采集规则或订阅地址无效：{source.id}")
        if not re.fullmatch(r"[a-z0-9-]+", source.id) or source.id in seen:
            raise ValueError(f"信源 ID 无效或重复：{source.id}")
        if source.id in RETIRED_LOGS:
            raise ValueError(f"已停收的更新日志标识不能复用：{source.id}")
        for url in (source.url, source.feed, source.listing_url, source.lead_feed):
            if not isinstance(url, str):
                raise ValueError(f"缺少订阅地址：{source.id}")
            if url:
                parts = urlsplit(url)
                if parts.scheme != "https" or not parts.hostname or parts.username is not None:
                    raise ValueError(f"需要公开 HTTPS 地址：{source.id}")
                if is_changelog(source.name, url):
                    raise ValueError(f"官网不收更新日志和版本说明：{source.id}")
        seen.add(source.id)
        sources.append(source)
    return sources


def markdown(sources: list[Source]) -> str:
    lines = ["# 官网"]
    company = None
    for s in sources:
        if company != s.company:
            company = s.company
            lines.extend(["", f"## {company}", "",
                          "| 名称 | 地址 | 获取方式 | 备注 |", "|---|---|---|---|"])
        access = s.deferred or s.access
        if s.feed:
            access += ("；RSS（未核实）：" if s.deferred else "；RSS：") + s.feed
        cells = [s.name, s.url, access, s.notes]
        lines.append("|" + "".join(" " + (c.replace("|", r"\|") + " " if c else "") + "|" for c in cells))
    return "\n".join(lines) + "\n"
