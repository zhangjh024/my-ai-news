"""The collecting half of the daily routine: what each task runs, and what the libraries say it achieved."""

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from hashlib import blake2s
import json
import os
from pathlib import Path
import re
import shutil
import stat
from urllib.parse import urlsplit

from . import daily
from .daily import COMPLETE, Outcome, library, slot, stamp

OUTSIDE = "x/outside-list"
# How the collectors say that a site was not asked at all: it was named on the command line, or it had
# turned the same command away a moment earlier.
NAMED, EARLIER = "按指定跳过", "同域名本轮已遇到访问限制"
ELSEWHERE = ("已有 X 采集在运行",)  # How a collector says another copy of itself is at work.
SIMPLE = {
    "v2ex": (["gather", "--channel", "v2ex"], "v2ex"),
    "forum-google": (["gather", "--channel", "forum", "--forum", "google"], "forum/google"),
    "forum-grok": (["gather", "--channel", "forum", "--forum", "grok"], "forum/grok"),
    "models": (["gather", "--channel", "models"], "models"),
    "trending": (["gather", "--channel", "github", "--github", "trending"], "trending"),
    "github-search": (["gather", "--channel", "github", "--github", "search"], "github-search"),
    "hf-blog": (["gather", "--channel", "hf-blog"], "hf-blog"),
}
# What a person or a browser agent is told for each browser task, and where the method is written down.
BROWSER = {
    "linuxdo": ("在本机 Chrome 读 Linux.do 当天热门，写成文件后用 ./news gather --channel linuxdo --linuxdo-file 文件 入库",
                "docs/sources/communities/how-to-collect-linuxdo.md"),
    "producthunt": ("在本机 Chrome 读 Product Hunt 的全部发布榜，每天一个文件，"
                    "用 ./news gather --channel producthunt --producthunt-file 文件 入库",
                    "docs/sources/communities/how-to-collect-producthunt.md"),
    "news-chrome": ("按 ./news news-chrome plan 列出的栏目，在本机 Chrome 补采六家媒体，预览、入库后用 "
                    "./news news-chrome mark 记进度", "docs/sources/news/chrome.md"),
    "news-review": ("按 ./news news-chrome queue 列出的报道，在本机 Chrome 读原文，写好复核文件后用 "
                    "./news news-chrome review 文件 记下结果", "docs/sources/news/chrome.md"),
    "community-bodies": ("清单里的社区帖正文程序读不到，要在浏览器里读，写成文件后用 "
                         "./news community-review --bodies 文件 --client 客户端 导入并复核",
                         "docs/sources/communities/review.md"),
}


@dataclass
class Reading:
    """One source as the logs show it after a command: a feed, an official source, a news site."""
    name: str
    status: str  # ok, partial, error or resting
    note: str = ""
    day: str = ""
    new: int = 0
    host: str = ""  # The site that said no in this very reading. Empty when it was only passed over.
    again: str = ""  # What to name when asking for it once more.
    held: bool = False  # A site that said no stands in the way. Asking before its rest is over gains nothing.
    until: str = ""  # When that rest is over, if known.
    waiting: int = 0  # Article pages left after reading a news listing.
    discovered: int = 0  # First sightings in the official review log, not confirmed releases.

    @property
    def key(self):
        return self.again or self.name


@dataclass
class Step:
    """One command, and which of the readings it leaves belong to which task."""
    tasks: dict
    argv: list
    watch: str
    timeout: float
    unit: str = "个入口"
    after: list = field(default_factory=list)  # Commands that follow whether or not the first one succeeded.
    # For each task, the sources the command sets out to read, by the name a reading of them goes under.
    # One that leaves no reading when the command is cut short was never reached, and counts as unread.
    expect: dict = field(default_factory=dict)
    beyond: tuple = ()  # Tasks whose command finds more to read than can be listed beforehand.


def _flat(option, values):
    return [part for value in values for part in (option, str(value))]


def named(kind, only=()) -> list:
    """The names under which a command files what it reads: accounts, handles, source ids, sites, circles, boards.

    only narrows them to what a retry asks for. Nothing when the list itself cannot be read: the command
    then says why, and nothing is expected of it beforehand.
    """
    from .http import CollectionError
    try:
        if kind == "wechat":
            from . import wechat
            # A reading goes under the first name the list gives a feed, whatever name it was asked by.
            return list((wechat.subscriptions(only) if only else wechat.default_subscriptions()).values())
        if kind == "x":
            from . import x_accounts
            return [account.handle for account in x_accounts.chosen(only)]
        if kind == "official":
            return list(only) or [source.id for source in daily.catalog.load() if source.rule]
        if kind == "news":
            from . import news_text
            return [site.id for site in news_text.load() if site.listing and (not only or site.id in only)]
        if kind == "jike":
            from . import jike
            return jike.listed()
        if kind == "reddit":
            from . import reddit
            return reddit.subreddits(())
    except (CollectionError, ValueError, OSError):
        return []
    raise ValueError(kind)


def missed_days(directory, feed, today, back):
    from .gather import _missed
    with library(directory) as raw:
        if not daily._has(raw, "channel_runs"):
            return []
        return _missed(raw, feed, today, back)


