"""Community posts from a first reading to a final verdict. Nothing here runs on gather."""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import re
import unicodedata
from urllib.parse import urlsplit

from . import agent_files, brief_clients, catalog, community_body as body, http, judge, judge_run, state
from .brief_clients import InvalidOutput
from .items import clean
from .paper_prompts import _array, _object

FOLDER = catalog.ROOT / "docs/sources/communities"
STANDARD, SCREEN, REVIEW = (FOLDER / name for name in ("standard-v2.txt", "screening-v1.txt", "review-body-v2.txt"))
PROMPTS = (STANDARD, SCREEN, REVIEW)
# Kept with each judgment, so a result can be traced to the wording that produced it.
SCREENED, REVIEWED, REREAD = "社区初筛 v1 标准 v2", "社区正文 v2 标准 v2", "社区正文 v2 标准 v2 全文复读"
# One client per run, named by the user. Nothing here falls back to another.
CLIENTS = {"claude": ("claude-sonnet-5-6", "high"), "codex": ("gpt-6-luna", "high")}
LOCAL = "gpt-6-luna high"  # What the private client outside the repository is expected to run.
BATCH, BATCH_BYTES, REVIEW_BATCH, REVIEW_BYTES = 20, 60_000, 8, 65_000
WORKERS = 6  # Subscription calls out at once. A full run has dozens of batches, each taking about a minute.
FIELDS = ("id", "quote", "reason", "label", "role", "title_zh", "what", "need_more")
SITES = ("Reddit", "Hacker News", "V2EX", "即刻", "Grok 社区论坛", "Google AI 开发者论坛", "Linux.do", "Product Hunt")
WAITING, UNREAD = ("待初筛", "待读全文"), ("待补正文", "正文未取得")
AGAIN = "待重新采集"
ANALYSIS = """
CREATE TABLE IF NOT EXISTS community_analysis (
    judgment_id INTEGER PRIMARY KEY REFERENCES judgments(id),
    title_zh TEXT NOT NULL
)
"""
# Rows a reader got wrong twice in one run, so the next run takes the others first and the reason is on record.
# The spot-check list is kept, so the same posts are read however often it is asked for.
NOTES = """
CREATE TABLE IF NOT EXISTS community_failures (
    id INTEGER PRIMARY KEY, feed TEXT NOT NULL, uid TEXT NOT NULL, material TEXT NOT NULL,
    kind TEXT NOT NULL, at TEXT NOT NULL, judge TEXT NOT NULL, reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS community_audit (
    feed TEXT NOT NULL, uid TEXT NOT NULL, chosen TEXT NOT NULL, PRIMARY KEY (feed, uid)
);
"""
_UNSEEN = "\u200b\u200c\u200d\u2060\ufeff"  # Characters a copy drops without anyone noticing.


def schema():
    """Evidence and reason come before the label, as in the first pass."""
    fields = {key: {"type": "string"} for key in FIELDS[:-1]}
    fields["label"]["enum"] = list(judge.LABELS)
    fields["role"]["enum"] = [*judge.ROLES, ""]
    fields["need_more"] = {"type": "boolean"}
    return _object(items=_array(dict(type="object", properties=fields, required=list(fields),
                                     additionalProperties=False)))


def _sections(text, mark):
    """A markdown text split at headings of one depth. What comes before the first is kept under ''."""
    parts, name = {"": []}, ""
    for line in text.splitlines():
        if line.startswith(mark + " "):
            name = line[len(mark) + 1:].strip()
            parts[name] = []
        else:
            parts[name].append(line)
    return {key: "\n".join(lines).strip() for key, lines in parts.items()}


