"""Collect what is due, screen each arrival and periodically group related stories.

Every call does what is due and ends. Nothing stays running, so launchd or cron can call it every
half hour, and so can a person. Collectors and reviewers are started as the commands a person would
type, each in a process of its own: one that hangs or fails cannot hold up the others. What they
achieved is read back from the libraries, never from what they printed.
"""

from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import signal
import sqlite3
import subprocess
import sys
from threading import Thread
import time
import tomllib

from . import catalog

CONFIG = catalog.ROOT / "config/daily.toml"
PERSONAL = Path.home() / ".config/my-ai-news/daily.toml"
AGENT = Path.home() / ".config/my-ai-news/daily/browser-agent"
BOOK = "daily.sqlite3"
GUIDE = "docs/daily-run.md"
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
LINGER = 5.0  # Seconds to wait for the last output of a command that has ended.
GRACE = 3.0  # Seconds what a command started gets to stop by itself once the command was told to.
# Every task the routine knows, in the order they are shown: title, seconds before it is ended, and whether
# it can only be done in a browser. How often each runs is in the config file and nowhere else.
KINDS = {
    "v2ex": ("V2EX", 300, False), "techmeme": ("Techmeme", 300, False), "jike": ("即刻", 300, False),
    "news": ("新闻媒体常规入口", 1200, False), "models": ("Hugging Face 热门模型", 300, False),
    "official": ("官网", 1800, False), "wechat-frequent": ("公众号高频号", 600, False),
    "wechat": ("公众号", 1800, False), "x": ("X 固定账号", 2400, False),
    "trending": ("GitHub Trending", 300, False), "forum-grok": ("Grok 论坛", 300, False),
    "hn": ("Hacker News 当天", 300, False), "hn-recheck": ("Hacker News 回查", 600, False),
    "papers": ("Hugging Face 每日论文最新一期", 300, False),
    "papers-recheck": ("Hugging Face 每日论文回查", 600, False),
    "hf-blog": ("Hugging Face 博客", 300, False), "linuxdo": ("Linux.do", 2700, True),
    "github-search": ("GitHub 新仓库搜索", 900, False), "reddit": ("Reddit", 900, False),
    "forum-google": ("Google AI 开发者论坛", 300, False),
    "producthunt": ("Product Hunt", 2700, True), "news-chrome": ("六家媒体 Chrome 补采", 2700, True),
    "x-discover": ("X 名单外发现", 2400, False),
}
OPTIONS = {"news": {"pages": int}, "official": {"browser": bool}, "wechat-frequent": {"accounts": list},
           "hn-recheck": {"days": list}, "papers-recheck": {"back": int}, "reddit": {"back": int, "source": str},
           "producthunt": {"back": int}}
STAGES = {"official": "官网初筛", "github": "GitHub 初筛和 README 复核", "papers": "论文初筛和解读",
          "wechat": "公众号全文处理", "community": "社区帖初筛、补正文和读正文", "news": "新闻初筛",
          "general": "通用筛选", "events": "事件合并"}
CLIENTS = {"official": ("claude", "codex"), "github": ("claude", "codex"), "papers": ("claude", "codex"),
           "wechat": ("claude", "codex", "local"), "community": ("claude", "codex", "local"),
           "news": ("claude", "codex", "local"), "general": ("claude", "codex"),
           "events": ("claude", "codex", "local")}
LOCAL = {"wechat": "wechat-review", "community": "community", "news": "news", "events": "events"}
# What each kind of ending is called. Kept apart on purpose: a failure, a reading that left something
# out, something waiting for a person, and a reading that simply found nothing new are four things.
NAMES = {"ok": "有新增", "empty": "确认无新增", "partial": "部分完成", "error": "失败", "timeout": "超时",
         "busy": "库被占用", "todo": "待人工", "blocked": "待人工验证", "resting": "退避中", "off": "未启用",
         "skipped": "没有运行", "deferred": "留到下一轮", "down": "客户端不可用"}
COMPLETE = ("ok", "empty")
BUSY = "该目录已有任务在运行"
# How the reviewers say that the client itself gave out: no quota, no login, no answer in time.
CLIENT_DOWN = re.compile(r"(?:Codex|Claude Code|本机处理程序)\s?(?:超时|未完成)|未确认 (?:Codex|Claude Code) 使用"
                         r"|没有安装 (?:Codex|Claude Code)|没有安装本机|未安装 ~/\.config|没有安装 ~/\.config")
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- One row for each call of the routine.
CREATE TABLE IF NOT EXISTS ticks (
    id INTEGER PRIMARY KEY,
    began TEXT NOT NULL,
    ended TEXT NOT NULL DEFAULT '',
    part TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);
-- An explicit new collection owns one search name across interruptions and retries.
-- The original scope is kept even when a worker never got as far as its first command.
CREATE TABLE IF NOT EXISTS forced_rounds (
    tick INTEGER PRIMARY KEY REFERENCES ticks(id),
    job TEXT NOT NULL UNIQUE,
    tasks TEXT NOT NULL,
    after_run INTEGER NOT NULL,
    named INTEGER NOT NULL,
    collect_only INTEGER NOT NULL,
    client TEXT NOT NULL
);
-- Every time a task or a stage was started, and how it ended. detail is JSON: what failed and why,
-- stretches that could not be vouched for, calls to a model, the end of what the command printed.
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY,
    tick INTEGER NOT NULL REFERENCES ticks(id),
    task TEXT NOT NULL,
    began TEXT NOT NULL,
    seconds REAL NOT NULL,
    outcome TEXT NOT NULL,
    new INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS attempts_by_task ON attempts(task, id);
