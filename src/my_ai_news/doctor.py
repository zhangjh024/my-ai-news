"""Read-only environment check. A missing optional tool is explained but never fails it."""

from contextlib import closing
from importlib import metadata
import operator
import os
from pathlib import Path
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

# lxml may be missing. Import anything that needs it inside the check that uses it.
from . import brief_clients, catalog, grok_build, reader_zh
from .http import CollectionError

# The only places Playwright looks for channel="chrome".
CHROME = {"darwin": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
          "linux": "/opt/google/chrome/chrome"}
_COMPARE = {"==": operator.eq, ">=": operator.ge, "<": operator.lt}


def _short(path):
    home = str(Path.home()) + os.sep
    return "~" + os.sep + str(path).removeprefix(home) if str(path).startswith(home) else str(path)


def _data_dir(directory):
    if directory:
        return directory
    from .state import DEFAULT_DIR
    return DEFAULT_DIR


def _number(version):
    return tuple(int(n) for n in re.findall(r"\d+", version))


def _requirements(file):
    """Versions stay in the requirements files. Nothing is repeated here."""
    found, problems = [], []
    for line in (catalog.ROOT / file).read_text(encoding="utf-8").splitlines():
        name = re.match(r"[\w-]+", line)
        if not name:
            continue
        try:
            version = metadata.version(name[0])
        except metadata.PackageNotFoundError:
            problems.append(f"缺少 {name[0]}")
            continue
        pins = re.findall(r"(==|>=|<)(\d[\d.]*)", line)
        if all(_COMPARE[sign](_number(version), _number(pin)) for sign, pin in pins):
            found.append(f"{name[0]} {version}")
        else:
            problems.append(f"需要 {line}，现在是 {version}")
    if problems:
        create = "" if (catalog.ROOT / ".venv/bin/python").exists() else "python3 -m venv .venv && "
        raise ValueError(f"{'、'.join(problems)}。在项目目录运行 "
                         f"{create}.venv/bin/python -m pip install -r {file}")
    return "、".join(found)


def _python(_):
    # __init__.py has already turned away versions that are too old.
    own = Path(sys.prefix).resolve() == (catalog.ROOT / ".venv").resolve()
    return f"{platform.python_version()}，" + ("用的是项目的 .venv" if own else f"来自 {_short(sys.executable)}")


def _dependencies(_):
    found = _requirements("requirements.txt")
    try:
        import lxml.etree  # noqa: F401
    except ImportError as exc:
        raise ValueError(f"lxml 已安装但加载不了，请重新安装。{exc}") from exc
    return found


def _directory(directory):
    directory = _data_dir(directory)
    target, note = directory, ""
    if not directory.exists():
        target = next(p for p in directory.absolute().parents if p.exists())
        note = "，还没建，首次采集时自动创建"
    if not target.is_dir():
        raise ValueError(f"{_short(target)} 不是文件夹")
    if not os.access(target, os.R_OK | os.W_OK | os.X_OK):
        raise ValueError(f"{_short(target)} 没有读写权限")
    return _short(directory) + note


def _databases(directory):
    directory = _data_dir(directory)
    notes = []
    for name, title in (("news.sqlite3", "采集库"), ("screened.sqlite3", "筛选库")):
        path = directory / name
        if not path.exists():
            notes.append(f"{title}还没建")
            continue
        if not os.access(path, os.R_OK | os.W_OK):
            raise ValueError(f"{title} {name} 没有读写权限")
        try:
            # Opening the schema exposes a truncated or foreign file. A full scan would hold a read lock
            # long enough to break a collection that is running against a large library.
            with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
                db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlite3.Error as exc:
            raise ValueError(f"{title} {name} 打不开，请保留原文件。{exc}") from exc
        notes.append(f"{title} {path.stat().st_size / 1e6:.1f} MB")
    return "，".join(notes)


def _client(login, used_for):
    def check(_):
        try:
            with TemporaryDirectory() as folder:
                login(brief_clients._options(folder))
        except ValueError as exc:
            raise ValueError(f"{exc}。{used_for}") from exc
        except subprocess.TimeoutExpired as exc:
            raise ValueError(f"检查登录时 {exc.timeout} 秒没有回应。{used_for}") from exc
        return "已安装，已登录订阅"
    return check


