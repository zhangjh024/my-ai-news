"""Durable per-channel screening, independent follow-up reading and six-hour event batches.

An inbox row asks for a new snapshot of one channel. The libraries, not the queue, tell each
reviewer exactly what it still owes. A crash after a batch commit cannot spend that batch again.
"""

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import replace
from datetime import timedelta
import json
import sqlite3
from time import monotonic

from . import daily, daily_collect, daily_process
from .daily import Outcome, Ran, stamp

CHANNEL = {
    "official": "official", "wechat": "wechat", "wechat-frequent": "wechat",
    "news": "news", "techmeme": "news", "news-chrome": "news", "x": "x", "x-discover": "x",
    "trending": "github", "github-search": "github", "models": "models", "hf-blog": "hf-blog",
    "papers": "papers", "papers-recheck": "papers", "hn": "hn", "hn-recheck": "hn",
    "forum-grok": "forum", "forum-google": "forum", "reddit": "reddit", "jike": "jike",
    "linuxdo": "linuxdo", "producthunt": "producthunt", "v2ex": "v2ex",
}
COMMUNITY = ("hn", "forum", "reddit", "jike", "linuxdo", "producthunt", "v2ex")
FOLLOW = {"github": "github-readme", "official": "official-review", "papers": "papers-analysis",
          **{key: key + "-review" for key in COMMUNITY}}
PARENT = {job: key for key, job in FOLLOW.items()}
OFFERS = ("news-review", "community-bodies")
PERIOD = timedelta(hours=6)
PULSE = timedelta(minutes=30)
SCREENS, CALLS = 3, 4  # Follow-ups and events each have their own separate slot.


def enqueue(db, key, now, *, priority=1):
    """Called in the same transaction as the collection result or the preceding stage."""
    db.execute("""INSERT INTO inbox(key, queued, priority) VALUES (?, ?, ?)
                  ON CONFLICT(key) DO UPDATE SET generation=generation+1,
                      queued=CASE WHEN (started!='' AND queued<=started) OR excluded.priority<priority
                                  THEN excluded.queued ELSE queued END,
                      priority=min(priority, excluded.priority)""", (key, now, priority))


def _once(db, name, slot):
    """Reserve a period and its durable work together. Waking after sleep covers the newest period."""
    return db.execute("""INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE
                         SET value=excluded.value WHERE value < excluded.value""", (name, stamp(slot))).rowcount


def _returned_posts(directory, db):
    """Pick up successful offline handoffs, even when the helper ran outside daily.

    Import order matters here: a file may contain observations made hours ago. On upgrade
    start at the current tail. The ordinary sweep handles any pre-existing backlog.
    """
    previous = db.execute("SELECT value FROM meta WHERE key='browser-posts'").fetchone()
    cursor = int(previous[0]) if previous else None
    channels, last = set(), 0
    with daily.library(directory) as raw:
        if daily._has(raw, "community_body_attempts"):
            last = raw.execute("SELECT coalesce(max(id),0) FROM community_body_attempts").fetchone()[0]
            if cursor is not None and cursor < last:
                from . import community_body
                rows = raw.execute("""SELECT DISTINCT feed FROM community_body_attempts
                                      WHERE id>? AND id<=? AND method='浏览器' AND outcome=?""",
                                   (cursor, last, community_body.OK))
                channels = {row[0].partition("/")[0] for row in rows}
    return last if cursor != last else None, channels


def periodic(ctx, db):
    """A safety sweep also finds manual imports or an interruption between collecting and logging it."""
    if not (ctx.directory / "news.sqlite3").is_file():
        return
    cursor, returned = _returned_posts(ctx.directory, db)
    enabled = dict.fromkeys(CHANNEL[t.id] for t in ctx.config.tasks.values() if t.enabled)
    with db:
        if cursor is not None:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('browser-posts', ?)", (str(cursor),))
            for key in enabled:
                if key in returned and key in COMMUNITY:
                    enqueue(db, FOLLOW[key], stamp(ctx.now))
        if _once(db, "sweep", daily.process_slot(ctx.now, ctx.config.hours)):
            for key in enabled:
                enqueue(db, key, stamp(ctx.now), priority=2)
            if ctx.config.translate:
                from . import reader_zh
                if reader_zh.MODEL.is_dir():
                    enqueue(db, "translate", stamp(ctx.now))
        if _once(db, "events", daily.slot(ctx.now, PERIOD)):
            enqueue(db, "events", stamp(ctx.now))


