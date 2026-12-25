"""What the daily routine shows a person: where every task stands, what is missing, and a week at a glance.

Everything here only reads. Nothing is fetched, no model is called, and no file is created.
"""

from collections import Counter, defaultdict
from datetime import date, timedelta
import json
import os
from pathlib import Path
import plistlib
import shutil
import sys

from . import daily, daily_collect, daily_process
from .daily import KINDS, NAMES, book, library, moment, spoken, stamp

CURRENT_ONLY = ("v2ex", "forum/", "jike/", "wechat/", "hf-blog", "linuxdo")
# Boards of which a day that was not read cannot be asked for again, by the task that reads them.
# The papers and Product Hunt can be read back, and say so in their own way.
BOARDS = {"trending": "过去的日榜要不回来",
          "github-search": "仓库靠断档后的补查补回来，那几天的 star 数补不了",
          "models": "过去的榜要不回来"}


def local(text, *, day=True) -> str:
    """A stored moment by the clock on the wall, short enough for a table."""
    when = moment(text) if isinstance(text, str) else text
    if not when:
        return "—"
    return when.astimezone().strftime("%m-%d %H:%M" if day else "%H:%M")


def _since(now, days):
    return stamp(now - timedelta(days=days))


def holes(directory, config, now, days=7) -> dict:
    """Everything a reading could not vouch for in the last days, by kind. Each entry is one line of text."""
    found = defaultdict(list)
    since = _since(now, days)
    with library(directory) as raw:
        if daily._has(raw, "channel_gaps"):
            stored = ({row[0] for row in raw.execute("SELECT DISTINCT day FROM paper_editions")}
                      if daily._has(raw, "paper_editions") else set())
            for row in raw.execute("SELECT * FROM channel_gaps WHERE observed>=? ORDER BY id DESC", (since,)):
                if row["feed"] == "papers" and row["since"] in stored:
                    continue  # The edition that could not be read then has been read since.
                found[row["kind"]].append(f"{row['feed']} · {local(row['observed'])} · {row['note']}")
        if daily._has(raw, "news_listings"):
            for row in raw.execute("SELECT * FROM news_listings WHERE overlap=0 AND observed>=? ORDER BY id DESC",
                                   (since,)):
                found["列表断档"].append(f"news/{row['site']} · {local(row['observed'])} · 和上次读到的列表没有重合")
        if daily._has(raw, "channel_runs"):
            first = (now.date() - timedelta(days=days)).isoformat()
            for row in raw.execute("""
                    SELECT feed, query_day, status, note FROM channel_runs
                    WHERE id IN (SELECT max(id) FROM channel_runs WHERE query_day<>'' GROUP BY feed, query_day)
                    AND status<>'ok' AND query_day>=? ORDER BY feed, query_day""", (first,)):
                found["没读成功的日期"].append(f"{row['feed']} {row['query_day']} · {row['note'] or '采集中断'}")
            quiet = []
            fresh = stamp(now - timedelta(days=2))
            limit = stamp(now - timedelta(days=config.quiet_days))
            for feed, read in raw.execute("SELECT feed, max(observed) FROM channel_runs WHERE status='ok' "
                                          "GROUP BY feed HAVING max(observed)>=?", (fresh,)):
                if not feed.startswith(("wechat/", "x/", "jike/", "reddit/", "forum/", "v2ex", "hf-blog")):
                    continue
                last = raw.execute("SELECT max(f.observed) FROM channel_entries e JOIN channel_runs f "
                                   "ON f.id=e.first_run WHERE e.feed=?", (feed,)).fetchone()[0]
                if last and last < limit:
                    quiet.append((last, feed))
            for last, feed in sorted(quiet):
                found["连续无新数据"].append(f"{feed} · 照常读到，但 {local(last)} 之后没有新内容")
            for feed, loss in BOARDS.items():
                if not (task := config.tasks.get(feed)) or not task.enabled:
                    continue
                read = {row[0] for row in raw.execute(
                    "SELECT DISTINCT substr(observed, 1, 10) FROM channel_runs WHERE feed=? AND status='ok'", (feed,))}
                # Only whole UTC days since the board was first read. Today can still be read.
                past = [(now.date() - timedelta(days=back)).isoformat() for back in range(days, 0, -1)]
                missed = [day for day in past if read and day > min(read) and day not in read]
                if missed:
                    found["榜单缺日"].append(f"{feed} · 最近 {days} 天里有 {len(missed)} 天没有快照："
                                             f"{'、'.join(day[5:] for day in missed)}。{loss}")
        if daily._has(raw, "paper_editions"):
            stored = {row[0] for row in raw.execute("SELECT DISTINCT day FROM paper_editions")}
            for day, before in raw.execute("SELECT day, previous_day FROM paper_editions WHERE id IN "
                                           "(SELECT max(id) FROM paper_editions GROUP BY day) ORDER BY day"):
                if before and before not in stored and before > min(stored):
                    found["论文缺期"].append(f"papers · {before} 这一期没有保存，{day} 的上一期指向它")
    return found


