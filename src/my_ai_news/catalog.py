"""One catalog drives the CLI and the human-readable source list."""

from dataclasses import dataclass
from pathlib import Path
import re
import tomllib
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config/official-sites.toml"
LIST = ROOT / "docs/sources/official-sites/official-sites.md"


@dataclass(frozen=True)
class Source:
    id: str
    company: str
    name: str
    url: str
    access: str = "直接请求"
    feed: str = ""
    notes: str = ""
    rule: str = ""

    @property
    def label(self) -> str:
        return f"{self.company} · {self.name}"


def load(path: Path = CONFIG) -> list[Source]:
    with path.open("rb") as f:
        data = tomllib.load(f)
    if set(data) != {"source"} or not isinstance(data["source"], list) or not data["source"]:
        raise ValueError("需要非空的 [[source]] 清单")
    sources = []
    seen = set()
    for row in data["source"]:
        try:
            source = Source(**row)
        except TypeError as exc:
            raise ValueError(f"信源配置字段错误：{exc}") from exc
        if not all(isinstance(v, str) and v.strip() for v in row.values()):
            raise ValueError(f"字段值无效：{source.id}")
        if not re.fullmatch(r"[a-z0-9-]+", source.id) or source.id in seen:
            raise ValueError(f"信源 ID 无效或重复：{source.id}")
        for url in (source.url, source.feed):
            if url:
                parts = urlsplit(url)
                if parts.scheme != "https" or not parts.hostname or parts.username is not None:
                    raise ValueError(f"需要公开 HTTPS 地址：{source.id}")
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
        access = s.access + (f"；RSS：{s.feed}" if s.feed else "")
        cells = [s.name, s.url, access, s.notes]
        lines.append("|" + "".join(" " + (c.replace("|", r"\|") + " " if c else "") + "|" for c in cells))
    return "\n".join(lines) + "\n"