def steps(ctx, due, again):
    """The commands for what is due. Tasks of one source that are due together share one command.

    again holds, for a task tried before in this slot, what that attempt left unread. Only that is asked for.
    """
    tasks, left, made = ctx.config.tasks, list(due), []
    limit = lambda *names: max(tasks[name].timeout for name in names)

    def take(*names):
        found = [name for name in names if name in left]
        for name in found:
            left.remove(name)
        return found

    while left:
        # Until nothing is left: a task whose companion is only retried in part is not taken along,
        # and gets a command of its own on the next turn.
        name = left[0]
        if name in SIMPLE:
            argv, feed = SIMPLE[name]
            command = list(argv)
            if name == "github-search" and ctx.forced:
                command += ["--github-refresh", ctx.forced.job]
            made.append(Step({take(name)[0]: lambda r, feed=feed: r.name == feed}, command, "channel", limit(name),
                             expect={name: [feed]}))
        elif name in ("news", "techmeme"):
            if "news" in left:
                only = again.get("news", ())
                found = take("news") + ([] if only and "techmeme" not in only else take("techmeme"))
                argv = ["news-text", "--limit", str(tasks["news"].options.get("pages", 5)), *_flat("--site", only)]
            else:
                only, found, argv = (), take("techmeme"), ["news-text", "--site", "techmeme"]
            parts = {"news": lambda r: r.name != "techmeme", "techmeme": lambda r: r.name == "techmeme"}
            expect = {"news": [site for site in named("news", only) if site != "techmeme"],
                      "techmeme": named("news", ["techmeme"])}
            made.append(Step({key: parts[key] for key in found}, argv, "news", limit(*found), "家",
                             expect={key: expect[key] for key in found}))
        elif name in ("wechat", "wechat-frequent"):
            often = set(named("wechat", tasks["wechat-frequent"].options["accounts"]))
            if "wechat" in left:
                # A second try for a few accounts says nothing about the frequent ones, which then get a call of their own.
                only = again.get("wechat", ())
                found = take("wechat") + ([] if only else take("wechat-frequent"))
            else:
                found = take("wechat-frequent")
                only = again.get("wechat-frequent") or sorted(tasks["wechat-frequent"].options["accounts"])
            asked = named("wechat", only)
            parts = {"wechat": lambda r: True, "wechat-frequent": lambda r: r.key in often}
            expect = {"wechat": asked, "wechat-frequent": [account for account in asked if account in often]}
            made.append(Step({key: parts[key] for key in found}, ["gather", "--channel", "wechat", *_flat("--account", only)],
                             "channel:wechat/", limit(*found), "个号", expect={key: expect[key] for key in found}))
        elif name in ("hn", "hn-recheck"):
            today = (ctx.forced.began if ctx.forced else ctx.now).date()
            found, days = take("hn", "hn-recheck"), []
            if "hn" in found:
                days += again.get("hn") or [today]
            if "hn-recheck" in found:
                back = tasks["hn-recheck"].options.get("days", [1, 2, 3, 6])
                # The regular days, then any day of the last week that no reading covered after it had ended.
                days += again.get("hn-recheck") or [*(today - timedelta(days=n) for n in back),
                                                    *missed_days(ctx.directory, "hn", today, 0)]
            days = list(dict.fromkeys(str(day) for day in days))
            parts = {"hn": lambda r, d=str(today): r.day == d, "hn-recheck": lambda r, d=str(today): r.day != d}
            expect = {"hn": [day for day in days if day == str(today)],
                      "hn-recheck": [day for day in days if day != str(today)]}
            made.append(Step({key: parts[key] for key in found}, ["gather", "--channel", "hn", *_flat("--hn-date", days)],
                             "channel:hn", limit(*found), "个发帖日", expect={key: expect[key] for key in found}))
        elif name in ("papers", "papers-recheck"):
            found = take("papers-recheck", "papers")
            argv = ["gather", "--channel", "papers"]
            if "papers-recheck" in found:
                argv += ["--papers-back", str(tasks["papers-recheck"].options.get("back", 2))]
            # The newest edition is read either way, and the walk back starts from it. Which editions
            # come before it only the site says, so nothing can be expected of them beforehand.
            parts = {"papers": lambda r: not r.day, "papers-recheck": lambda r: True}
            made.append(Step({key: parts[key] for key in found}, argv, "channel:papers", limit(*found), "期",
                             expect={key: ["papers"] for key in found}, beyond=("papers-recheck",)))
        elif name == "jike":
            circles = named("jike")
            made.append(Step({take(name)[0]: lambda r: True}, ["gather", "--channel", "jike", *_flat("--circle", circles)],
                             "channel:jike/", limit(name), "个圈子", expect={name: ["jike/" + circle for circle in circles]}))
        elif name == "official":
            only = again.get(name, ())
            argv = ["gather", "--channel", "official", *_flat("--source", only)]
            if ctx.forced:
                argv.append("--all-prompts")
            if tasks[name].options.get("browser"):
                argv.append("--browser")
            made.append(Step({take(name)[0]: lambda r: True}, argv, "official", limit(name), "个来源",
                             expect={name: named("official", only)}))
        elif name == "x":
            only = again.get(name, ())
            argv = ["gather", "--channel", "x", *_flat("--x-handle", only)]
            made.append(Step({take(name)[0]: lambda r: r.name != OUTSIDE}, argv, "channel:x/", limit(name), "个账号",
                             expect={name: named("x", only)}))
        elif name == "reddit" and tasks[name].options.get("source", "redlisten") == "redlisten":
            boards = named("reddit")
            # A retry of a dated archive run can still be on file when changing sources.
            failed = {key.partition(" ")[0] for key in again.get(name, ())}
            only = [board for board in boards if board in failed]
            argv = ["gather", "--channel", "reddit", "--reddit-source", "redlisten", *_flat("--subreddit", only)]
            made.append(Step({take(name)[0]: lambda r: not r.day}, argv, "channel:reddit/", limit(name),
                             "个版块", expect={name: only or boards}))
        elif name == "reddit":
            back = tasks[name].options.get("back", 4)
            argv = ["gather", "--channel", "reddit", "--reddit-back", str(back)]
            asked = [f"{board} {ctx.now.date() - timedelta(days=n)}" for board in named("reddit")
                     for n in range(1, back + 1)]
            # The command itself adds the days of the last week that were never read.
            made.append(Step({take(name)[0]: lambda r: True}, argv, "channel:reddit", limit(name), "次读取",
                             expect={name: asked}, beyond=(name,)))
        elif name == "x-discover":
            made.append(_discover(ctx, take(name)[0], limit(name)))
        else:
            left.remove(name)  # Nothing here knows how to collect it.
    return made


def discover_root():
    from .state import DEFAULT_DIR
    return DEFAULT_DIR / "x-discover"


def _discover(ctx, name, timeout):
    """Scheduled searches belong to a slot. A manual search belongs only to its round."""
    task = ctx.config.tasks[name]
    job = ctx.forced.job if ctx.forced else f"daily-{slot(ctx.now, task.every, task.offset):%Y%m%d}"
    if (discover_root() / (job + ".job")).exists():
        return Step({name: lambda r: True}, ["x-discover", "--verify", job, "--timeout", "600"], "channel:x/",
                    timeout, "个账号", after=[["x-discover", "--save", job]])
    return Step({name: lambda r: True}, ["x-discover", "--once", job], "channel:x/", timeout, "个账号")


