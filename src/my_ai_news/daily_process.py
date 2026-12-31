"""The reviewing half of the daily routine: screen what came in, read what needs reading, merge it into events.

Every stage is one of the existing review commands. Each of them already skips what it has settled, so a
stage that is cut short loses nothing: the next pass goes on where it stopped. A stage uses the one client
the configuration names for it. When that client gives out, its stages wait. No other client stands in.
"""

from collections import Counter
from contextlib import nullcontext
from datetime import timedelta
import json
import math
import os
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from . import daily, daily_collect
from .daily import CLIENT_DOWN, CLIENTS, LOCAL, STAGES, Outcome, library, moment, stamp

TITLES = dict(STAGES, **{"github-readme": "GitHub README 复核", "translate": "阅读页译文", "process": "集中处理"})
TITLES.update({"papers-analysis": "重点论文解读", "official-review": "官网原文复核",
               "news-review": "新闻正文待办", "community-bodies": "社区正文待办",
               "x": "X 初筛", "hf-blog": "Hugging Face 博客初筛", "models": "热门模型初筛"})
for _key, _name in (("hn", "Hacker News"), ("forum", "开发者论坛"), ("jike", "即刻"), ("linuxdo", "Linux.do"),
                    ("producthunt", "Product Hunt"), ("reddit", "Reddit"), ("v2ex", "V2EX")):
    TITLES[_key], TITLES[_key + "-review"] = _name + "初筛", _name + "正文复核"
# The tables of the screening library each stage writes to. What a stage added is counted there.
# How the reviewers say three different things when they end badly. Another run of the same step holds
# their lock. They stopped before they had tried everything, which is worth another go soon. Or they went
# through everything and some rows did not pass their checks, which the next pass takes up.
RUNNING = re.compile(r"已有.{2,12}任务在运行|社区复核正在运行")
ABORTED = re.compile(r"未完成条目下次继续|这一天和之后的条目留到下次")
LEFT = re.compile(r"未通过校验|没通过校验|没有归入的条目下次运行会再处理|太长没有送出|超过单次任务上限")
# A batch handed out by hand and not brought back yet. The step does nothing until it is, and says so politely.
HANDED_OUT = "已导出过一批还没导入"
READABLE = "程序可读，尚未读取"  # How the community review marks a post it has simply not read yet.
WRITES = {"official": ("official_screenings",), "github": ("judgments",), "github-readme": ("judgments",),
          "papers": ("paper_screenings", "paper_analyses"), "wechat": ("judgments",), "community": ("judgments",),
          "news": ("judgments",), "general": ("judgments",), "events": ("event_items",)}


def clients(ctx) -> dict:
    """The client of each stage for this call. One named on the command line replaces the configured one
    wherever that stage can use it."""
    return {stage: ctx.client if ctx.client in CLIENTS[stage] and ctx.config.ai[stage] else ctx.config.ai[stage]
            for stage in STAGES}


def stages(ctx, late: str, since: str) -> list[tuple[str, str, str, list]]:
    """(key, stage it takes its client and limit from, client, command) in the order they run."""
    ai = clients(ctx)

    def most(stage):
        return ["--limit", str(ctx.config.limits[stage])] if stage in ctx.config.limits else []

    rows = [
        ("official", "official", ["official-review", "--client", ai["official"], *most("official")]),
        ("github", "github", ["github-review", "--since", since, "--client", ai["github"], *most("github")]),
        ("github-readme", "github", ["github-review", "--readme", "--since", since, "--client", ai["github"],
                                     *most("github")]),
        ("papers", "papers", ["paper-review", "--since", _editions_since(ctx, late, since), "--client",
                              ai["papers"], *most("papers")]),
        ("wechat", "wechat", ["wechat-review", "--client", ai["wechat"], "--late-since", late, *most("wechat")]),
        ("community", "community", ["community-review", "--client", ai["community"], "--late-since", late,
                                    *most("community")]),
    ]
    if ai["news"] and ai["news"] != ai["general"]:
        # News has a rubric and a reader of its own, so it can also go to a client the other channels cannot use.
        rows.append(("news", "news", ["judge", "run", "--channel", "news", "--client", ai["news"],
                                      "--late-since", late, *most("news")]))
        rows.append(("general", "general", ["judge", "run", "--channel", "x", "--channel", "hf-blog", "--channel",
                                            "models", "--client", ai["general"], "--late-since", late,
                                            *most("general")]))
    else:
        news_cap = ["--news-limit", str(ctx.config.limits["news"])] if "news" in ctx.config.limits else []
        rows.append(("general", "general", ["judge", "run", "--client", ai["general"], "--late-since", late,
                                            *most("general"), *news_cap]))
    rows.append(("events", "events", ["events", "run", "--client", ai["events"], "--late-since", late,
                                      *most("events")]))
    return [(key, stage, ai[stage], argv) for key, stage, argv in rows]