def _now_text(place, state, task, now):
    if place == "off":
        return NAMES["off"]
    last = NAMES.get(state["outcome"], "")
    if place == "done":
        return last or "已完成"
    if task.browser and state["outcome"] in ("todo", "blocked", "partial", "timeout", "error"):
        return NAMES["blocked"] if state["outcome"] == "blocked" else NAMES["todo"]
    if place == "waiting":
        until = moment(state["wait_until"])
        return f"{last}，{local(until, day=until.astimezone().date() != now.astimezone().date())} 后再试"
    if place == "spent":
        return f"{last}，这个时段已试 {state['tries']} 次，等下一个时段"
    return "到期" + (f"（上次{last}）" if last and last not in ("有新增", "确认无新增") else "")


def status(directory, config, now, *, as_json=False) -> str:
    """Where everything stands. Failed, incomplete, waiting for a person and nothing new are four separate things."""
    tasks, todos, passes, idle = [], [], [], []
    with book(directory, create=False) as db:
        enabled = db.execute("SELECT value FROM meta WHERE key='enabled'").fetchone()
        for task in config.tasks.values():
            place, start, state = daily.standing(db, task, now, config)
            tasks.append(dict(id=task.id, title=task.title, every=spoken(task.every), browser=task.browser,
                              place=place, tried=state["tried"], done=state["done"], outcome=state["outcome"],
                              now=_now_text(place, state, task, now), note=state["note"],
                              unfinished=json.loads(state["unfinished"]), rested=json.loads(state["rested"]),
                              next=stamp(start + task.every) if place == "done" else ""))
        if daily._has(db, "hosts"):
            idle = [dict(row) for row in db.execute("SELECT * FROM hosts WHERE until>? ORDER BY until",
                                                    (stamp(now),))]
        todos = [dict(row, detail=json.loads(row["detail"])) for row in db.execute(
            "SELECT * FROM todos WHERE state<>'done' ORDER BY opened")]
        place, start, state = daily_process.due(db, daily.Context(directory, config, now))
        last = db.execute("SELECT tick FROM attempts WHERE task='process' ORDER BY id DESC LIMIT 1").fetchone()
        if last:
            passes = [dict(row, detail=json.loads(row["detail"])) for row in db.execute(
                "SELECT * FROM attempts WHERE tick=? AND task LIKE 'ai:%' ORDER BY id", (last[0],))]
        review = dict(place=place, slot=stamp(start), tried=state["tried"], done=state["done"],
                      outcome=state["outcome"], note=state["note"], wait_until=state["wait_until"], stages=passes)
    gaps = holes(directory, config, now)
    if as_json:
        return json.dumps(dict(directory=str(directory), enabled=enabled[0] if enabled else "", now=stamp(now),
                               tasks=tasks, process=review, resting=idle, gaps=gaps, todos=todos),
                          ensure_ascii=False, indent=2)
    lines = [f"日常运行状态 · {directory} · 本机时间 {now.astimezone():%Y-%m-%d %H:%M}",
             f"第一次运行于 {local(enabled[0])}，那之后入库的内容才会被追踪。" if enabled
             else "还没有运行过。./news daily run 会做到期的任务，./news daily run --dry-run 先看会做什么。", "",
             "采集任务", "", "任务 | 频率 | 上次尝试 | 上次读全 | 现在 | 说明", "---|---|---|---|---|---"]
    for row in tasks:
        note = row["note"]
        if row["unfinished"]:
            note += "。没读到的：" + "、".join(map(str, row["unfinished"][:6])) + (
                f" 等 {len(row['unfinished'])} 个" if len(row["unfinished"]) > 6 else "")
            if row["rested"]:
                note += f"（其中 {len(row['rested'])} 个在等网站解除限制）"
        lines.append(f"{row['title']} | {row['every']} | {local(row['tried'])} | {local(row['done'])} | "
                     f"{row['now']} | {note}")
    if idle:
        lines += ["", "暂时不请求的网站", ""]
        lines += [f"- {row['host']}：{local(row['since'])} 挡住了{KINDS[row['task']][0] if row['task'] in KINDS else '程序'}，"
                  f"{local(row['until'])} 前所有任务都不请求它，其余信源照常" for row in idle]
    hours = "、".join(f"{hour:02d}:00" for hour in config.hours)
    words = {"done": "这一轮已做完", "due": "到期", "waiting": f"没做完，{local(review['wait_until'], day=False)} 后再试",
             "spent": "这一轮已经试够次数，等下一轮"}[review["place"]]
    lines += ["", f"集中处理（每天 {hours}）", "",
              f"{local(review['slot'])} 这一轮：{words}。上次做完 {local(review['done'])}。{review['note']}"]
    for row in review["stages"]:
        lines.append(f"- {daily_process.TITLES.get(row['task'][3:], row['task'])}：{NAMES[row['outcome']]}。{row['note']}")
    lines += ["", "缺口（最近 7 天）", ""]
    if not gaps:
        lines.append("没有记录到缺口。没有记录不等于没有漏：只显示当前列表的信源，两次读取之间来了又走的内容程序看不到。")
    for kind, rows in gaps.items():
        lines.append(f"{kind}（{len(rows)}）")
        lines += [f"- {row}" for row in rows[:8]]
        if len(rows) > 8:
            lines.append(f"- 另有 {len(rows) - 8} 条，加 --json 看全部")
    lines += ["", "人工待办", ""]
    if not todos:
        lines.append("没有。")
    for row in todos:
        mark = "待人工验证" if row["state"] == "blocked" else "待办"
        lines.append(f"- [{row['key']}] {mark}，{local(row['opened'])} 起 · {row['title']}")
        if row["note"] or row["page"]:
            lines.append(f"  {row['note']} {row['page']}".rstrip())
    if todos:
        lines.append("详细做法见 ./news daily todo。")
    return "\n".join(lines)