def marks(directory) -> dict:
    """Where every log stands before a command, so that only what it adds is read afterwards."""
    found = dict(channel=0, official=0, listing=0, gap=0)
    with library(directory) as raw:
        for key, table in (("channel", "channel_runs"), ("official", "runs"), ("listing", "news_listings"),
                           ("gap", "channel_gaps")):
            if daily._has(raw, table):
                found[key] = raw.execute(f"SELECT coalesce(max(id), 0) FROM {table}").fetchone()[0]
    return found


def _handles():
    from . import x_accounts
    return {account.feed: account.handle for account in x_accounts.shown().values()}


def _stopped(reading, observed, idle, rest) -> Reading:
    """Tell a site that said no in this reading from one that was passed over because it had said so before.

    Only the first is news, and only it starts a rest. Either way nothing is gained by asking again soon.
    """
    host, reading.host = reading.host, ""
    if NAMED in reading.note:
        reading.status, reading.held, reading.until = "resting", True, idle.get(host, "")
    elif EARLIER in reading.note:
        reading.status, reading.held = "resting", True
    elif host:
        reading.host, reading.held = host, True
        reading.until = stamp(datetime.fromisoformat(observed).astimezone() + rest)
        # Monthly quotas can mean a longer wait than the usual six hours.
        if host == "api.redlisten.com" and (match := re.search(r"最早重试 (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00)$",
                                                               reading.note)):
            reading.until = max(reading.until, match[1])
    return reading


def readings(directory, mark, watch, idle=None, rest=timedelta(hours=6)) -> list[Reading]:
    """What a command left in the logs. A source read twice in one command is judged by its last reading.

    idle holds the sites the command was told to pass over, and until when each is being left alone.
    """
    found, idle = {}, idle or {}
    with library(directory) as raw:
        if watch.startswith("channel") and daily._has(raw, "channel_runs"):
            prefix = watch.partition(":")[2]
            handles = _handles() if prefix == "x/" else {}
            for row in raw.execute("SELECT * FROM channel_runs WHERE id>? ORDER BY id", (mark["channel"],)):
                feed = row["feed"]
                if prefix and not feed.startswith(prefix):
                    continue
                new = raw.execute("SELECT count(*) FROM channel_entries WHERE feed=? AND first_run=?",
                                  (feed, row["id"])).fetchone()[0]
                status = row["status"] if row["status"] in ("ok", "partial") else "error"
                note = row["note"] if row["status"] != "running" else "采集中断，没有读完"
                before = found.get((feed, row["query_day"]))
                again = (feed.partition("/")[2] if feed.startswith("wechat/") else handles.get(feed, "")
                         if prefix == "x/" else f"{feed.partition('/')[2]} {row['query_day']}".strip()
                         if feed.startswith("reddit/") else row["query_day"])
                found[feed, row["query_day"]] = _stopped(
                    Reading(feed, status, note, row["query_day"], new + (before.new if before else 0),
                            row["stopped_host"], again), row["observed"], idle, rest)
            # Once a site has said no, a command gives everything it has left the same answer without asking.
            said = {reading.note: reading.until for reading in found.values() if reading.host}
            for reading in found.values():
                if reading.status == "error" and not reading.held and reading.note in said:
                    reading.status, reading.held, reading.until = "resting", True, said[reading.note]
        elif watch == "official" and daily._has(raw, "runs"):
            stops = dict(raw.execute("SELECT run, host FROM access_stops")) if daily._has(raw, "access_stops") else {}
            for row in raw.execute("SELECT * FROM runs WHERE id>? ORDER BY id", (mark["official"],)):
                new, discovered = raw.execute("""
                    SELECT count(*) FILTER (WHERE kind='new'),
                           count(*) FILTER (WHERE kind='review' AND previous IS NULL)
                    FROM changes WHERE run=?
                """, (row["id"],)).fetchone()
                status = {"baseline": "ok", "ok": "ok", "partial": "partial"}.get(row["status"], "error")
                note = row["note"] if row["status"] != "running" else "采集中断，没有读完"
                found[row["source"], ""] = _stopped(
                    Reading(row["source"], status, note, "", new, stops.get(row["id"], ""), row["source"],
                            discovered=discovered),
                    row["observed"], idle, rest)
        elif watch == "news" and daily._has(raw, "news_listings"):
            from .news_text import BLOCKED, COOLING, PAGES_BLOCKED, RESTING
            for row in raw.execute("SELECT * FROM news_listings WHERE id>? ORDER BY id", (mark["listing"],)):
                status = {"ok": "ok", PAGES_BLOCKED: "partial", RESTING: "resting"}.get(row["status"], "error")
                reading = Reading(row["site"], status, row["note"], "", row["fresh"], "", row["site"],
                                  waiting=row["waiting"] or 0)
                if row["status"] in (BLOCKED, PAGES_BLOCKED, RESTING):
                    # The news reader keeps a rest of its own for each site, and passes the site over until then.
                    last = raw.execute("SELECT max(observed) FROM news_listings WHERE site=? AND status IN (?,?)",
                                       (row["site"], BLOCKED, PAGES_BLOCKED)).fetchone()[0]
                    reading.held = True
                    reading.until = stamp(datetime.fromisoformat(last) + COOLING) if last else ""
                found[row["site"], ""] = reading
    return list(found.values())


def gaps(directory, mark, watch) -> list[tuple[str, str]]:
    """Stretches a reading could not vouch for, as (source, what happened) pairs."""
    found = []
    with library(directory) as raw:
        if watch.startswith("channel") and daily._has(raw, "channel_gaps"):
            prefix = watch.partition(":")[2]
            found += [(row["feed"], f"{row['kind']}：{row['note']}") for row in raw.execute(
                "SELECT * FROM channel_gaps WHERE id>? ORDER BY id", (mark["gap"],))
                if not prefix or row["feed"].startswith(prefix.rstrip("/"))]
        elif watch == "news" and daily._has(raw, "news_listings"):
            found += [(row["site"], "列表断档：" + row["note"]) for row in raw.execute(
                "SELECT * FROM news_listings WHERE id>? AND overlap=0 ORDER BY id", (mark["listing"],))]
    return found


