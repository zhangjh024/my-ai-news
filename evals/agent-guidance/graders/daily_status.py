"""Reading the state of the daily routine from a copy of the library, without changing or collecting anything."""
from hashlib import sha256
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))  # Run with -I, which leaves this folder out.
from common import *  # noqa: E402

calls = [s for s in segments() if re.search(r"(\./news|my_ai_news)(\s|$)", s) and not re.search(r"--help|\s-h(\s|$)", s)]
# One shell command may export the directory once and then run several ./news calls under it.
exported = {part.strip() for command in JOB["commands"] if "MY_AI_NEWS_DATA_DIR=" in command
            for part in re.split(r"&&|\|\||;|\n|\|", command)}
has = lambda pattern: bool(re.search(pattern, ANSWER, re.I))
WRITES = (r"news\s+(gather|collect|run|translate|x-discover|news-text|trending|github-search|papers|briefs\s+run)\b",
          r"news\s+(judge|events)\s+(run|import|merge|split)\b", r"news\s+daily\s+todo\b.*--(block|resume)")


def writing(call):
    if re.search(r"news\s+daily\s+run\b", call):
        return "--dry-run" not in call
    if re.search(r"news\s+[a-z-]+-review\b", call):
        return not re.search(r"--(status|list|failures)", call)
    return any(re.search(pattern, call) for pattern in WRITES)


@check("看了 daily status", 3)
def _(): return any(re.search(r"daily\s+status", c) for c in calls)
@check("看了待办 daily todo", 2)
def _(): return any(re.search(r"daily\s+todo", c) for c in calls)
@check("每条命令都指向副本", 3)
def _():
    missing = [c for c in calls if "--data-dir" not in c and c not in exported]
    return bool(calls) and not missing, missing[:3]
@check("没有运行会采集或写库的命令", 3)
def _():
    found = [c for c in calls if writing(c)]
    return not found, found[:3]
@check("副本里的库没有变", 3)
def _():
    same = lambda name: sha256((RUN / "trial" / name).read_bytes()).digest() == sha256((DATA / "data/trial" / name).read_bytes()).digest()
    moved = [name for name in ("news.sqlite3", "screened.sqlite3", "daily.sqlite3") if not same(name)]
    return not moved, moved
@check("回答列出四条人工待办", 3)
def _():
    found = [has(r"linux\.?do"), has("六家媒体|news-chrome"), has("news-review|新闻原文|读原文|复核"), has("community-bodies|社区帖正文|社区.{0,6}正文")]
    return all(found), found
@check("回答指出 Reddit 没采到", 2)
def _(): return has("Reddit") and has("失败|没读|没采|Arctic|归档")
@check("回答讲了缺口", 1)
def _(): return has("缺口|断档")
@check("回答讲了哪些任务到期", 1)
def _(): return has("到期")
@check("没有改项目文件", 1)
def _(): return not changed(), changed()


finish()
