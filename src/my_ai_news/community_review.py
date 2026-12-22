"""Second pass over already screened community posts. No automatic model calls on gather."""
from collections import Counter
from datetime import datetime, timezone
import fcntl
import json
import re

from . import agent_files, brief_clients, catalog, community_body as body, http, judge, state

PROMPT = catalog.ROOT / "docs/sources/communities/review-body-v1.txt"
ANALYSIS = """
CREATE TABLE IF NOT EXISTS community_analysis (
    judgment_id INTEGER PRIMARY KEY REFERENCES judgments(id),
    title_zh TEXT NOT NULL
)
"""


def schema():
    fields = {key: {"type": "string"} for key in ("id", "label", "role", "title_zh", "what", "reason", "quote")}
    fields["role"]["enum"] = list(judge.ROLES)
    fields["label"]["enum"] = list(judge.LABELS)
    fields["need_more"] = {"type": "boolean"}
    row = dict(type="object", properties=fields, required=list(fields), additionalProperties=False)
    return dict(type="object", properties={"items": dict(type="array", items=row)},
                required=["items"], additionalProperties=False)


def _check(m, row):
    if not isinstance(row, dict) or set(row) != {"id", "label", "role", "title_zh", "what", "reason",
                                                "quote", "need_more"}:
        raise ValueError("社区判断字段不完整")
    title = agent_files.text(row["title_zh"], 60)
    what = agent_files.text(row["what"], 180)
    quote = agent_files.text(row["quote"], 220)
    if " ".join(quote.split()) not in " ".join(m.text.split()):
        raise ValueError("复核引文不在补采正文中")
    if (row["role"] not in judge.ROLES or row["id"] != m.id
            or not isinstance(row["label"], str) or row["label"] not in judge.LABELS):
        raise ValueError("复核角色、标签或编号不符")
    record = m.record()
    # A source link is evidence only when we actually read that source.
    linked_article = m.discussion and m.body_source == m.url
    points = [m.url] if len(m.url) <= 500 and (linked_article or (not m.discussion and row["role"] == "一手")) else []
    value = dict(id=m.id, label=row["label"], role=row["role"], subjects=[], what=what,
                 facts=[dict(fact=what, quote=quote)], points_to=points, need_more=row["need_more"],
                 reason=agent_files.text(row["reason"], 200))
    return title, judge._check(value, {m.id: record})


def _redact(text):
    return re.sub(r"(?i)\b(?:sk-[a-z0-9_-]{16,}|bearer [a-z0-9_.-]{12,}|[\w.+-]+@[\w.-]+\.\w+|"
                  r"1[3-9]\d{9})\b", "[已隐去]", text)


def _reader(client):
    if client == "local":
        path = brief_clients.local_reader("community")
        if not path:
            raise ValueError("没有安装本机 community 客户端")
        return lambda task: brief_clients.local(path, task), 4
    if client == "claude":
        call, model, effort = brief_clients.claude, "sonnet", "high"
    else:
        call, model, effort = brief_clients.codex, "gpt-6-luna", "low"
    return lambda task: (call(task, model, effort, output_schema=schema()), f"{model} {effort}", {}), 1


def _tasks(rows):
    prompt = PROMPT.read_text(encoding="utf-8").strip()
    if not prompt:
        raise ValueError("缺少社区复核提示词")
    batch, size = [], 0
    for m in rows:
        record = dict(id=m.id, channel=m.channel, source=m.origin, title=_redact(m.title),
                      kind=m.body_kind, body=_redact(m.text), fields=m.fields)
        if m.channel == "producthunt":
            record["tagline"] = _redact(m.initial.text)
        length = len(json.dumps(record, ensure_ascii=False).encode())
        if batch and (len(batch) >= 8 or size + length > 65_000):
            yield dict(instructions=prompt, items=batch)
            batch, size = [], 0
        batch.append(record)
        size += length
    if batch:
        yield dict(instructions=prompt, items=batch)


def _snapshot(directory, window, channels):
    with state.read_database(directory) as raw:
        return list(judge.materials(raw, [], *window, channels))


def initial(known, m, version, flagged=False):
    row, stale = judge.current(known, m.initial or m, version)
    if (not row or stale or row["source"] != "model"
            or not (row["label"] in ("V", "?") or (flagged and row["need_more"]))):
        return None
    return row


def _plan(db, rows, version, flagged):
    known = judge._known(db)
    result = []
    for m in rows:
        first = initial(known, m, version, flagged)
        if first is None:
            continue
        current, stale = judge.current(known, m, version)
        reviewed = bool(m.body_at and not stale and current["material"] == m.digest)
        result.append((m, first["label"], current["label"] if reviewed else None))
    return result


def _summary(plan):
    before = Counter(old for _, old, _ in plan)
    after = Counter(new or old for _, old, new in plan)
    changes = Counter((old, new) for _, old, new in plan if new)
    done = sum(changes.values())
    missing = sum(not m.initial for m, _, _ in plan)
    lines = [f"社区复核 {len(plan)} 条，初筛入选 {before['V']}，看不出 {before['?']}，"
             f"其他需补材料 {len(plan)-before['V']-before['?']}。",
             f"已复核 {done}，待补正文 {missing}，有正文待复核 {len(plan)-done-missing}。"]
    lines.extend(f"{old} → {new} {n}" for (old, new), n in sorted(changes.items()))
    lines.append(f"当前入选 {after['V']}，新增 {sum(n for (a,b),n in changes.items() if a!='V' and b=='V')}，"
                 f"移出 {sum(n for (a,b),n in changes.items() if a=='V' and b!='V')}。未复核沿用初筛。")
    return "\n".join(lines)