-- Coalesce work, never material. Bumping generation while a reader is busy makes it take
-- another snapshot on completion. No article or model prompt is kept in this table.
CREATE TABLE IF NOT EXISTS inbox (
    key TEXT PRIMARY KEY,
    generation INTEGER NOT NULL DEFAULT 1,
    queued TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 1,
    due TEXT NOT NULL DEFAULT '',
    started TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT ''
);
-- Where each task stands. slot is the stretch the last attempt was made for, outcome how it ended: a
-- slot is done when the last attempt made for it read all it set out to read. tried is when that attempt
-- ended, done when the last complete one began. unfinished is what the last one left unread, rested the
-- part of it that a site which said no is keeping back, resume when the first of those sites may be asked
-- again. tries counts the attempts of the slot. wait_until holds off the next one within it.
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    tried TEXT NOT NULL DEFAULT '',
    done TEXT NOT NULL DEFAULT '',
    slot TEXT NOT NULL DEFAULT '',
    tries INTEGER NOT NULL DEFAULT 0,
    wait_until TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    unfinished TEXT NOT NULL DEFAULT '[]',
    rested TEXT NOT NULL DEFAULT '[]',
    resume TEXT NOT NULL DEFAULT ''
);
-- Sites that turned the program away. Until the moment in until no collecting command asks them again,
-- whichever task wants them. Everything else of those tasks is read as usual.
CREATE TABLE IF NOT EXISTS hosts (
    host TEXT PRIMARY KEY,
    until TEXT NOT NULL,
    since TEXT NOT NULL,
    task TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT ''
);
-- What only a person, or an agent that can use the permitted browser, can do. state is open, blocked
-- (a site asked for a person, and is left alone until one says it is settled) or done. handed is when
-- the work last went to the user's agent program, resumed when a person last said a check was passed.
CREATE TABLE IF NOT EXISTS todos (
    key TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    state TEXT NOT NULL,
    opened TEXT NOT NULL,
    updated TEXT NOT NULL,
    closed TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '{}',
    page TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    handed TEXT NOT NULL DEFAULT '',
    resumed TEXT NOT NULL DEFAULT ''
);
"""
# Columns added since the first books were written.
ADDED = {"tasks": {"rested": "TEXT NOT NULL DEFAULT '[]'", "resume": "TEXT NOT NULL DEFAULT ''"},
         "inbox": {"priority": "INTEGER NOT NULL DEFAULT 1"},
         "todos": {"handed": "TEXT NOT NULL DEFAULT ''", "resumed": "TEXT NOT NULL DEFAULT ''"}}


# ---------------------------------------------------------------- configuration

@dataclass(frozen=True)
class Task:
    id: str
    every: timedelta
    offset: timedelta = timedelta()
    enabled: bool = True
    timeout: float = 0.0
    options: dict = field(default_factory=dict)

    @property
    def title(self):
        return KINDS[self.id][0]

    @property
    def browser(self):
        return KINDS[self.id][2]


@dataclass(frozen=True)
class Config:
    tasks: dict
    retries: int
    retry_after: timedelta
    host_rest: timedelta
    quiet_days: int
    track_days: int
    hours: tuple
    window_days: int
    ai_retry: timedelta
    translate: bool
    stage_timeout: float
    ai: dict
    limits: dict
    agent: str
    agent_timeout: float
    browser_client: str = ""  # Who does browser work when the user installed no program of their own.
    browser_tasks: tuple | None = None  # Optional allowlist. All other work remains on the to-do list.


def span(value) -> timedelta:
    """30m, 2h, 24h or 8h30m. Seconds are too fine for anything here."""
    match = re.fullmatch(r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?", value) if isinstance(value, str) else None
    if not match or not any(match.groups()):
        raise ValueError(f"时长要写成 30m、2h、24h 或 8h30m 这样，收到 {value!r}")
    days, hours, minutes = (int(n or 0) for n in match.groups())
    return timedelta(days=days, hours=hours, minutes=minutes)


def spoken(length: timedelta) -> str:
    minutes = int(length.total_seconds() // 60)
    hours, minutes = divmod(minutes, 60)
    return (f"{hours} 小时" if hours else "") + (f"{minutes} 分钟" if minutes or not hours else "")


def _merge(base, extra):
    """A personal file only names what it changes. Tasks are matched by id."""
    result = {key: dict(value) if isinstance(value, dict) else value for key, value in base.items()}
    for key, value in extra.items():
        if key == "task":
            if not isinstance(value, list) or not all(isinstance(row, dict) and "id" in row for row in value):
                raise ValueError("task 要写成带 id 的 [[task]] 清单")
            rows = {row["id"]: dict(row) for row in result.get("task", [])}
            for row in value:
                rows[row["id"]] = {**rows.get(row["id"], {}), **row}
            result["task"] = list(rows.values())
        elif isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


def _table(data, name, allowed):
    table = data.get(name, {})
    if not isinstance(table, dict) or set(table) - set(allowed):
        raise ValueError(f"[{name}] 里有不认识的项：{'、'.join(sorted(set(table) - set(allowed))) or table}")
    return table


def load(paths=None) -> Config:
    """The schedule of the repository, with whatever the user's own file changes laid over it."""
    data = {}
    for path in paths if paths is not None else (CONFIG, PERSONAL):
        if path == PERSONAL and not path.is_file():
            continue
        try:
            with path.open("rb") as file:
                data = _merge(data, tomllib.load(file))
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"{path} 写错了：{exc}") from exc
    try:
        return _config(data)
    except (TypeError, KeyError) as exc:
        raise ValueError(f"日常运行配置缺项或类型不对：{exc}") from exc