def _rules():
    """The method document stays the only copy of the shared criteria. Both readings are cut from it."""
    doc = judge.DOC.read_text(encoding="utf-8")
    match = re.search(r"^## 第一遍：逐条读\n(.+?)(?=^## 第二遍)", doc, re.M | re.S)
    table = re.search(r"^## 例子\n(.+?)(?=^## |\Z)", doc, re.M | re.S)
    if not match or not table:
        raise ValueError("找不到 docs/processing.md 的“第一遍：逐条读”或“例子”一节")
    top = _sections(match[1], "##")
    parts = _sections(top[""], "###")
    notes = [note for note in re.split(r"\n(?=- \*\*)", top.get("各渠道要注意的", ""))
             if re.match(r"- \*\*(?:社区|Product Hunt)\*\*", note)]
    rows = [line for line in table[1].splitlines() if line.startswith("|")]
    examples = rows[:2] + [line for line in rows[2:] if line.split("|")[2].strip().startswith(SITES)]
    wanted = ("七类标签", "怎么选标签", "一手、转述、讨论")
    if len(notes) != 2 or not all(parts.get(name) for name in wanted) or len(examples) < 3:
        raise ValueError("docs/processing.md 里缺少社区判断要用的小节、社区注意事项或例子")
    notes = "社区帖要注意的\n\n" + "\n".join(notes)
    shared = "\n\n".join(f"### {name}\n\n{parts[name]}" for name in wanted) + "\n\n### " + notes
    return top[""] + "\n\n## " + notes, shared, judge.title_rules(doc), "\n".join(examples)


def _fill(path, parts):
    text = path.read_text(encoding="utf-8").strip()
    if sorted(re.findall(r"\{\{(.+?)\}\}", text)) != sorted(parts) or not all(parts.values()):
        raise ValueError(f"{path.name} 的占位和程序要填的内容对不上")
    return re.sub(r"\{\{(.+?)\}\}", lambda match: parts[match[1]].strip(), text) + "\n"


def prompt(kind):
    """What a reader is told. screen is the first pass, review the reading of a body."""
    first, shared, titles, examples = _rules()
    standard = STANDARD.read_text(encoding="utf-8").strip()
    if kind == "screen":
        return _fill(SCREEN, {"第一遍规则": first, "社区判断标准": standard, "标题规则": titles, "社区例子": examples})
    return _fill(REVIEW, {"判断标准": shared, "社区判断标准": standard, "标题规则": titles})


def digests():
    """What a private client pins, so it only ever sends the wording kept in this repository."""
    return {kind: sha256(prompt(kind).encode()).hexdigest() for kind in ("screen", "review")}


def _redact(text):
    return re.sub(r"(?i)\b(?:sk-[a-z0-9_-]{16,}|bearer [a-z0-9_.-]{12,}|[\w.+-]+@[\w.-]+\.\w+|"
                  r"1[3-9]\d{9})\b", "[已隐去]", text)


def _seen(m):
    """The record as a reader got it. A quote is checked against this, never against what was hidden."""
    post = m.initial.text if m.initial and m.body_kind not in body.OWN else ""
    return dict(m.record(), title=_redact(m.title), material=_redact((post + "\n" if post else "") + m.text))


def _plain(ch):
    """One character as a comparison sees it. Typography that would change a length is left alone."""
    folded = unicodedata.normalize("NFKC", ch).translate(judge._PLAIN).casefold()
    return folded if len(folded) == 1 else ch


def _span(quote, text):
    """The stretch of text a quote was copied from, whatever happened to its line breaks and typography on the way."""
    marks = [n for n, ch in enumerate(text) if not ch.isspace() and ch not in _UNSEEN]
    wanted = "".join(_plain(ch) for ch in quote if not ch.isspace() and ch not in _UNSEEN)
    at = "".join(_plain(text[n]) for n in marks).find(wanted)
    return text[marks[at]:marks[at + len(wanted) - 1] + 1] if wanted and at >= 0 else ""


def _first(record, row):
    """A first-pass row, with each quote put back as the material has it before the usual checks.

    A post read whole has many lines, and a reader that joins two of them has still copied faithfully.
    """
    if not isinstance(row, dict) or set(row) != set(judge_run.ROW["properties"]):
        raise ValueError("字段和约定不符")
    text, mended = record["title"] + "\n" + record.get("material", ""), dict(row)
    try:
        if isinstance(row["quote"], str):
            mended["quote"] = _span(row["quote"], text) or row["quote"]
        if isinstance(row["facts"], list):
            mended["facts"] = [dict(fact, quote=(_span(fact["quote"], text) or fact["quote"])[:300])
                               if isinstance(fact, dict) and isinstance(fact.get("quote"), str) else fact
                               for fact in row["facts"]]
        return judge_run._check(record, mended)
    except TypeError as exc:
        raise ValueError("字段类型和约定不符") from exc