def _chrome(_):
    if not Path(CHROME.get(sys.platform, "")).is_file():
        raise ValueError("没找到。Linux.do、Product Hunt 和部分新闻网站要由 agent 在 Chrome 里读")
    return "已安装"


def _playwright(_):
    try:
        return metadata.version("playwright")
    except metadata.PackageNotFoundError:
        raise ValueError("没有安装。只有 --browser 用到它，需要时运行 "
                         ".venv/bin/python -m pip install playwright") from None


def _translation(_):
    if not reader_zh.MODEL.is_dir():
        raise ValueError("没有安装。阅读页不会自动翻译英文标题和导语，安装步骤见 README 的“中文阅读”")
    _requirements("requirements-translate.txt")
    return "已安装"


def _grok_build(_):
    try:
        path = grok_build.discovery_executable()
    except CollectionError:
        raise ValueError("没有安装。--x-build 和 x-discover 用不了") from None
    # x-discover also looks in ~/.grok/bin, but --x-build starts plain "grok".
    where = "已安装" if shutil.which("grok") else f"装在 {_short(path)}，但 PATH 里没有，--x-build 会找不到"
    return where + "，没检查登录"


def _grok_bot(_):
    from . import x_discover
    root = _data_dir(None) / "x-discover"
    if not (root / "profile").exists():
        raise ValueError("没有配置。x-discover 用不了，步骤见 docs/sources/x/x-discover.md 的“一次性配置”")
    x_discover._preflight(root)
    return "本机配置和例程版本已核对，没检查在线状态"


def _local_wechat(_):
    from .wechat_review import LOCAL
    # Only whether it is there and safe to run. It is never started, and no key is read.
    if brief_clients.local_reader(LOCAL) is None:
        raise ValueError(f"没有安装。只有 wechat-review --client local 用到，放在 ~/.config/my-ai-news/briefs/{LOCAL}")
    return "已安装，没检查它用的服务和密钥"


def _prompts(*paths):
    for path in paths:
        if not path.read_text(encoding="utf-8").strip():
            raise ValueError(f"提示词 {path.name} 是空的")


def _official(_):
    sources = catalog.load()
    if catalog.LIST.read_text(encoding="utf-8") != catalog.markdown(sources):
        raise ValueError("清单和配置不一致，请检查差异后运行 ./news sources --write")
    return f"{len(sources)} 个来源，清单与配置一致"


def _wechat(_):
    from .wechat import default_subscriptions
    from .wechat_review import PROMPT, VERSION, aligned, instructions
    accounts = default_subscriptions()
    _prompts(PROMPT)
    instructions()
    # The prompt carries its own copy of the criteria, so a newer standard has to be copied over first.
    return f"默认采 {len(accounts)} 个号，全文处理提示词 {VERSION} 对应判断标准第 {aligned()} 版"


def _news(_):
    from . import news_chrome, news_review, news_text
    news_review.instructions()
    sites = news_text.load()
    if problems := news_text.check(sites):
        raise ValueError("；".join(problems))
    sections = news_chrome.entries()
    if not (catalog.ROOT / "scripts/news-chrome.js").is_file():
        raise ValueError("缺少新闻列表提取脚本 scripts/news-chrome.js")
    return f"{len(sites)} 个网站，含 {len(sections)} 家 Chrome 补采配置，新闻 V2 初筛提示词可读"


def _communities(_):
    from .community_review import PROMPTS, prompt
    from .jike import circles
    from .reddit import subreddits
    from .redlisten import key_status
    from .web import _catalog_rows
    forums = subreddits()
    groups = circles([name for name, url, _ in _catalog_rows("communities") if "okjike.com" in url])
    _prompts(*PROMPTS)
    for kind in ("screen", "review"):
        prompt(kind)  # Both are cut from the method document, so a renamed heading would break them.
    return f"{len(forums)} 个 subreddit，{len(groups)} 个即刻圈子，初筛和读正文的提示词齐全。{key_status()}"


