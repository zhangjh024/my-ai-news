"""Review one GitHub observation day, optionally supplementing the first pass with READMEs."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import fcntl
import json
import re

from . import agent_files, brief_clients, catalog, judge, state

PROMPT = catalog.ROOT / "docs" / "sources" / "github-huggingface" / "review-v1.txt"
README_PROMPT = PROMPT.with_name("review-readme-v1.txt")
CATEGORIES = ("agent 与框架", "编程 agent / harness", "skill 与插件", "MCP", "提示词", "AI 应用与工具")
BATCH_SIZE = 20
README_BATCH_SIZE = 6
README_BATCH_BYTES = 100_000
FEEDS = ("github-search", "trending")
TEXT_FIELDS = ("id", "label", "category", "title_zh", "what", "reason", "quote")
ANALYSIS = """
CREATE TABLE IF NOT EXISTS github_analysis (
    judgment_id INTEGER PRIMARY KEY REFERENCES judgments(id),
    category TEXT NOT NULL,
    title_zh TEXT NOT NULL
)
"""


def schema(*, readme=False):
    fields = {k: {"type": "string"} for k in TEXT_FIELDS}
    if readme:
        fields["quote"].update(minLength=1, maxLength=200)
    fields["label"]["enum"] = list(judge.LABELS)
    fields["category"]["enum"] = [*CATEGORIES, ""]
    fields["need_more"] = {"type": "boolean"}
    item = dict(type="object", properties=fields, required=list(fields), additionalProperties=False)
    return dict(type="object", properties={"items": dict(type="array", items=item)},
                required=["items"], additionalProperties=False)


def _reader(directory, client, *, readme=False):
    if client is None and directory.resolve() == state.DEFAULT_DIR.resolve():
        path = brief_clients.local_reader("github-readme" if readme else "github")
        if path:
            return lambda task: brief_clients.local(path, task), 4
    if client == "claude":
        call, model, effort = brief_clients.claude, "sonnet", "high"
    else:
        call, model, effort = brief_clients.codex, "gpt-6-luna", "low"

    def read(task):
        return call(task, model, effort, output_schema=schema(readme=readme)), f"{model} {effort}", {}

    # Only a scheduled first pass with spare capacity can overlap short descriptions.
    return read, 1 if readme else (brief_clients.batch_slots() or 1)


def _snapshot(directory, day):
    with state.read_database(directory) as raw:
        if not raw.execute("SELECT 1 FROM sqlite_master WHERE name='channel_runs'").fetchone():
            raise ValueError("没有 GitHub 采集记录，请先采集")
        if not day:
            day = raw.execute("""
                SELECT max(date(observed)) FROM channel_runs WHERE feed IN (?,?) AND status='ok'
            """, FEEDS).fetchone()[0]
        if not day:
            raise ValueError("没有成功的 GitHub 采集记录")
        earlier = {r[0] for r in raw.execute("""
            SELECT e.uid FROM channel_entries e JOIN channel_runs f ON e.first_run=f.id
            WHERE e.feed IN (?,?) AND date(f.observed) < ?
        """, (*FEEDS, day))}
        rows = [m for m in judge.materials(raw, [], day, day, {"github"}) if m.feed in FEEDS]
    return day, earlier, rows


def _plan(rows, db, version, recheck=None):
    known = judge._known(db, feeds=FEEDS)
    done, unknown, rules, groups = Counter(), Counter(), [], defaultdict(list)
    for m in rows:
        row, stale = judge.current(known, m, version)
        if recheck is not None:
            if m.initial:
                raise ValueError(f"{m.title} 已补采 README，请加 --readme 复核")
            if not judge._settled(row, stale) or row["source"] != "model":
                raise ValueError(f"{m.title} 没有生效的模型判断，不能复核")
            recheck[m.id] = (row["id"], row["judged_at"])
        elif judge._settled(row, stale):
            done[row["label"]] += 1
            if row["label"] == "?":
                unknown[row["source"]] += 1
            continue
        elif rule := judge._rule(m):
            rules.append((m, rule))
            continue
        m = m.initial or m
        # Only a stable repo ID and identical text can share a reading.
        key = m.uid if m.uid.startswith("id:") else m.id
        groups[key, m.digest].append(m)
    return done, unknown, rules, list(groups.values())


def _input(group, earlier, readme):
    m = group[0]
    item = dict(id=m.id, repo=m.title, material=m.text, level=m.level,
                sources=[r.feed for r in group], previously_seen=m.uid in earlier)
    if readme:
        item.update(level="README", description=m.initial.text)
    return item, len(json.dumps(item, ensure_ascii=False).encode()) if readme else 0


def _tasks(groups, earlier, *, readme=False):
    instructions = (README_PROMPT if readme else PROMPT).read_text(encoding="utf-8").strip()
    if not instructions:
        raise ValueError("没有 GitHub 筛选提示词")
    items, size = [], 0
    for group in groups:
        item, length = _input(group, earlier, readme)
        if items and (len(items) >= (README_BATCH_SIZE if readme else BATCH_SIZE) or size + length > README_BATCH_BYTES):
            yield dict(instructions=instructions, items=items)
            items, size = [], 0
        items.append(item)
        size += length
    if items:
        yield dict(instructions=instructions, items=items)


def _check(m, row):
    if (not isinstance(row, dict) or set(row) != {*TEXT_FIELDS, "need_more"} or row["id"] != m.id
            or any(not isinstance(row[k], str) for k in TEXT_FIELDS)):
        raise ValueError("GitHub 返回字段或编号不符")
    label, category = row["label"], row["category"]
    if category not in (*CATEGORIES, "") or (label == "V" and not category):
        raise ValueError("GitHub 项目类别无效")
    for key, limit in (("title_zh", 100), ("what", 200), ("reason", 300)):
        value = row[key]
        if (not re.search(r"[\u3400-\u9fff]", value) or len(value) > limit or len(value.splitlines()) != 1):
            raise ValueError(f"GitHub {key} 应为一行中文")
    quote = row["quote"].strip()
    if m.initial and quote and len(quote) <= 200 and quote not in m.text:
        # GitHub can hard-wrap a sentence. Preserve the original span, including its line breaks.
        start = m.text.replace("\n", " ").find(quote)
        if start >= 0:
            quote = m.text[start:start + len(quote)]
    if (m.initial and not quote) or (quote and (len(quote) > 200 or quote not in m.text)):
        raise ValueError("缺少可核对的本条原文引用")
    if label == "V" and ((m.text and not quote) or (not m.text and not row["need_more"])):
        raise ValueError("有价值的仓库缺少依据")
    parsed = dict(id=m.id, label=label, role="一手", subjects=[m.title] if len(m.title) <= 80 else [],
                  what=row["what"], reason=row["reason"], need_more=row["need_more"], points_to=[m.url],
                  facts=[dict(fact=row["what"], quote=quote)] if quote else [])
    checked = judge._check(parsed, {m.id: m.record()})
    if m.initial:
        checked["facts"][0]["quote"] = quote
    return checked


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run(directory, db, day, version, earlier, groups, client, recheck, *, readme=False, force=False):
    read, workers = _reader(directory, client, readme=readme)
    index = {group[0].id: group for group in groups}

    def validate(task, result):
        _check(index[task["items"][0]["id"]][0], result["items"][0])

    def save(_task, result, model):
        # Collection and manual judgments can both advance while the model runs.
        if version != judge.standard():
            raise ValueError("判断标准已变化，请重新运行")
        _, _, rows = _snapshot(directory, day)
        current = {m.id: m if readme else (m.initial or m) for m in rows}
        stamp, applied = _now(), 0
        reviewer = model + " · GitHub v1" + (" 复核" if recheck else "")
        if readme:
            reviewer = model + " · GitHub README v1" + (" 复核" if force else "")
        with db:
            db.execute("BEGIN IMMEDIATE")
            known = judge._known(db, feeds=FEEDS)
            db.execute(ANALYSIS)
            for row in result["items"]:
                group = index[row["id"]]
                checked = _check(group[0], row)
                saved = False
                for old in group:
                    m = current.get(old.id)
                    if not m or m.digest != old.digest or m.note:
                        continue
                    active, stale = judge.current(known, m, version)
                    if recheck:
                        if (not active or active["source"] != "model" or stale
                                or (active["id"], active["judged_at"]) != recheck[m.id]):
                            continue
                    elif judge._settled(active, stale):
                        continue
                    # Preserve each explicitly requested README decision, including earlier corrections.
                    author = f"{reviewer} #{active['id']}" if force else reviewer
                    number = judge._store(db, judge._snapshot(m), version, "model", author, stamp, None, checked)
                    db.execute("""INSERT INTO github_analysis VALUES (?,?,?)
                                  ON CONFLICT(judgment_id) DO UPDATE SET
                                      category=excluded.category, title_zh=excluded.title_zh""",
                               (number, row["category"], row["title_zh"].strip()))
                    saved = True
                applied += saved
        return applied

    tasks = _tasks(groups, earlier, readme=readme)
    # A repository that fails its check twice is set aside, as in the other reviews. The batches after it still go out.
    return brief_clients.run_batches(tasks, read, workers, save, validate,
                                     "GitHub README 分析" if readme else "GitHub 分析", defer_invalid=True)


def _days(directory, since):
    """The observation days from this one on that hold anything, oldest first.

    An entry belongs to the last day it was seen, so a day is never empty merely because it was read again later.
    """
    with state.read_database(directory) as raw:
        if not raw.execute("SELECT 1 FROM sqlite_master WHERE name='channel_runs'").fetchone():
            raise ValueError("没有 GitHub 采集记录，请先采集")
        today = datetime.now(timezone.utc).date().isoformat()
        return sorted({m.day for m in judge.materials(raw, [], since.isoformat(), today, {"github"})
                       if m.feed in FEEDS})


def execute(directory, *, on=None, since=None, status=False, client=None, limit=None, recheck=None,
            readme=False, inspect_readme=None):
    """since goes through every observation day from that one on, so a day collected after the last
    review is not passed over when a newer day already exists."""
    if inspect_readme is not None:
        if not inspect_readme.strip() or status or limit is not None or recheck or since or readme:
            raise ValueError("--inspect-readme 只检查一个初筛为无关的项目，可加 --on 指定观察日")
        recheck, readme = [inspect_readme], True
    if limit is not None and limit < 1:
        raise ValueError("--limit 必须为正整数")
    if recheck and (status or limit):
        raise ValueError("--recheck 不能和 --limit 或 --status 一起使用")
    if since and (on or recheck):
        raise ValueError("--since 不能和 --on 或 --recheck 一起使用")
    if not status and not (directory / "news.sqlite3").is_file():
        raise ValueError("没有采集库，请先采集 GitHub")
    days = _days(directory, since) if since else [on.isoformat() if on else None]
    if since and not days:
        return f"{since} 起没有 GitHub 观察日，未调用模型。"
    if status:
        return "\n\n".join(_execute(directory, day, True, client, limit, readme=readme) for day in days)
    if since and brief_clients.batch_slots():
        days.reverse()  # Keep old missing READMEs behind the current day's work too.
    # Don't hold the collector or a SQLite write transaction while calling the reader.
    with (directory / ".github-review.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("已有 GitHub 筛选任务在运行") from exc
        from . import http
        reports, left = [], False
        # One reader of pages for the whole run: once GitHub says no, the days that follow do not ask it again.
        fetcher = http.Client() if readme else None
        for day in days:
            try:
                reports.append(_execute(directory, day, False, client, limit, recheck, readme=readme,
                                        fetcher=fetcher, inspect=inspect_readme is not None))
            except brief_clients.InvalidItems as exc:
                # Every batch of this day was tried, and some repositories failed their checks. They wait
                # for the next run. The days after this one still get their turn.
                reports.append(str(exc))
                left = True
            except ValueError as exc:
                # The reader itself gave out, and would do so for every later day. What was stored stays.
                raise ValueError("\n\n".join([*reports, str(exc)])) from exc
        if left:
            raise brief_clients.InvalidItems("\n\n".join(reports))
        return "\n\n".join(reports)


def _execute(directory, day, status, client, limit, targets=None, *, readme=False, fetcher=None,
             inspect=False):
    day, earlier, rows = _snapshot(directory, day)
    version = judge.standard()
    recheck = None
    if targets:
        names = {name.casefold() for name in targets}
        rows = [m for m in rows if m.title.casefold() in names]
        if names != {m.title.casefold() for m in rows}:
            raise ValueError("该观察日没有找到全部待复核仓库，请核对仓库全名")
        if inspect and len({(m.uid, (m.initial or m).digest) for m in rows}) != 1:
            raise ValueError("同名仓库有不同编号或简介，请先核对")
        recheck = {}
    with judge.screened(directory, create=not status) as db:
        if readme:
            return _review_readmes(directory, db, day, version, earlier, rows, status, client, limit, bool(targets) and not inspect,
                                   fetcher, inspect=inspect)
        done, unknown, rules, groups = _plan(rows, db, version, recheck)
        summary = f"GitHub {day} UTC 观察日，"
        if recheck:
            summary += f"指定复核 {len(groups)} 个项目，共 {len(rows)} 条已有模型判断。"
        else:
            summary += (f"共 {len(rows)} 条，已有判断 {sum(done.values())} 条，"
                        f"待规则预筛 {len(rules)} 条，待模型判断 {len(groups)} 个项目。")
        if status or not (groups or rules):
            result = "未调用模型。"
        else:
            with db:
                stamp = _now()
                for m, rule in rules:
                    judge.store_rule(db, m, version, stamp, rule)
            result = f"规则已写入 {len(rules)} 条。" if rules else ""
            if groups:
                result += _run(directory, db, day, version, earlier, brief_clients.limited(groups, limit), client, recheck)
            else:
                result += "未调用模型。"
            if groups:
                _, _, latest = _snapshot(directory, day)
                selected = {m.id for m in rows}
                rows = [m for m in latest if m.id in selected]
            done, unknown, _, _ = _plan(rows, db, version)
        labels = "，".join(f"{name} {done[label]}" for label, name in judge.LABELS.items() if done[label])
        return summary + "\n" + result + (f"\n当前生效 {labels}。" if labels else "") + (
            "\n" + judge.github_unknowns(unknown) if unknown else "")


def _readme_plan(rows, known, version, force=False, *, inspect=False):
    # An explicit inspection can supply missing evidence without broadening scheduled requests.
    labels = ("O",) if inspect else ("V", "?")
    before, pending, previous = {}, defaultdict(list), {}
    for m in rows:
        base = m.initial or m
        first, stale = judge.current(known, base, version)
        if (m.note or not judge._settled(first, stale) or first["source"] != "model"
                or first["label"] not in labels):
            if inspect:
                raise ValueError(f"{m.title} 只能抽查模型初筛为无关的项目")
            if force:
                raise ValueError(f"{m.title} 没有符合补采范围的初筛判断")
            continue
        before[m.id] = first
        active, _ = judge.current(known, m, version)
        if m.initial and active["material"] == m.digest and not force:
            continue
        previous[m.id] = active["id"], active["judged_at"]
        key = m.uid if m.uid.startswith("id:") else m.id
        pending[key, m.digest].append(m)
    # Finish any cached analysis first, even if a different repository stays unreadable.
    return before, sorted(pending.values(), key=lambda group: not group[0].initial), previous


def _inspection_hints(rows, known, version):
    """Some application descriptions name a task but only the README names the model."""
    for m in rows:
        text = (m.initial or m).text
        if m.note or not re.search(r"转写|转录|听写|语音识别|transcrib|transcription|speech[- ]to[- ]text", text, re.I):
            continue
        first, stale = judge.current(known, m.initial or m, version)
        if not first or stale or first["source"] != "model" or first["label"] != "O":
            continue
        active, _ = judge.current(known, m, version)
        if not m.initial or active["material"] != m.digest:
            yield m.title


def _review_readmes(directory, db, day, version, earlier, rows, status, client, limit, force, fetcher=None,
                    *, inspect=False):
    from . import github_readme

    known = judge._known(db, feeds=FEEDS)
    before, pending, previous = _readme_plan(rows, known, version, force, inspect=inspect)
    needs = sum(not group[0].initial for group in pending)
    lines = [f"GitHub README {day} UTC 观察日，初筛入选 {sum(r['label']=='V' for r in before.values())} 条，"
             f"模型看不出 {sum(r['label']=='?' for r in before.values())} 条，"
             f"待补采 {needs} 组，已有正文待分析 {len(pending) - needs} 组。"]
    if inspect:
        lines[0] = f"GitHub README {day} UTC 观察日，抽查初筛为无关的 {rows[0].title}。"
    elif status:
        for repo in sorted(set(_inspection_hints(rows, known, version))):
            lines.append(f"转写项目初筛为无关，可核对是否以模型为主：--inspect-readme {repo} --on {day}")
    if needs and not status and not force and not inspect and (window := brief_clients.review_window()):
        ready = github_readme.due(directory, pending, window)
        if held := len(pending) - len(ready):
            brief_clients._append_usage(dict(readme_waiting=held))
            lines.append(f"{held} 组已核实页面没有可读 README，暂不重复请求。")
        pending = ready
    if pending and not status:
        space = agent_files.MAX_BYTES - len(README_PROMPT.read_text(encoding="utf-8").strip().encode()) - 128
        oversize = []

        def fits(group):
            if _input(group, earlier, True)[1] <= space:
                return True
            oversize.append(f"{group[0].title} README 超过单次任务上限，正文已保留，未截断送审")
            return False

        # A large cached README must not take the first slot on every limited run.
        if limit and len(pending) > limit:
            pending = github_readme.retry_order(directory, pending)
        selected = []
        for group in pending:
            if not limit or not group[0].initial or fits(group):
                selected.append(group)
                if len(selected) == limit:
                    break
        brief_clients.log_limit(len(pending) - len(selected) - len(oversize))
        fetched, failures = github_readme.collect(directory, selected, client=fetcher)
        if failures:
            brief_clients._append_usage(dict(readme_failures=len(failures)))
        lines.append(f"补采成功 {fetched} 个仓库。")
        lines.extend(failures)
        _, _, rows = _snapshot(directory, day)
        known = judge._known(db, feeds=FEEDS)
        current = {m.id: m for m in rows}
        ready = []
        for group in selected:
            valid = []
            for old in group:
                m = current.get(old.id)
                if not m or not m.initial or m.initial.digest != (old.initial or old).digest:
                    continue
                active, stale = judge.current(known, m, version)
                if (not stale and active and active["source"] == "model"
                        and previous[m.id] == (active["id"], active["judged_at"])):
                    valid.append(m)
            if valid and fits(valid):
                ready.append(valid)
        if ready:
            try:
                lines.append(_run(directory, db, day, version, earlier, ready, client, previous,
                                  readme=True, force=force))
            except brief_clients.InvalidItems as exc:
                raise brief_clients.InvalidItems("\n".join([*lines, *oversize, str(exc)])) from exc
            known = judge._known(db, feeds=FEEDS)
            _, _, rows = _snapshot(directory, day)
        else:
            lines.append("未调用模型。")
        if oversize:
            raise brief_clients.InvalidItems("\n".join([*lines, *oversize]))
    else:
        lines.append("未调用模型。")
    transitions = Counter()
    recategorized = 0
    effective = Counter()
    for m in rows:
        first = before.get(m.id)
        if not first:
            continue
        row, stale = judge.current(known, m, version)
        if not judge._settled(row, stale):
            continue
        effective[row["label"]] += 1
        if m.initial and row["source"] == "model" and row["material"] == m.digest:
            transitions[first["label"], row["label"]] += 1
            if (first["label"] == row["label"] == "V" and "category" in first.keys()
                    and first["category"] and row["category"] and first["category"] != row["category"]):
                recategorized += 1
    total = sum(transitions.values())
    lines.append(f"已按 README 复核 {total} 条，未完成 {len(before) - total} 条。")
    for label in ("V", "?", "O"):
        parts = [f"{name} {transitions[label, k]}" for k, name in judge.LABELS.items() if transitions[label, k]]
        if parts:
            lines.append(f"初筛{judge.LABELS[label]} → " + "，".join(parts))
    if before:
        lines.append(f"这批项目当前入选 {effective['V']} 条，其中 {recategorized} 条保留入选并调整分类。")
    return "\n".join(lines)