def _check(m, row):
    if not isinstance(row, dict) or set(row) != set(FIELDS):
        raise ValueError("社区判断字段不完整")
    if row["id"] != m.id or not all(isinstance(row[key], str) for key in FIELDS[:-1]):
        raise ValueError("编号和这一条不符，或者字段不是文字")
    record = _seen(m)
    quote = agent_files.text(row["quote"], 300)
    # The body first. A post that is all pictures leaves only its title to quote.
    quote = _span(quote, record["material"]) or _span(quote, record["title"]) or quote
    what, reason = row["what"], row["reason"]
    # A source link is evidence only when we actually read that source.
    linked_article = m.discussion and m.body_source == m.url
    points = [m.url] if len(m.url) <= 500 and (linked_article or (not m.discussion and row["role"] == "一手")) else []
    value = dict(id=m.id, label=row["label"], role=row["role"], subjects=[], what=what,
                 facts=[dict(fact=clean(what) or clean(reason), quote=quote[:300])], points_to=points,
                 need_more=row["need_more"], reason=reason, title_zh=row["title_zh"])
    try:
        checked = judge._check(value, {m.id: record})
    except ValueError as exc:
        raise ValueError(str(exc).replace("原句在素材里找不到", "引文不在这一条的材料里")) from exc
    return checked.pop("title_zh"), checked


def _codex_schema(answer):
    """Enforce the existing per-label field requirements while decoding. Keep the evidence first."""
    fields = answer["properties"]["items"]["items"]["properties"]
    cases = []
    for labels in (["V", "L"], [key for key in judge.LABELS if key not in ("V", "L")]):
        props = dict(fields, label=dict(type="string", enum=labels))
        # Do not cap a decoder mid-title. Enforce the 100-character limit on the final choice.
        props["title_zh"] = dict(type="string", pattern="^[^\\r\\n]*[\u4e00-\u9fff][^\\r\\n]*$")
        if "V" in labels:
            props["role"] = dict(type="string", enum=list(judge.ROLES))
            props["what"] = dict(type="string", minLength=1, maxLength=200)
        cases.append(_object(**props))
    return _object(items=_array({"anyOf": cases}))


def _preferred_title(text):
    """The title instructions rank five alternatives but require only the first in title_zh."""
    parts = re.split(r"(?:[ \t]+/[ \t]+|\r?\n)(?=\d+[.、][ \t]+)", text.strip())
    if len(parts) != 5:
        return text
    choices = []
    for i, part in enumerate(parts, 1):
        match = re.fullmatch(rf"{i}[.、][ \t]+(.+)", part)
        if not match or not re.search(r"[\u4e00-\u9fff]", match[1]) or len(match[1]) > 100:
            return text
        choices.append(match[1].strip())
    return choices[0]


def _reader(client, kind):
    """What reads one batch, and how many batches may be out at once."""
    answer = schema() if kind == "review" else _object(items=_array(judge_run.ROW))
    if client == "local":
        path = brief_clients.local_reader("community")
        if not path:
            raise ValueError("没有安装本机 community 客户端，做法见 docs/sources/communities/review.md")

        def read(task):
            try:
                output, model, usage = brief_clients.local(path, dict(task, kind=kind, schema=answer))
            except ValueError as exc:
                # The private client answers a changed prompt with this code, and says no more.
                hint = "。本机客户端按校验值核对提示词，提示词或方法文档改过后要更新，见 --status 的最后一行"
                raise ValueError(str(exc) + hint * ("退出码 4" in str(exc))) from exc
            if model != LOCAL:
                raise ValueError(f"本机客户端用的是 {model}，约定的是 {LOCAL}，未写入")
            return output, model, usage

        return read, 4
    model, effort = CLIENTS[client]
    if client == "codex":
        answer = _codex_schema(answer)
    call = brief_clients.claude if client == "claude" else brief_clients.codex

    def read(task):
        try:
            result = call(task["instructions"] + json.dumps(task["items"], ensure_ascii=False, indent=1),
                          model, effort, output_schema=answer, timeout=600)
        except http.CollectionError as exc:
            raise InvalidOutput("result", str(exc)) from exc
        if client == "codex" and isinstance(result, dict) and isinstance(result.get("items"), list):
            for row in result["items"]:
                if isinstance(row, dict) and isinstance(row.get("title_zh"), str):
                    row["title_zh"] = _preferred_title(row["title_zh"])
        return brief_clients.in_order(task, result), f"{model} {effort}", {}

    return read, WORKERS


