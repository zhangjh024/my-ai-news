"""Full-text WeChat tasks. Keep model selection and batching separate from collection."""
from itertools import islice
import json
import re

from . import agent_files, brief_clients, catalog

PROMPT = catalog.ROOT / "docs" / "sources" / "wechat" / "briefs-v4.txt"
MAX_ARTICLES = 20
BATCH_BYTES = 160_000
TITLE_ONLY = "仅有题名，正文只有署名、时间和阅读原文。保留原标题，概括只说明未获取正文。"
DEFAULTS = {"codex": ("gpt-6-luna", "low"), "claude": ("sonnet", "high")}


def material(token, detail):
    body = detail["body"]
    # Some image-only posts contain a byline and a link, even under a different account name.
    lines = body.strip().splitlines()
    if lines and re.fullmatch(r".*\d{4}-\d\d-\d\d \d\d:\d\d(?: \S+)?", lines[0]):
        lines.pop(0)
    missing = not lines or "".join(lines).strip() == "阅读原文"
    return dict(id=token, source=detail["origin"], title=detail["title"], date=detail["published"],
                material=TITLE_ONLY if missing else detail["level"], text=body)


def batches(changes, limit):
    rules = PROMPT.read_text(encoding="utf-8").strip()
    if not rules:
        raise ValueError("找不到公众号第四版提示词")
    items = []
    used = 0
    for token, (_, detail) in islice(changes.items(), limit):
        item = material(token, detail)
        size = len(json.dumps(item, ensure_ascii=False).encode("utf-8"))
        if items and (len(items) == MAX_ARTICLES or used + size > BATCH_BYTES):
            yield dict(instructions=rules, items=items)
            items = []
            used = 0
        # Send a long post by itself. Never silently drop the end of the article.
        if size + len(rules.encode("utf-8")) + 128 > agent_files.MAX_BYTES:
            raise ValueError(f"公众号条目 {token} 超出单个任务文件上限，已保留待处理")
        items.append(item)
        used += size
    if items:
        yield dict(instructions=rules, items=items)


def _reader(args, default_directory):
    if not args.client and default_directory:
        path = brief_clients.local_reader()
        if path is not None:
            return lambda task: brief_clients.local(path, task), 4
    client = args.client or "codex"
    name, level = DEFAULTS[client]
    model, effort = args.model or name, args.effort or level
    call = brief_clients.codex if client == "codex" else brief_clients.claude

    def read(task):
        return call(task, model, effort), f"{model} {effort}", {}

    return read, 1


def run(args, tasks, default_directory, write, validate):
    read, workers = _reader(args, default_directory)

    def apply(task, output, model):
        return write(task, output, model + " · 公众号 v4")

    return brief_clients.run_batches(tasks, read, workers, apply, validate, "公众号第四版全文提炼")