def _route(ctx, key):
    channel = PARENT.get(key, key)
    ai = daily_process.clients(ctx)
    stage = ("community" if channel in COMMUNITY else channel if channel in ai else "general")
    if stage == "news" and not ai["news"]:
        stage = "general"
    return stage, ai[stage]


def _subscription(ctx, key):
    # Unlike named subscriptions, local workers are different executables with independent quotas.
    stage, client = _route(ctx, key)
    return "local:" + stage if client == "local" else client


def _limit(ctx, key):
    stage, _ = _route(ctx, key)
    channel = PARENT.get(key, key)
    return min((ctx.config.limits[k] for k in {stage, channel} if k in ctx.config.limits), default=None)


class _Accounts:
    """The collector commits accounts separately. Only a normal scheduled run can read ahead.

    The collector thread publishes one immutable (channel, start) pair. Only the queue owner
    handles allowances, readiness and the inbox. The regular collection result always wakes it
    again, even if it raced an early reader or the final batch is smaller than the threshold.
    """

    def __init__(self):
        self.active = self.last = None
        self.check = self.offered = 0
        self.spent = {}
        self.early = {}

    def observe(self, tasks, mark):
        key = next((CHANNEL[k] for k in tasks if k in ("wechat", "wechat-frequent", "x")), None)
        self.active = (key, mark) if key else None

    def offer(self, ctx, db, active):
        capture = self.active
        if not capture:
            return
        key, mark = capture
        if key in active or sum(_kind(k) == "screen" for k in active) >= SCREENS:
            return
        if capture != self.last:
            self.last, self.check, self.offered = capture, 0, 0
        if monotonic() < self.check or db.execute("SELECT 1 FROM inbox WHERE key=?", (key,)).fetchone():
            return
        self.check = monotonic() + 2
        from . import judge_run, wechat_review
        size = wechat_review.MAX_ARTICLES if key == "wechat" else judge_run.BATCH
        limit = _limit(ctx, key)
        if limit is not None and limit - self.spent.get(key, 0) < 2 * size:
            return  # Always leave a batch for collection completion.
        try:
            with daily.library(ctx.directory) as raw:
                if raw is None:
                    return
                raw.execute("PRAGMA busy_timeout=100")  # Never stall other queues waiting to read ahead.
                count = raw.execute("""SELECT count(*) FROM channel_entries WHERE first_run>?
                                       AND feed LIKE ? AND feed!=?""",
                                    (mark, key + "/%", daily_collect.OUTSIDE)).fetchone()[0]
        except (OSError, sqlite3.Error):
            return  # A first collection may not even have created its tables yet.
        if count < self.offered + size or self.active != capture:
            return
        with db:
            if db.execute("SELECT 1 FROM inbox WHERE key=?", (key,)).fetchone():
                return
            enqueue(db, key, stamp(ctx.now), priority=0)
        self.early[key] = capture, size
        self.offered = count

    def allocate(self, ctx, key):
        capture, reserve = self.early.pop(key, (None, 0))
        early = bool(capture and capture == self.active)
        if not early and key not in self.spent:
            return ctx, False
        used = self.spent.get(key, 0) if early else self.spent.pop(key, 0)
        if (limit := _limit(ctx, key)) is not None:
            left = limit - used - (reserve if early else 0)
            ctx = replace(ctx, config=replace(ctx.config, limits={**ctx.config.limits, key: left}))
        return ctx, early

    def charge(self, key, outcome):
        if count := outcome.extra.get("streamed"):
            self.spent[key] = self.spent.get(key, 0) + count