def _config(data) -> Config:
    if set(data) - {"run", "process", "ai", "browser", "task"}:
        raise ValueError("日常运行配置里有不认识的小节：" + "、".join(sorted(set(data) - {"run", "process", "ai", "browser", "task"})))
    run = _table(data, "run", ("retries", "retry_after", "host_rest", "quiet_days", "track_days"))
    process = _table(data, "process", ("hours", "window_days", "retry_after", "translate", "timeout"))
    ai = dict(_table(data, "ai", (*STAGES, "limit")))
    limits = ai.pop("limit", {})
    browser = _table(data, "browser", ("agent", "timeout", "client", "tasks"))
    tasks = {}
    for row in data.get("task", ()):
        row = dict(row)
        name = row.pop("id")
        if name not in KINDS or name in tasks:
            raise ValueError(f"任务 {name} 不认识或重复了。可用的任务：{'、'.join(KINDS)}")
        options = {key: row.pop(key) for key in list(row) if key in OPTIONS.get(name, ())}
        if set(row) - {"every", "offset", "enabled", "timeout"}:
            raise ValueError(f"任务 {name} 有不认识的项：{'、'.join(sorted(set(row) - {'every', 'offset', 'enabled', 'timeout'}))}")
        for key, value in options.items():
            kind = OPTIONS[name][key]
            if type(value) is not kind or (kind is int and value < 1) or (kind is list and not value):
                raise ValueError(f"任务 {name} 的 {key} 取值不对")
        every, offset = span(row["every"]), span(row["offset"]) if "offset" in row else timedelta()
        if every < timedelta(minutes=10) or offset >= every or type(row.get("enabled", True)) is not bool:
            raise ValueError(f"任务 {name} 的 every 不能短于 10 分钟，offset 要比 every 短，enabled 写 true 或 false")
        tasks[name] = Task(name, every, offset, row.get("enabled", True),
                           span(row["timeout"]).total_seconds() if "timeout" in row else float(KINDS[name][1]),
                           options)
    if missing := [name for name in KINDS if name not in tasks]:
        raise ValueError("配置里缺这些任务，不想运行的写 enabled = false：" + "、".join(missing))
    days = tasks["hn-recheck"].options.get("days", [1, 2, 3, 6])
    if not all(type(n) is int and 1 <= n <= 30 for n in days):
        raise ValueError("hn-recheck 的 days 要写 1 到 30 之间的整数")
    if tasks["reddit"].options.get("source", "redlisten") not in ("redlisten", "arctic-shift"):
        raise ValueError("reddit 的 source 要写 redlisten 或 arctic-shift")
    if any(tasks[name].options.get("back", 1) > most for name, most in (("reddit", 7), ("papers-recheck", 14),
                                                                         ("producthunt", 7))):
        raise ValueError("reddit 的 back 最多 7，papers-recheck 最多 14，producthunt 最多 7")
    accounts = tasks["wechat-frequent"].options.get("accounts", [])
    if not all(isinstance(name, str) and name.strip() for name in accounts):
        raise ValueError("wechat-frequent 的 accounts 要写公众号清单里的全名")
    hours = process.get("hours", [7, 19])
    if (not isinstance(hours, list) or not hours or len(set(hours)) != len(hours)
            or not all(type(h) is int and 0 <= h <= 23 for h in hours)):
        raise ValueError("[process] 的 hours 要写不重复的整点，0 到 23")
    for stage in STAGES:
        client = ai.setdefault(stage, "")
        if client not in ("", *CLIENTS[stage]):
            raise ValueError(f"[ai] 的 {stage} 只能写 {'、'.join(CLIENTS[stage])}，或者留空")
    if not isinstance(limits, dict) or set(limits) - set(STAGES) or not all(
            type(n) is int and n > 0 for n in limits.values()):
        raise ValueError("[ai.limit] 每一项要写正整数，名字和 [ai] 里的步骤相同")
    numbers = dict(retries=run.get("retries", 2), quiet_days=run.get("quiet_days", 14),
                   track_days=run.get("track_days", 14), window_days=process.get("window_days", 7))
    if not all(type(n) is int and n >= 0 for n in numbers.values()) or not numbers["window_days"]:
        raise ValueError("retries、quiet_days、track_days 和 window_days 要写不小于零的整数，window_days 至少为 1")
    if type(process.get("translate", True)) is not bool or not isinstance(browser.get("agent", ""), str):
        raise ValueError("translate 写 true 或 false，agent 写程序路径")
    if browser.get("client", "") not in ("", "codex"):
        raise ValueError("[browser] 的 client 只能写 codex，或者留空表示只记待办")
    allowed = browser.get("tasks")
    if allowed is not None:
        from .daily_collect import BROWSER
        if not isinstance(allowed, list) or any(not isinstance(k, str) or k not in BROWSER for k in allowed):
            raise ValueError("[browser] 的 tasks 要写浏览器任务编号列表，可用 " + "、".join(BROWSER))
        allowed = tuple(dict.fromkeys(allowed))
    return Config(tasks, numbers["retries"], span(run.get("retry_after", "10m")), span(run.get("host_rest", "6h")),
                  numbers["quiet_days"], numbers["track_days"], tuple(sorted(hours)), numbers["window_days"],
                  span(process.get("retry_after", "1h")), process.get("translate", True),
                  span(process.get("timeout", "90m")).total_seconds(), ai, dict(limits),
                  browser.get("agent", ""), span(browser.get("timeout", "45m")).total_seconds(),
                  browser.get("client", ""), allowed)