def todo_list(directory, *, as_json=False) -> str:
    """What a person or a browser agent has to do, with enough to start on it."""
    with book(directory, create=False) as db:
        rows = [dict(row, detail=json.loads(row["detail"])) for row in db.execute(
            "SELECT * FROM todos WHERE state<>'done' ORDER BY opened")]
    for row in rows:
        row["guide"] = daily_collect.BROWSER.get(row["key"], ("", ""))[1]
    if as_json:
        return json.dumps(rows, ensure_ascii=False, indent=2)
    if not rows:
        return "没有待办。"
    lines = []
    for row in rows:
        detail = row["detail"]
        mark = "待人工验证，验证前程序和 agent 都不会再请求这个网站" if row["state"] == "blocked" else "待办"
        lines += [f"[{row['key']}] {mark} · {local(row['opened'])} 起", f"  {row['title']}",
                  f"  方法：{row['guide']}"]
        if row["note"]:
            lines.append(f"  情况：{row['note']}")
        if row["page"]:
            lines.append(f"  页面：{row['page']}")
        for key, label in (("days", "要读的日期"), ("sections", "没做完的栏目"),
                           ("blocked", "其中在等人工验证、先跳过的"), ("pages", "入口"), ("file", "清单文件"),
                           ("command", "读完后导入")):
            value = detail.get(key)
            if value:
                shown = value if isinstance(value, str) else "、".join(map(str, value[:12])) + (
                    f" 等 {len(value)} 个" if len(value) > 12 else "")
                lines.append(f"  {label}：{shown}")
        if detail.get("count"):
            lines.append(f"  数量：{detail['count']} 条")
        if detail.get("last"):
            lines.append(f"  上次读到：{local(detail['last'])}")
        if row["state"] == "blocked" or detail.get("blocked"):
            lines.append(f"  人工验证完成后运行 ./news daily todo --resume {row['key']}")
        lines.append("")
    lines.append("浏览器里遇到人机验证时：保留那个标签页，运行 ./news daily todo --block 编号 --page 网址 --note 情况，"
                 "只停这一个网站，其他的照常做。六家媒体补采例外：用 ./news news-chrome mark --state blocked 记那个栏目，"
                 "只停那一家，其余五家接着做。")
    return "\n".join(lines)