@dataclass(frozen=True)
class Standing:
    """Where one post is between collection and its final verdict."""
    stage: str
    row: object = None  # The judgment in force.
    first: object = None  # The first pass a reading of the body builds on.
    problem: str = ""  # Why a wanted body is not there: how the last try ended, or that only a browser may read it.
    detail: str = ""
    unverified: bool = False  # Read as far as it can be read, and still not told apart.
    reread: bool = False  # Read as an outline that turned out not to be enough.
    sampled: bool = False  # Turned down on its title, then picked for a spot check.

    @property
    def label(self):
        return self.row["label"] if self.row else ""


def gap(first, base):
    """What a first pass decided without reading, or '' when it had the whole post."""
    if base.level != "全文":
        return "只读了" + base.level
    if base.truncated:
        return "只读了开头"
    return "外链原文没读" if base.discussion and first["need_more"] else ""


def _problem(m, tries):
    tries = tries or {}
    last = tries.get((m.feed, m.uid, m.digest))
    if last and last[2] != body.OK:
        return last[2], last[3]
    if m.channel == "jike":
        # An excerpt kept by an early collection. The whole post comes with the next one.
        return AGAIN, "旧记录只有摘录，重新采集这个圈子后会带上全文"
    try:
        url = body.automatic(m)
    except ValueError:
        return body.BROWSER, "外链不是标准的 HTTPS 地址，程序不读，只能由浏览器读取"
    # Another post may have asked for the same page already. What it found holds for this one too.
    last = tries.get(("url", url))
    if url and last and last[2] != body.OK:
        return last[2], last[3]
    return ("", "") if url else (body.BROWSER, "")


def standing(known, m, version, tries=None, flagged=False, wanted=False):
    """Whether a reading is final depends on what was read, never on which site the post is from.

    wanted asks for the body of a post that was turned down on its title, as a spot check does.
    """
    base = m.initial or m
    row, stale = judge.current(known, m, version)
    if row and row["source"] == "human":
        return Standing("人工判断", row)
    first, old = judge.current(known, base, version)
    first = first if judge._settled(first, old) else None
    if m.initial and judge._settled(row, stale) and row["material"] == m.digest:
        # An outline was enough unless its reader said otherwise.
        if row["level"] == "节选" and (row["need_more"] or row["label"] == "?"):
            return Standing("待复核", row, first, reread=True)
        # The author's own words were read, and what they point to is still needed. This goes on as after a first pass.
        if m.body_kind in body.OWN and gap(row, m) and (row["label"] in ("V", "?") or flagged):
            problem, detail = _problem(m, tries)
            return Standing(UNREAD[problem not in ("", body.BROWSER, AGAIN)], row, row, problem, detail)
        return Standing("已复核" if first else "读全文定案", row, first, unverified=row["label"] == "?")
    if not first:
        # A post whose own text is already here goes straight to one reading of all of it.
        return Standing(WAITING[bool(m.initial) and m.body_kind in body.OWN])
    if first["source"] != "model":
        return Standing("规则预筛", first)
    if not gap(first, base):
        return Standing("读全文定案", first, unverified=first["label"] == "?")
    if first["label"] not in ("V", "?") and not (flagged and first["need_more"]) and not wanted:
        return Standing("按标题略过", first)
    if m.initial:
        return Standing("待复核", first, first)
    problem, detail = _problem(base, tries)
    return Standing(UNREAD[problem not in ("", body.BROWSER, AGAIN)], first, first, problem, detail)


def _snapshot(directory, window, channels, also=(), body_since=None):
    with state.read_database(directory) as raw:
        return list(judge.materials(raw, [], *window, channels, also=also, body_since=body_since))


def _tries(directory, at=None):
    with state.read_database(directory) as raw:
        return (body.attempts(raw), body.cooling(raw, at)) if at else body.attempts(raw)


def _kept(db, table, fields):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return []
    return db.execute(f"SELECT {fields} FROM {table}").fetchall()


def sampled(directory):
    """The posts picked for a spot check so far. The reader page needs them to show the same stages."""
    with judge.screened(directory, create=False) as db:
        return {tuple(row) for row in _kept(db, "community_audit", "feed,uid")}


