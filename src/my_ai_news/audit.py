"""Review category exclusions on one public feed without advancing collection."""

import re
from urllib.parse import quote

from .catalog import Source, is_changelog
from .http import Client, CollectionError
from .items import Item, clean, exclusion_reason, select
from .readers import feed_page
from .report import _safe


def check(client: Client, source: Source, phrase: str, *, whole_word: bool = False) -> str:
    if source.rule != "feed" or not (source.include or source.exclude or source.require_tags):
        raise CollectionError("仅支持有分类筛选规则的官网订阅")
    phrase = clean(phrase)
    if not phrase:
        raise CollectionError("请输入要复核的关键词")
    term = re.escape(phrase.casefold())
    # Chinese text often adjoins an English product name without spaces.
    pattern = re.compile(r"(?<!\w)" + term + r"(?!\w)" if whole_word else term, re.ASCII)
    matches = []
    logs = 0

    def inspect_entry(item: Item, description: str, body: str) -> None:
        nonlocal logs
        if is_changelog(item.title, item.url, item.tags):
            logs += 1
            return
        reason = exclusion_reason(source, item)
        if not reason:
            return
        for location, text in (("标题", item.title), ("摘录", item.summary),
                               ("订阅其余文字", description), ("订阅其余文字", body)):
            if pattern.search(text.casefold()):
                link = quote(source.reader_url(item.url), safe=":/#?&=%+,;@~-._")
                meta = " · ".join((item.date_label, reason, "、".join(item.tags) or "无分类", location))
                matches.append(f"- [{_safe(item.title)}]({link})\n  - {_safe(meta)}")
                break

    page = feed_page(source, client.get(source.feed), inspect_entry=inspect_entry)
    batch = select(source, page.items)
    mode = "按完整英文词匹配。" if whole_word else ""
    lines = [f"# {_safe(source.label)} 分类筛选复核", "",
             f"范围内的订阅条目共 {batch.scanned - logs} 条，按分类筛掉 {batch.filtered - logs} 条，"
             f"其中 {len(matches)} 条提到「{_safe(phrase)}」。",
             mode + "仅检查订阅自带的文字，按标题、摘录、其余文字的顺序标记首个匹配位置。"
             "相关性需看原文确认，结果不进入日报。", "", *matches]
    return "\n".join(lines).rstrip() + "\n"
