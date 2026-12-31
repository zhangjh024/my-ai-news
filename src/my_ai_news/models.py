"""Check a small public sample of the Hugging Face trending model tree.

The first page is also returned whole, as listed, so that one reading can later be compared with the next.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re

from lxml import etree, html

from .http import Client, CollectionError, Restricted
from .readers import text

_SITE = "https://huggingface.co"
LIST = _SITE + "/models?sort=trending"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*")


def is_card(name: str, url: str) -> bool:
    return bool(_ID.fullmatch(name)) and url == _SITE + "/" + name


def _public(model: dict) -> None:
    if model.get("private") is not False or model.get("gated") is not False:
        raise Restricted("所选模型受限或公开状态没能核实，已停止")


@dataclass(frozen=True)
class Listed:
    """One row of the trending page as the page itself gives it. Nothing here is checked on the model's own page."""
    rank: int
    name: str
    likes: int | None = None
    downloads: int | None = None
    modified: str = ""
    task: str = ""
    gated: bool = False

    def numbers(self) -> dict:
        """What a later reading is compared with. An empty field is left out, never guessed."""
        found = dict(likes=self.likes, downloads=self.downloads, modified=self.modified, task=self.task)
        return {key: value for key, value in found.items() if value not in (None, "")} | (
            {"gated": True} if self.gated else {})


def _count(value) -> int | None:
    return value if type(value) is int and 0 <= value < 2**63 else None


def _moment(value) -> str:
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        return ""
    return stamp.astimezone(timezone.utc).isoformat(timespec="seconds") if stamp.tzinfo else ""


def _listing(data: bytes, ranks: list[int]) -> tuple[list[Listed], list[tuple[int, str]]]:
    page = html.fromstring(data.decode("utf-8"))
    section, = page.xpath('//*[@data-target="ModelList"]')
    listing = json.loads(section.get("data-props"))["initialValues"]
    rows = listing["models"]
    cards = section.xpath(".//article")
    if (listing["sortBy"] != "trending" or listing["pageIndex"] != 0 or listing["searchQuery"]
            or any(listing["activeFilters"].values()) or not cards
            or len(cards) != len(rows) or len(cards) != listing["numItemsPerPage"]):
        raise CollectionError("热门模型首页排序、筛选或条数不符")
    seen = set()
    for card, row in zip(cards, rows):
        name = row["id"]
        heading, = card.xpath(".//h4")
        if (not _ID.fullmatch(name) or name in seen or text(heading) != name
                or card.xpath(".//a/@href") != ["/" + name]):
            raise CollectionError("榜单卡片与模型编号不符或重复")
        seen.add(name)
    if max(ranks) > len(rows):
        raise CollectionError("所选名次不在当前首页")
    for rank in ranks:
        _public(rows[rank - 1])
    # Rows that were not chosen may be gated. They are only listed, with that said, and never opened.
    listed = [Listed(rank, row["id"], _count(row.get("likes")), _count(row.get("downloads")),
                     _moment(row.get("lastModified")),
                     " ".join(row["pipeline_tag"].split())[:60] if isinstance(row.get("pipeline_tag"), str) else "",
                     row.get("gated") is not False)
              for rank, row in enumerate(rows, 1)]
    return listed, [(rank, rows[rank - 1]["id"]) for rank in sorted(ranks)]


def _relation(data: bytes, name: str) -> tuple[str, str]:
    page = html.fromstring(data.decode("utf-8"))
    props, = page.xpath('//*[@data-target="ModelHeader"]/@data-props')
    model = json.loads(props)["model"]
    _public(model)
    if model["id"] != name or page.xpath('//link[@rel="canonical"]/@href') != [_SITE + "/" + name]:
        raise CollectionError("模型详情页与所选榜单条目不符")
    # Other parts of the card can mention quantization or list downstream
    # variants. Only the incoming edge in this model's tree counts.
    headings = [h for h in page.xpath("//h2") if text(h) == "Model tree for " + name]
    if len(headings) == 1:
        rows = headings[0].xpath("following-sibling::*[1][self::div]/div")
        if len(rows) >= 2 and text(rows[0]).startswith("Base model "):
            parent = text(rows[0]).removeprefix("Base model ")
            if (_ID.fullmatch(parent) and parent != name
                    and rows[0].xpath(".//a/@href") == ["/" + parent]):
                tags = {t for t in model["tags"] if t.startswith("base_model:")}
                for label, kind in (("Quantized", "quantized"), ("Adapter", "adapter")):
                    edge = f"base_model:{kind}:{parent}"
                    if (tags == {"base_model:" + parent, edge}
                            and rows[1].xpath(".//a/@href") == ["/models?other=" + edge]
                            and re.fullmatch(label + r" \([0-9,]+\) this model", text(rows[1]))):
                        if kind == "quantized" and model.get("isQuantized") is True:
                            return parent, "量化版"
                        if kind == "adapter":
                            return name, f"适配器，基座为 `{parent}`，单列复核"
    return name, "未确认其为量化版"


@dataclass(frozen=True)
class Model:
    rank: int
    name: str
    url: str
    group: str
    relation: str


def reading(client: Client, ranks: list[int]) -> tuple[list[Listed], list[Model]]:
    """The whole first page as listed, and the chosen ranks checked on their own pages.

    Listing every row costs no request beyond the page that is read anyway.
    """
    if not 1 <= len(ranks) <= 3 or len(set(ranks)) != len(ranks) or min(ranks) < 1:
        raise CollectionError("每次指定首页中 1 至 3 个不重复的正整数名次")
    results = []
    try:
        listed, selected = _listing(client.get(LIST), ranks)
        for rank, name in selected:
            address = _SITE + "/" + name
            key, label = _relation(client.get(address), name)
            results.append(Model(rank, name, address, key, label))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, etree.LxmlError) as exc:
        raise CollectionError("热门模型的榜单或详情结构异常，没能核实") from exc
    return listed, results


def sample(client: Client, ranks: list[int]) -> list[Model]:
    return reading(client, ranks)[1]


def check(client: Client, ranks: list[int]) -> str:
    selected = sample(client, ranks)
    observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
    groups = {}
    for m in selected:
        groups.setdefault(m.group, []).append(f"- 第 {m.rank} 名 · [`{m.name}`]({m.url}) · {m.relation}")
    lines = ["# Hugging Face 热门模型抽查", "",
             f"[榜单首页]({LIST}) · {observed}，抽查 {len(selected)} 项，按明确的量化关系列为 {len(groups)} 组。",
             "", "仅核对所选名次的公开模型页。分组依据是页面提供的关系，未独立验证权重或原模型归属。"]
    for name, items in groups.items():
        lines.extend(["", f"## `{name}`", "", *items])
    return "\n".join(lines) + "\n"