def check() -> str:
    """What the environment check says about the schedule. Names that the source lists do not have are refused here."""
    from . import daily_collect, jike, wechat
    from .http import CollectionError

    config = load()
    try:
        wechat.default_subscriptions()
    except CollectionError:
        pass  # The list itself is broken, which its own line of the check says.
    else:
        text = wechat.LIST.read_text(encoding="utf-8")
        unknown = []
        for name in config.tasks["wechat-frequent"].options["accounts"]:
            try:
                wechat.subscription(name, text)
            except CollectionError:
                unknown.append(name)
        if unknown:
            raise ValueError("wechat-frequent 的 accounts 里这些号不在公众号清单里：" + "、".join(unknown))
    if not jike.listed():
        raise ValueError("社区清单里没有即刻圈子")
    helper = daily_collect.agent(config)  # A helper that is there but unsafe to run is a mistake worth knowing about.
    active = [task for task in config.tasks.values() if task.enabled]
    unset = [STAGES[stage] for stage in STAGES if not config.ai[stage] and stage != "news"]
    text = (f"{len(active)} 个任务启用，{len(config.tasks) - len(active)} 个停用。"
            f"采完即筛，每 6 小时归并事件，每天 {'、'.join(f'{h:02d}:00' for h in config.hours)} 检查遗漏")
    if unset:
        text += "，没有指定客户端的步骤不会运行：" + "、".join(unset)
    text += "。浏览器任务" + ("交给 Codex 在本机 Chrome 里做" if helper == daily_collect.BUILT_IN
                         else "交给自己装的 agent 程序" if helper else "只记待办，等人或 agent 来做")
    if helper and config.browser_tasks is not None:
        text += "，只交接 " + "、".join(config.browser_tasks) + "，其余记待办"
    return text + ("。另有个人设置 " + str(PERSONAL).replace(str(Path.home()), "~") if PERSONAL.is_file() else "")


# ---------------------------------------------------------------- the routine's own records

def stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def moment(text: str) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


@contextmanager
def book(directory: Path, *, create=True):
    """The routine's records. Looking at them must not leave a file behind."""
    path = directory / BOOK
    if not create and not path.is_file():
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            db.executescript(SCHEMA)
            yield db
        return
    if create:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = path if create else path.absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(target, timeout=30, uri=not create)) as db:
        db.row_factory = sqlite3.Row
        if create:
            db.executescript(SCHEMA)
            for table, columns in ADDED.items():
                have = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
                for name, kind in columns.items():
                    if name not in have:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
        yield db


def resting(db, now: datetime) -> dict:
    """The sites that are being left alone right now, and until when."""
    if not _has(db, "hosts"):
        return {}
    return dict(db.execute("SELECT host, until FROM hosts WHERE until>? ORDER BY host", (stamp(now),)))


def rest(db, host: str, until: str, since: str, task: str, note: str = "") -> None:
    """A site said no. It is left alone until then, by every task."""
    with db:
        db.execute("""INSERT INTO hosts (host, until, since, task, note) VALUES (?,?,?,?,?)
                      ON CONFLICT(host) DO UPDATE SET until=max(until, excluded.until), since=excluded.since,
                      task=excluded.task, note=excluded.note""", (host, until, since, task, note[:300]))


@contextmanager
def library(directory: Path, name="news.sqlite3"):
    """One of the two libraries, read only. None before it exists."""
    path = directory / name
    if not path.is_file():
        yield None
        return
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        yield db


def _has(db, table) -> bool:
    return db is not None and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                         (table,)).fetchone() is not None