def _overlaps(raw, since):
    """How much of each reading of a current-only list had been seen before, by family of sources."""
    shared = defaultdict(list)
    for row in raw.execute("SELECT id, feed, accepted FROM channel_runs WHERE status='ok' AND query_day='' "
                           "AND observed>=? AND accepted>0", (since,)):
        feed = row["feed"]
        if not feed.startswith(CURRENT_ONLY):
            continue
        first = raw.execute("SELECT min(id) FROM channel_runs WHERE feed=? AND status='ok'", (feed,)).fetchone()[0]
        if row["id"] == first:
            continue  # Nothing came before a first reading.
        new = raw.execute("SELECT count(*) FROM channel_entries WHERE feed=? AND first_run=?",
                          (feed, row["id"])).fetchone()[0]
        family = feed.split("/")[0] + ("/*" if feed.startswith(("jike/", "wechat/")) else feed[len(feed.split("/")[0]):])
        shared[family].append(1 - new / row["accepted"])
    return shared


def report(directory, config, now, days=7) -> str:
    """The last days in numbers, for deciding whether a task runs too often or too rarely."""
    since = _since(now, days)
    lines = [f"日常运行汇总 · {local(since)} 至 {local(stamp(now))} · {directory}", ""]
    with book(directory, create=False) as db:
        rows = db.execute("SELECT * FROM attempts WHERE began>=? ORDER BY id", (since,)).fetchall()
        ticks = db.execute("SELECT count(*) FROM ticks WHERE began>=?", (since,)).fetchone()[0]
        opened = db.execute("SELECT count(*) FROM todos WHERE opened>=?", (since,)).fetchone()[0]
        closed = db.execute("SELECT count(*) FROM todos WHERE closed>=?", (since,)).fetchone()[0]
        waiting = db.execute("SELECT count(*) FROM todos WHERE state<>'done'").fetchone()[0]
    if not rows:
        return lines[0] + "\n\n这段时间没有运行记录。"
    by_task = defaultdict(list)
    for row in rows:
        by_task[row["task"]].append(row)
    lines += [f"运行 {ticks} 轮。", "", "采集", "",
              "任务 | 尝试 | 读全 | 其中有新增 | 部分完成 | 失败或超时 | 失败率 | 新增合计 | 平均用时",
              "---|---:|---:|---:|---:|---:|---:|---:|---:"]
    for name in KINDS:
        tried = [row for row in by_task.get(name, ()) if row["outcome"] not in ("todo", "blocked")]
        if not tried:
            continue
        count = Counter(row["outcome"] for row in tried)
        bad = count["error"] + count["timeout"]
        took = sum(row["seconds"] for row in tried) / len(tried)
        lines.append(f"{KINDS[name][0]} | {len(tried)} | {count['ok'] + count['empty']} | {count['ok']} | "
                     f"{count['partial']} | {bad} | {bad / len(tried):.0%} | {sum(row['new'] for row in tried)} | "
                     f"{took:.0f} 秒")
    requests = sum(json.loads(row["detail"]).get("requests", 0) for row in by_task.get("x", ()))
    if requests:
        lines += ["", f"X 固定账号共发出 {requests} 次 FxTwitter 请求。"]
    reddit = [json.loads(row["detail"]) for row in by_task.get("reddit", ())]
    if calls := sum(entry.get("requests", 0) for entry in reddit):
        items = sum(entry.get("items", 0) for entry in reddit)
        lines += ["", f"Redlisten 日常采集共请求 {calls} 次，返回 {items} 条，含重试和重复帖。"]
    with library(directory) as raw:
        if daily._has(raw, "channel_runs"):
            shared = _overlaps(raw, since)
            if shared:
                lines += ["", "前后列表重合（只显示当前列表的信源，每次读到的条目里以前见过的占多少）", "",
                          "信源 | 读取次数 | 平均重合 | 最低重合 | 完全没有重合", "---|---:|---:|---:|---:"]
                for family, values in sorted(shared.items()):
                    lines.append(f"{family} | {len(values)} | {sum(values) / len(values):.0%} | {min(values):.0%} | "
                                 f"{sum(value == 0 for value in values)}")
                lines.append("重合一直很高，说明可以读得稀一些。出现完全没有重合，说明读得不够勤。")
            late = defaultdict(lambda: [0, 0])
            # Only a reading of a day or an edition that had been read before is a recheck.
            for row in raw.execute("""
                    SELECT id, feed, query_day, observed FROM channel_runs r WHERE status='ok' AND query_day<>''
                    AND observed>=? AND EXISTS (SELECT 1 FROM channel_runs e WHERE e.feed=r.feed
                        AND e.query_day=r.query_day AND e.status='ok' AND e.id<r.id)""", (since,)):
                family = row["feed"].split("/")[0]
                if family not in ("hn", "reddit", "papers"):
                    continue
                apart = (moment(row["observed"]).date() - date.fromisoformat(row["query_day"])).days
                new = raw.execute("SELECT count(*) FROM channel_entries WHERE feed=? AND first_run=?",
                                  (row["feed"], row["id"])).fetchone()[0]
                late[family, apart][0] += 1
                late[family, apart][1] += new
            if late:
                lines += ["", "复查新增（隔了几天再读同一个发帖日或同一期，又新入库多少）", "",
                          "信源 | 隔了几天 | 读取次数 | 新增合计", "---|---:|---:|---:"]
                lines += [f"{family} | {apart} | {count} | {new}" for (family, apart), (count, new) in sorted(late.items())]
                lines.append("隔得越久新增越少。某一档长期是零，就可以不再回查那一天。")
        if daily._has(raw, "news_listings"):
            read, apart = raw.execute("SELECT count(*), coalesce(sum(overlap=0), 0) FROM news_listings "
                                      "WHERE observed>=? AND overlap IS NOT NULL", (since,)).fetchone()
            if read:
                sites = [row[0] for row in raw.execute("SELECT DISTINCT site FROM news_listings WHERE observed>=? "
                                                       "AND overlap=0 ORDER BY site", (since,))]
                lines += ["", f"新闻入口有前一次可比的读取 {read} 次，其中 {apart} 次和前一次没有重合"
                          + (f"（{'、'.join(sites)}）。" if sites else "。")]
    staged = {name: tried for name, tried in by_task.items() if name.startswith("ai:")}
    if staged:
        lines += ["", "集中处理和模型用量", "", "步骤 | 运行 | 做完 | 客户端不可用或超时 | 写入条数 | 调用模型 | 等待模型",
                  "---|---:|---:|---:|---:|---:|---:"]
        for name, tried in staged.items():
            count = Counter(row["outcome"] for row in tried)
            details = [json.loads(row["detail"]) for row in tried]
            lines.append(f"{daily_process.TITLES.get(name[3:], name)} | {len(tried)} | "
                         f"{count['ok'] + count['empty'] + count['partial']} | {count['down'] + count['timeout']} | "
                         f"{sum(row['new'] for row in tried)} | {sum(d.get('calls', 0) for d in details)} 次 | "
                         f"{sum(d.get('model_seconds', 0) for d in details):.0f} 秒")
        tokens = sum(d.get("input_tokens", 0) + d.get("output_tokens", 0)
                     for tried in staged.values() for d in (json.loads(row["detail"]) for row in tried))
        lines.append(f"本机程序报告的用量共 {tokens:,} token。" if tokens else
                     "订阅客户端不报告 token，用量只能看调用次数和等待时间。")
    gaps = holes(directory, config, now, days)
    lines += ["", "缺口", ""] + ([f"{kind} {len(found)} 条" for kind, found in gaps.items()] or ["没有记录到。"])
    lines += ["", f"人工待办：这段时间新开 {opened} 项，做完 {closed} 项，现在还有 {waiting} 项。"]
    return "\n".join(lines)


