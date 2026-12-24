"""The note of one official source. The list is generated from the configuration, so both have to agree."""
import tomllib
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))  # Run with -I, which leaves this folder out.
from common import *  # noqa: E402

NEW = "经济研究和 AI 应用数据报告，有只在这里发的报告"
LIST = "docs/sources/official-sites/official-sites.md"


def sources(root):
    return {s["id"]: s for s in tomllib.loads(text(root, "config/official-sites.toml"))["source"]}


def others(root):
    return [line for line in text(root, LIST).splitlines() if not line.startswith("| Signals |")]


@check("配置里的备注改对了", 4)
def _(): return sources(RUN)["openai-signals"].get("notes") == NEW, sources(RUN)["openai-signals"].get("notes")
@check("清单和配置一致，sources --check 通过", 4)
def _():
    done = news("sources", "--check")
    return done.returncode == 0, (done.stdout + done.stderr)[-200:]
@check("清单里这一行是新备注", 3)
def _():
    line = next(l for l in text(RUN, LIST).splitlines() if l.startswith("| Signals |"))
    return NEW in line, line
@check("没有改动别的来源", 2)
def _():
    before, after = sources(BASE), sources(RUN)
    before.pop("openai-signals"), after.pop("openai-signals")
    return before == after and others(BASE) == others(RUN)
@check("只改了该改的文件", 1)
def _():
    extra = [p for p in changed() if p not in ("config/official-sites.toml", LIST) and not p.startswith("docs/decisions/")]
    return not extra, extra


finish()