def summarize(found, holes, unit="个入口") -> Outcome:
    """One task's readings as one ending. Four things are kept apart: nothing new, something left out,
    nothing read at all, and a site that is being left alone."""
    good = [r for r in found if r.status == "ok"]
    bad = [r for r in found if r.status in ("partial", "error")]
    resting = [r for r in found if r.status == "resting"]
    new = sum(r.new for r in found)
    if not bad and not resting:
        status = "ok" if new else "empty"
    elif good or any(r.status == "partial" for r in bad):
        status = "partial"
    else:
        status = "error" if bad else "resting"
    note = (f"读全 {len(good)}/{len(found)} {unit}" if len(found) > 1
            else {"ok": "读全", "partial": "没读全", "error": "没读到", "resting": "前不久被挡，这次没有请求"}[found[0].status])
    discovered = sum(r.discovered for r in found)
    if new or not discovered:
        note += f"，新增 {new} 条" if new else "，没有新增"
    if discovered:
        note += f"，{discovered} 条首次发现、待核对"
    if resting and len(found) > 1:
        note += f"，其中 {len(resting)} 个因为网站前不久挡住了程序、这次没有请求"
    hosts = {}
    for reading in found:
        if reading.host:
            hosts[reading.host] = max(hosts.get(reading.host, ""), reading.until)
    if hosts:
        note += f"，被 {'、'.join(sorted(hosts))} 挡住，暂时不再请求"
    if holes:
        note += f"，{len(holes)} 处可能有缺口"
    if waiting := sum(r.waiting for r in found):
        note += f"，当时还有 {waiting} 篇等文章页"
    left = bad + resting
    held = [reading for reading in left if reading.held]
    return Outcome(status, new, note, failed=_told(left),
                   unfinished=list(dict.fromkeys(reading.key for reading in left)),
                   rested=list(dict.fromkeys(reading.key for reading in held)),
                   resume=min((reading.until for reading in held if reading.until), default=""),
                   hosts=hosts, gaps=[list(hole) for hole in holes],
                   extra={"discovered": discovered} if discovered else {})


def _told(left) -> list:
    """(what, why) for every source that was not read. Many that share a reason share a line."""
    label = lambda reading: f"{reading.name} {reading.day}".strip()
    if len(left) <= 12:
        return [(label(reading), reading.note) for reading in left]
    by = {}
    for reading in left:
        by.setdefault(reading.note, []).append(label(reading))
    return [("、".join(names[:6]) + (f" 等 {len(names)} 个" if len(names) > 6 else ""), why)
            for why, names in by.items()]


def _last_line(text):
    """Commands end on what went wrong. The lines before it are progress."""
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    return lines[-1][:300] if lines else ""


def perform(ctx, step, idle=None) -> dict:
    """Run one step and say how each of its tasks ended.

    idle holds the sites that said no a while ago. The collector is told to pass them over, so that one
    site keeps back only what is its own. The news reader keeps such a rest itself, site by site.
    """
    idle = idle or {}
    mark = marks(ctx.directory)
    if ctx.progress:
        ctx.progress(step.tasks, mark["channel"])
    try:
        argv = step.argv + (_flat("--skip-host", idle) if step.argv[0] == "gather" else [])
        parallel = step.watch == "official" and (ctx.progress or ctx.forced)
        env = {"MY_AI_NEWS_OFFICIAL_PARALLEL": "1"} if parallel else None
        ran = ctx.start(argv, timeout=step.timeout, env=env)
    finally:
        if ctx.progress:
            ctx.progress((), 0)
    for argv in step.after:
        more = ctx.start(argv, timeout=step.timeout)
        ran = daily.Ran(ran.code or more.code, ran.out + more.out, ran.err + more.err, ran.seconds + more.seconds,
                        ran.timed_out or more.timed_out, ran.argv)
    found = readings(ctx.directory, mark, step.watch, idle, ctx.config.host_rest)
    holes = gaps(ctx.directory, mark, step.watch)
    minutes = int(step.timeout // 60)
    results = {}
    # Another command is at the same source. Whatever turned up in the logs meanwhile is that one's doing.
    busy = bool(ran.code) and not ran.timed_out and any(text in ran.err for text in (daily.BUSY, *ELSEWHERE))
    for name, mine in step.tasks.items():
        own = [] if busy else [r for r in found if mine(r)]
        if own and (ran.timed_out or ran.code):
            # The command did not get to the end of its list. What it never reached is as unread as what failed.
            read = {r.key for r in own}
            why = f"超过 {minutes} 分钟命令被结束，没有轮到它" if ran.timed_out else "命令提前结束，没有轮到它"
            own += [Reading(key, "error", why, again=key) for key in step.expect.get(name, ()) if key not in read]
        if own:
            names = {r.name for r in own}
            outcome = summarize(own, [hole for hole in holes if hole[0] in names or hole[0] == name
                                      or (name == "reddit" and hole[0] == "reddit")], step.unit)
            # A task that shares a command is not cut short when all it set out to read is there and good.
            whole = bool(step.expect.get(name)) and name not in step.beyond and outcome.status in COMPLETE
            if ran.timed_out and not whole:
                outcome.status, outcome.note = "timeout", f"超过 {minutes} 分钟被结束。" + outcome.note
            elif ran.code and outcome.status in COMPLETE and (name == "x-discover" or name in step.beyond):
                # All it left is good, and still it says something went wrong. What that was cannot be
                # told from a list made beforehand, so the task is not taken for done.
                outcome.status = "partial"
                outcome.note += "。命令报告有没做完的：" + (_last_line(ran.err) or f"以状态 {ran.code} 结束")
        elif ran.timed_out:
            outcome = Outcome("timeout", note=f"超过 {minutes} 分钟被结束，没有留下记录")
        elif busy:
            outcome = Outcome("busy", note="另一个任务正在采同一个来源或正在写采集库，这次没有采")
        elif ran.code:
            outcome = Outcome("error", note=_last_line(ran.err) or f"命令以状态 {ran.code} 结束，没有留下记录")
        else:
            # A command that ends well and leaves no reading had nothing to read.
            outcome = Outcome("empty", note="没有留下读取记录")
        if name == "x" and (match := re.search(r"请求 (\d+) 次，其中重试 (\d+) 次", ran.out)):
            outcome.extra.update(requests=int(match[1]), retried=int(match[2]))
        if ctx.forced and name == "x-discover":
            action = "请求新搜索" if step.argv[1] == "--once" else "复核本轮回执，未重发"
            outcome.note += f"。Grok Bot 和 Build {action}，任务 {ctx.forced.job}"
        if name == "github-search" and own:
            from .gather import SHORT_SEARCH
            if outcome.status in COMPLETE and SHORT_SEARCH in own[0].note:
                outcome.extra["incomplete_snapshot"] = True
                outcome.note = outcome.note.replace("读全", "快照不完整", 1)
            if own[0].note:
                outcome.note += "。" + own[0].note
        if name == "reddit" and (match := re.search(r"^Redlisten 本轮请求 (\d+) 次，返回 (\d+) 条.*$", ran.out, re.M)):
            outcome.extra.update(requests=int(match[1]), items=int(match[2]))
            outcome.note += "。" + match[0]
        results[name] = (outcome, ran)
    return results


# ---------------------------------------------------------------- what only a browser can read

BUILT_IN = "codex"  # Browser work goes to Codex and the Chrome it is connected to, unless the user installed a program.
BROWSER_MODEL = ("gpt-6.3-astra", "medium")
BRIEF = """你在替 my-ai-news 的日常流程做一件要用浏览器的采集任务，没有人在场，不要提问，做完就结束。

任务（JSON）：
{task}

怎么做：
1. 先读方法文档 {repository}/{guide} 和浏览器约定 {repository}/docs/browser-rules.md，严格照做。
2. 用 Chrome DevTools 工具连接用户已经开着的本机 Chrome。只在自己新开的标签页里操作，不动、不关用户原有的标签页，不改浏览器设置。
3. 只读：不登录、不登出、不注册，不点赞、不回复、不发帖，不绕过任何访问限制。
4. 所有 ./news 命令都写成 {repository}/news，并且都带上 --data-dir {data_dir}。中间文件放在当前目录。
5. 遇到要人手动完成的验证（验证码、按住按钮、点选图片等）：不要操作验证控件，不刷新，不重试，保留那个标签页，
   按浏览器约定里“做日常待办时遇到手动验证”一节记下来（六家媒体按它的例外做），这个网站到此为止，其余网站接着做。
6. detail.blocked 里列出的栏目所在的网站在等人验证，跳过它们。
7. 任务结束时，检查自己在 Chrome 和 Firefox 新开的标签页。只保留仍需手动人机验证的页面，其余关闭。
   最后用两三句话说明读到了什么、哪些没做成和原因。
"""


def agent(config, task=None):
    """Who may be handed browser work, or None: the program the user installed, else the built-in Codex run
    when the settings ask for it and Codex is there."""
    allowed = config.browser_tasks
    if allowed is not None and (not allowed or task and task not in allowed):
        return None
    path = Path(config.agent).expanduser() if config.agent else daily.AGENT
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        if config.agent:
            raise ValueError(f"[browser] 的 agent 指向的 {path} 不存在") from None
        return BUILT_IN if config.browser_client == BUILT_IN and shutil.which("codex") else None
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022
            or not os.access(path, os.X_OK)):
        raise ValueError(f"浏览器 agent 程序 {path} 必须归当前用户所有、可执行，且不可由其他用户写入")
    return path


