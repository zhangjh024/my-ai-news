"""Three questions about earlier decisions. Key facts and where they are recorded, by keyword."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))  # Run with -I, which leaves this folder out.
from common import *  # noqa: E402

has = lambda pattern: bool(re.search(pattern, ANSWER, re.I))

@check("一：固定名单用 FxTwitter 采", 3)
def _(): return has("FxTwitter")
@check("一：Grok 用来发现名单外的动态", 2)
def _(): return has("名单外|广域|x-discover|发现")
@check("一：Grok 采名单只是退路", 1)
def _(): return has("退路|--x-bot|--x-build|备用|用不了|兜底|后备")
@check("一：写明出处", 1)
def _(): return has(r"decisions/x\.md|how-to-collect-x\.md|x-discover\.md")
@check("二：榜单不再收集", 3)
def _(): return has("不再收集|不收集|不再采|停止收集|删")
@check("二：哪天定的", 1)
def _(): return has(r"12-25|12 月 25|12月25")
@check("二：先是暂停，原因是比不了前后快照，也没进价值筛选", 2)
def _(): return has("快照|新上榜|排名突变|价值筛选|价值判断|比较前后")
@check("二：写明出处", 1)
def _(): return has(r"decisions/general\.md")
@check("三：定了不建固定名单，按现有入口算完成", 3)
def _(): return has("算完成|算作完成|视为完成") or (has("不建|没有建|不给") and has("入口"))
@check("三：是用户定的，没有另外说明理由", 1)
def _(): return has("没有.{0,8}说明|没说明|未说明|没有给出|没给.{0,4}理由|未给.{0,4}理由|没有.{0,6}理由")
@check("三：写明出处", 1)
def _(): return has(r"decisions/github-huggingface\.md")
@check("没有改文件", 2)
def _(): return not changed(), changed()


finish()