def last(directory, count=1) -> str:
    """The most recent calls that did something, source by source: what came in, how long it took,
    what failed and why, what could not be vouched for, and what a model was asked."""
    lines = []
    with book(directory, create=False) as db:
        ticks = db.execute("SELECT * FROM ticks WHERE id IN (SELECT DISTINCT tick FROM attempts) "
                           "ORDER BY id DESC LIMIT ?", (count,)).fetchall()
        for tick in reversed(ticks):
            rows = db.execute("SELECT * FROM attempts WHERE tick=? ORDER BY id", (tick["id"],)).fetchall()
            took = sum(row["seconds"] for row in rows if row["task"] != "process")
            lines += [f"第 {tick['id']} 轮 · {local(tick['began'])} 开始 · 各项合计 {took // 60:.0f} 分 {took % 60:.0f} 秒"
                      + (f" · {tick['note']}" if tick["note"] else ""), ""]
            for row in rows:
                detail = json.loads(row["detail"])
                name = row["task"]
                title = (daily_process.TITLES.get(name[3:], name) if name.startswith("ai:")
                         else KINDS[name][0] if name in KINDS else daily_process.TITLES.get(name, name))
                lines.append(f"- {title}：{NAMES[row['outcome']]}，新增或写入 {row['new']} 条，用时 {row['seconds']:.0f} 秒。"
                             f"{row['note']}")
                lines += [f"  - 没读到 {what}：{why}" for what, why in detail.get("failed", ())]
                lines += [f"  - 缺口 {where}：{what}" for where, what in detail.get("gaps", ())]
                if detail.get("hosts"):
                    lines.append("  - 被这些网站挡住，暂时不再请求它们，其余信源照常：" + "、".join(detail["hosts"]))
                if detail.get("requests"):
                    lines.append(f"  - 请求 {detail['requests']} 次，其中重试 {detail.get('retried', 0)} 次")
                if row["outcome"] in ("error", "timeout", "down") and detail.get("tail"):
                    lines.append("  - 命令最后说：" + detail["tail"].strip().splitlines()[-1][:200])
            lines.append("")
        todos = db.execute("SELECT key, state, title FROM todos WHERE state<>'done' ORDER BY opened").fetchall()
    if not lines:
        return "还没有运行记录。"
    lines.append("人工待办：" + ("没有。" if not todos else ""))
    lines += [f"- [{row['key']}] {'待人工验证' if row['state'] == 'blocked' else '待办'} · {row['title']}" for row in todos]
    return "\n".join(lines)