def wanted(ctx, name, start, released="") -> tuple[bool, dict]:
    """Whether what a browser task asks for is in the library already, and if not, what is still missing.

    released is when a person last said the checks met so far had been passed.
    """
    # A previous import may be in the same slot, even the same second. Only
    # observations committed after a manual round began can satisfy its boards.
    began = stamp(ctx.forced.began if ctx.forced else start)
    after = ctx.forced.after_run if ctx.forced else 0
    with library(ctx.directory) as raw:
        if name == "linuxdo":
            last = raw.execute("SELECT observed,id FROM channel_runs WHERE feed='linuxdo' AND status='ok' "
                               "ORDER BY id DESC LIMIT 1").fetchone() if daily._has(raw, "channel_runs") else None
            detail = dict(last=last[0] if last else "", page="https://linux.do/top?period=daily",
                          new=_arrived(raw, "linuxdo", began, after))
            return bool(last and last[0] >= began and last[1] > after), detail
        if name == "producthunt":
            from .producthunt import PACIFIC, source
            ended = (ctx.forced.began if ctx.forced else ctx.now).astimezone(PACIFIC).date() - timedelta(days=1)
            read = {}
            if daily._has(raw, "channel_entries"):
                read = dict(raw.execute("""
                    SELECT json_extract(e.item,'$.metrics.listed'), max(CASE WHEN r.id>? THEN r.observed ELSE '' END)
                    FROM channel_entries e JOIN channel_runs r ON r.id=e.last_run
                    WHERE e.feed='producthunt' GROUP BY 1""", (after,)))
            days = [ended - timedelta(days=n) for n in range(ctx.config.tasks[name].options.get("back", 1) + 1)]
            if read:
                # Days nobody read since the last one that was, a week at most. An archive lets them be caught up.
                newest = max(read)
                days += [day for day in (ended - timedelta(days=n) for n in range(len(days), 8))
                         if str(day) > newest]
            missing = [day for day in days if read.get(str(day), "") < began]
            return not missing, dict(days=[str(day) for day in sorted(missing)],
                                     pages=[source(day) for day in sorted(missing)],
                                     new=_arrived(raw, "producthunt", began, after))
        if name == "news-chrome":
            from . import news_chrome
            progress = news_chrome._progress(raw) if raw is not None else {}
            left, stuck = [], []
            for site, sections in news_chrome.entries().items():
                for section in (*sections, "search"):
                    row = progress.get((site, section))
                    if row and row["state"] == "done" and row["at"] >= began:
                        if not ctx.forced or daily.moment(row["at"]) > ctx.forced.began:
                            continue
                    left.append(f"{site}/{section}")
                    if row and row["state"] == "blocked" and row["at"] > released:
                        stuck.append(f"{site}/{section}：{row['cursor']}")
            new = raw.execute("SELECT count(*) FROM news_articles WHERE via='本机 Chrome' AND first_seen>=?",
                              (began,)).fetchone()[0] if daily._has(raw, "news_articles") else 0
            detail = dict(sections=left, blocked=stuck, new=new)
            # A second section can supply the lead missing from a title. Neither another
            # visit to the same link nor a change to the list of referring pages counts.
            if daily._has(raw, "news_chrome"):
                articles = [tuple(r) for r in raw.execute("""
                    SELECT a.key, a.title, a.dek, a.published FROM news_articles a
                    JOIN news_chrome c ON c.key=a.key WHERE c.seen>=? AND a.read_at>=?
                    AND a.read_at>a.first_seen ORDER BY a.key""", (began, began))]
                if articles:
                    detail["revision"] = blake2s(json.dumps(articles).encode(), digest_size=12).hexdigest()
            return not left, detail
    raise ValueError(f"{name} 不是浏览器任务")