def _editions_since(ctx, late: str, since: str) -> str:
    """The first edition to look at. An older edition that only came in lately, as after a long stop, is
    reached too. Papers are counted by the edition they are listed in, so no range of days finds them."""
    with library(ctx.directory) as raw:
        if not daily._has(raw, "channel_entries"):
            return since
        oldest = raw.execute("""
            SELECT min(json_extract(e.item,'$.metrics.listed')) FROM channel_entries e
            JOIN channel_runs f ON f.id=e.first_run WHERE e.feed='papers' AND f.observed>=?""", (late,)).fetchone()[0]
    return min(since, oldest) if oldest else since


def client_problem(client: str, stage: str) -> str:
    """Why this client cannot be used right now, or nothing. Asked before anything is spent."""
    from . import brief_clients

    try:
        if client == "local":
            return "" if brief_clients.local_reader(LOCAL[stage]) else f"没有安装本机 {LOCAL[stage]} 处理程序"
        with TemporaryDirectory() as folder:
            check = brief_clients.claude_login if client == "claude" else brief_clients.codex_login
            check(brief_clients._options(folder))
    except subprocess.TimeoutExpired:
        return "检查登录时没有回应"
    except (ValueError, OSError) as exc:
        return str(exc)
    return ""


def _counts(directory, key, channel=None) -> int:
    with library(directory, "screened.sqlite3") as db:
        if channel and channel not in ("official", "papers", "events"):
            return (db.execute("SELECT count(*) FROM judgments WHERE channel=?", (channel,)).fetchone()[0]
                    if daily._has(db, "judgments") else 0)
        if channel:
            key = channel
        return sum(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                   for table in WRITES.get(key, ()) if daily._has(db, table))


def _event_calls(directory, since_id):
    """Calls the second pass paid for since that row, which it logs itself."""
    with library(directory, "screened.sqlite3") as db:
        if not daily._has(db, "event_tasks"):
            return 0, 0, 0.0
        last, calls, seconds = db.execute("SELECT coalesce(max(id), 0), count(*), coalesce(sum(seconds), 0) "
                                          "FROM event_tasks WHERE id>? AND kind!='human'", (since_id,)).fetchone()
        return last if calls else since_id, calls, seconds


def _used(path):
    """Usage and the final failure, if known. Older commands only report usage."""
    total, failure = Counter(), ""
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            if row.get("review_failure") in ("partial", "error"):
                failure = row["review_failure"]
            if type(row.get("written_at")) is int and row["written_at"] > 0:
                total.setdefault("first_write", row["written_at"])
            for key in ("calls", "seconds", "input_tokens", "cached_input_tokens", "output_tokens",
                        "readme_failures", "readme_waiting", "held_by_limit", "held_by_validation",
                        "retry_calls", "retry_items", "streamed"):
                value = row.get(key)
                if type(value) is int and value >= 0:
                    total[key] += value
                elif key == "seconds" and type(value) is float and math.isfinite(value) and value >= 0:
                    total[key] += value
        path.unlink()
    return total, failure


def _tail(text, size=1200):
    return text.strip()[-size:]


def _reason(text) -> str:
    """The line that says what went wrong, which is the one that says the rest was left."""
    for line in reversed(text.strip().splitlines()):
        if ABORTED.search(line):
            return line.strip()[:300]
    return daily_collect._last_line(text)


