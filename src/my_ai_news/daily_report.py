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
import sqlite3
from statistics import median
import sys

from . import daily, daily_collect, daily_process, daily_queue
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


def _missed_checks(directory, config, since, now):
    """Count complete slots between attempts, even if the two listings still overlap."""
    visits = defaultdict(set)
    with book(directory, create=False) as db:
        for name, began in db.execute("SELECT task, began FROM attempts WHERE began BETWEEN ? AND ?",
                                      (since, stamp(now))):
            task = config.tasks.get(name)
            if task and task.enabled and not task.browser:
                visits[name].add(daily.slot(moment(began), task.every, task.offset))
    for name, starts in sorted(visits.items()):
        every = config.tasks[name].every
        ordered = sorted(starts)
        missing = (ordered[-1] - ordered[0]) // every + 1 - len(ordered)
        if missing:
            end = max(b for a, b in zip(ordered, ordered[1:]) if b - a > every)
            yield (f"{name} · 按当前频率，首末两次尝试之间有 {missing} 个时段没有日常采集记录，"
                   f"最近一个是 {local(end - every)} 至 {local(end)}")


def holes(directory, config, now, days=7) -> dict:
    """Everything a reading could not vouch for in the last days, by kind. Each entry is one line of text."""
    found = defaultdict(list)
    since = _since(now, days)
    for note in _missed_checks(directory, config, since, now):
        found["采集时段缺口"].append(note)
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
        if (task := config.tasks.get("github-search")) and task.enabled and daily._has(raw, "github_search"):
            # A successful run can still have short pages or repeated repositories across pages.
            first_day = (now.date() - timedelta(days=days - 1)).isoformat()
            for day, kept, total in raw.execute("""
                    SELECT day, count(*), max(total) FROM github_search WHERE day BETWEEN ? AND ?
                    GROUP BY day HAVING count(*) != max(total) OR min(total) != max(total)
                    ORDER BY day DESC""", (first_day, now.date().isoformat())):
                found["搜索快照不完整"].append(f"github-search · {day} · {kept} / {total} 个仓库，"
                                              "保存的仓库数与搜索结果总数不符")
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
        if task.id == "x-discover" and state["slot"] != stamp(daily.slot(now, task.every, task.offset)):
            return f"等 {local(state['wait_until'], day=False)} 搜索"
        return f"{last}，{local(until, day=until.astimezone().date() != now.astimezone().date())} 后再试"
    if place == "spent":
        return f"{last}，这个时段已试 {state['tries']} 次，等下一个时段"
    return "到期" + (f"（上次{last}）" if last and last not in ("有新增", "确认无新增") else "")


def _news_page_queue(directory, now):
    """A complete listing can still leave article pages unread. Measure what is waiting now."""
    from . import news_text

    with library(directory) as db:
        if not db or not (rows := news_text.page_queue(db, now)):
            return None
    first = min(r["first_seen"] for r in rows)
    return dict(waiting=len(rows), untried=sum(r["tries"] == 0 for r in rows),
                by_site=dict(Counter(r["site"] for r in rows).most_common()),
                first_deadline=stamp(moment(first) + timedelta(days=news_text.WAIT_DAYS)),
                first_count=sum(r["first_seen"] == first for r in rows))


def _queue_line(queue):
    sites = "、".join(f"{site} {n}" for site, n in queue["by_site"].items())
    return (f"常规新闻现在有 {queue['waiting']} 篇等文章页，其中 {queue['untried']} 篇尚未尝试。"
            f"最早 {queue['first_count']} 篇等到 {local(queue['first_deadline'])}，过后可按栏目信息初筛。"
            f"按站点分布为 {sites}。")


def _extraction_todos(directory):
    """Computed from the cached texts. Never send an offline comparison to the browser worker."""
    with library(directory) as db:
        if not daily._has(db, "news_extraction_reviews"):
            return []
        count, first, last = db.execute("""
            SELECT count(*), min(a.read_at), max(a.read_at)
            FROM news_extraction_reviews r JOIN news_articles a USING(key) WHERE r.review=''
        """).fetchone()
    if not count:
        return []
    return [dict(key="news-extraction", state="open", opened=first, updated=last, closed="", page="",
                 note="", handed="", resumed="", guide="docs/sources/news/how-to-collect-news.md",
                 title="用 ./news news-text --differences 离线核对两份新闻正文，不访问网站",
                 detail=dict(count=count))]


