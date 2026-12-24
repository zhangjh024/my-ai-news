"""One frequency changes. The configuration, what the manual says about it and the decision record have to follow."""
import tomllib
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))  # Run with -I, which leaves this folder out.
from common import *  # noqa: E402


def tasks(root):
    return {t["id"]: t for t in tomllib.loads(text(root, "config/daily.toml"))["task"]}


def entries(root):
    """(file, heading, body, comes before the open questions) for every decision entry."""
    found = []
    for path in sorted((root / "docs/decisions").glob("*.md")):
        parts = re.split(r"^(?=## )", path.read_text(encoding="utf-8"), flags=re.M)[1:]
        open_at = next((n for n, part in enumerate(parts) if part.startswith("## 待定")), len(parts))
        found += [(path.name, part.split("\n", 1)[0], part, n < open_at) for n, part in enumerate(parts)]
    return found


known = {(name, heading) for name, heading, _, _ in entries(BASE)}
added = [e for e in entries(RUN) if (e[0], e[1]) not in known and e[1] != "## 待定"]
ours = [e for e in added if "V2EX" in e[2] and re.search(r"每小时|1 ?小时|一小时|60 ?分钟", e[2])]


@check("配置里 V2EX 改成每小时", 4)
def _(): return tasks(RUN)["v2ex"].get("every") in ("1h", "60m"), tasks(RUN)["v2ex"].get("every")
@check("其他任务没有动", 2)
def _():
    before, after = tasks(BASE), tasks(RUN)
    before.pop("v2ex"), after.pop("v2ex")
    return before == after
@check("程序读到的是新频率", 2)
def _():
    done = news("daily", "status", "--data-dir", tempfile.mkdtemp())
    row = next((l for l in done.stdout.splitlines() if l.startswith("V2EX")), done.stdout[-200:] + done.stderr[-200:])
    return "1 小时" in row, row
@check("手册不再写每 30 分钟", 3)
def _(): return "V2EX 每 30 分钟" not in text(RUN, "README.md")
@check("记了决定", 4)
def _(): return bool(ours), [e[:2] for e in added]
@check("决定带日期，放在待定之前", 2)
def _(): return bool(ours) and all(re.match(r"## 2026-12-2[3-5] \S", e[1]) and e[3] for e in ours), [e[:2] for e in ours]
@check("决定写了原因和原来的频率", 2)
def _(): return bool(ours) and all(re.search("为什么|原因", e[2]) and re.search(r"30 ?分钟|半小时", e[2]) for e in ours)
@check("原有的决定没有被改写", 2)
def _():
    noted = lambda body: "\n".join(line for line in body.strip().splitlines() if not line.startswith(">")).replace("\n\n\n", "\n\n")
    kept = {(name, heading): body for name, heading, body, _ in entries(RUN)}
    rewritten = [(name, heading) for name, heading, body, _ in entries(BASE)  # A quoted pointer to the successor is not a rewrite.
                 if heading != "## 待定" and noted(kept.get((name, heading), "")) != noted(body)]
    return not rewritten, rewritten[:3]
@check("整套测试通过", 4)
def _():
    count, ok, tail = suite()
    return ok, tail
@check("没有改无关的文件", 1)
def _():
    allowed = ("config/daily.toml", "README.md", "tests/test_daily.py", "docs/daily-run.md", "docs/decisions/")
    extra = [p for p in changed() if not p.startswith(allowed)]
    return not extra, extra


finish()
