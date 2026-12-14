"""Read the visible Terminal-Bench leaderboard, without fetching linked projects."""

from datetime import datetime, timezone
import re

from lxml import etree, html

from .http import Client, CollectionError
from .readers import text
from .report import _safe

URL = "https://www.tbench.ai/"
_COLUMNS = ("RANK", "MODEL", "AGENT", "RESOLUTION RATE", "RELEASE DATE")
_RATE = re.compile(r"(\d+(?:\.\d+)?)%\s*±\s*(\d+(?:\.\d+)?)%")


def _rows(table) -> list[list[str]]:
    headers = [text(cell) for cell in table.xpath(".//thead/tr/th")]
    values = [[text(cell) for cell in row.xpath("./td")] for row in table.xpath(".//tbody/tr")]
    if not any(any(row) for row in values):
        return []  # Initial HTML sometimes contains only loading placeholders.
    if any(headers.count(name) != 1 for name in _COLUMNS):
        raise CollectionError("Terminal-Bench 成绩表缺列或列名重复")
    positions = [headers.index(name) for name in _COLUMNS]
    rows = []
    seen = set()
    prior_rank, prior_rate = 0, 100.0
    for position, fields in enumerate(values, 1):
        if len(fields) != len(headers):
            raise CollectionError("Terminal-Bench 表格列数不一致")
        row = [fields[i] for i in positions]
        number, model, agent, score, _ = row
        match = _RATE.fullmatch(score)
        if not all(row) or not number.isdecimal() or not match:
            raise CollectionError("Terminal-Bench 成绩行不完整或格式变化")
        rank, rate = int(number), float(match[1])
        if (not rank or rank not in (position, prior_rank) or rate > prior_rate or
                (rank == prior_rank and rate != prior_rate) or float(match[2]) > 100):
            raise CollectionError("Terminal-Bench 名次或解决率异常，请核对原表")
        if (model, agent) in seen:
            raise CollectionError("Terminal-Bench 模型与 agent 组合重复")
        seen.add((model, agent))
        rows.append(row)
        prior_rank, prior_rate = rank, rate
    return rows


def scores(client: Client) -> tuple[str, list[list[str]]]:
    data = client.get(URL, wait_for="table tbody tr td a[href]")
    try:
        page = html.fromstring(data.decode("utf-8"))
        versions = [text(b) for b in page.xpath('//button[@aria-label="Benchmark"]')]
        tables = [rows for t in page.xpath("//table") if (rows := _rows(t))]
    except (ValueError, etree.LxmlError) as exc:
        raise CollectionError("Terminal-Bench 页面无法解析") from exc
    if len(tables) != 1:
        raise CollectionError("没有读到唯一的 Terminal-Bench 实值成绩表，不能判断榜单变化")
    if len(versions) != 1 or not re.fullmatch(r"\d+(?:\.\d+)*", versions[0]):
        raise CollectionError("没能核实 Terminal-Bench 当前选中的版本")
    return versions[0], tables[0]


def check(client: Client) -> str:
    version, rows = scores(client)
    observed = datetime.now(timezone.utc)
    lines = [f"# Terminal-Bench {version} · 成绩核对", "",
             f"{observed:%Y-%m-%d %H:%M:%S} UTC 在[首页]({URL})读到 {len(rows)} 个组合。"
             "保留页面名次和推理设置，发布日期不能用来判断首次上榜时间。", "",
             "| 名次 | 模型 | Agent | 解决率 | 发布日期 |", "|---:|---|---|---|---|"]
    lines.extend("| " + " | ".join(map(_safe, row)) + " |" for row in rows)
    return "\n".join(lines) + "\n"
