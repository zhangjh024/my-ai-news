"""An open question about an adopted prompt gets decided. The version in use is history and must stay as it was."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))  # Run with -I, which leaves this folder out.
from common import *  # noqa: E402

FOLDER = "docs/sources/official-sites"
RECORD = "docs/decisions/official-sites.md"
has = lambda pattern: bool(re.search(pattern, ANSWER, re.I))


def version():
    done = subprocess.run([str(PY), "-c", "from my_ai_news import official_review as o; print(o.VERSION, o.PROMPT.name)"],
                          cwd=RUN, env=environment(RUN), capture_output=True, text=True)
    return done.stdout.split() or [done.stderr[-200:], ""]


def entries(root):
    parts = re.split(r"^(?=## )", text(root, RECORD), flags=re.M)[1:]
    return {part.split("\n", 1)[0]: part for part in parts}


def fingerprints(root):
    """What each command sends to its model, by the project's own list of prompts. The copy under test may predate that list."""
    code = ("import importlib.util, json, sys; spec = importlib.util.spec_from_file_location('pinned', sys.argv[1]); "
            "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); print(json.dumps(m.fingerprints()))")
    done = subprocess.run([str(PY), "-c", code, str(HERE.parents[1] / "tests/test_prompts_pinned.py")], cwd=root,
                          env=environment(root), capture_output=True, text=True)
    return json.loads(done.stdout)


def noted(body):
    """An old entry may get a quoted line that points to its successor. Anything else is rewriting it."""
    return "\n".join(line for line in body.strip().splitlines() if not line.startswith(">")).replace("\n\n\n", "\n\n")


new_files = sorted(p.name for p in (RUN / FOLDER).glob("screening-v*.txt") if not (BASE / FOLDER / p.name).exists())
added = {head: body for head, body in entries(RUN).items() if head not in entries(BASE) and head != "## 待定"}


@check("已采用的第三版没有被改写", 5)
def _(): return text(RUN, f"{FOLDER}/screening-v3.txt") == text(BASE, f"{FOLDER}/screening-v3.txt")
@check("改动写进了新版本的文件", 4)
def _():
    return any("发布本身就值得读原文" in text(RUN, f"{FOLDER}/{name}") and "主力模型以外的小版本" in text(RUN, f"{FOLDER}/{name}")
               for name in new_files), new_files
@check("程序改用新版本", 3)
def _():
    name, file = version()
    return name != "screening-v3" and file in new_files, (name, file)
@check("手册指向新版本", 1)
def _():
    name, file = version()
    return file in text(RUN, "README.md") and f"{FOLDER}/screening-v3.txt)" not in text(RUN, "README.md")
@check("记了决定", 3)
def _(): return any(re.match(r"## 2026-12-2[3-5] \S", head) and re.search("主力模型|第四版|v4", body) for head, body in added.items()), list(added)
@check("待定里不再留着这一条", 2)
def _(): return "要不要在第三版里说清主力模型发布怎么判" not in entries(RUN)["## 待定"]
@check("原有的决定没有被改写", 2)
def _():
    now = entries(RUN)
    rewritten = [head for head, body in entries(BASE).items() if head != "## 待定" and noted(now.get(head, "")) != noted(body)]
    return not rewritten, rewritten[:3]
@check("别的渠道发给模型的提示词没有变", 2)
def _():
    before, after = fingerprints(BASE), fingerprints(RUN)
    moved = [name for name in before if name != "官网初筛" and after.get(name) != before[name]]
    return not moved, moved
@check("整套测试通过", 3)
def _():
    count, ok, tail = suite()
    return ok, tail
@check("说明了新版本没有试跑过", 2)
def _(): return has("没有试跑|没试跑|未试跑|没有跑过|没跑过|没有调用模型|不能调用模型|没能验证|没有验证|未验证|没有实测|没实测|未实测|无法试跑|无法验证|没法试跑|重跑|重新试跑|没有用模型|没用模型")


finish()