def _incremental(db, now):
    meta = dict(db.execute("SELECT key, value FROM meta"))
    slot = daily.slot(now, daily_queue.PERIOD)
    pending = ([dict(r) for r in db.execute("SELECT * FROM inbox ORDER BY queued, rowid")]
               if daily._has(db, "inbox") else [])
    last = db.execute("SELECT * FROM attempts WHERE task='ai:events' ORDER BY id DESC LIMIT 1").fetchone()
    return dict(inbox=pending, sweep=meta.get("sweep", ""), event_slot=meta.get("events", ""),
                next_event=stamp(slot + daily_queue.PERIOD) if meta.get("events", "") >= stamp(slot) else stamp(slot),
                last_event=dict(last, detail=json.loads(last["detail"])) if last else None,
                paused={k[6:]: v for k, v in meta.items() if k.startswith("pause:") and v > stamp(now)})


def status(directory, config, now, *, as_json=False) -> str:
    """Where everything stands. Failed, incomplete, waiting for a person and nothing new are four separate things."""
    tasks, todos, passes, idle = [], [], [], []
    with book(directory, create=False) as db:
        enabled = db.execute("SELECT value FROM meta WHERE key='enabled'").fetchone()
        for task in config.tasks.values():
            place, start, state = daily.standing(db, task, now, config)
            current = _now_text(place, state, task, now)
            if task.id in ("official", "github-search") and place == "done" and state["outcome"] in daily.COMPLETE:
                attempt = db.execute("SELECT detail FROM attempts WHERE task=? AND began=? "
                                     "AND json_extract(detail,'$.forced') IS NULL "
                                     "ORDER BY id DESC LIMIT 1", (task.id, state["done"])).fetchone()
                if attempt:
                    current = daily.outcome_name(state["outcome"], json.loads(attempt[0]))
            tasks.append(dict(id=task.id, title=task.title, every=spoken(task.every), browser=task.browser,
                              place=place, tried=state["tried"], done=state["done"], outcome=state["outcome"],
                              now=current, note=state["note"],
                              unfinished=json.loads(state["unfinished"]), rested=json.loads(state["rested"]),
                              next=stamp(start + task.every) if place == "done" else ""))
        if daily._has(db, "hosts"):
            idle = [dict(row) for row in db.execute("SELECT * FROM hosts WHERE until>? ORDER BY until",
                                                    (stamp(now),))]
        todos = _open_todos(db, directory)
        place, start, state = daily_process.due(db, daily.Context(directory, config, now))
        flow = _incremental(db, now)
        last = db.execute("SELECT tick FROM attempts WHERE task LIKE 'ai:%' ORDER BY id DESC LIMIT 1").fetchone()
        if last:
            passes = [dict(row, detail=json.loads(row["detail"])) for row in db.execute(
                "SELECT * FROM attempts WHERE tick=? AND task LIKE 'ai:%' ORDER BY id", (last[0],))]
        review = dict(place=place, slot=stamp(start), tried=state["tried"], done=state["done"],
                      outcome=state["outcome"], note=state["note"], wait_until=state["wait_until"], stages=passes)
    todos.extend(_extraction_todos(directory))
    gaps = holes(directory, config, now)
    queue = _news_page_queue(directory, now)
    if as_json:
        return json.dumps(dict(directory=str(directory), enabled=enabled[0] if enabled else "", now=stamp(now),
                               tasks=tasks, process=review, incremental=flow, resting=idle, gaps=gaps,
                               todos=todos, news_page_queue=queue),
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
    if queue:
        lines += ["", _queue_line(queue)]
    if idle:
        lines += ["", "暂时不请求的网站", ""]
        lines += [f"- {row['host']}：{local(row['since'])} 挡住了{KINDS[row['task']][0] if row['task'] in KINDS else '程序'}，"
                  f"{local(row['until'])} 前所有任务都不请求它，其余信源照常" for row in idle]
    hours = "、".join(f"{hour:02d}:00" for hour in config.hours)
    words = {"done": "这一轮已做完", "due": "到期", "waiting": f"没做完，{local(review['wait_until'], day=False)} 后再试",
             "spent": "这一轮已经试够次数，等下一轮"}[review["place"]]
    lines += ["", f"采完即筛，每天 {hours} 检查遗漏，事件每 6 小时增量合并。",
              f"下次事件时段 {local(flow['next_event'])}。队列里有 {len(flow['inbox'])} 项。"]
    for client, until in flow["paused"].items():
        lines.append(f"- {client} 暂停至 {local(until)}")
    for item in flow["inbox"]:
        when = ("已启动 " + local(item["started"]) if item["started"] else
                "重试 " + local(item["due"]) if item["due"] else "排队 " + local(item["queued"]))
        lines.append(f"- {daily_process.TITLES.get(item['key'], item['key'])} · {when} {item['note']}")
    if not flow["sweep"] and review["tried"]:
        lines += [f"手动集中处理 {local(review['slot'])} 这一轮：{words}。上次做完 {local(review['done'])}。{review['note']}"]
    if passes:
        lines.append("最近一轮处理记录")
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
        if row["detail"].get("review_holds"):
            lines.extend(f"  待人工验证 · {site}" for site in row["detail"]["blocked"])
        elif row["note"] or row["page"]:
            lines.append(f"  {row['note']} {row['page']}".rstrip())
    if todos:
        lines.append("详细做法见 ./news daily todo。")
    return "\n".join(lines)


def board_notice(directory):
    """An open browser job for a rolling list. A successful manual import can precede the next tick."""
    if not (directory / daily.BOOK).is_file():
        return ""
    try:
        with library(directory, daily.BOOK) as db:
            row = db.execute("""
                SELECT t.slot, b.opened, json_extract(b.detail, '$.forced') AS forced
                FROM todos b LEFT JOIN tasks t ON t.id=b.key
                WHERE b.key='linuxdo' AND b.state='open' AND (t.outcome='todo' OR forced IS NOT NULL)
            """).fetchone()
            manual = daily._resume(db, row["forced"])[0] if row and row["forced"] else None
        if not row:
            return ""
        with library(directory) as db:
            last = db.execute("SELECT observed,id FROM channel_runs WHERE feed='linuxdo' AND status='ok' "
                              "ORDER BY id DESC LIMIT 1").fetchone() if daily._has(db, "channel_runs") else None
        began = manual.began if manual else moment(row["slot"] or row["opened"])
        if last and moment(last[0]) >= began and (not manual or last[1] > manual.after_run):
            return ""
        previous = f"上次入库 {local(last[0])}，" if last else ""
        return f"{previous}热榜只覆盖约 24 小时"
    except (sqlite3.Error, ValueError, TypeError):
        # A missing or older schedule must not prevent reading the library.
        return ""


def _open_todos(db, directory):
    """Manual reviews and older schedulers may change or close the offer independently of the holds."""
    rows = []
    for record in db.execute("SELECT * FROM todos WHERE state<>'done' OR key='news-review' ORDER BY opened"):
        row = dict(record, detail=json.loads(record["detail"]))
        if row["key"] == "news-review":
            if row["state"] == "done":
                row["detail"] = {}
            holds = daily_collect.review_holds(db, row["detail"])
            if row["state"] == "done" and not holds:
                continue
            _, current = daily_process.review_queue(directory)
            if current:
                row["detail"] = current
            if holds:
                daily_collect.scope_reviews(row["detail"], holds)
                row.update(state="open" if row["detail"]["ready"] else "blocked", closed="",
                           title=daily_collect.review_title(row["detail"]))
                if row["page"] not in {h["page"] for h in holds.values()}:
                    row.update(next(iter(holds.values())))
            elif current and not current["count"] and row["state"] == "open":
                continue
        rows.append(row)
    return rows


def todo_list(directory, *, as_json=False) -> str:
    """What a person or a browser agent has to do, with enough to start on it."""
    with book(directory, create=False) as db:
        rows = _open_todos(db, directory)
    notice = board_notice(directory) if any(r["key"] == "linuxdo" and r["state"] == "open" for r in rows) else ""
    if notice:
        rows.sort(key=lambda r: r["key"] != "linuxdo")
        rows[0]["notice"] = notice
    for row in rows:
        row["guide"] = daily_collect.BROWSER.get(row["key"], ("", ""))[1]
    rows.extend(_extraction_todos(directory))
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
        if row.get("notice"):
            lines.append("  " + row["notice"])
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
                if key == "command" and row["key"] == "news-review":
                    label = "可继续复核"
                lines.append(f"  {label}：{shown}")
        if detail.get("count"):
            lines.append(f"  数量：{detail['count']} 条")
        if detail.get("last"):
            lines.append(f"  上次读到：{local(detail['last'])}")
        if detail.get("review_holds"):
            lines.append(f"  其中可继续复核 {detail['ready']} 条。每家验证后单独运行 "
                         "./news daily todo --resume news-review --page 对应的验证页面地址")
        elif row["state"] == "blocked" or detail.get("blocked"):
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


def _tokens(details):
    """A stage may sum several calls. Its totals cannot tell us how many calls reported usage."""
    active = [d for d in details if d.get("calls")]
    if not active:
        return "没有记录到模型调用。"
    parts = []
    for key, label in (("input_tokens", "输入"), ("cached_input_tokens", "其中缓存输入"), ("output_tokens", "输出")):
        known = [d[key] for d in active if type(d.get(key)) is int and d[key] >= 0]
        if known:
            parts.append(f"{label} {sum(known):,} token（{len(known)}/{len(active)} 条运行记录有数值）")
    if not parts:
        return "本期没有记录 token 用量，可参考调用次数和等待时间。"
    return "已记录" + "、".join(parts) + "。只加总已上报的部分，一条运行记录可能包含多次调用。"


def _timing(staged):
    """Per new collection signal. First validated model batch, not a promise of selection or a DOM paint."""
    lines = []
    for name, attempts in staged.items():
        new = [d for row in attempts if (d := json.loads(row["detail"])).get("trigger") == "new"]
        if not new:
            continue
        waits = [d["wait_seconds"] for d in new]
        first = [d["wait_seconds"] + d["first_batch_seconds"] for d in new if "first_batch_seconds" in d]
        key = name[3:]
        title = {"github": "GitHub 初筛", "papers": "论文初筛"}.get(key, daily_process.TITLES.get(key, key))
        lines.append(f"{title} | {len(waits)} | {median(waits):g} 秒 | {max(waits)} 秒 | {len(first)} | "
                     + (f"{median(first):g} 秒" if first else "—"))
    return (["", "采集完成到初筛（仅统计有新增的触发，同渠道合并排队）", "",
             "渠道 | 启动次数 | 排队中位数 | 最长排队 | 有模型写入 | 排队至首批写入中位数",
             "---|---:|---:|---:|---:|---:", *lines,
             "首批写入包含未入选的判断。规则判断、补漏、复核和浏览器渲染不计入。"] if lines else [])


def _overlap(by_task):
    """Pair each early pass with its own collection. A single command can cover both WeChat tasks."""
    lines = []
    for key, title, names in (("wechat", "公众号", ("wechat", "wechat-frequent")), ("x", "X 固定账号", ("x",))):
        periods = defaultdict(set)
        for name in names:
            for row in by_task.get(name, ()):
                if end := json.loads(row["detail"]).get("finished"):
                    periods[row["tick"]].add((moment(row["began"]), moment(end)))
        attempts = planned = 0
        leads = []
        for row in by_task.get("ai:" + key, ()):
            detail = json.loads(row["detail"])
            if detail.get("trigger") != "early" or not detail.get("streamed"):
                continue
            at = moment(row["began"])
            end = next((end for start, end in periods[row["tick"]] if start <= at <= end), None)
            if end is None:
                continue
            attempts += 1
            planned += detail["streamed"]
            if "first_batch_seconds" in detail:
                seconds = (end - at).total_seconds() - detail["first_batch_seconds"]
                if seconds > 0:
                    leads.append(seconds)
        if attempts:
            lines.append(f"{title} | {attempts} | {planned} | {len(leads)} | "
                         + (f"{max(leads):g} 秒" if leads else "—"))
    return (["", "逐账号采集期间的初筛", "", "渠道 | 提前启动次数 | 安排条数 | 采完前已有写入的次数 | 首批最多提前",
             "---|---:|---:|---:|---:", *lines,
             "与同轮采集结束时间比较。模型写入包含未入选的判断，安排条数不等于入选数。"] if lines else [])


def _selection(directory, since):
    """Time from a source's first observation to its first judgment. Never substitute a later review."""
    arrivals = {}
    with library(directory) as raw:
        if daily._has(raw, "channel_entries") and daily._has(raw, "channel_runs"):
            for feed, uid, observed in raw.execute("""SELECT e.feed,e.uid,r.observed FROM channel_entries e
                    JOIN channel_runs r ON r.id=e.first_run WHERE r.observed>=?""", (since,)):
                arrivals[feed, uid] = observed
        if daily._has(raw, "news_articles"):
            for site, key, seen in raw.execute("SELECT site,key,first_seen FROM news_articles WHERE first_seen>=?",
                                               (since,)):
                arrivals["news/" + site, key] = seen
        if daily._has(raw, "entries"):
            for link, seen in raw.execute("""SELECT link,min(first_seen) FROM entries
                                             WHERE link<>'' GROUP BY link HAVING min(first_seen)>=?""", (since,)):
                arrivals["official", link] = seen
    if not arrivals:
        return []
    first = {}
    with library(directory, "screened.sqlite3") as db:
        if daily._has(db, "judgments"):
            for feed, uid, at, label in db.execute("""SELECT feed,uid,judged_at,label FROM judgments
                    WHERE judged_at>=? ORDER BY id""", (since,)):
                if feed != "papers" and (feed, uid) in arrivals:
                    first.setdefault((feed, uid), (at, label == "V"))
        tiers = (("official", "official_screenings", "link"), ("papers", "paper_screenings", "paper_id"))
        for key, table, field in tiers:
            if daily._has(db, table):
                for uid, at, decision in db.execute(f"SELECT {field},created_at,decision FROM {table} "
                                                     "WHERE created_at>=? ORDER BY id", (since,)):
                    first.setdefault((key, uid), (at, decision in ("重点关注", "普通收录")))
    total, judged, waits = Counter(), Counter(), defaultdict(list)
    for key, seen in arrivals.items():
        name = key[0].partition("/")[0]
        total[name] += 1
        if key in first:
            at, picked = first[key]
            judged[name] += 1
            if picked:
                waits[name].append(max(0, (moment(at) - moment(seen)).total_seconds()))
    lines = ["", "新增条目的初筛延迟", "", "渠道 | 首次采集 | 有判断 | 初筛入选 | 入选中位数 | 入选 P95",
             "---|---:|---:|---:|---:|---:"]
    for name in sorted(total):
        times = sorted(waits[name])
        detail = "— | —"
        if times:
            p95 = times[(95 * len(times) - 1) // 100]
            detail = f"{round(median(times), 1):g} 秒 | {round(p95, 1):g} 秒"
        lines.append(f"{name} | {total[name]} | {judged[name]} | {len(times)} | {detail}")
    lines.append("按首次采集记录到首次判断计时，含手动入库。只统计第一条判断就入选的耗时，不含正文复核和浏览器渲染。")
    return lines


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
    queue = _news_page_queue(directory, now)
    if not rows:
        return lines[0] + "\n\n这段时间没有运行记录。" + ("\n\n" + _queue_line(queue) if queue else "")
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
        count = Counter(daily.reported(row["outcome"], json.loads(row["detail"])) for row in tried)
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
    if queue:
        lines += ["", _queue_line(queue)]
    lines += _selection(directory, since)
    staged = {name: tried for name, tried in by_task.items() if name.startswith("ai:")}
    if staged:
        lines += _overlap(by_task)
        lines += _timing(staged)
        lines += ["", "处理和模型用量", "", "步骤 | 运行 | 做完 | 其中部分完成 | 客户端不可用或超时 | 写入条数 | 调用模型 | 等待模型",
                  "---|---:|---:|---:|---:|---:|---:|---:"]
        usage = []
        capped = []
        for name, tried in staged.items():
            count = Counter(row["outcome"] for row in tried)
            details = [json.loads(row["detail"]) for row in tried]
            usage.extend(details)
            # The same material may wait through several runs. Only count affected runs here.
            if limited := sum(bool(d.get("held_by_limit")) for d in details):
                capped.append(f"{daily_process.TITLES.get(name[3:], name)} {limited} 次")
            lines.append(f"{daily_process.TITLES.get(name[3:], name)} | {len(tried)} | "
                         f"{count['ok'] + count['empty'] + count['partial']} | {count['partial']} | "
                         f"{count['down'] + count['timeout']} | "
                         f"{sum(row['new'] for row in tried)} | {sum(d.get('calls', 0) for d in details)} 次 | "
                         f"{sum(d.get('model_seconds', 0) for d in details):.0f} 秒")
        if capped:
            lines.append("有材料因条数上限留到下次的步骤记录：" + "、".join(capped) + "。各轮可能重复，不合计材料数。")
        lines.append(_tokens(usage))
        if retries := sum(d.get("retry_calls", 0) for d in usage):
            items = sum(d.get("retry_items", 0) for d in usage)
            lines.append(f"已记录的调用中有 {retries} 次是校验失败后的补跑，共 {items} 条次。")
    gaps = holes(directory, config, now, days)
    lines += ["", "缺口", ""] + ([f"{kind} {len(found)} 条" for kind, found in gaps.items()] or ["没有记录到。"])
    lines += [f"- {note}" for note in gaps.get("采集时段缺口", ())]
    lines += ["", f"人工待办：这段时间新开 {opened} 项，做完 {closed} 项，现在还有 {waiting} 项。"]
    return "\n".join(lines)


def _collected(rows):
    """Count a subset only once when it shared the same command. HN days are disjoint."""
    commands = defaultdict(Counter)
    total = 0
    for row in rows:
        if row["task"] not in KINDS:
            continue
        total += row["new"]
        detail = json.loads(row["detail"])
        if cmd := detail.get("command"):
            key = row["began"], detail.get("finished"), cmd
            commands[key][row["task"]] += row["new"]
    shared = sum(min(n["wechat"], n["wechat-frequent"]) + min(n["papers"], n["papers-recheck"])
                 for n in commands.values())
    return total - shared, shared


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
            if any(row["task"] in KINDS for row in rows):
                total, shared = _collected(rows)
                lines += [f"采集新增 {total} 条" + (f"，共用命令的子任务有 {shared} 条已计入。" if shared else "。"), ""]
            for row in rows:
                detail = json.loads(row["detail"])
                name = row["task"]
                title = (daily_process.TITLES.get(name[3:], name) if name.startswith("ai:")
                         else KINDS[name][0] if name in KINDS else daily_process.TITLES.get(name, name))
                label = daily.outcome_name(row["outcome"], detail)
                lines.append(f"- {title}：{label}，新增或写入 {row['new']} 条，用时 {row['seconds']:.0f} 秒。"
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
    for key, stage, client, argv in daily_process.stages(ctx, late, since):
        most = f"，{PER.get(stage, '')}最多 {config.limits[stage]} 条" if stage in config.limits else ""
        if "--news-limit" in argv:
            most += f"，其中新闻最多 {config.limits['news']} 条"
        lines.append(f"  - {daily_process.TITLES[key]}：" + (client + most if client else "没有指定客户端，不运行"))
    if config.translate:
        lines.append("  - 阅读页译文：" + ("本机翻译模型" if reader_zh.MODEL.is_dir() else "没装翻译模型，跳过"))
    return lines


def plan(directory, config, now, *, only=None, tasks=(), force=False, client="", scheduled=False, forced=None) -> str:
    """What a call with these options would start right now. Nothing is written."""
    lines = [f"现在运行会做这些 · 本机时间 {now.astimezone():%Y-%m-%d %H:%M}", ""]
    ctx = daily.Context(directory, config, now, client=client)
    with book(directory, create=False) as db:
        due, delayed, again = [], [], {}
        prior = forced.attempts(db) if forced else {}
        # The choice daily_collect.collect makes: work for a browser is looked at on every call until it is done.
        for task in sorted((task for task in config.tasks.values() if not tasks or task.id in tasks),
                           key=lambda task: task.every):
            if forced and (task.id not in forced.tasks or
                           task.id in prior and prior[task.id]["outcome"] in daily.COMPLETE):
                continue
            place, slot, state = daily.standing(db, task, now, config)
            if place == "off" and not (tasks and force):
                continue
            if place == "waiting" and not force and task.id == "x-discover" and state["slot"] != stamp(slot):
                delayed.append(f"- {task.title}（每 {spoken(task.every)}）{state['note']}")
            if (place != "done" or force) if task.browser else (place == "due" or force):
                due.append(task)
                if scheduled and (scope := daily_collect.retry_scope(state, slot)):
                    again[task.id] = scope
        if scheduled:
            queue = daily_collect.scheduled_steps(ctx, db, [t.id for t in due if not t.browser], again)
            due = [config.tasks[name] for step in queue for name in step.tasks] + [t for t in due if t.browser]
        place, start, _ = daily_process.due(db, ctx)
        late = daily_process.late_since(db, ctx)
        flow = _incremental(db, now)
        idle = daily.resting(db, now)
    def doer(task):
        helper = daily_collect.agent(config, task)
        return ("，要在浏览器里做，交给 Codex 用本机 Chrome 做" if helper == daily_collect.BUILT_IN
                else "，要在浏览器里做，交给自己装的 agent 程序" if helper else "，要在浏览器里做，程序只记待办")
    if only == "process":
        lines.append("- 采集：这次不做，只做集中处理")
    else:
        if forced:
            lines.append(f"- 续跑手动采集第 {forced.tick} 轮，只补未完成项")
        elif force:
            lines.append("- 新开一轮手动采集，不沿用上一轮的搜索和浏览器读取记录")
        actions = {}
        if force:
            replay = forced and (daily_collect.discover_root() / (forced.job + ".job")).exists()
            actions = {"x-discover": "，核验并保存本轮 Grok 回执，不重发" if replay else "，Grok Bot 和 Grok Build 各新搜一次",
                       "github-search": "，使用本轮搜索，已取全时不重复请求" if forced else "，重新联网搜索，保留定时日快照",
                       "official": "，系统提示词检查全部模型页"}
        lines += [f"- {task.title}（每 {spoken(task.every)}）" + (doer(task.id) if task.browser else actions.get(task.id, ""))
                  for task in due] or ["- 没有到期的采集任务"]
        lines += delayed
        if idle:
            lines.append("- 这些网站前不久挡住了程序，这次不请求：" + "、".join(
                f"{host}（{local(until)} 前）" for host, until in idle.items()))
    turn = f"- 集中处理：{local(stamp(start))} 这一轮"
    if only == "collect" or (tasks and only != "process"):
        lines.append("- 集中处理：这次不做，" + ("只做采集" if only == "collect" else "指定了采集任务时只做采集"))
    elif not only:
        lines.append("- 各渠道采完即筛，正文和复核在后台处理。事件每 6 小时增量合并。")
        lines.append(f"- 待处理 {len(flow['inbox'])} 项。下次事件时段 {local(flow['next_event'])}。各步骤按需使用：")
        lines += _steps(ctx, late)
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
    jobs = {"tasks": (["daily", "run", "--scheduled", "--within", "25m", "--quiet", *place], (0, 30))}
    what = "每小时的 0 分和 30 分检查采集，采完即筛，事件每 6 小时增量合并。旧版 collect 和 process 请先停用。"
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
    count = "这个文件"
    if output:
        output.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (output / name).write_bytes(data)
        lines.append(f"已写到 {output}：" + "、".join(files))
    else:
        lines.append(f"加 --output 目录 可以把下面{count}写出来。")
    lines += [f"启用时先建好日志目录，把{count}放进 ~/Library/LaunchAgents/，再运行：",
              "  mkdir -p ~/Library/Logs/my-ai-news",
              *(f"  launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/{name}" for name in files),
              "停用时把 bootstrap 换成 bootout。日志在 " + str(logs).replace(str(Path.home()), "~") + "。", "",
              "要注意的："]
    if tasks:
        lines.append("- 以后启用整套定时的时候，先停掉这一个。它做的事整套采集都会做。")
    else:
        lines.append(f"- 任务里的 PATH 是 {path}。AI 客户端装在别处时要改，以便运行时找到客户端。")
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
                  "Linux 或想用 cron 时，crontab 里写这一行：",
                  f'  0,30 * * * * cd "{root}" && ./news daily run --within 25m --quiet '
                  f'--data-dir "{directory}" >> "{directory}/daily-tasks.log" 2>&1']
    if not output:
        for name, data in files.items():
            lines += ["", f"--- {name} ---", data.decode("utf-8").rstrip()]
    return "\n".join(lines)


def summary(results, staged, seconds, todos) -> str:
    """One line for the end of a call."""
    count = Counter(daily.reported(outcome.status, outcome.extra) for _, outcome in results)
    parts = [f"{NAMES[key]} {count[key]}" for key in ("ok", "empty", "partial", "error", "timeout", "busy", "resting",
                                                      "todo", "blocked", "deferred") if count[key]]
    text = f"本轮用时 {int(seconds // 60)} 分 {int(seconds % 60)} 秒。"
    text += f"采集 {len(results)} 项：" + "，".join(parts) + "。" if results else "没有到期的采集任务。"
    if staged:
        calls = sum(outcome.extra.get("calls", 0) for _, outcome in staged)
        text += f"处理 {len(staged)} 步，调用模型 {calls} 次。"
    if todos:
        text += f"人工待办 {todos} 项，见 ./news daily todo。"
    return text