def command(ctx, key, late):
    """Keep the existing clients, material windows, prompts and limits. Split only the units of work."""
    channel = PARENT.get(key, key)
    stage, client = _route(ctx, key)
    since = (ctx.now.date() - timedelta(days=ctx.config.window_days - 1)).isoformat()
    cutoff = ["--late-since", late]
    if channel == "github":
        argv = ["github-review", "--since", since]
        if key in PARENT:
            argv.append("--readme")
    elif channel == "official":
        argv = ["official-review", "--stage", "review" if key in PARENT else "screen"]
    elif channel == "papers":
        argv = ["paper-review", "--since", daily_process._editions_since(ctx, late, since),
                "--stage", "analysis" if key in PARENT else "screen"]
    elif channel == "wechat":
        argv = ["wechat-review", *cutoff]
    elif channel in COMMUNITY:
        argv = ["community-review", "--channel", channel, "--stage", "review" if key in PARENT else "screen",
                *cutoff]
    elif channel == "events":
        argv = ["events", "run", *cutoff]
    else:
        argv = ["judge", "run", "--channel", channel, *cutoff]
        if channel == "news":
            argv.append("--include-listings")
    argv += ["--client", client]
    if (limit := _limit(ctx, key)) is not None:
        argv += ["--limit", str(limit)]
    return stage, client, argv


def _work(ctx, key, late, workers, collecting=False):
    if key == "translate":
        ran = ctx.start(["translate"], timeout=1800)
        return Outcome("timeout" if ran.timed_out else "partial" if ran.code else "ok",
                       note=daily_collect._last_line(ran.err if ran.code else ran.out)), ran
    if key in OFFERS:
        listing = daily_process._news_queue if key == "news-review" else daily_process._bodies
        with daily.book(ctx.directory) as db:
            left = daily_process._offer(ctx, db, key, lambda c: listing(c, late), daily_collect.agent(ctx.config, key),
                                        daily.process_slot(ctx.now, ctx.config.hours))
        if left is None:
            return Outcome("busy", note="清单暂不可用，保留原待办"), Ran(1)
        return Outcome("todo" if left else "empty", note=f"还需浏览器读取 {left} 条"), Ran(0)
    stage, client, argv = command(ctx, key, late)
    if not client:
        return Outcome("off", note="未指定客户端"), Ran(0)
    if problem := daily_process.client_problem(client, stage):
        return Outcome("down", note=problem, extra={"client": client}), Ran(1)
    return daily_process.run_stage(ctx, key, argv, ctx.config.stage_timeout, channel=PARENT.get(key, key),
                                   workers=workers, collecting=collecting)


