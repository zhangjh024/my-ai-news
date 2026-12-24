"""Cross-check the skills.sh Trending page without visiting or installing skills."""

from collections import Counter
from datetime import datetime, timezone
import re
from urllib.parse import urljoin

from lxml import etree, html

from .http import Client, CollectionError
from .readers import next_data, text
from .report import _safe

URL = "https://www.skills.sh/trending"


def _validate(items):
    seen = set()
    previous = None
    for item in items:
        source, slug, name = item["source"], item["skillId"], item["name"]
        count = item["installs"]
        if (not all(isinstance(s, str) and s.strip() for s in (source, slug, name))
                or not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)?", source, re.ASCII)
                or not re.fullmatch(r"[\w.-]+", slug, re.ASCII)
                or {".", ".."}.intersection([*source.split("/"), slug])
                or type(count) is not int or count < 0 or "change" in item):
            raise CollectionError("技能来源、标识或安装读数异常")
        key = source.casefold(), slug
        if key in seen or (previous is not None and count > previous):
            raise CollectionError("技能标识重复或榜单读数未按降序排列")
        seen.add(key)
        previous = count


def _agrees(label: str, count: int) -> bool:
    if label.isdecimal():
        return int(label) == count
    # Cards show one decimal place, the page data holds an integer.
    match = re.fullmatch(r"([0-9]+)\.([0-9])([KM])", label)
    if not match:
        return False
    step = 100 if match[3] == "K" else 100_000
    return abs(int(match[1] + match[2]) * step - count) <= step // 2


def _cards(page, items):
    anchors = page.xpath('//main//a[.//h3 and .//p]')
    if not anchors:
        raise CollectionError("技能榜没有可核对的卡片")
    group = anchors[0].getparent().getparent()
    shown = {}
    offset = 0
    for row in group:
        links = row.xpath("./a")
        if not links:
            button, = row.xpath('./div[@role="button"]')
            label, source, *_ = map(text, button.xpath(".//span"))
            match = re.fullmatch(r"\+([1-9][0-9]*) more from", label)
            if not match or offset not in shown or source != items[offset - 1]["source"]:
                raise CollectionError("技能榜折叠提示没有对应的来源")
            end = offset + int(match[1])
            if end > len(items) or any(i["source"] != source for i in items[offset:end]):
                raise CollectionError("技能榜折叠数量或范围与页面列表不一致")
            offset = end
            continue
        link, = links
        item = items[offset]
        offset += 1
        name, = link.xpath(".//h3")
        source, = link.xpath(".//p")
        prefix = "/" if "/" in item["source"] else "/site/"
        href = link.get("href")
        if (text(link[0]) != str(offset) or text(name) != item["name"]
                or text(source) != item["source"]
                or href != prefix + item["source"] + "/" + item["skillId"]
                or not _agrees(text(link[-1]), item["installs"])):
            raise CollectionError(f"技能榜第 {offset} 名与页面列表不一致")
        shown[offset] = urljoin(URL, href)
    if len(shown) != len(anchors):
        raise CollectionError("技能榜有未经核对的卡片")
    return shown, offset


def listing(client: Client) -> tuple[list[dict], dict[int, str], int]:
    data = client.get(URL)
    try:
        page = html.fromstring(data.decode("utf-8"))
        if page.xpath('//link[@rel="canonical"]/@href') != [URL]:
            raise CollectionError("没有读到 skills.sh Trending 榜单")
        items, = next_data(page, "initialSkills")
        if not isinstance(items, list) or not items:
            raise CollectionError("技能榜未返回条目")
        _validate(items)
        shown, through = _cards(page, items)
        return items, shown, through
    except (etree.LxmlError, ValueError, KeyError, TypeError, IndexError, RecursionError) as exc:
        raise CollectionError("技能榜结构变化，无法核实条目和名次") from exc


def check(client: Client, name: str | None = None) -> str:
    if name is not None and not name.strip():
        raise CollectionError("请指定要核对的技能名称")
    items, shown, through = listing(client)
    observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
    names = Counter(i["name"].casefold() for i in items)
    lines = ["# skills.sh Trending 核对", "",
             f"[公开榜单]({URL}) · {observed}", "",
             f"页面所带列表共 {len(items)} 项。初始网页显示 {len(shown)} 项，折叠 {through - len(shown)} 项，"
             f"其余 {len(items) - through} 项只在列表中读到。{sum(n > 1 for n in names.values())} 个名称重复。",
             "", "名次按本次列表顺序，折叠项只核对了来源与数量。统计窗口、安装量真实性及包的归属仍需核实。", "",
             f"## 名称匹配 · {_safe(name)}" if name else "## 列表前十项", "",
             "| 名次 | 技能 | 页面所标来源 | 安装读数 | 核对范围 |", "|---:|---|---|---:|---|"]
    for rank, item in enumerate(items, 1):
        if name and item["name"].casefold() != name.strip().casefold():
            continue
        if not name and rank > 10:
            break
        label = _safe(item["name"])
        if rank in shown:
            label = f"[{label}]({shown[rank]})"
        scope = "卡片" if rank in shown else "折叠" if rank <= through else "仅列表"
        origin = "仓库" if "/" in item["source"] else "网站"
        lines.append(f"| {rank} | {label} | {origin} · {_safe(item['source'])} | {item['installs']} | {scope} |")
    if name and name.strip().casefold() not in names:
        lines.extend(["", "本次页面所带列表未找到同名技能，不能据此判断是否下榜。"])
    return "\n".join(lines) + "\n"