def _plan(db, rows, version, flagged, tries, audit=0, keep=False):
    """Every post with where it stands. audit asks for that many spot checks in all, and keep records new picks."""
    known = judge._known(db, feeds=sorted({m.feed for m in rows}))
    chosen = {tuple(row) for row in _kept(db, "community_audit", "feed,uid")}
    posts = [(m, standing(known, m, version, tries, flagged, (m.feed, m.uid) in chosen)) for m in rows]
    posts = [(m, replace(s, sampled=True) if (m.feed, m.uid) in chosen else s) for m, s in posts]
    room = audit - sum(s.sampled for _, s in posts)
    # A fixed order, so a status check shows the posts a run would pick.
    more = sorted((m for m, s in posts if s.stage == "按标题略过"),
                  key=lambda m: sha256(m.id.encode()).hexdigest())[:max(room, 0)]
    if more and keep:
        with db:
            db.executescript(NOTES)
            db.executemany("INSERT OR IGNORE INTO community_audit VALUES (?,?,?)",
                           [(m.feed, m.uid, body.now()) for m in more])
    picked = {m.id for m in more}
    return [(m, replace(standing(known, m, version, tries, flagged, True), sampled=True) if m.id in picked else s)
            for m, s in posts]


def _failed(db):
    """How often a reader got each post wrong, by what it was reading at the time."""
    return Counter(tuple(row) for row in _kept(db, "community_failures", "feed,uid,material"))


def _note(db, items, kind):
    def note(task, issues, model, attempt):
        if attempt < 2:
            return  # The row gets one more try in this run.
        with db:
            db.executescript(NOTES)
            db.executemany("INSERT INTO community_failures(feed,uid,material,kind,at,judge,reason) VALUES (?,?,?,?,?,?,?)",
                           [(m.feed, m.uid, m.digest, kind, body.now(), model or "", str(issues[item["id"]])[:200])
                            for item in task["items"] if item["id"] in issues for m in [items[item["id"]]]])

    return note


def _batches(records, instructions, most, limit, alone=False):
    batch, size = [], 0
    for record in records:
        length = len(json.dumps(record, ensure_ascii=False).encode())
        if batch and (alone or len(batch) >= most or size + length > limit):
            yield dict(instructions=instructions, items=batch)
            batch, size = [], 0
        batch.append(record)
        size += length
    if batch:
        yield dict(instructions=instructions, items=batch)


def _prescreen(db, version, posts):
    """Only the obvious. A matched post is recorded without being read."""
    ruled = [(m.initial or m, rule) for m, s in posts
             if s.stage in WAITING and (rule := judge._rule(m.initial or m))]
    with db:
        for m, rule in ruled:
            judge.store_rule(db, m, version, body.now(), rule)
    return len(ruled)


def _ready(db, pending, kind):
    window = brief_clients.review_window()
    if not window or not pending or not db.execute("PRAGMA table_info(community_failures)").fetchone():
        return pending
    failed = set(map(tuple, db.execute("SELECT feed,uid,material FROM community_failures WHERE at>=? AND kind=?",
                                       (window, kind))))
    return brief_clients.after_failures(pending, failed, lambda m: (m.feed, m.uid, m.digest))


def _screen(db, version, posts, client, limit):
    pending, failed = [m.initial or m for m, s in posts if s.stage == WAITING[0]], _failed(db)
    pending = _ready(db, pending, "初筛")
    # Newest first, so an interrupted run has covered the latest days. A post that failed its checks before
    # goes last, or a few of them would use up every limited run.
    pending.sort(key=lambda m: m.id)
    pending.sort(key=lambda m: m.day, reverse=True)
    pending.sort(key=lambda m: failed[m.feed, m.uid, m.digest])
    total, pending = len(pending), brief_clients.limited(pending, limit)
    if not pending:
        return "初筛：没有待判断的帖子，未调用模型。"
    read, workers = _reader(client, "screen")
    items = {m.id: m for m in pending}

    def check(task, result):
        _first(task["items"][0], result["items"][0])

    def write(task, result, model):
        if version != judge.standard():
            raise ValueError("判断标准已更新，请重新运行")
        stamp = body.now()
        # The digest of what was read is stored too, so a post collected again meanwhile only becomes stale.
        with db:
            for record, row in zip(task["items"], result["items"], strict=True):
                judge._store(db, judge._snapshot(items[record["id"]]), version, "model",
                             f"{model} · {SCREENED}", stamp, None, _first(record, row))
        return len(task["items"])

    rules = prompt("screen")

    def batches(rows):
        return _batches(rows, rules, BATCH, BATCH_BYTES)

    tasks = batches(map(_seen, pending))
    later = f"，还有 {total - len(pending)} 条留到下次" if total > len(pending) else ""
    return (f"初筛：本次 {len(pending)} 条{later}。"
            + brief_clients.run_batches(tasks, read, workers, write, check, "社区初筛", defer_invalid=True,
                                        on_invalid=_note(db, items, "初筛"), rebatch=batches))