@contextmanager
def only_one(directory: Path, name: str):
    """True when no other call holds this part of the routine. A second one steps aside, it does not wait."""
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / f".daily-{name}.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def slot(now: datetime, every: timedelta, offset: timedelta = timedelta()) -> datetime:
    """The start of the stretch a task is due once in. Counted in UTC, so no change of clocks moves it."""
    return EPOCH + offset + ((now - EPOCH - offset) // every) * every


def process_slot(now: datetime, hours) -> datetime:
    """The latest of the daily hours that has passed, by the clock on the wall.

    Each hour is placed by the rules that held on its own day. Counted from today's offset, seven
    yesterday evening would move by an hour the night the clocks change, and the pass done for it
    would look like one that was never made.
    """
    today = now.astimezone().date()
    starts = [datetime(day.year, day.month, day.day, hour).astimezone()
              for day in (today, today - timedelta(days=1)) for hour in hours]
    return max(start for start in starts if start <= now).astimezone(timezone.utc)


def reported(status, detail):
    """A short daily search is a coverage gap even when the scheduled command finished."""
    return "partial" if status in COMPLETE and detail.get("incomplete_snapshot") else status


def outcome_name(status, detail):
    status = reported(status, detail)
    if status == "empty" and detail.get("discovered"):
        return "有首次发现的待核对条目"
    return NAMES[status]


@dataclass
class Outcome:
    status: str
    new: int = 0
    note: str = ""
    failed: list = field(default_factory=list)  # (what, why) pairs
    unfinished: list = field(default_factory=list)  # Everything that was not read. A retry asks for these.
    rested: list = field(default_factory=list)  # The part of it that a site which said no is keeping back.
    resume: str = ""  # When the first of those sites may be asked again, if known.
    hosts: dict = field(default_factory=dict)  # Sites that turned the program away just now, and until when.
    gaps: list = field(default_factory=list)  # Stretches the reading cannot vouch for.
    extra: dict = field(default_factory=dict)

    def detail(self, ran=None):
        data = dict(self.extra, failed=self.failed, gaps=self.gaps, hosts=sorted(self.hosts))
        if ran is not None:
            data.update(exit=ran.code, command=" ".join(ran.argv))
            if self.status not in COMPLETE:
                data["tail"] = (ran.err.strip() or ran.out.strip())[-1500:]
        return {key: value for key, value in data.items() if value not in ([], {}, "", None)}


@dataclass
class Ran:
    code: int
    out: str = ""
    err: str = ""
    seconds: float = 0.0
    timed_out: bool = False
    argv: tuple = ()


def launch(argv, *, timeout, env=None, echo=None) -> Ran:
    """One command of this program in a process group of its own, ended with all it started when it takes too long."""
    command = [sys.executable, "-m", "my_ai_news", *argv]
    environment = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]), PYTHONUNBUFFERED="1",
                       **(env or {}))
    return _spawn(command, timeout, environment, echo, argv=tuple(argv))


def _spawn(command, timeout, environment, echo, *, argv=(), given=None, cwd=None) -> Ran:
    began = time.monotonic()
    process = subprocess.Popen(command, stdin=subprocess.PIPE if given is not None else subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                               errors="replace", env=environment, start_new_session=True, cwd=cwd)
    kept = ([], [])

    def follow(stream, lines):
        # Whoever reads a pipe to its end closes it. Something the command started may outlive it and keep
        # the pipe open: closing it from outside would then wait for that process for as long as it lives.
        with stream:
            for line in stream:
                lines.append(line)
                if echo:
                    try:
                        echo("    " + line.rstrip("\n"))
                    except (OSError, ValueError):
                        pass  # Nobody is listening any more. The command is still read to its end.

    def deliver():
        # An unresponsive helper can fill the stdin pipe before the parent gets to wait(timeout).
        try:
            with process.stdin as stream:
                stream.write(given)
        except BrokenPipeError:
            pass  # The helper closed its input or the timeout ended it.

    pipes = [Thread(target=follow, args=pair, daemon=True) for pair in zip((process.stdout, process.stderr), kept)]
    if given is not None:
        pipes.append(Thread(target=deliver, daemon=True))
    timed_out = False
    try:
        for thread in pipes:
            thread.start()
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _end(process)
    except BaseException:
        _end(process)
        raise
    # What the command printed last may still be on its way. A pipe held open by something it left
    # running is not waited for beyond that.
    patience = time.monotonic() + LINGER
    for thread in pipes:
        thread.join(timeout=max(0.0, patience - time.monotonic()))
    return Ran(process.returncode, "".join(kept[0]), "".join(kept[1]), time.monotonic() - began, timed_out, argv)


def _end(process):
    """A reviewer starts a model client of its own. Ending the group ends that too.

    Everything in the group is asked to stop, and what is still there a little later is stopped
    outright: the command itself, or something it started that did not listen.
    """
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    patience = time.monotonic() + GRACE
    while time.monotonic() < patience:
        try:
            os.killpg(process.pid, 0)
        except (ProcessLookupError, PermissionError):
            break  # Nobody is left.
        if process.poll() is None:
            break  # The command itself did not listen. Waiting longer for the others is pointless.
        time.sleep(0.1)
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    process.wait()


@dataclass(frozen=True)
class ForcedRound:
    tick: int
    job: str
    tasks: tuple[str, ...]
    began: datetime
    after_run: int

    def attempts(self, db):
        """Last recorded attempt for each task, including earlier resumes."""
        return {r["task"]: r for r in db.execute("""
            SELECT task, outcome, detail FROM attempts
            WHERE tick>=? AND json_extract(detail, '$.forced')=? ORDER BY id
        """, (self.tick, self.tick))}


def _resume(db, number):
    row = _has(db, "forced_rounds") and db.execute("""
        SELECT f.*, t.began FROM forced_rounds f JOIN ticks t ON t.id=f.tick WHERE f.tick=?
    """, (number,)).fetchone()
    if not row:
        raise ValueError(f"当前数据目录没有第 {number} 轮强制采集，请核对轮号和数据目录")
    return ForcedRound(number, row["job"], tuple(json.loads(row["tasks"])), moment(row["began"]), row["after_run"]), row


@dataclass
class Context:
    directory: Path
    config: Config
    now: datetime
    run: object = launch
    echo: object = None
    client: str = ""  # Given on the command line: every stage uses this one for this call.
    clock: object = None  # The time as it moves on while tasks run. now stays where the call began.
    lines: list = field(default_factory=list)
    progress: object = None  # Only the scheduled owner watches committed account batches.
    forced: ForcedRound | None = None

    def __post_init__(self):
        self.clock = self.clock or (lambda: datetime.now(timezone.utc) if self.run is launch else self.now)

    def say(self, text=""):
        self.lines.append(text)
        if self.echo:
            self.echo(text)

    def start(self, argv, *, timeout, env=None, quiet=False) -> Ran:
        """Run one command against this call's own directory. Without it a command would use the everyday one."""
        return self.run([*argv, "--data-dir", str(self.directory)], timeout=timeout, env=env,
                        echo=None if quiet else self.echo)