def run_stage(ctx, key, argv, timeout, *, channel=None, workers=1, collecting=False) -> tuple[Outcome, daily.Ran]:
    usage = ctx.directory / f".daily-usage-{key}.jsonl"
    usage.unlink(missing_ok=True)
    before = _counts(ctx.directory, key, channel)
    mark = _event_calls(ctx.directory, 0)[0] if key == "events" else 0
    env = {"MY_AI_NEWS_USAGE": str(usage)}
    if collecting:
        env["MY_AI_NEWS_FULL_BATCHES"] = "1"
    if channel:
        env["MY_AI_NEWS_BATCH_WORKERS"] = str(workers)
        env["MY_AI_NEWS_REVIEW_WINDOW"] = stamp(daily.process_slot(ctx.now, ctx.config.hours))
    ran = ctx.start(argv, timeout=timeout, env=env)
    used, failure = _used(usage)
    if key == "events" and not used["calls"]:
        # Older runs and interrupted commands may only have the successful batches in the database.
        _, calls, seconds = _event_calls(ctx.directory, mark)
        used.update(calls=calls, seconds=seconds)
    written = max(0, _counts(ctx.directory, key, channel) - before)
    text = ran.out + "\n" + ran.err
    if ran.timed_out:
        status, note = "timeout", f"超过 {int(timeout // 60)} 分钟被结束，已经写入的都在"
    elif ran.code and failure == "partial":
        # A title or a validator's explanation in the report can also contain a client's error message.
        status, note = "partial", "有条目没通过校验或过长，下次接着处理"
    elif ran.code and CLIENT_DOWN.search(text):
        status, note = "down", daily_collect._last_line(ran.err or ran.out)
    elif ran.code and (daily.BUSY in text or RUNNING.search(text)):
        status, note = "busy", "同一步骤的另一次运行还没结束，或者另一个任务正在写采集库"
    elif ran.code and ABORTED.search(text):
        # One batch went wrong and the rest were never sent. The pass is not done.
        status, note = "error", "中途停下，后面的没有处理：" + _reason(ran.err or ran.out)
    elif ran.code and not failure and LEFT.search(text) and "Traceback (most recent call last)" not in ran.err:
        status, note = "partial", "有条目没通过校验，下次接着处理"
    elif ran.code:
        # The command itself failed. That is no row failing its checks, and the pass is not done.
        status, note = "error", "命令出错：" + daily_collect._last_line(ran.err or ran.out)
    elif HANDED_OUT in text:
        status, note = "partial", "有一批手动导出的还没导入，这一步没有处理。导入或取消以后才会继续"
    elif used["readme_failures"] or used["readme_waiting"]:
        status, note = "partial", ""
    else:
        status, note = ("ok", "") if written or used["calls"] else ("empty", "没有要处理的新内容，未调用模型")
    parts = [note] if note else []
    if used["streamed"]:
        parts.append(f"采集期间先筛 {used['streamed']} 条")
    if used["readme_failures"]:
        parts.append(f"README 补采报错 {used['readme_failures']} 次，保留初筛判断")
    if used["readme_waiting"]:
        parts.append(f"{used['readme_waiting']} 组暂无可读 README，暂不重复请求")
    if used["held_by_limit"]:
        parts.append(f"受条数上限影响，{used['held_by_limit']} 项留到下次")
    if used["held_by_validation"]:
        parts.append(f"本时段已补跑仍未通过校验，{used['held_by_validation']} 项留待下次补漏")
    if written:
        parts.append(f"写入 {written} 条")
    if used["calls"]:
        parts.append(f"调用模型 {used['calls']} 次，等了 {used['seconds']:.0f} 秒")
    extra = dict(calls=used["calls"], model_seconds=round(used["seconds"], 1), client=argv[argv.index("--client") + 1]
                 if "--client" in argv else "", tail=_tail(ran.out))
    for name in ("input_tokens", "cached_input_tokens", "output_tokens", "held_by_limit", "held_by_validation",
                 "retry_calls", "retry_items", "streamed", "readme_failures", "readme_waiting"):
        if name in used:
            extra[name] = used[name]
    if "first_write" in used:
        extra["first_batch_seconds"] = max(0, used["first_write"] - int(ctx.now.timestamp()))
    return Outcome(status, written, "，".join(parts), extra=extra), ran


def _offer(ctx, db, key, count, helper, start) -> int | None:
    """Keep one piece of reading work on the to-do list, and hand it to the user's browser agent when there
    is one. Returns how many items are still waiting, or None when the list could not be made this time.

    Keep the built-in model and unchanged lists to one handoff per pass. A scoped external
    reader can pick up newly eligible posts without waiting for another sweep.
    """
    # A manual collection can be using the browser even while we own the process lock.
    with daily.only_one(ctx.directory, "browser") if helper else nullcontext(True) as free:
        if not free:
            return None
        return _update_offer(ctx, db, key, count, helper, start)


