"""Incremental abstract screenings and priority-only readings, keyed by the original paper."""

from collections import Counter
from datetime import date, datetime, timezone
import fcntl
from hashlib import sha256
import json

from . import agent_files, brief_clients, judge, paper_prompts as prompts, state

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS paper_screenings (
    id INTEGER PRIMARY KEY,
    paper_id TEXT NOT NULL,
    material TEXT NOT NULL,
    title_zh TEXT NOT NULL,
    quote TEXT NOT NULL,
    summary TEXT NOT NULL,
    reason TEXT NOT NULL,
    value_types TEXT NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('重点关注','普通收录','待核对','略过')),
    significance TEXT NOT NULL,
    need_more INTEGER NOT NULL CHECK(need_more IN (0,1)),
    check_points TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source IN ('model','human')),
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS by_paper ON paper_screenings(paper_id,material,source,id);
CREATE TABLE IF NOT EXISTS paper_summary_revisions (
    id INTEGER PRIMARY KEY,
    screening_id INTEGER NOT NULL REFERENCES paper_screenings(id),
    summary TEXT NOT NULL CHECK(length(trim(summary)) > 0),
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_analyses (
    id INTEGER PRIMARY KEY,
    screening_id INTEGER NOT NULL REFERENCES paper_screenings(id),
    input_hash TEXT NOT NULL,
    takeaway TEXT NOT NULL,
    background TEXT NOT NULL,
    innovation TEXT NOT NULL,
    findings TEXT NOT NULL,
    applications TEXT NOT NULL,
    implications TEXT NOT NULL,
    limitations TEXT NOT NULL,
    open_questions TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source IN ('model','human')),
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS by_screening ON paper_analyses(screening_id,source,id);
CREATE TABLE IF NOT EXISTS paper_validation_failures (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    paper_id TEXT NOT NULL,
    stage TEXT NOT NULL CHECK(stage IN ('screen','analysis')),
    input_hash TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    field TEXT NOT NULL,
    reason TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source IN ('model','human')),
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS paper_failures_by_day ON paper_validation_failures(day,stage,id);
"""
# Reconsider the day's priority picks together. Fit a typical day in one call.
BATCH = 60


def _hash(data):
    return sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def material(item):
    return _hash([item["title"], item["abstract"]])


def _decode(row, spec):
    result = dict(row)
    for key, field in spec["properties"].items():
        if field["type"] == "array":
            result[key] = json.loads(row[key])
        elif field["type"] == "boolean":
            result[key] = bool(row[key])
    return result


def results(db, day=None):
    """Prefer manual corrections, then the last valid revision for the same source material."""
    if not db.execute("PRAGMA table_info(paper_screenings)").fetchone():
        return {}
    screens = {}
    # 'day' is a snapshot of the raw papers in scope. Only read their revisions on a CLI run.
    where, args = (" WHERE paper_id IN (SELECT value FROM json_each(?))", (json.dumps(list(day)),)) if day else ("", ())
    for row in db.execute("SELECT * FROM paper_screenings" + where + " ORDER BY source='human',id", args):
        screens[row["paper_id"], row["material"]] = _decode(row, prompts.SCREEN)
    analyses = {}
    where, args = (" WHERE screening_id IN (SELECT value FROM json_each(?))",
                   (json.dumps([s["id"] for s in screens.values()]),)) if day else ("", ())
    for row in db.execute("SELECT * FROM paper_analyses" + where + " ORDER BY source='human',id", args):
        analyses[row["screening_id"]] = _decode(row, prompts.ANALYSIS)
    return {key: (s, analyses.get(s["id"]) if s["decision"] == "重点关注" else None)
            for key, s in screens.items()}


def current(index, item):
    return index.get((item["id"], material(item)), (None, None))


def reading_results(db):
    """Use the latest copy for this exact screening only. Keep the original analysis inputs intact."""
    index = results(db)
    if index and db.execute("PRAGMA table_info(paper_summary_revisions)").fetchone():
        screens = {s["id"]: s for s, _ in index.values() if s["source"] == "model"}
        for revision in db.execute("SELECT * FROM paper_summary_revisions ORDER BY id"):
            screen = screens.get(revision["screening_id"])
            if screen is not None:
                screen.update(summary=revision["summary"], summary_version=revision["prompt_version"])
    return index


def _snapshot(raw, day):
    if not raw.execute("PRAGMA table_info(channel_entries)").fetchone():
        raise ValueError("请先运行 gather --channel papers 采集论文")
    if not day:
        day = raw.execute("""SELECT max(json_extract(item,'$.metrics.listed'))
                             FROM channel_entries WHERE feed='papers'""").fetchone()[0]
    records = {}
    for pid, text in raw.execute("""SELECT uid,item FROM channel_entries
            WHERE feed='papers' AND json_extract(item,'$.metrics.listed')=?""", (day,)):
        row = json.loads(text)
        records[pid] = dict(id=pid, title=row["title"], abstract=row.get("summary") or "")
    if not records:
        raise ValueError(f"没有找到 {day or '最近一期'} 的论文，请先用 gather 采集该期")
    return day, records


def _input(item, stage, screen):
    if stage == "screen":
        return item
    if not screen or screen["decision"] != "重点关注":
        raise ValueError("只有当前重点关注的论文可以解读")
    return dict(item, **{key: screen[key] for key in prompts.CONTEXT})


def _append(db, stage, item, previous, output, model):
    screening = stage == "screen"
    table = "paper_screenings" if screening else "paper_analyses"
    keys = (dict(paper_id=item["id"], material=material(item)) if screening
            else dict(screening_id=previous["id"], input_hash=_hash(item)))
    # Field names come exclusively from the schema. Never interpolate model values into SQL.
    fields = (prompts.SCREEN if screening else prompts.ANALYSIS)["properties"]
    for key in fields:
        if key != "id":
            value = output[key]
            keys[key] = json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value
    keys.update(source="model" if model else "human", model=model, prompt_version=prompts.VERSIONS[stage],
                created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    db.execute(f"INSERT INTO {table} ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})", tuple(keys.values()))


def _validate(stage, item, output):
    check = prompts.validate_screen if stage == "screen" else prompts.validate_analysis
    return check(item, output)


def _record_failures(db, day, stage, task, issues, model, attempt):
    """Commit diagnostics separately so retries and failed result writes cannot erase them."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    records = []
    for item in task["items"]:
        issue = issues.get(item["id"])
        if issue is None:
            continue
        field = getattr(issue, "field", "result")
        reason = getattr(issue, "reason", str(issue))
        records.append((day, item["id"], stage, _hash(item), attempt, field, reason,
                        "model" if model else "human", model, prompts.VERSIONS[stage], now))
    with db:
        db.executemany("""INSERT INTO paper_validation_failures
            (day,paper_id,stage,input_hash,attempt,field,reason,source,model,prompt_version,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""", records)


def _failures(db, day, stage="both", *, after=0):
    if not db.execute("PRAGMA table_info(paper_validation_failures)").fetchone():
        return []
    return db.execute("""SELECT * FROM paper_validation_failures
        WHERE day=? AND (?='both' OR stage=?) AND id>? ORDER BY id""", (day, stage, stage, after)).fetchall()


def _describe_failure(row):
    stage = "初筛" if row["stage"] == "screen" else "解读"
    source = "人工修正" if row["source"] == "human" else f"{row['model']} 第 {row['attempt']} 次"
    return (f"{row['created_at']} · {row['paper_id']} · {stage} {row['prompt_version']} · "
            f"{source} · {row['field']} · {row['reason']}")


def _save(directory, db, day, stage, expected, task, result, model):
    # No DB transaction across inference. Re-check material and the parent revision at commit.
    with state.read_database(directory) as raw, db:
        db.execute("BEGIN IMMEDIATE")
        _, latest = _snapshot(raw, day)
        index = results(db, latest)
        for item, output in zip(task["items"], result["items"], strict=True):
            pid = item["id"]
            previous = current(index, latest[pid]) if pid in latest else (None, None)
            screen = previous[0]
            if (pid not in latest or previous != expected[pid]
                    or item != _input(latest[pid], stage, screen)):
                raise ValueError(f"{pid} 的材料或判断已变化，未写入过期结果")
            checked = _validate(stage, item, output)
            _append(db, stage, item, screen, checked, model)
    return len(task["items"])


def _run(directory, db, day, rows, stage, client, limit, recheck):
    index = results(db, rows)
    expected, pending = {}, []
    for pid, item in rows.items():
        if not item["abstract"] or (recheck and pid != recheck):
            continue
        screen, analysis = expected[pid] = current(index, item)
        if stage == "analysis" and (not screen or screen["decision"] != "重点关注"):
            continue
        previous = screen if stage == "screen" else analysis
        if previous and (not recheck or previous["source"] == "human"):
            continue
        pending.append(_input(item, stage, screen))
    if recheck and not pending:
        raise ValueError("指定论文不可重跑，请核对上榜日、摘要、当前分档和人工修正")
    if not pending:
        return ""
    # Keep the stable permutation independent of rank and votes. Only if some papers
    # must wait, rotate past inputs that already failed both attempts in an earlier run.
    pending.sort(key=lambda item: _hash([day, item["id"]]))
    window = brief_clients.review_window() if not recheck else ""
    if window or (limit and len(pending) > limit):
        failed = [row for row in _failures(db, day, stage) if row["source"] == "model" and row["attempt"] == 2
                  and row["prompt_version"] == prompts.VERSIONS[stage]]
        if window:
            recent = {row["input_hash"] for row in failed if row["created_at"] >= window}
            pending = brief_clients.after_failures(pending, recent, _hash)
            if not pending:
                return ""
        if failed and limit and len(pending) > limit:
            misses = Counter(row["input_hash"] for row in failed)
            pending.sort(key=lambda item: misses[_hash(item)])
    pending = brief_clients.limited(pending, limit)
    size = BATCH if stage == "screen" else 1
    tasks = (dict(items=pending[i:i+size]) for i in range(0, len(pending), size))

    def validate(task, result):
        _validate(stage, task["items"][0], result["items"][0])

    def write(task, result, model):
        return _save(directory, db, day, stage, expected, task, result, model)

    def record(task, issues, model, attempt):
        _record_failures(db, day, stage, task, issues, model or " ".join(prompts.settings(client)), attempt)

    return brief_clients.run_batches(tasks, prompts.reader(stage, client), 1, write, validate,
                                     "论文初筛" if stage == "screen" else "论文解读",
                                     defer_invalid=True, on_invalid=record)


def _report(db, day, rows):
    index = results(db, rows)
    counts = Counter()
    for item in rows.values():
        screen, analysis = current(index, item)
        if not item["abstract"]:
            counts["缺摘要"] += 1
        elif not screen:
            counts["待初筛"] += 1
        else:
            counts[screen["decision"]] += 1
            if screen["decision"] == "重点关注":
                counts["已解读" if analysis else "待解读"] += 1
    labels = ("缺摘要", "待初筛", *prompts.DECISIONS, "已解读", "待解读")
    return f"HF 上榜日 {day}，共 {len(rows)} 篇，" + "，".join(f"{k} {counts[k]}" for k in labels) + "。"


def _editable(db, rows, pid, stage):
    if pid not in rows:
        raise ValueError("该上榜日没有找到指定论文")
    screen, analysis = current(results(db, rows), rows[pid])
    row = screen if stage == "screen" else analysis
    if not row:
        raise ValueError("没有可修正的有效结果")
    fields = (prompts.SCREEN if stage == "screen" else prompts.ANALYSIS)["properties"]
    return dict(stage=stage, revision=row["id"], input=_input(rows[pid], stage, screen),
                result=dict(id=pid, **{key: row[key] for key in fields if key != "id"}))


def _correct(directory, db, day, rows, path):
    data = agent_files.read(path, {"stage", "revision", "input", "result"}, "论文人工修正")
    stage = data["stage"]
    if stage not in ("screen", "analysis") or not isinstance(data["input"], dict):
        raise ValueError("无效的修正文件")
    pid = data["input"].get("id")
    if not isinstance(pid, str) or dict(data, result=None) != dict(_editable(db, rows, pid, stage), result=None):
        raise ValueError("人工修正对应的论文材料或版本已变化")
    expected = {pid: current(results(db, rows), rows[pid])}
    task = {"items": [data["input"]]}
    try:
        _save(directory, db, day, stage, expected, task, {"items": [data["result"]]}, "")
    except brief_clients.InvalidOutput as exc:
        _record_failures(db, day, stage, task, {pid: exc}, "", 1)
        raise


def editions(directory, since):
    """The editions listed from this day on that are stored, oldest first."""
    with state.read_database(directory) as raw:
        if not raw.execute("PRAGMA table_info(channel_entries)").fetchone():
            raise ValueError("请先运行 gather --channel papers 采集论文")
        return [date.fromisoformat(row[0]) for row in raw.execute("""
            SELECT DISTINCT json_extract(item,'$.metrics.listed') FROM channel_entries
            WHERE feed='papers' AND json_extract(item,'$.metrics.listed')>=? ORDER BY 1""", (since.isoformat(),))]


def execute(directory, *, on=None, since=None, status=False, client=None, stage="both", limit=None,
            recheck=None, show=None, correct=None, failures=False):
    """since goes through every stored edition from that day on. Papers are added to an edition for days,
    and an edition read again after a newer one came out would otherwise never be looked at again."""
    if since:
        if on or recheck or show or correct or failures:
            raise ValueError("--since 只和 --status、--stage、--client、--limit 一起使用")
        if limit is not None and limit < 1:
            raise ValueError("--limit 必须为正整数")
        reports, problems = [], False
        for day in editions(directory, since):
            try:
                report, invalid = _edition(directory, on=day, status=status, client=client, stage=stage, limit=limit)
            except ValueError as exc:
                # A reader that is out of quota or signed out fails the same way for every later edition.
                raise ValueError("\n\n".join([*reports, str(exc)])) from exc
            reports.append(report)
            problems = problems or invalid
        text = "\n\n".join(reports) or f"{since} 起没有已采集的论文期次，未调用模型。"
        if problems:
            raise brief_clients.InvalidItems(text)
        return text
    report, invalid = _edition(directory, on=on, status=status, client=client, stage=stage, limit=limit,
                               recheck=recheck, show=show, correct=correct, failures=failures)
    if invalid:
        raise brief_clients.InvalidItems(report)
    return report


def _edition(directory, *, on=None, status=False, client=None, stage="both", limit=None,
             recheck=None, show=None, correct=None, failures=False):
    """One edition. Returns the report and whether rows were left that failed their checks twice."""
    if limit is not None and limit < 1:
        raise ValueError("--limit 必须为正整数")
    if recheck and (limit or stage == "both"):
        raise ValueError("--recheck 需单独指定 --stage screen 或 analysis，不能与 --limit 同用")
    if sum(map(bool, (status, show, correct, recheck, failures))) > 1:
        raise ValueError("请只指定一种操作")
    with state.read_database(directory) as raw:
        day, rows = _snapshot(raw, on.isoformat() if on else None)
    if status or show or failures:
        with judge.screened(directory, create=False) as db:
            if show:
                editable = _editable(db, rows, show, "analysis" if stage == "analysis" else "screen")
                return json.dumps(editable, ensure_ascii=False, indent=2), False
            history = _failures(db, day, stage)
            if failures:
                header = f"HF 上榜日 {day}，历史校验失败 {len(history)} 次，包含后来已通过的记录。"
                return "\n".join([header, *map(_describe_failure, history)]), False
            report = _report(db, day, rows)
            if history:
                report += f"\n历史校验失败 {len(history)} 次（含已补跑通过），改用 --failures 可查看明细。"
            return report, False
    with (directory / ".paper-review.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("已有论文处理任务在运行") from exc
        with judge.screened(directory) as db:
            db.executescript(SCHEMA)
            before = db.execute("SELECT coalesce(max(id),0) FROM paper_validation_failures").fetchone()[0]
            lines = []
            invalid = False
            if correct:
                _correct(directory, db, day, rows, correct)
            else:
                for step in (("screen", "analysis") if stage == "both" else (stage,)):
                    try:
                        if message := _run(directory, db, day, rows, step, client, limit, recheck):
                            lines.append(message)
                    except brief_clients.InvalidItems as exc:
                        # A bad quote in one paper must not block readings of unrelated valid papers.
                        lines.append(str(exc))
                        invalid = True
            problems = _failures(db, day, stage, after=before)
            if problems:
                lines.append(f"本次校验失败 {len(problems)} 次（含已补跑通过）")
                lines.extend(map(_describe_failure, problems))
            return "\n".join([*lines, _report(db, day, rows)]), invalid