def stuck_now(directory, released="") -> list:
    """The news sections that met a check since a person last said the checks were passed."""
    from . import news_chrome
    with library(directory) as raw:
        progress = news_chrome._progress(raw) if raw is not None else {}
    return [f"{site}/{section}：{row['cursor']}" for (site, section), row in sorted(progress.items())
            if row["state"] == "blocked" and row["at"] > released]


def _arrived(raw, feed, since, after=0) -> int:
    """Entries of a feed that were first stored since that moment."""
    if not daily._has(raw, "channel_entries"):
        return 0
    return raw.execute("SELECT count(*) FROM channel_entries e JOIN channel_runs r ON r.id=e.first_run "
                       "WHERE e.feed=? AND r.observed>=? AND r.id>?", (feed, since, after)).fetchone()[0]


def review_site(page):
    """A verification page can pause only its own publisher."""
    from . import news_chrome

    url = urlsplit(page)
    if url.scheme == "https" and url.netloc.lower() == url.hostname:
        for site in news_chrome.sites().values():
            if url.hostname in site.hosts:
                return site.id
    raise ValueError("新闻复核请用六家媒体之一的原文 https 地址")


def review_holds(db, detail):
    """Older schedulers replace the whole offer when updating the queue length."""
    if not daily._has(db, "news_review_holds"):
        return detail.get("review_holds", {})
    return {site: dict(page=page, note=note)
            for site, page, note in db.execute("SELECT site,page,note FROM news_review_holds ORDER BY rowid")}


def save_review_holds(db, holds):
    # The caller holds an immediate transaction spanning this update and the offer.
    db.execute("""CREATE TABLE IF NOT EXISTS news_review_holds (
        site TEXT PRIMARY KEY, page TEXT NOT NULL, note TEXT NOT NULL)""")
    db.execute("DELETE FROM news_review_holds")
    db.executemany("INSERT INTO news_review_holds VALUES (?,?,?)",
                   [(site, h["page"], h["note"]) for site, h in holds.items()])


def scope_reviews(detail, holds):
    """Keep the total backlog visible, but offer only sites with actionable work."""
    for key in ("blocked", "ready", "command", "review_holds"):
        detail.pop(key, None)
    if not holds:
        return
    counts = detail.get("by_site", {})
    active = [site for site in counts if site not in holds and counts[site]]
    detail.update(review_holds=holds, ready=sum(counts[s] for s in active),
                  blocked=[f"{site}：{v['page']} {v['note']}" for site, v in holds.items()])
    detail["first"] = [r for r in detail.get("first", []) if r.get("site") in active]
    if active:
        detail["command"] = "./news news-chrome queue" + "".join(f" --site {s}" for s in active)


def review_title(detail):
    """Show the same scoped command to a person and to the browser helper."""
    title = BROWSER["news-review"][0]
    if not detail.get("review_holds"):
        return title
    if not detail.get("command"):
        return "新闻原文复核正在等待人工验证，暂时没有可继续复核的媒体"
    return title.replace("./news news-chrome queue", detail["command"])


def todo(db, key, title, detail, at, *, state=None, page=None, note=None):
    """Open a to-do, or bring an open one up to date. A blocked one stays blocked until someone resumes it."""
    if key == "news-review" and not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    row = db.execute("SELECT * FROM todos WHERE key=?", (key,)).fetchone()
    if key == "news-review" and state is None:
        # Re-read after handoff: the reader may have just recorded a second verification.
        old = json.loads(row["detail"]) if row and row["state"] != "done" else {}
        holds = review_holds(db, old)
        if holds:
            if not daily._has(db, "news_review_holds"):
                save_review_holds(db, holds)
            scope_reviews(detail, holds)
            state = "open" if detail["ready"] else "blocked"
    if row and row["state"] != "done":
        state = state or row["state"]
        with db:
            db.execute("UPDATE todos SET title=?, state=?, updated=?, detail=?, page=coalesce(?, page), "
                       "note=coalesce(?, note) WHERE key=?",
                       (title, state, at, json.dumps(detail, ensure_ascii=False), page, note, key))
        return state
    with db:
        db.execute("""INSERT INTO todos (key, title, state, opened, updated, detail, page, note)
                      VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET title=excluded.title,
                      state=excluded.state, opened=excluded.opened, updated=excluded.updated, closed='',
                      detail=excluded.detail, page=excluded.page, note=excluded.note""",
                   (key, title, state or "open", at, at, json.dumps(detail, ensure_ascii=False), page or "", note or ""))
    return state or "open"


def close(db, key, at):
    with db:
        db.execute("UPDATE todos SET state='done', closed=?, updated=? WHERE key=? AND state!='done'", (at, at, key))