def _collect(directory, missing, limit, retry, at):
    """Request what the program may read by itself. Every try is recorded, however it ended."""
    client, fetched, ended, tried = http.Client(pause=1.5), {}, Counter(), 0
    tries, stopped = _tries(directory, at)
    if retry:
        stopped = set()
    for m, _ in missing:
        if limit is not None and tried >= limit:
            break
        try:
            url = body.automatic(m)
        except ValueError:
            continue
        # The limit and the wait belong to the page, whichever post asks for it and however its title changes.
        if not url or not body.due(tries.get(("url", url)), at, retry):
            continue
        host = urlsplit(url).hostname
        if host in stopped:
            ended["同站已受限未请求"] += 1
            continue
        tried += 1
        # Two posts can link to one page. It is asked for once, and only that request counts against its limit.
        method = "同页" if url in fetched else "自动"
        if url not in fetched:
            fetched[url] = (*body.read(m, client), body.now())
        outcome, reason, kind, text, stamp = fetched[url]
        if outcome == body.BLOCKED:
            stopped.add(host)
        body.save(directory, [(m, url, stamp, kind, text)] if outcome == body.OK else [],
                  [(m, method, url, stamp, outcome, reason)])
        ended[outcome] += 1
    if not ended:
        return "补正文：没有程序可以自动读取的帖子。"
    return "补正文：自动读取 " + "，".join(f"{name} {n}" for name, n in ended.most_common()) + "。"


def _tasks(rows, whole):
    for m in rows:
        text, cut = (m.text, False) if whole else body.outline(_redact(m.text))
        record = dict(id=m.id, channel=m.channel, source=m.origin, title=_redact(m.title), url=m.url,
                      kind=m.body_kind, body=_redact(text), fields=m.fields)
        if cut:
            record["coverage"] = "节选"
        if m.initial.text and m.body_kind not in body.OWN:
            record["post"] = _redact(m.initial.text)
        yield record


def _analyze(directory, snapshot, db, version, todo, client, flagged, whole=False):
    read, workers = _reader(client, "review")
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
            known = judge._known(db, feeds=sorted({originals[item["id"]].feed for item in task["items"]}))
            for item, row in zip(task["items"], output["items"], strict=True):
                m = fresh.get(row["id"])
                if not m or not m.initial or m.digest != originals[row["id"]].digest:
                    continue
                # Everything in todo was wanted when it was chosen. Here only what changed meanwhile is left out.
                now = standing(known, m, version, None, flagged, True)
                if now.reread != whole or now.stage not in ("待复核", WAITING[1]):
                    continue
                title, checked = _check(m, row)
                snap = dict(judge._snapshot(m), level="节选" if "coverage" in item else m.level)
                jid = judge._store(db, snap, version, "model", f"{model} · {REREAD if whole else REVIEWED}",
                                   body.now(), None, checked)
                db.execute("INSERT INTO community_analysis VALUES (?,?) ON CONFLICT(judgment_id) "
                           "DO UPDATE SET title_zh=excluded.title_zh", (jid, title))
                applied += 1
        return applied

    name = "全文复读" if whole else "读正文"
    rules = prompt("review")

    def batches(rows):
        return _batches(rows, rules, REVIEW_BATCH, REVIEW_BYTES, alone=whole)

    tasks = batches(_tasks(todo, whole))
    return (f"{name}：本次 {len(todo)} 条。"
            + brief_clients.run_batches(tasks, read, workers, save, validate, "社区" + name, defer_invalid=True,
                                        on_invalid=_note(db, originals, name), rebatch=batches))