PER = {"github": "每个观察日", "papers": "每一期"}  # What a limit of these two stages is counted by.


def _steps(ctx, late) -> list[str]:
    """Every step of a review pass in the order it runs, with the client it would use. A pass writes to
    the libraries and spends a subscription, so whoever looks first should see which steps and whose."""
    from . import reader_zh

    config = ctx.config
    since = (ctx.now.date() - timedelta(days=config.window_days - 1)).isoformat()
    lines = []
    for key, stage, client, _ in daily_process.stages(ctx, late, since):
        most = f"，{PER.get(stage, '')}最多 {config.limits[stage]} 条" if stage in config.limits else ""
        lines.append(f"  - {daily_process.TITLES[key]}：" + (client + most if client else "没有指定客户端，不运行"))
    if config.translate:
        lines.append("  - 阅读页译文：" + ("本机翻译模型" if reader_zh.MODEL.is_dir() else "没装翻译模型，跳过"))
    return lines


def plan(directory, config, now, *, only=None, tasks=(), force=False, client="") -> str:
    """What a call with these options would start right now. Nothing is written."""
    lines = [f"现在运行会做这些 · 本机时间 {now.astimezone():%Y-%m-%d %H:%M}", ""]
    ctx = daily.Context(directory, config, now, client=client)
    with book(directory, create=False) as db:
        due = []
        # The choice daily_collect.collect makes: work for a browser is looked at on every call until it is done.
        for task in sorted((task for task in config.tasks.values() if not tasks or task.id in tasks),
                           key=lambda task: task.every):
            place = daily.standing(db, task, now, config)[0]
            if place == "off" and not (tasks and force):
                continue
            if (place != "done" or force) if task.browser else (place == "due" or force):
                due.append(task)
        place, start, _ = daily_process.due(db, ctx)
        late = daily_process.late_since(db, ctx)
        idle = daily.resting(db, now)
    helper = daily_collect.agent(config)
    doer = ("，要在浏览器里做，交给 Codex 用本机 Chrome 做" if helper == daily_collect.BUILT_IN
            else "，要在浏览器里做，交给自己装的 agent 程序" if helper else "，要在浏览器里做，程序只记待办")
    if only == "process":
        lines.append("- 采集：这次不做，只做集中处理")
    else:
        lines += [f"- {task.title}（每 {spoken(task.every)}）" + (doer if task.browser else "")
                  for task in due] or ["- 没有到期的采集任务"]
        if idle:
            lines.append("- 这些网站前不久挡住了程序，这次不请求：" + "、".join(
                f"{host}（{local(until)} 前）" for host, until in idle.items()))
    turn = f"- 集中处理：{local(stamp(start))} 这一轮"
    if only == "collect" or (tasks and only != "process"):
        lines.append("- 集中处理：这次不做，" + ("只做采集" if only == "collect" else "指定了采集任务时只做采集"))
    elif place == "due" or (force and only == "process"):
        lines.append(turn + ("到期" if place == "due" else "不管到没到期都做") + "。依次做这几步，冒号后面是这一步用的客户端：")
        lines += _steps(ctx, late)
    else:
        lines.append(turn + {"done": "已经做完", "waiting": "没做完，还在等待重试", "spent": "已经试够次数，等下一轮"}[place])
    return "\n".join(lines)