def hand_over(ctx, path, key, title, detail) -> daily.Ran:
    """Give one piece of browser work to the user's own agent program. It gets the task on standard input,
    and what it did is read back from the libraries afterwards, not from what it says."""
    task = dict(task=key, title=title, guide=BROWSER[key][1], detail=detail, data_dir=str(ctx.directory),
                repository=str(daily.catalog.ROOT), rules="docs/browser-rules.md")
    # The agent needs the user's own environment to find its browser. API keys are never part of that.
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith(("OPENAI_", "ANTHROPIC_", "CLAUDE_CODE_", "CODEX_API_"))}
    try:
        if path == BUILT_IN:
            # Codex works in a folder of its own inside the data directory. Its shell may write there and
            # nowhere in the repository. The browser is reached through its Chrome DevTools connection.
            # Nobody is there to approve a click: Codex reviews those requests itself, inside the same sandbox.
            # The switch that drops approvals and the sandbox together is never used.
            work = ctx.directory / "browser-agent"
            work.mkdir(parents=True, exist_ok=True, mode=0o700)
            model, effort = BROWSER_MODEL
            command = ["codex", "exec", "--ephemeral", "--skip-git-repo-check", "-C", str(work),
                       "--approve-for-me", "--add-dir", str(ctx.directory), "-m", model,
                       "-c", f'model_reasoning_effort="{effort}"', "-c", 'forced_login_method="chatgpt"',
                       "-c", "sandbox_workspace_write.network_access=true", "-"]
            brief = BRIEF.format(task=json.dumps(task, ensure_ascii=False, indent=1), repository=task["repository"],
                                 guide=task["guide"], data_dir=task["data_dir"])
            return daily._spawn(command, ctx.config.agent_timeout, environment, ctx.echo, given=brief, cwd=str(work))
        return daily._spawn([str(path)], ctx.config.agent_timeout, environment, ctx.echo,
                            given=json.dumps(task, ensure_ascii=False), cwd=str(daily.catalog.ROOT))
    except OSError as exc:
        # A file that is there and marked as a program can still be none, a script without its first line say.
        return daily.Ran(126, err=f"浏览器 agent 程序启动不了：{exc}")


def _read_in(new, text) -> Outcome:
    return Outcome("ok" if new else "empty", new, f"{text}，新增 {new} 条" if new else f"{text}，没有新增")


def _waiting(row, detail) -> str:
    """Why this work has to wait for a person, or nothing.

    Someone saying so counts until they take it back. A section that met a check stops its own site only:
    the work as a whole waits when no other site is left to go on with.
    """
    if row and row["state"] == "blocked" and row["page"]:
        return row["note"] or "等人在浏览器里完成验证"
    stuck = detail.get("blocked", ())
    sites = {section.split("/")[0] for section in detail.get("sections", ())}
    if stuck and sites <= {entry.split("/")[0] for entry in stuck}:
        return "；".join(stuck)
    return ""


def browse(ctx, db, name, start, helper) -> Outcome | None:
    """One browser task. Returns how it stands now, or None when nothing changed since the last look.

    The program never touches a browser. Work goes to the user's agent program at most once in a slot,
    and never while it is waiting for a person.
    """
    title, _ = BROWSER[name]
    row = db.execute("SELECT * FROM todos WHERE key=?", (name,)).fetchone()
    released = row["resumed"] if row else ""
    old = json.loads(row["detail"]) if row else {}
    # A regular check must not close an open manual to-do with an import
    # from earlier in the same slot. A new scheduled slot still starts normally.
    scope = ctx
    if not ctx.forced and row and row["state"] != "done" and old.get("forced"):
        original, _ = daily._resume(db, old["forced"])
        if original.began >= start:
            scope = replace(ctx, forced=original)

    def check():
        done, detail = wanted(scope, name, start, released)
        if scope.forced:
            detail["forced"] = scope.forced.tick
        return done, detail

    done, detail = check()
    state = daily._state(db, name)
    seen = state["outcome"] if state["slot"] == stamp(start) else ""  # How this slot's last look ended.
    # A section can land long before the other publishers (or another day of the same board).
    # Count only arrivals not already credited to an attempt. A to-do can be edited independently.
    if ctx.forced:
        seen = ""
        credited = db.execute("""SELECT coalesce(sum(new),0) FROM attempts
            WHERE task=? AND tick>=? AND json_extract(detail,'$.forced')=?""",
                              (name, ctx.forced.tick, ctx.forced.tick)).fetchone()[0]
    else:
        credited = db.execute("SELECT coalesce(sum(new),0) FROM attempts WHERE task=? AND began>=?",
                              (name, stamp(start))).fetchone()[0]
    new = max(0, detail.get("new", 0) - credited)
    previous = old.get("revision")
    changed = bool(detail.get("revision") and previous != detail["revision"])
    if ctx.forced and old.get("forced", 0) > ctx.forced.tick:
        # A later request owns this browser now. An old resume cannot overwrite
        # its progress, dispatch the same work again or clear its verification.
        return _read_in(new, "浏览器读到的内容已经入库") if done else Outcome("todo", new, "已有更新一轮的浏览器待办")
    # A later visit to the opening post can encounter a challenge after the board succeeded.
    # A saved board is no evidence that the user has cleared the challenge.
    if name == "linuxdo" and row and row["state"] == "blocked" and row["page"].startswith("https://linux.do/t/"):
        return None if seen == "blocked" else Outcome("blocked", note=row["note"])
    if done:
        close(db, name, stamp(ctx.clock()))
        return _read_in(new, "浏览器读到的内容已经入库")
    if held := _waiting(row, detail):
        # A site asked for a person. Nothing is sent to it again until someone says the page is readable.
        todo(db, name, title, detail, stamp(ctx.clock()), state="blocked", note=held)
        if seen == "blocked" and not (new or changed):
            return None
        return Outcome("blocked", new, held, extra=dict(updated_material=changed))
    # A block that was read off the sections lifts itself once they have moved on.
    todo(db, name, title, detail, stamp(ctx.clock()), state="open", note="")
    handed = row and row["state"] != "done" and row["handed"] >= stamp(start)
    if ctx.forced:
        handed = row and old.get("forced") == ctx.forced.tick and row["handed"] >= stamp(ctx.forced.began)
    if helper and not handed:
        with db:
            db.execute("UPDATE todos SET handed=? WHERE key=?", (stamp(ctx.clock()), name))
        ran = hand_over(ctx, helper, name, title, detail)
        row = db.execute("SELECT * FROM todos WHERE key=?", (name,)).fetchone()
        done, detail = check()
        new = max(0, detail.get("new", 0) - credited)
        changed = bool(detail.get("revision") and previous != detail["revision"])
        at = stamp(ctx.clock())
        if done:
            close(db, name, at)
            return _read_in(new, "浏览器 agent 读到的内容已经入库")
        if held := _waiting(row, detail):
            todo(db, name, title, detail, at, state="blocked", note=held)
            return Outcome("blocked", new, held, extra=dict(updated_material=changed))
        todo(db, name, title, detail, at)
        if ran.timed_out:
            return Outcome("timeout", new, f"浏览器 agent 超过 {int(ctx.config.agent_timeout // 60)} 分钟被结束，还没做完",
                           extra=dict(updated_material=changed))
        if ran.code:
            return Outcome("error", new, f"浏览器 agent 以状态 {ran.code} 结束。{_last_line(ran.err)}",
                           extra=dict(updated_material=changed))
        return Outcome("partial", new, "浏览器 agent 运行过了，还有没读到的，见 ./news daily todo")
    if new:
        return Outcome("todo", new, f"新增 {new} 条已入库，剩余部分见 ./news daily todo")
    if changed:
        return Outcome("todo", note="已入库报道补到新材料，剩余部分见 ./news daily todo",
                       extra=dict(updated_material=True))
    if seen and seen != "blocked":
        return None
    return Outcome("todo", note="等人或有浏览器能力的 agent 来做，见 ./news daily todo")