def _update_offer(ctx, db, key, count, helper, start):
    title, _ = daily_collect.BROWSER[key]
    number, detail = count(ctx)
    if number is None:
        return None  # Not knowing is no reason to close a to-do, least of all one waiting for a person.
    if number:
        fresh = False
        if (key == "community-bodies" and helper and helper != daily_collect.BUILT_IN
                and ctx.config.browser_tasks is not None):
            old = db.execute("SELECT state,detail FROM todos WHERE key=?", (key,)).fetchone()
            seen = json.loads(old["detail"]).get("requests", ()) if old and old["state"] != "done" else ()
            fresh = bool(set(detail.get("requests", ())).difference(seen))
        state = daily_collect.todo(db, key, title, detail, stamp(ctx.clock()))
        row = db.execute("SELECT handed FROM todos WHERE key=?", (key,)).fetchone()
        if helper and state != "blocked" and (fresh or row["handed"] < stamp(start)):
            with db:
                db.execute("UPDATE todos SET handed=? WHERE key=?", (stamp(ctx.clock()), key))
            instruction = daily_collect.review_title(detail) if key == "news-review" else title
            daily_collect.hand_over(ctx, helper, key, instruction, detail)
            number, detail = count(ctx)
            if number:
                daily_collect.todo(db, key, title, detail, stamp(ctx.clock()))
    if number == 0:
        if key == "news-review" and not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT state, page, detail FROM todos WHERE key=?", (key,)).fetchone()
        # Nothing to read right now says nothing about the site that asked for a person. Closing the to-do
        # would let the next list go straight to the agent, with nobody having said the check was passed.
        if not (row and ((row["state"] == "blocked" and row["page"]) or
                         (key == "news-review" and daily_collect.review_holds(db, json.loads(row["detail"]))))):
            daily_collect.close(db, key, stamp(ctx.clock()))
        else:
            daily_collect.todo(db, key, title, dict(count=0), stamp(ctx.clock()))  # The old list is gone.
    return number


def _news_queue(ctx, late=""):
    return review_queue(ctx.directory)


def review_queue(directory):
    """Reports the first pass wants read in full. Only a browser can open them."""
    from . import news_chrome

    with library(directory) as raw:
        if not daily._has(raw, "news_articles") or not (directory / "screened.sqlite3").is_file():
            return 0, {}
        try:
            rows = news_chrome.queue(raw, directory, news_chrome.SITES)
        except (ValueError, sqlite3.Error):
            return None, {}
    counts = Counter(row["site"] for row in rows)
    first = [{k: row[k] for k in ("title", "url", "task", "site")} for row in rows[:10]]
    return len(rows), dict(count=len(rows), by_site=dict(counts), first=first)


def _bodies(ctx, late=""):
    """Community posts whose text only a browser can read, as the review command lists them.

    late takes in the posts that came in late, as the review itself does. The same moment goes into the
    command that brings the texts back, or the late ones would be listed and then never read.
    """
    path = ctx.directory / "daily-community-bodies.json"
    fresh = path.with_name(".daily-community-bodies.new.json")  # The review refuses to write over a file.
    fresh.unlink(missing_ok=True)
    more = ["--late-since", late] if late else []
    ran = ctx.start(["community-review", "--collect-only", "--offline", "--tasks", str(fresh), *more], timeout=900,
                    quiet=True)
    try:
        if ran.code or not fresh.is_file():
            return None, {}  # The list the to-do points to is left where it is.
        try:
            listed = json.loads(fresh.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return None, {}
        if not isinstance(listed, list) or any(
            not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]
            or not isinstance(row.get("reason"), str) for row in listed
        ):
            return None, {}  # Even an empty JSON object must not close an existing list.
    finally:
        fresh.unlink(missing_ok=True)
    # The list also names posts the program can read itself and has not got to yet. Those are not a person's work.
    rows = [row for row in listed if row.get("reason") != READABLE]
    if not rows:
        path.unlink(missing_ok=True)
        return 0, {}
    fresh.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(fresh, path)
    client = clients(ctx)["community"] or "客户端"
    return len(rows), dict(count=len(rows), file=str(path),
                           requests=[r["id"] + "." + str(r.get("base_digest", "")) for r in rows],
                           command=" ".join(["./news community-review --bodies 写好的文件 --client", client, *more]),
                           first=[dict(title=row.get("title", ""), url=row.get("url", "")) for row in rows[:10]])


def due(db, ctx):
    """Whether the twice-daily pass is due, and the hour it belongs to."""
    start = daily.process_slot(ctx.now, ctx.config.hours)
    state = daily._state(db, "process")
    if daily.settled(state, start):
        return "done", start, state
    if state["slot"] == stamp(start):
        if state["tries"] > ctx.config.retries:
            return "spent", start, state
        if state["wait_until"] and ctx.now < moment(state["wait_until"]):
            return "waiting", start, state
    return "due", start, state