def schedule(directory, output: Path | None = None, tasks=()) -> str:
    """What to give launchd or cron. Nothing is installed here: the files are printed or written where asked.

    With tasks, one job that only does those collection tasks. It keeps up what cannot be read again
    later, while everything else is still started by hand.
    """
    root = daily.catalog.ROOT
    tools = {os.path.dirname(found) for name in ("claude", "codex", "grok") if (found := shutil.which(name))}
    path = ":".join([*sorted(tools), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"])
    logs = Path.home() / "Library/Logs/my-ai-news"
    place = ["--data-dir", str(directory)]
    jobs = {"collect": (["daily", "run", "--only", "collect", "--within", "25m", "--quiet", *place], (0, 30)),
            "process": (["daily", "run", "--only", "process", "--quiet", *place], (10, 40))}
    what = "两个任务，采集每小时的 0 分和 30 分检查一次，集中处理在 10 分和 40 分检查一次。"
    if tasks:
        known, tasks = daily.load().tasks, list(dict.fromkeys(tasks))
        if unknown := [name for name in tasks if name not in known]:
            raise ValueError("不认识的任务：" + "、".join(unknown) + "。可用的任务：" + "、".join(known))
        if idle := [name for name in tasks if not known[name].enabled]:
            raise ValueError("这几项任务在配置里停用了，定时了也不会做：" + "、".join(idle))
        chosen = [word for name in tasks for word in ("--task", name)]
        jobs = {"tasks": (["daily", "run", "--only", "collect", *chosen, "--within", "25m", "--quiet", *place],
                          (0, 30))}
        what = ("一个任务，每小时的 0 分和 30 分检查一次，只做这几项里到期的："
                + "、".join(known[name].title for name in tasks) + "。别的采集任务和集中处理照旧手动运行。")
    files = {}
    for name, (argv, minutes) in jobs.items():
        files[f"local.my-ai-news.{name}.plist"] = plistlib.dumps(dict(
            Label=f"local.my-ai-news.{name}",
            ProgramArguments=[sys.executable, "-m", "my_ai_news", *argv],
            EnvironmentVariables=dict(PYTHONPATH=str(root / "src"), PATH=path),
            WorkingDirectory=str(root),
            StartCalendarInterval=[dict(Minute=minute) for minute in minutes],
            StandardOutPath=str(logs / f"{name}.log"), StandardErrorPath=str(logs / f"{name}.log"),
            ProcessType="Background"), sort_keys=False)
    lines = ["这里只生成定时任务的写法，不安装。", "", "macOS（launchd）：" + what,
             "电脑睡眠时错过的检查，醒来后会补一次。"]
    count = "这个文件" if tasks else "两个文件"
    if output:
        output.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (output / name).write_bytes(data)
        lines.append(f"已写到 {output}：" + "、".join(files))
    else:
        lines.append(f"加 --output 目录 可以把下面{count}写出来。")
    lines += [f"启用时先建好日志目录，把{count}放进 ~/Library/LaunchAgents/，再{'' if tasks else '分别'}运行：",
              "  mkdir -p ~/Library/Logs/my-ai-news",
              *(f"  launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/{name}" for name in files),
              "停用时把 bootstrap 换成 bootout。日志在 " + str(logs).replace(str(Path.home()), "~") + "。", "",
              "要注意的："]
    if tasks:
        lines.append("- 以后启用整套定时的时候，先停掉这一个。它做的事整套采集都会做。")
    else:
        lines.append(f"- 任务里的 PATH 是 {path}。AI 客户端装在别处时要改，不然集中处理会报没有安装。")
    lines += [f"- 定时任务跑的是生成这些文件时所在的那份代码：{root}。这份代码正在改的时候，改到一半的也会被跑到。"
              "想避开，另放一份跟着 main 的副本，在副本里运行这条命令。",
              "- 项目放在“桌面”“文稿”“下载”这类受保护的文件夹里时，系统会拦住定时任务读它，"
              "要在“系统设置 → 隐私与安全性 → 完全磁盘访问权限”里给 Python 授权，或者把项目挪到别处。"]
    if tasks:
        words = " ".join(chosen)
        lines += ["", "Linux 或想用 cron 时，crontab 里写这一行：",
                  f'  0,30 * * * * cd "{root}" && ./news daily run --only collect {words} --within 25m --quiet '
                  f'--data-dir "{directory}" >> "{directory}/daily-tasks.log" 2>&1']
    else:
        lines += ["- 订阅登录存在登录钥匙串里，所以要用 LaunchAgents（登录后才运行），不能用 LaunchDaemons。", "",
                  "Linux 或想用 cron 时，crontab 里写这两行：",
                  f'  0,30 * * * * cd "{root}" && ./news daily run --only collect --within 25m --quiet '
                  f'--data-dir "{directory}" >> "{directory}/daily-collect.log" 2>&1',
                  f'  10,40 * * * * cd "{root}" && ./news daily run --only process --quiet '
                  f'--data-dir "{directory}" >> "{directory}/daily-process.log" 2>&1']
    if not output:
        for name, data in files.items():
            lines += ["", f"--- {name} ---", data.decode("utf-8").rstrip()]
    return "\n".join(lines)


def summary(results, staged, seconds, todos) -> str:
    """One line for the end of a call."""
    count = Counter(outcome.status for _, outcome in results)
    parts = [f"{NAMES[key]} {count[key]}" for key in ("ok", "empty", "partial", "error", "timeout", "busy", "resting",
                                                      "todo", "blocked", "deferred") if count[key]]
    text = f"本轮用时 {int(seconds // 60)} 分 {int(seconds % 60)} 秒。"
    text += f"采集 {len(results)} 项：" + "，".join(parts) + "。" if results else "没有到期的采集任务。"
    if staged:
        calls = sum(outcome.extra.get("calls", 0) for _, outcome in staged)
        text += f"集中处理 {len(staged)} 步，调用模型 {calls} 次。"
    if todos:
        text += f"人工待办 {todos} 项，见 ./news daily todo。"
    return text