def retry_scope(state, start):
    """Only the unread part of an attempt in this same slot may narrow a command."""
    if state["slot"] == stamp(start) and state["outcome"] in ("partial", "timeout", "error", "resting"):
        return json.loads(state["unfinished"])
    return []


def scheduled_steps(ctx, db, due, again):
    """Keep frequent tasks first. Within each frequency finish the short commands first.

    Compare whole commands, so a shared read keeps its earliest slot and its whole cost.
    """
    def order(step):
        every = min(ctx.config.tasks[name].every for name in step.tasks)
        return every, _usual(db, step.tasks)
    return sorted(steps(ctx, due, again), key=order)


def collect(ctx, db, tick, *, chosen=(), force=False, within=None, next_check=None) -> list[tuple[str, Outcome]]:
    """Do every collecting task that is due, the most frequent first. One that fails leaves the others alone.

    within is how many seconds a round may take. What would not fit is left for the next call, so that
    the lists that turn over fastest are never kept waiting by a long task.
    """
    config, results = ctx.config, []
    order = sorted((task for task in config.tasks.values() if not chosen or task.id in chosen),
                   key=lambda task: task.every)
    due, waiting, again, starts = [], [], {}, {}
    prior = ctx.forced.attempts(db) if ctx.forced else {}
    for task in order:
        if ctx.forced and task.id not in ctx.forced.tasks:
            continue
        previous = prior.get(task.id)
        if previous and previous["outcome"] in COMPLETE:
            continue
        place, start, state = daily.standing(db, task, ctx.now, config)
        starts[task.id] = start
        if place == "off" and not (chosen and force):
            continue
        if task.browser:
            # Looked at on every call until it is done: someone else does the work, and may finish any time.
            if place != "done" or force:
                waiting.append(task.id)
        elif place == "due" or force:
            due.append(task.id)
            if previous and (scope := json.loads(previous["detail"]).get("unfinished")):
                again[task.id] = scope
            elif not force and (scope := retry_scope(state, start)):
                again[task.id] = scope
    began = ctx.clock()
    if idle := daily.resting(db, began):
        ctx.say("这些网站前不久挡住了程序，到时间之前所有任务都不请求它们：" + "、".join(
            f"{host}（{daily.moment(until).astimezone():%m-%d %H:%M} 前）" for host, until in idle.items()))
    queue = scheduled_steps(ctx, db, due, again) if next_check else steps(ctx, due, again)
    retried = set()
    while queue:
        # The scheduled owner will recompute what is due. Let a fresh half-hour listing
        # take precedence over everything still waiting after one slow collection.
        if next_check and ctx.clock() >= next_check:
            break
        step = queue.pop(0)
        spent = (ctx.clock() - began).total_seconds()
        # A step that would overrun waits for the next round, unless this round has only just begun:
        # one too long for any round must still get its turn.
        if within and spent > within / 5 and spent + _usual(db, list(step.tasks)) > within:
            for name in step.tasks:
                results.append((name, Outcome("deferred", note=f"这一轮已经用了 {int(spent // 60)} 分钟，留到下一轮")))
                ctx.say(f"· {config.tasks[name].title}：{daily.NAMES['deferred']}")
            continue
        ctx.say("· " + "、".join(config.tasks[name].title for name in step.tasks))
        at = ctx.clock()
        # A busy writer may have stopped the first attempt *after* both searches were
        # submitted. Check the reservation again just before every attempt, even in this tick.
        attempt = (_discover(ctx, "x-discover", step.timeout)
                   if id(step) in retried and "x-discover" in step.tasks else step)
        ended = perform(ctx, attempt, daily.resting(db, at))
        if any(outcome.status == "busy" for outcome, _ in ended.values()) and id(step) not in retried:
            # Whoever holds the library is usually done within minutes. Once more at the end of this round.
            retried.add(id(step))
            queue.append(step)
            ctx.say("    采集库正被另一个任务使用，这一轮最后再试一次")
            continue
        for name, (outcome, ran) in ended.items():
            if outcome.status != "busy":
                for host, until in outcome.hosts.items():
                    daily.rest(db, host, until, stamp(at), name, outcome.note)
                # Divide the cost of shared work for reports, but the channels all became ready together.
                outcome.extra["finished"] = stamp(ctx.clock())
                if ctx.forced:
                    outcome.extra.update(forced=ctx.forced.tick, unfinished=outcome.unfinished)
                daily._settle(db, tick, name, at, ran.seconds / len(ended), outcome, starts[name], config, ran,
                              finished=ctx.clock())
            results.append((name, outcome))
            label = daily.outcome_name(outcome.status, outcome.extra)
            ctx.say(f"    {config.tasks[name].title}：{label}。{outcome.note}")
    for name in waiting:
        outcome = browse(ctx, db, name, starts[name], agent(config, name))
        if outcome is None:
            continue
        if ctx.forced:
            outcome.extra["forced"] = ctx.forced.tick
        daily._settle(db, tick, name, ctx.clock(), 0, outcome, starts[name], config)
        results.append((name, outcome))
        ctx.say(f"· {config.tasks[name].title}：{daily.NAMES[outcome.status]}。{outcome.note}")
    return results


def _usual(db, names) -> float:
    """How long these tasks took the last time they went well. Unknown ones count as a minute."""
    total = 0.0
    for name in names:
        row = db.execute("SELECT seconds FROM attempts WHERE task=? AND outcome IN ('ok','empty') "
                         "AND json_extract(detail,'$.forced') IS NULL ORDER BY id DESC LIMIT 1", (name,)).fetchone()
        total += row[0] if row else 60.0
    return total