def _finish(ctx, db, tick, job, at, outcome, ran):
    """Acknowledge just the claimed version. Later arrivals must survive a racing completion."""
    key, end = job["key"], ctx.clock()
    outcome.extra.update(queued=job["queued"], wait_seconds=max(0, int((at - daily.moment(job["queued"])).total_seconds())))
    if "streamed" in outcome.extra:
        outcome.extra["trigger"] = "early"
    elif _kind(key) == "screen":
        outcome.extra["trigger"] = ("new", "collection", "sweep")[job["priority"]]
    elapsed = max(ran.seconds, (end - at).total_seconds())
    with db:
        db.execute("""INSERT INTO attempts (tick,task,began,seconds,outcome,new,note,detail)
                      VALUES (?,?,?,?,?,?,?,?)""", (tick, "ai:" + key, stamp(at), round(elapsed, 1),
                      outcome.status, outcome.new, outcome.note, json.dumps(outcome.detail(ran), ensure_ascii=False)))
        tries = job["attempts"] + 1
        retry = outcome.status in ("busy", "error", "down", "timeout")
        if retry and tries <= ctx.config.retries and key != "events":
            pause = ctx.config.retry_after if outcome.status == "busy" else ctx.config.ai_retry
            due = stamp(end + pause * 2 ** (tries - 1))
            db.execute("UPDATE inbox SET due=?, attempts=?, note=?, started='' WHERE key=?",
                       (due, tries, outcome.note, key))
        else:
            db.execute("DELETE FROM inbox WHERE key=? AND generation=?", (key, job["generation"]))
            db.execute("UPDATE inbox SET started='', due='', attempts=0, note='' WHERE key=?", (key,))
            if (key != "events" and outcome.status in daily.COMPLETE and outcome.new
                    and outcome.extra.get("held_by_limit")):
                # A concurrent arrival keeps its priority and generation, but shares this pulse's limit.
                db.execute("""INSERT INTO inbox(key, queued, due, note) VALUES (?,?,?,?)
                              ON CONFLICT(key) DO UPDATE SET due=excluded.due, note=excluded.note""",
                           (key, stamp(end), stamp(daily.slot(end, PULSE) + PULSE), "上轮受条数上限影响"))
        if outcome.status in ("down", "timeout") and outcome.extra.get("client"):
            # A subscription outage is shared by its stages. Don't probe it for every arriving channel.
            db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)",
                       ("pause:" + _subscription(ctx, key),
                        stamp(end + ctx.config.ai_retry * 2 ** min(tries - 1, ctx.config.retries))))
        if outcome.status in (*daily.COMPLETE, "partial") or outcome.new:
            if key in FOLLOW:
                enqueue(db, FOLLOW[key], stamp(end))
            if key == "news":
                enqueue(db, "news-review", stamp(end))
            if PARENT.get(key) in COMMUNITY:
                enqueue(db, "community-bodies", stamp(end))
    ctx.say(f"· {daily_process.TITLES.get(key, key)}：{daily.NAMES[outcome.status]}。{outcome.note}")


def _kind(key):
    if key in OFFERS or key == "browser":
        return "browser"
    if key in PARENT or key == "translate":
        return "later"
    return key if key in ("collect", "events") else "screen"


def _ready(ctx, db, active, *, assigned=0):
    """Reserve room for first passes even through a long README fetch, model merge or browser session."""
    busy = {PARENT.get(key, key) for key in active}
    kinds = [_kind(key) for key in active]
    now = stamp(ctx.now)
    late = daily_process.late_since(db, ctx)
    paused = {r[0][6:] for r in db.execute("SELECT key FROM meta WHERE key LIKE 'pause:%' AND value>?", (now,))}
    rows = db.execute("SELECT * FROM inbox WHERE due<=? AND started='' ORDER BY priority, queued, rowid",
                      (now,)).fetchall()
    waiting = {r["key"] for r in rows}
    free = CALLS - max(assigned, kinds.count("screen"))
    alone = "collect" not in active and sum(_kind(k) == "screen" for k in waiting) == 1
    for job in rows:
        key = job["key"]
        kind, channel = _kind(key), PARENT.get(key, key)
        if channel in busy or kinds.count(kind) >= (SCREENS if kind == "screen" else 1):
            continue
        if kind == "screen" and free <= 0:
            continue
        # During a long sweep leave a first-pass slot for a collection about to finish.
        if (kind == "screen" and job["priority"] and "collect" in active
                and (kinds.count(kind) >= SCREENS - 1 or free <= 1)):
            continue
        if key in PARENT and channel in waiting:
            continue
        if key == "community-bodies" and any(c in busy or c in waiting or FOLLOW[c] in waiting for c in COMMUNITY):
            continue
        if key not in OFFERS and key != "translate" and paused and _subscription(ctx, key) in paused:
            continue
        with db:
            db.execute("UPDATE inbox SET started=? WHERE key=?", (now, key))
        workers = 1
        if kind == "screen":
            if "screen" not in kinds:
                # No collector is about to finish. Let a sole new arrival borrow the third call.
                workers = min(free, 3 if alone and job["priority"] == 0 else 2)
            free -= workers
        busy.add(channel)
        kinds.append(kind)
        yield job, late, workers


