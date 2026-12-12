"""One catalog drives the CLI and the human-readable source list."""

from dataclasses import dataclass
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
    details: str = ""  # Full change descriptions for comparison, never stored.
    tabs: str = ""  # Tab controls for independent lists within one page.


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
    deferred: str = ""
    identity: str = "auto"
    version_archive: str = ""
    prefer_https: bool = False
    dated_sections: bool = False
    track_details: bool = False
    require_tags: bool = False
    review_only: bool = False
    exclude: tuple[str, ...] = ()
    include: tuple[str, ...] = ()
    selectors: Selectors | None = None
    channels: dict[str, str] | None = None

    @property
    def label(self) -> str:
        return f"{self.company} · {self.name}"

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
        for key in ("include", "exclude"):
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
        flags = {"require_tags", "review_only", "prefer_https", "dated_sections", "track_details"}
        if not all(isinstance(v, str) and v.strip() for k, v in row.items()
                   if k not in flags | {"include", "exclude", "selectors", "channels"}):
            raise ValueError(f"字段值无效：{source.id}")
        if (not all(isinstance(getattr(source, name), bool) for name in flags)
                or source.identity not in ("version", "auto")):
            raise ValueError(f"分类或标识配置无效：{source.id}")
        if source.rule and source.deferred:
            raise ValueError(f"不能同时启用和暂缓：{source.id}")
        if source.dated_sections and source.rule != "feed":
            raise ValueError(f"日期小节需要订阅：{source.id}")
        if source.track_details and source.rule not in ("feed", "channels"):
            raise ValueError(f"更新说明需要订阅：{source.id}")
        if source.version_archive and (source.version_archive != "mintlify" or
                                       source.rule != "feed" or source.identity != "version" or
                                       urlsplit(source.url).netloc != urlsplit(source.feed).netloc):
            raise ValueError(f"版本历史需要同站的版本订阅：{source.id}")
        listings = ("html", "openai-signals", "cursor-blog", "anchored-log")
        if (source.rule in (*listings, "daily")) != bool(source.selectors):
            raise ValueError(f"HTML 规则需要选择器：{source.id}")
        if source.rule in listings and not source.selectors.href:
            raise ValueError(f"HTML 规则缺少文章链接：{source.id}")
        if source.selectors and source.selectors.current_page and not source.selectors.next:
            raise ValueError(f"页码规则需要下一页选择器：{source.id}")
        if source.selectors and source.selectors.details and (
                source.rule != "html" or source.identity == "version" or not source.selectors.summary):
            raise ValueError(f"变更明细需要带摘要的网页列表：{source.id}")
        if source.selectors and source.selectors.tabs and (
                source.rule != "html" or source.selectors.next or source.browser_section):
            raise ValueError(f"分栏核对需要单页的静态列表：{source.id}")
        if source.listing_url and (source.rule != "html" or
                                   urlsplit(source.listing_url).netloc != urlsplit(source.url).netloc):
            raise ValueError(f"需要同站的列表页：{source.id}")
        if source.browser_section and (source.rule != "html" or
                                       not re.fullmatch(r"[a-z][a-z0-9-]+", source.browser_section)):
            raise ValueError(f"需要动态栏目的 HTML 标签名：{source.id}")
        if source.rule == "daily" and not source.selectors.date:
            raise ValueError(f"更新日志缺少分组日期：{source.id}")
        if (source.channels is not None and not isinstance(source.channels, dict)
                or (source.rule == "channels") != bool(source.channels)):
            raise ValueError(f"产品订阅配置无效：{source.id}")
        if (source.rule not in ("", "feed", "channels", "anthropic", *listings, "daily",
                                "gemini-log", "prompts", "meta-research", "meta-blog",
                                "openai-library")
                or (source.rule == "feed" and not source.feed)):
            raise ValueError(f"采集规则或订阅地址无效：{source.id}")
        if not re.fullmatch(r"[a-z0-9-]+", source.id) or source.id in seen:
            raise ValueError(f"信源 ID 无效或重复：{source.id}")
        if source.id in RETIRED_LOGS:
            raise ValueError(f"已停收的更新日志标识不能复用：{source.id}")
        for url in (source.url, source.feed, source.listing_url, *(source.channels or {}).values()):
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