def _report(posts, older=None, failed=None):
    heads = ("条目", "待初筛", "读全文定案", "按标题略过", "规则和人工", "待补正文", "正文未取得", "待复核", "已复核",
             "待核实", "入选")
    table, changes, unread = defaultdict(Counter), Counter(), {name: Counter() for name in UNREAD}
    for m, s in posts:
        count = table[m.channel]
        count["条目"] += 1
        count[{"待读全文": "待初筛", "规则预筛": "规则和人工", "人工判断": "规则和人工"}.get(s.stage, s.stage)] += 1
        count["待核实"] += s.unverified
        count["入选"] += s.label == "V"
        if s.stage == "已复核":
            changes[s.first["label"], s.label] += 1
        if s.stage in UNREAD:
            unread[s.stage][s.problem or "可自动读取"] += 1
    total = sum(table.values(), Counter())
    lines = ["渠道 | " + " | ".join(heads), "---|" + "---:|" * len(heads)]
    lines += [f"{name} | " + " | ".join(str(count[h]) for h in heads) for name, count in sorted(table.items())]
    lines += ["合计 | " + " | ".join(str(total[h]) for h in heads), ""]
    moved = [f"{old} → {new} {n}" for (old, new), n in sorted(changes.items()) if old != new]
    lines.append(f"已复核 {total['已复核']}，待补正文 {total['待补正文']}，正文未取得 {total['正文未取得']}，"
                 f"有正文待复核 {total['待复核']}，待核实 {total['待核实']}。")
    lines.append(f"当前入选 {total['入选']}，复核新增 {sum(n for (a, b), n in changes.items() if a != 'V' and b == 'V')}，"
                 f"移出 {sum(n for (a, b), n in changes.items() if a == 'V' and b != 'V')}。"
                 + ("改判：" + "，".join(moved) + "。" if moved else ""))
    if checked := [s for _, s in posts if s.sampled]:
        read = [s for s in checked if s.stage == "已复核"]
        lines.append(f"抽检：按标题略过的帖子里取了 {len(checked)} 条读正文，已读 {len(read)} 条，"
                     f"其中 {sum(s.label == 'V' for s in read)} 条读后入选。")
    stuck = [m for m, s in posts if s.stage in (*WAITING, "待复核") and failed
             and failed[m.feed, m.uid, (m if s.stage != WAITING[0] else m.initial or m).digest]]
    if stuck:
        lines.append(f"其中 {len(stuck)} 条上次没通过校验，会排在后面重试。")
    for name, note in zip(UNREAD, ("等程序或浏览器读取", "沿用初筛结果")):
        if unread[name]:
            lines.append(f"{name}（{note}）：" + "，".join(f"{why} {n}" for why, n in unread[name].most_common()) + "。")
    if older:
        lines.append("更早还有 " + "、".join(f"{n} 条{name}" for name, n in older.items())
                     + "，加 --since 指定起始日才会处理。")
    return "\n".join(lines)


def _older(directory, db, start, channels, version, posts):
    """What a default run leaves alone. Nothing old is read again unless the user widens the range."""
    before = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
    earlier = _snapshot(directory, ("0001-01-01", before), channels)
    known = judge._known(db, feeds=sorted({m.feed for m in earlier}))
    included = {m.id for m, _ in posts if m.day < start}
    stages = Counter(standing(known, m, version).stage for m in earlier
                     if not included or m.id not in included)
    found = {"没初筛": stages[WAITING[0]] + stages[WAITING[1]], "有正文没读": stages["待复核"]}
    return {name: n for name, n in found.items() if n}