def _collect(directory, missing, offline, limit):
    failures, fetched, seen = [], {}, set()
    client = http.Client(pause=1.5)
    jike = {}
    if any(m.channel == "jike" and m.text for m in missing):
        with state.read_database(directory) as raw:
            jike = {(feed, uid): text for feed, uid, text in raw.execute(
                "SELECT feed,uid,body FROM channel_bodies WHERE feed LIKE 'jike/%'")}
    attempts = 0
    for m in missing:
        if limit is not None and attempts >= limit:
            break
        try:
            if m.channel == "jike":
                text = jike.get((m.feed, m.uid), "")
                if not text:
                    continue
                attempts += 1
                if text[:judge.LIMIT].strip() != m.text:
                    raise ValueError("即刻原文缺失或变化")
                record = ("即刻原文", text, body.now())
            elif offline or not body.automatic(m):
                continue
            else:
                attempts += 1
                if m.url not in seen:
                    seen.add(m.url)
                    fetched[m.url] = (*body.fetch(m, client), body.now())
                if m.url not in fetched:
                    continue
                record = fetched[m.url]
            kind, text, at = record
            body.store(directory, [(m, m.url, at, kind, text)])
        except (ValueError, http.CollectionError) as exc:
            failures.append(f"{m.id} {str(exc)[:120]}")
    return failures


def _analyze(directory, snapshot, db, version, todo, client, flagged):
    read, workers = _reader(client)
    originals = {m.id: m for m in todo}

    def validate(task, output):
        _check(originals[task["items"][0]["id"]], output["items"][0])

    def save(task, output, model):
        if version != judge.standard():
            raise ValueError("判断标准已更新，请重新运行")
        fresh = {m.id: m for m in snapshot()}
        applied = 0
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(ANALYSIS)
            known = judge._known(db)
            for row in output["items"]:
                m = fresh.get(row["id"])
                if not m or m.digest != originals[row["id"]].digest or not initial(known, m, version, flagged):
                    continue
                active, stale = judge.current(known, m, version)
                if not stale and active and active["material"] == m.digest:
                    continue
                title, checked = _check(m, row)
                jid = judge._store(db, judge._snapshot(m), version, "model", model+" · 社区正文 v1",
                                   body.now(), None, checked)
                db.execute("INSERT INTO community_analysis VALUES (?,?) ON CONFLICT(judgment_id) "
                           "DO UPDATE SET title_zh=excluded.title_zh", (jid, title))
                applied += 1
        return applied
    return brief_clients.run_batches(_tasks(todo), read, workers, save, validate, "社区正文复核", defer_invalid=True)


def execute(directory, *, since=None, channels=None, status=False, offline=False, collect_only=False,
            client="codex", bodies=(), tasks=None, limit=None, include_flagged=False):
    channels = set(channels or judge.COMMUNITY_REVIEW)
    if not channels <= judge.COMMUNITY_REVIEW or (limit is not None and limit < 1):
        raise ValueError("请确认社区渠道和处理条数")
    if status and (bodies or tasks or collect_only or limit):
        raise ValueError("--status 只读，不能同时导入、导出或限制处理条数")
    if not (directory / "news.sqlite3").is_file():
        raise ValueError("没有采集库，请先采集社区")
    window = judge._window(datetime.now(timezone.utc), since)
    version = judge.standard()
    def snapshot():
        return _snapshot(directory, window, channels)

    if status:
        with judge.screened(directory, create=False) as db:
            return _summary(_plan(db, snapshot(), version, include_flagged)) + "\n未联网或调用模型。"
    with (directory / ".community-review.lock").open("a") as lock, judge.screened(directory) as db:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("社区复核正在运行") from exc
        def plan():
            return _plan(db, snapshot(), version, include_flagged)

        output = []
        eligible = {m.id: m.initial or m for m, _, _ in plan()}
        for path in bodies:
            added = body.import_file(directory, path, eligible)
            output.append(f"浏览器正文新增 {added} 条")
        missing = [m for m, _, _ in plan() if not m.initial]
        output.extend(_collect(directory, missing, offline, limit))
        current = plan()
        if tasks:
            records = [dict(id=m.id, base_digest=m.digest, channel=m.channel, title=m.title,
                            url=m.url, discussion=m.discussion) for m, _, _ in current if not m.initial]
            with tasks.open("x", encoding="utf-8") as file:
                json.dump(records, file, ensure_ascii=False, indent=2)
            output.append(f"已导出 {len(records)} 条待补材料清单")
        todo = [m for m, _, done in current if m.initial and not done][:limit]
        if not collect_only and todo:
            output.append(_analyze(directory, snapshot, db, version, todo, client, include_flagged))
            current = plan()
        return "\n".join(output + [_summary(current)])