def _state(db, name):
    row = db.execute("SELECT * FROM tasks WHERE id=?", (name,)).fetchone()
    blank = dict(id=name, tried="", done="", slot="", tries=0, wait_until="", outcome="", note="",
                 unfinished="[]", rested="[]", resume="")
    return {**blank, **dict(row)} if row else blank


def _settle(db, tick, name, began, seconds, outcome: Outcome, start: datetime, config: Config, ran=None, *,
            pause=None, finished=None):
    """Write one attempt down, and move the task on or set when it may be tried again.

    pause is the wait before the first retry, when it is not the one collecting tasks share.
    """
    end = finished or began + timedelta(seconds=seconds)
    state = _state(db, name)
    tries = state["tries"] if state["slot"] == stamp(start) else 0
    wait = resume = ""
    done = state["done"]
    if outcome.status in COMPLETE:
        done, tries = stamp(began), tries + 1
    elif outcome.status in ("partial", "error", "timeout", "down", "resting"):
        tries += 1
        if outcome.rested:
            resume = max(outcome.resume or stamp(end + config.host_rest), stamp(end))
        if outcome.unfinished and not set(map(str, outcome.unfinished)) - set(map(str, outcome.rested)):
            # All that is left is kept back by sites that said no. Asking sooner than they allow gains nothing.
            wait = resume
        else:
            wait = stamp(end + (pause or config.retry_after) * 2 ** (tries - 1))
    with db:
        db.execute("""INSERT INTO attempts (tick, task, began, seconds, outcome, new, note, detail)
                      VALUES (?,?,?,?,?,?,?,?)""",
                   (tick, name, stamp(began), round(seconds, 1), outcome.status, outcome.new, outcome.note,
                    json.dumps(outcome.detail(ran), ensure_ascii=False)))
        # Manual collections have their own retry history. Neither success nor failure
        # spends a scheduled slot or changes its backoff. New material still enters the inbox.
        if not outcome.extra.get("forced"):
            db.execute("""INSERT INTO tasks (id, tried, done, slot, tries, wait_until, outcome, note, unfinished,
                                             rested, resume)
                          VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET tried=excluded.tried,
                          done=excluded.done, slot=excluded.slot, tries=excluded.tries, wait_until=excluded.wait_until,
                          outcome=excluded.outcome, note=excluded.note, unfinished=excluded.unfinished,
                          rested=excluded.rested, resume=excluded.resume""",
                       (name, stamp(end), done, stamp(start), tries, wait, outcome.status, outcome.note,
                        json.dumps(outcome.unfinished, ensure_ascii=False),
                        json.dumps(outcome.rested, ensure_ascii=False), resume))
        fresh = outcome.new or outcome.extra.get("discovered")
        if name in config.tasks and (fresh or outcome.extra.get("updated_material")
                                     or outcome.status in (*COMPLETE, "partial")):
            from . import daily_queue
            daily_queue.enqueue(db, daily_queue.CHANNEL[name], stamp(end), priority=0 if fresh else 1)


def settled(state, start: datetime) -> bool:
    """Whether the stretch that begins at start is done: the last attempt was made for it, and read everything.

    Judged by the stretch an attempt was made for, not by the clock when it ended. A round that runs
    on past a boundary has done the work of the stretch it began in, not of the next one.
    """
    return state["slot"] == stamp(start) and state["outcome"] in COMPLETE


def standing(db, task: Task, now: datetime, config: Config):
    """Whether a task is due, and if not, why and when it is next.

    A new slot always starts afresh. A site that said no is kept out of it by name, see resting(),
    so the rest of the task does not wait for that site.
    """
    start = slot(now, task.every, task.offset)
    state = _state(db, task.id)
    if not task.enabled:
        return "off", start, state
    if settled(state, start):
        return "done", start, state
    if (task.id == "x-discover" and task.every == timedelta(days=1) and start.date() < now.date()
            and state["slot"] != stamp(start)):
        # This is a rolling 48-hour search, not a dated archive. Starting yesterday's missed search
        # now would spend today's two quotas a second time at the configured hour. An existing job
        # can still be verified and saved without paying for another search.
        from .daily_collect import discover_root
        if not (discover_root() / f"daily-{start:%Y%m%d}.job").exists():
            state["wait_until"] = stamp(start + task.every)
            state["note"] = "等今天的搜索时段，不额外发送昨天错过的滚动搜索"
            return "waiting", start, state
    if state["slot"] == stamp(start):
        if state["tries"] > config.retries:
            # The tries may all have gone on other sources while a site that said no kept some back.
            # Those are owed one go when that site may be asked again, however many tries are spent.
            if json.loads(state["rested"]) and state["resume"] and now >= moment(state["resume"]):
                return "due", start, state
            return "spent", start, state
        if state["wait_until"] and now < moment(state["wait_until"]):
            return "waiting", start, state
    return "due", start, state


# ---------------------------------------------------------------- one call