def execute(directory, *, since=None, channels=None, status=False, offline=False, collect_only=False,
            client=None, bodies=(), tasks=None, limit=None, include_flagged=False, stage="all", retry=False,
            audit=0, late_since=None):
    """late_since also takes posts that only came in since that moment, however long ago they were written."""
    channels = set(channels or judge.COMMUNITY_REVIEW)
    if not channels <= judge.COMMUNITY_REVIEW or (limit is not None and limit < 1) or audit < 0:
        raise ValueError("请确认社区渠道和处理条数")
    if status and (bodies or tasks or collect_only or limit or client or retry or stage != "all"):
        raise ValueError("--status 只读，不能同时导入、导出、指定客户端或限制处理条数")
    if tasks and tasks.exists():
        raise ValueError(f"{tasks} 已存在，请换一个文件名")
    if collect_only and (client or stage != "all"):
        raise ValueError("--collect-only 只补正文，不调用模型，不用加 --client 或 --stage")
    if not status and not collect_only and client not in (*CLIENTS, "local"):
        raise ValueError("请用 --client 指定 claude、codex 或 local。每次运行只用指定的这一种，失败时不换别的")
    if not (directory / "news.sqlite3").is_file():
        raise ValueError("没有采集库，请先采集社区")
    at = datetime.now(timezone.utc)
    window = judge._window(at, since)
    version = judge.standard()
    also = ()
    if late_since:
        with state.read_database(directory) as raw:
            also = judge.late(raw, late_since, window[0], channels)

    def snapshot():
        return _snapshot(directory, window, channels, also, late_since)

    def report(db, posts):
        return _report(posts, _older(directory, db, window[0], channels, version, posts), _failed(db))

    if status:
        with judge.screened(directory, create=False) as db:
            posts = _plan(db, snapshot(), version, include_flagged, _tries(directory), audit)
            return (f"标准版本 {version}，范围 {window[0]} 至 {window[1]} UTC。\n\n"
                    + report(db, posts)
                    + "\n未联网或调用模型。\n"
                    + "提示词校验值（本机客户端用）：" + "，".join(f"{k} {v}" for k, v in digests().items()))
    with judge.review_lock(directory, "community-review", channels, "社区复核正在运行"), judge.screened(directory) as db:

        def plan():
            return _plan(db, snapshot(), version, include_flagged, _tries(directory), audit, keep=True)

        output, unfinished, down = [], [], []

        def step(run):
            # Rows that failed a check wait for the next run. The other stages still go ahead.
            try:
                output.append(run())
            except brief_clients.InvalidItems as exc:
                output.append(str(exc))
                unfinished.append(exc)
            except ValueError as exc:
                # The client gave out: no quota, no login, no answer. What needs no model still goes ahead,
                # so a text someone read in a browser is stored whether or not the reader is there.
                if "未完成条目下次继续" not in str(exc):
                    raise
                output.append(str(exc))
                unfinished.append(exc)
                down.append(exc)

        # Reuse the plan between read-only steps. Refresh after writes and client calls, even
        # if an edit made a reply stale. _analyze also rechecks the material before every save.
        posts = plan()
        if not collect_only:
            if ruled := _prescreen(db, version, posts):
                output.append(f"规则预筛 {ruled} 条。")
                posts = plan()
            if stage != "review":
                step(lambda: _screen(db, version, posts, client, limit))
                if any(s.stage == WAITING[0] for _, s in posts):
                    posts = plan()
        if bodies:
            # An import can answer any earlier request, including one made with different flags.
            known = judge._known(db, feeds=sorted({m.feed for m, _ in posts}))
            eligible = {m.id: m if s.stage in UNREAD else m.initial or m for m, _ in posts
                        if (s := standing(known, m, version, None, True, True)).first is not None}
            for path in bodies:
                added, none = body.import_file(directory, path, eligible)
                output.append(f"浏览器正文新增 {added} 条" + (f"，报告没有正文 {none} 条" if none else ""))
            posts = plan()
        if stage != "screen" and not offline:
            missing = [p for p in posts if p[1].stage in UNREAD]
            output.append(_collect(directory, missing, limit, retry, at))
            if missing:
                posts = plan()
        if tasks:
            records = [dict(id=m.id, base_digest=m.digest, channel=m.channel, title=m.title, url=m.url,
                            discussion=m.discussion, reason=s.problem or "程序可读，尚未读取")
                       for m, s in posts if s.stage in UNREAD and s.problem not in (*body.FINAL, AGAIN)]
            with tasks.open("x", encoding="utf-8") as file:
                json.dump(records, file, ensure_ascii=False, indent=2)
            output.append(f"已导出 {len(records)} 条待补材料清单")
        if not collect_only and stage != "screen" and not down:
            failed = _failed(db)
            todo = [m for m, s in posts if (s.stage == "待复核" and not s.reread) or s.stage == WAITING[1]
                    and not judge._rule(m.initial)]
            todo.sort(key=lambda m: failed[m.feed, m.uid, m.digest])
            if todo := brief_clients.limited(_ready(db, todo, "读正文"), limit):
                step(lambda: _analyze(directory, snapshot, db, version, todo, client, include_flagged))
                posts = plan()
            again = [m for m, s in posts if s.reread]
            if not down and (again := brief_clients.limited(_ready(db, again, "全文复读"), limit)):
                step(lambda: _analyze(directory, snapshot, db, version, again, client, include_flagged, whole=True))
                posts = plan()
        text = "\n".join(output + ["", report(db, posts)])
        if down:
            raise ValueError(text)
        if unfinished:
            raise brief_clients.InvalidItems(text)
        return text