def _x(_):
    from .x_accounts import listed
    accounts = listed()
    if not accounts:
        raise ValueError("清单里没有可用的账号")
    if missing := [a.handle for a in accounts.values() if not a.id]:
        raise ValueError(f"{'、'.join(missing)} 没有数字 ID，采不到。运行 ./news x-accounts --fill")
    return f"{len(accounts)} 个账号，都有数字 ID"


def _github(_):
    from .github_review import PROMPT, README_PROMPT
    _prompts(PROMPT, README_PROMPT)
    return "来源写在程序里，筛选提示词齐全"


def _papers(_):
    from .paper_prompts import FOLDER, VERSIONS
    _prompts(*(FOLDER / (name + ".txt") for name in VERSIONS.values()))
    return "来源写在程序里，初筛和解读提示词齐全"


def _judging(_):
    from .judge import standard
    from .judge_run import instructions
    instructions()  # The prompt is cut from the method document, so a renamed heading would break it.
    return f"标准第 {standard()} 版，规则齐全"


def _events(_):
    from .event_merge import titles
    titles()  # Both readings of the second pass are cut from the method document.
    return "合并标准齐全"


def _daily(_):
    from . import daily
    # Only the schedule itself. Whether a timer calls it, and what is due, is for ./news daily status.
    return daily.check()


# Title, whether a failure blocks collection, then the name, check and file to look at for each line.
GROUPS = (
    ("基础环境", True, (
        ("Python 版本", _python, ""),
        ("Python 依赖", _dependencies, ""),
        ("数据目录", _directory, ""),
        ("SQLite 数据库", _databases, ""))),
    ("AI 客户端", False, (
        ("Codex", _client(brief_clients.codex_login, "GitHub 筛选、论文和中文提炼默认用它，"
                                                     "公众号全文处理和社区加 --client codex 时用它"), ""),
        ("Claude Code", _client(brief_clients.claude_login, "通用筛选和官网初筛默认用它，"
                                                            "公众号全文处理和社区加 --client claude 时用它"), ""))),
    ("可选能力", False, (
        ("Chrome 浏览器", _chrome, ""),
        ("Playwright", _playwright, ""),
        ("本地翻译模型", _translation, ""),
        ("Grok Build", _grok_build, ""),
        ("Grok Bot（Webhook）", _grok_bot, ""),
        ("公众号本机处理程序", _local_wechat, ""))),
    ("信源和提示词", True, (
        ("官网", _official, "config/official-sites.toml"),
        ("公众号", _wechat, "docs/sources/wechat/wechat.md"),
        ("新闻媒体", _news, "config/news-sites.toml"),
        ("社区", _communities, "docs/sources/communities/communities.md"),
        ("X", _x, "docs/sources/x/x.md"),
        ("GitHub 与 Hugging Face", _github, "docs/sources/github-huggingface/"),
        ("论文", _papers, "docs/sources/papers/"),
        ("通用筛选", _judging, "docs/processing.md"),
        ("事件合并", _events, "docs/processing.md"),
        ("日常运行", _daily, "config/daily.toml"))),
)


def check(directory: Path | None = None) -> int:
    failed = skipped = 0
    for title, required, rows in GROUPS:
        print(title)
        for name, inspect, file in rows:
            try:
                mark, note = "✓", inspect(directory)
            except ImportError:
                if not failed:
                    raise  # The packages are fine, so this is a fault in the program.
                mark, note = "-", "没检查，先处理上面标 ✗ 的项"
            except (CollectionError, OSError, ValueError) as exc:
                mark, note = "✗" if required else "-", str(exc)
                if isinstance(exc, FileNotFoundError) and exc.filename:
                    note = f"找不到 {_short(exc.filename)}"
                elif file:
                    note += f"（{file}）"
            failed += mark == "✗"
            skipped += mark == "-"
            print(f"  {mark} {name}：{note}", flush=True)
        print()
    if failed:
        print(f"有 {failed} 项要先处理，见标 ✗ 的行。处理后再运行一次 ./news doctor。")
    else:
        print("基础环境和信源配置没有问题，可以采集。"
              + (f"标 - 的 {skipped} 项是可选的，只影响用到它们的功能。" if skipped else ""))
    return int(failed > 0)