def run(directory: Path, *, only=None, tasks=(), force=False, resume_force=None, within=None, client="", dry_run=False,
        scheduled=False, quiet=False, now=None, runner=launch, config=None, clock=None) -> int:
    """Do what is due and end. Collecting and reviewing each step aside for a call that is already at it."""
    from . import daily_process, daily_queue, daily_report

    config = config or load()
    now = now or datetime.now(timezone.utc)
    if unknown := [name for name in tasks if name not in config.tasks]:
        raise ValueError("不认识的任务：" + "、".join(unknown) + "。可用的任务：" + "、".join(config.tasks))
    if client and client not in ("claude", "codex", "local"):
        raise ValueError("--client 只能写 claude、codex 或 local")
    forced = None
    if resume_force is not None:
        if scheduled or force or only == "process" or tasks:
            raise ValueError("--resume-force 沿用原轮的任务，不能和 --force、--scheduled、--only process 或 --task 同用")
        if not 0 < resume_force < 2 ** 63:
            raise ValueError("请填写有效的手动采集轮号")
        with book(directory, create=False) as db:
            forced, original = _resume(db, resume_force)
        force, client = True, client or original["client"]
        if original["named"]:
            tasks = forced.tasks
        if original["collect_only"]:
            only = "collect"
    if scheduled and (only or tasks or force):
        raise ValueError("--scheduled 用于整套日常运行，不能和 --only、--task 或 --force 同用")
    if dry_run:
        print(daily_report.plan(directory, config, now, only=only, tasks=tasks, force=force, client=client,
                                scheduled=scheduled, forced=forced))
        return 0
    # Whoever watches a log wants each line as it happens, not when the call ends.
    ctx = Context(directory, config, now, run=runner, echo=None if quiet else lambda text: print(text, flush=True),
                  client=client, clock=clock, forced=forced)
    began = time.monotonic()
    results, staged = [], []
    with book(directory) as db:
        with db:
            first = db.execute("INSERT OR IGNORE INTO meta VALUES ('enabled', ?)", (stamp(now),)).rowcount
            new_round = force and only != "process" and not forced
            # Chrome checkpoints have subsecond precision. Keep the original boundary on resume.
            at = now.astimezone(timezone.utc).isoformat() if new_round else stamp(now)
            tick = db.execute("INSERT INTO ticks (began, part) VALUES (?, ?)", (at, only or "all")).lastrowid
            if new_round:
                from . import daily_collect
                names = tuple(tasks) or tuple(t.id for t in config.tasks.values() if t.enabled)
                job = f"manual-{now:%Y%m%d}-{tick}-{secrets.token_hex(8)}"
                after = daily_collect.marks(directory)["channel"]
                ctx.forced = ForcedRound(tick, job, names, now, after)
                db.execute("INSERT INTO forced_rounds VALUES (?,?,?,?,?,?,?)",
                           (tick, job, json.dumps(names), after, bool(tasks), bool(only or tasks), client))
        if ctx.forced:
            ctx.say(f"手动采集第 {ctx.forced.tick} 轮，中断后用 ./news daily run --resume-force {ctx.forced.tick} 继续")
        if first:
            ctx.say("第一次运行日常流程。从现在起入库的内容会被追踪，之前已有的沿用原来的范围规则，不补跑历史。")
        note = f"手动采集第 {ctx.forced.tick} 轮" if ctx.forced else ""
        try:
            if not only and not tasks:
                results, staged = daily_queue.run(ctx, db, tick, force=force, within=within, scheduled=scheduled)
            elif only != "process":
                for browser in (False, True):
                    results.extend(daily_queue.collect(ctx, tick, browser, force, within, chosen=tasks))
            else:
                with only_one(directory, "process") as free:
                    if free:
                        staged = daily_process.process(ctx, db, tick, force=force and only == "process")
                    else:
                        ctx.say("另一轮集中处理还在进行，这次不重复处理。")
        except KeyboardInterrupt:
            note = "中断"
            raise
        finally:
            with db:
                db.execute("UPDATE ticks SET ended=?, note=? WHERE id=?", (stamp(ctx.clock()), note, tick))
        waiting = db.execute("SELECT count(*) FROM todos WHERE state<>'done'").fetchone()[0]
    text = daily_report.summary(results, staged, time.monotonic() - began, waiting)
    if ctx.forced:
        text += f" · 手动采集第 {ctx.forced.tick} 轮（续跑 --resume-force {ctx.forced.tick}）"
    # A quiet call still leaves one line in the log of whatever started it.
    print(text, flush=True) if quiet else ctx.say(text)
    failed = {"error", "timeout", "down"}
    if ctx.forced:
        failed.add("busy")
    return int(any(outcome.status in failed for _, outcome in results + staged))