def late_since(db, ctx) -> str:
    """From when on a late arrival is still owed a review. Never from before the routine was first used:
    what the libraries held then keeps the rules it was collected under."""
    enabled = db.execute("SELECT value FROM meta WHERE key='enabled'").fetchone()
    floor = ctx.now - timedelta(days=ctx.config.track_days)
    return stamp(max(floor, moment(enabled[0])) if enabled else ctx.now)


def process(ctx, db, tick, *, force=False) -> list[tuple[str, Outcome]]:
    """One pass over everything that came in. Returns how each stage ended."""
    place, start, _ = due(db, ctx)
    if place != "due" and not force:
        return []
    config, results, down, checked = ctx.config, [], {}, {}
    late = late_since(db, ctx)
    since = (ctx.now.date() - timedelta(days=config.window_days - 1)).isoformat()
    began = ctx.clock()
    ctx.say(f"集中处理：{start.astimezone():%m-%d %H:%M} 这一轮。GitHub 和论文从 {since} 起逐日逐期处理，其余步骤用各自的默认范围，"
            f"另加 {late} 之后才入库的更早条目")

    def note(key, outcome, at, seconds=0.0, ran=None):
        with db:
            db.execute("""INSERT INTO attempts (tick, task, began, seconds, outcome, new, note, detail)
                          VALUES (?,?,?,?,?,?,?,?)""",
                       (tick, "ai:" + key, stamp(at), round(seconds, 1), outcome.status, outcome.new,
                        outcome.note, json.dumps(outcome.detail(ran), ensure_ascii=False)))
        results.append((key, outcome))
        ctx.say(f"· {TITLES[key]}：{daily.NAMES[outcome.status]}。{outcome.note}")

    for key, stage, client, argv in stages(ctx, late, since):
        if key == "events":
            # Whatever a browser has to read is asked for before the merge, which then sees what came of it.
            for name, count in (("news-review", _news_queue), ("community-bodies", _bodies)):
                left = _offer(ctx, db, name, lambda ctx, count=count: count(ctx, late),
                              daily_collect.agent(config, name), start)
                if left is None:
                    ctx.say(f"· 待办 {name}：这次没能列出要读的清单，待办保持原样")
                elif left:
                    ctx.say(f"· 待办 {name}：{left} 条要在浏览器里读，见 ./news daily todo")
        at = ctx.clock()
        if not client:
            if stage != "news":
                note(key, Outcome("off", note="配置里没有给这一步指定客户端"), at)
            continue
        # Each local stage has a separate executable. Only subscription stages share a client.
        probe = (client, stage if client == "local" else "")
        if probe in down:
            note(key, Outcome("skipped", note=f"{client} 这一轮不可用（{down[probe]}），没有运行"), at)
            continue
        if probe not in checked:
            checked[probe] = client_problem(client, stage)
        if checked[probe]:
            down[probe] = checked[probe]
            note(key, Outcome("down", note=checked[probe]), at)
            continue
        outcome, ran = run_stage(ctx, key, argv, config.stage_timeout)
        if outcome.status in ("down", "timeout"):
            down[probe] = outcome.note or "超时"
        note(key, outcome, at, ran.seconds, ran)
    if config.translate:
        from . import reader_zh
        at = ctx.clock()
        if reader_zh.MODEL.is_dir():
            ran = ctx.start(["translate"], timeout=1800)
            status = "timeout" if ran.timed_out else "partial" if ran.code else "ok"
            note("translate", Outcome(status, note=daily_collect._last_line(ran.out if not ran.code else ran.err)), at,
                 ran.seconds, ran)
    unfinished = [key for key, outcome in results if outcome.status in ("down", "timeout", "skipped", "busy", "error")]
    calls = sum(outcome.extra.get("calls", 0) for _, outcome in results)
    written = sum(outcome.new for key, outcome in results if key != "translate")
    if unfinished:
        whole = Outcome("down", written, "没做完的步骤：" + "、".join(TITLES[key] for key in unfinished)
                        + f"。已经写入的都在，{daily.spoken(config.ai_retry)}后再试",
                        unfinished=unfinished, extra=dict(calls=calls))
    else:
        whole = Outcome("ok" if written else "empty", written, f"写入 {written} 条，调用模型 {calls} 次",
                        extra=dict(calls=calls))
    daily._settle(db, tick, "process", began, (ctx.clock() - began).total_seconds(), whole, start, config,
                  pause=config.ai_retry)
    ctx.say(f"集中处理：{daily.NAMES[whole.status] if whole.status != 'down' else '没有做完'}。{whole.note}")
    return results

