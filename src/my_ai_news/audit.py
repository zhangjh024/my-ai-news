"""Review category exclusions on one public feed without advancing collection."""

from datetime import date
import re
from urllib.parse import quote

from .catalog import Source, is_changelog
from .http import Client, CollectionError
from .items import Item, clean, exclusion_reason, select
from .readers import feed_page
from .report import _published_day, _safe


def check(client: Client, source: Source, phrase: str | None = None, *, whole_word: bool = False,
          published_on: date | None = None) -> str:
    if source.rule != "feed" or not (source.include or source.exclude or source.require_tags):
        raise CollectionError("仅支持有分类筛选规则的官网订阅")
    pattern = None
    if phrase is not None or whole_word or published_on is None:
        phrase = clean(phrase)
        if not phrase:
            raise CollectionError("请输入要复核的关键词")
        term = re.escape(phrase.casefold())
        # Chinese text often adjoins an English product name without spaces.
        pattern = re.compile(r"(?<!\w)" + term + r"(?!\w)" if whole_word else term, re.ASCII)
    matches = []
    scanned = filtered = undated = 0

    def inspect_entry(item: Item, description: str, body: str) -> None:
        nonlocal scanned, filtered, undated
        if is_changelog(item.title, item.url, item.tags):
            return
        if published_on:
            day = _published_day(item.published)
            if not day:
                undated += 1
            if day != published_on.isoformat():
                return
        scanned += 1
        reason = exclusion_reason(source, item)
        if not reason:
            return
        filtered += 1
        fields = [item.date_label, reason, "、".join(item.tags) or "无分类"]
        if pattern:
            for location, text in (("标题", item.title), ("摘录", item.summary),
                                   ("订阅其余文字", description), ("订阅其余文字", body)):
                if pattern.search(text.casefold()):
                    fields.append(location)
                    break
            else:
                return
        link = quote(source.reader_url(item.url), safe=":/#?&=%+,;@~-._")
        matches.append(f"- [{_safe(item.title)}]({link})\n  - {_safe(' · '.join(fields))}")

    page = feed_page(source, client.get(source.feed), inspect_entry=inspect_entry)
    select(source, page.items)  # Validate the whole page, including categories outside the requested day.
    scope = f"当前订阅页标注发布于 {published_on} 的条目" if published_on else "范围内的订阅条目"
    hits = f"，其中 {len(matches)} 条提到「{_safe(phrase)}」" if pattern else ""
    lines = [f"# {_safe(source.label)} 分类筛选复核", "",
             f"{scope}共 {scanned} 条，按分类筛掉 {filtered} 条{hits}。"]
    if published_on:
        lines.append(f"带时区的发布时间按 UTC 计日。当前页另有 {undated} 条没能核实发布日期，"
                     "未计入当天。当前页不一定覆盖全天。")
    if pattern:
        mode = "按完整英文词匹配。" if whole_word else ""
        lines.append(mode + "仅检查订阅自带的文字，按标题、摘录、其余文字的顺序标记首个匹配位置。")
    lines.extend(["相关性需看原文确认，结果不进入日报。", "", *matches])
    return "\n".join(lines).rstrip() + "\n"