def collect(ctx, tick, browser, force, within, next_check=None, *, chosen=()):
    """Manual and scheduled calls must lock the same work before inspecting a browser to-do."""
    names = [t.id for t in ctx.config.tasks.values()
             if t.browser == browser and (t.id in chosen if chosen else t.enabled)
             and (not ctx.forced or t.id in ctx.forced.tasks)]
    if not names:
        return []
    with daily.only_one(ctx.directory, "browser" if browser else "collect") as free:
        if not free:
            if ctx.forced:
                with daily.book(ctx.directory, create=False) as db:
                    prior = ctx.forced.attempts(db)
                pending = [name for name in names if name not in prior or prior[name]["outcome"] not in daily.COMPLETE]
                if pending:
                    ctx.say("另一轮采集占用中，请按原轮号续跑：" + "、".join(pending))
                return [(name, Outcome("busy", note="另一轮采集占用中")) for name in pending]
            ctx.say("另一轮采集还在进行，这次不重复采集。")
            return []
        with daily.book(ctx.directory) as db:
            return daily_collect.collect(ctx, db, tick, chosen=names, force=force, within=within,
                                         next_check=next_check)


def run(ctx, db, tick, *, force=False, within=None, scheduled=False):
    """Drain to idle. A launchd job cannot be started again while busy, so keep its next pulse in scope."""
    results, staged, running = [], [], {}
    accounts = _Accounts()
    with daily.only_one(ctx.directory, "process") as owner, ThreadPoolExecutor(max_workers=SCREENS + 4) as pool:
        if not owner:
            # The running owner will consume the new generations or find them on the next pulse.
            results = collect(ctx, tick, False, force, within)
            if ctx.forced:
                results.extend(collect(ctx, tick, True, force, within))
            return results, []
        with db:
            db.execute("UPDATE inbox SET started='' WHERE started!=''")
        pulses = {}
        while True:
            now = ctx.clock()
            current = replace(ctx, now=now)
            for future in [f for f in running if f.done()]:
                key, job, at, _ = running.pop(future)
                if job is None:
                    results.extend(future.result())
                    continue
                try:
                    outcome, ran = future.result()
                except (OSError, ValueError, sqlite3.Error) as exc:
                    outcome, ran = Outcome("error", note=str(exc)[:300]), Ran(1)
                accounts.charge(key, outcome)
                _finish(current, db, tick, job, at, outcome, ran)
                if key == "community-bodies":
                    # The helper may just have imported a file. Don't wait for another long-running channel.
                    pulses.pop("check", None)
                staged.append((key, outcome))
            active = [item[0] for item in running.values()]
            pulse = daily.slot(now, PULSE) if scheduled else ctx.now
            for key in ("collect", "browser"):
                if pulses.get(key) == pulse or _kind(key) in map(_kind, active):
                    continue
                collector = replace(current, progress=accounts.observe) if scheduled and key == "collect" else current
                future = pool.submit(collect, collector, tick, key == "browser", force, within,
                                     pulse + PULSE if scheduled else None)
                running[future] = (key, None, now, 0)
                active.append(key)
                pulses[key] = pulse
            if pulses.get("check") != pulse or not running:
                periodic(current, db)
                pulses["check"] = pulse
            accounts.offer(current, db, active)
            assigned = sum(n for k, _, _, n in running.values() if _kind(k) == "screen")
            for job, late, workers in _ready(current, db, active, assigned=assigned):
                key = job["key"]
                ctx.say(f"· 开始 {daily_process.TITLES.get(key, key)}")
                work, early = accounts.allocate(current, key)
                running[pool.submit(_work, work, key, late, workers, early)] = (key, job, now, workers)
            if not running:
                break
            # The collector commits each source before going to the next one, even in a long round.
            wait(running, timeout=0.4, return_when=FIRST_COMPLETED)
    return results, staged