def note_todo(directory: Path, key: str, *, block=False, page="", note="", now=None) -> str:
    """A person, or the agent reading for them, says a site is waiting for a person, or that it is readable again."""
    from . import daily_collect

    if key not in daily_collect.BROWSER:
        raise ValueError("待办编号只能是：" + "、".join(daily_collect.BROWSER))
    at = stamp(now or datetime.now(timezone.utc))
    with book(directory) as db:
        if key == "news-review":
            db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM todos WHERE key=?", (key,)).fetchone()
        detail = json.loads(row["detail"]) if row and row["state"] != "done" else {}
        holds = daily_collect.review_holds(db, detail) if key == "news-review" else {}
        if key == "news-review" and "by_site" not in detail and (holds or block):
            from . import daily_process
            _, current = daily_process.review_queue(directory)
            if current:
                detail = current
        if block:
            if not page.startswith("https://") or not note.strip():
                raise ValueError("--block 要同时写 --page 页面地址 和 --note 情况说明，地址以 https:// 开头")
            if key == "news-review":
                site = daily_collect.review_site(page)
                if row and row["state"] == "blocked" and not holds:
                    raise ValueError("旧版整项暂停可能涉及多家媒体，原记录已保留。请先核实原验证页面。")
                holds[site] = dict(page=page, note=note.strip()[:300])
                daily_collect.save_review_holds(db, holds)
                daily_collect.scope_reviews(detail, holds)
                state = "open" if detail["ready"] else "blocked"
                daily_collect.todo(db, key, daily_collect.BROWSER[key][0], detail, at,
                                   state=state, page=page, note=holds[site]["note"])
                return (f"已暂停 {site} 的原文复核，其他媒体可继续。验证完成后运行 "
                        f"./news daily todo --resume news-review --page {shlex.quote(page)}")
            daily_collect.todo(db, key, daily_collect.BROWSER[key][0], json.loads(row["detail"]) if row else {}, at,
                               state="blocked", page=page, note=note.strip()[:300])
            more = ("这条待办管六个网站，现在六家都停了。只想停一家时先 --resume，再用 "
                    "./news news-chrome mark --state blocked 记那个栏目。") if key == "news-chrome" else ""
            return (f"已记下 {key} 在等人工验证：{page}。验证前程序和 agent 都不会再请求这个网站，其他任务照常。"
                    f"{more}验证完成后运行 ./news daily todo --resume {key}")
        if key == "news-review" and holds:
            if not page and len(holds) > 1:
                raise ValueError("多家媒体正在等验证，请用 --page 指定已完成验证的原文地址")
            site = daily_collect.review_site(page) if page else next(iter(holds))
            if site not in holds or (page and holds[site]["page"] != page):
                raise ValueError("请使用待办中记录的验证页面，其他网站保持暂停")
            del holds[site]
            daily_collect.save_review_holds(db, holds)
            daily_collect.scope_reviews(detail, holds)
            remaining = next(iter(holds.values()), {})
            with db:
                db.execute("""UPDATE todos SET state=?, detail=?, page=?, note=?, updated=?, closed='', handed='', resumed=?
                              WHERE key='news-review'""",
                           ("blocked" if holds and not detail["ready"] else "open",
                            json.dumps(detail, ensure_ascii=False), remaining.get("page", ""),
                            remaining.get("note", ""), at, at))
                from . import daily_queue
                daily_queue.enqueue(db, key, at)
            return f"已恢复 {site} 的原文复核，另有 {len(holds)} 家仍在等验证。"
        if key == "news-review" and page:
            raise ValueError("没有匹配的分站验证记录，旧版整项暂停请先核实全部验证页面")
        # One site of several may be waiting while the to-do itself stays open for the others. The sections
        # are looked at as they stand now: one may have met a check since the routine last came by.
        stuck = daily_collect.stuck_now(directory, row["resumed"] if row else "") if key == "news-chrome" else []
        if not stuck and (not row or row["state"] == "done" or (
                row["state"] != "blocked" and not json.loads(row["detail"]).get("blocked"))):
            return f"{key} 现在没有在等人工验证。"
        if not row or row["state"] == "done":
            daily_collect.todo(db, key, daily_collect.BROWSER[key][0], dict(blocked=stuck), at)
        post = key == "linuxdo" and row and row["page"].startswith("https://linux.do/t/")
        with db:
            # Checks met before this moment count as passed. The next call may hand the work out again,
            # as if this slot had not been tried.
            db.execute("UPDATE todos SET state='open', updated=?, note='', page='', handed='', resumed=? "
                       "WHERE key=?", (at, at, key))
            db.execute("UPDATE tasks SET outcome='', tries=0, wait_until='' WHERE id=? AND (? OR outcome='blocked')",
                       (key, not post))
            if key in ("news-review", "community-bodies") or post:
                from . import daily_queue

                target = "community-bodies" if post else key
                if post:
                    db.execute("UPDATE todos SET handed='' WHERE key=?", (target,))
                    db.execute("UPDATE todos SET state='done', closed=? WHERE key=?", (at, key))
                daily_queue.enqueue(db, target, at)
                return f"已恢复 {key}。已将 {target} 放回处理队列。想马上做，运行 ./news daily run"
        return f"已恢复 {key}。下一次运行会从断点接着做。"


def main(args) -> int:
    from . import daily_report
    from .state import DEFAULT_DIR

    directory = args.data_dir or DEFAULT_DIR
    now = datetime.now(timezone.utc)
    if args.action == "run":
        return run(directory, only=args.only, tasks=args.task or (), force=args.force, resume_force=args.resume_force,
                   within=span(args.within).total_seconds() if args.within else None, client=args.client or "",
                   dry_run=args.dry_run, quiet=args.quiet, scheduled=args.scheduled)
    if args.action == "status":
        print(daily_report.status(directory, load(), now, as_json=args.json))
    elif args.action == "report":
        print(daily_report.last(directory, args.last) if args.last else
              daily_report.report(directory, load(), now, args.days))
    elif args.action == "todo":
        if args.block or args.resume:
            print(note_todo(directory, args.block or args.resume, block=bool(args.block), page=args.page or "",
                            note=args.note or ""))
        else:
            print(daily_report.todo_list(directory, as_json=args.json))
    else:
        print(daily_report.schedule(directory, args.output, args.task or ()))
    return 0
