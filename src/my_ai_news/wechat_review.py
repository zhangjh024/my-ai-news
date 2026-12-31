"""Read each WeChat article whole and, in one reading, judge it, title it and quote it.

The collection is only read. Results go to screened.sqlite3 beside every other channel's
judgments, so the reader and a later second pass need nothing of their own for WeChat.
Exactly one client is used per run, the one named on the command line.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import re
import sys
import unicodedata

from . import agent_files, brief_clients, catalog, judge, reader_zh, state, wechat
from .brief_clients import InvalidOutput
from .events import channel_feeds, observations
from .http import CollectionError
from .items import clean
from .paper_prompts import TEXT, _array, _object
from .papers import paper_id

VERSION = "review-v2"
PROMPT = catalog.ROOT / "docs" / "sources" / "wechat" / (VERSION + ".txt")
# The criteria in the prompt were copied from this version of docs/processing.md.
STANDARD = "3"
MODELS = {"claude": ("claude-sonnet-5-6", "high"), "codex": ("gpt-6-luna", "high")}
CLIENTS = (*MODELS, "local")
LOCAL = "wechat-review"  # The user's own program, under ~/.config/my-ai-news/briefs/.
MAX_ARTICLES, BATCH_BYTES = 8, 100_000
WORKERS, LOCAL_WORKERS = 3, 4
TIMEOUT = 1200
TASK = "wechat-review-task.json"
FULL, JUDGED = "全部", "只补判断"
NO_BODY = "订阅没有提供可读正文，只有标题"
# Evidence and reason come before the label, the order the other screening prompts were tested with.
ROW = _object(id=TEXT, quote=TEXT, reason=TEXT, label=dict(TEXT, enum=list(judge.LABELS)),
              role=dict(TEXT, enum=[*judge.ROLES, ""]), title_zh=TEXT, summary_zh=TEXT, subjects=_array(TEXT),
              facts=_array(_object(fact=TEXT, quote=TEXT)), points_to=_array(TEXT), need_more={"type": "boolean"})
OUTPUT = _object(items=_array(ROW))
LIMITS = {"title_zh": 100, "summary_zh": 200}
SCHEMA = """
-- The judgment itself is a row of judgments, like any other channel's. This keeps what only a
-- whole-article reading has: the sentence the verdict rests on, and whether the title was kept.
CREATE TABLE IF NOT EXISTS wechat_analysis (
    judgment_id INTEGER PRIMARY KEY REFERENCES judgments(id),
    quote TEXT NOT NULL,
    mode TEXT NOT NULL CHECK(mode IN ('全部','只补判断')),
    prompt TEXT NOT NULL
);
-- Every refused answer and failed call, including those a retry later put right.
CREATE TABLE IF NOT EXISTS wechat_failures (
    id INTEGER PRIMARY KEY,
    feed TEXT NOT NULL,
    uid TEXT NOT NULL,
    material TEXT NOT NULL,
    title TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    field TEXT NOT NULL,
    reason TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS wechat_failed_item ON wechat_failures(feed, uid);
"""
_BYLINE = re.compile(r".*\d{4}-\d\d-\d\d \d\d:\d\d(?: \S+)?")
_HAN = re.compile(r"[\u4e00-\u9fff]")
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,79}")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def instructions() -> str:
    """One prompt for every client, and for a task file handed to another agent."""
    rules = PROMPT.read_text(encoding="utf-8").strip()
    if not rules:
        raise ValueError(f"公众号提示词 {PROMPT.name} 是空的")
    return rules


def fingerprint() -> str:
    """What a program outside the repository can pin, to refuse any other prompt."""
    return sha256(instructions().encode("utf-8")).hexdigest()


def aligned() -> str:
    """The prompt carries its own copy of the criteria. Refuse to label judgments with a version it was not written for."""
    version = judge.standard()
    if version != STANDARD:
        raise ValueError(f"判断标准已是第 {version} 版，公众号提示词 {PROMPT.name} 还是按第 {STANDARD} 版写的。"
                         "请先对照 docs/processing.md 同步提示词，再改 wechat_review.STANDARD")
    return version


@dataclass(frozen=True)
class Job:
    m: judge.Material
    brief: dict | None = None  # A title and summary already written from the whole article. They are kept.

    @property
    def token(self) -> str:
        """Bound to the exact text that was read, so a late answer cannot land on a revised article."""
        return f"{self.m.id}.{self.m.digest}"

    @property
    def mode(self) -> str:
        return JUDGED if self.brief else FULL

    def item(self) -> dict:
        m = self.m
        row = dict(id=self.token, source=m.origin, title=m.title, published=m.published, url=m.url)
        if m.links:
            row["links"] = list(m.links)
        if self.brief:
            row.update(title_zh=self.brief["title_zh"], summary_zh=self.brief["summary_zh"])
        row["text"] = m.text
        return row


@dataclass
class Plan:
    version: str
    start: str
    end: str
    jobs: list = field(default_factory=list)  # Waiting for a reader. New articles first, then the newest.
    bare: list = field(default_factory=list)  # Nothing to read. A rule records these.
    labels: Counter = field(default_factory=Counter)  # Verdicts in force inside the scope.
    check_releases: list = field(default_factory=list)  # Status only. Never queue a second reading.
    outside: int = 0  # Outside the range and never judged.
    titled: int = 0  # Of those, how many already have a title and only lack the judgment.
    earliest: str = ""


def _bare(m) -> bool:
    """A post that is only an image leaves a byline and a link back, or nothing at all."""
    if m.level != "全文":
        return True
    lines = m.text.splitlines()
    if lines and _BYLINE.fullmatch(lines[0]):
        lines.pop(0)
    return not lines or "".join(lines).strip() == "阅读原文"


def _plan(directory, since=None, exported=(), late_since=None, *, audit=False) -> Plan:
    """What is in scope and what still waits. exported names articles already handed out in a task file.

    late_since also takes articles that only came in since that moment, however long ago they were published.
    """
    plan = Plan(aligned(), *judge._window(datetime.now(timezone.utc), since))
    try:
        cache = reader_zh.read_briefs(directory)
    except (OSError, ValueError) as exc:
        raise ValueError(f"读不了已有的中文提炼 {reader_zh.BRIEFS}，为免重写已有标题，这次没有处理。{exc}") from exc
    with state.read_database(directory) as raw:
        feeds = channel_feeds(raw, {"wechat"})
        every = {judge.item_id(ref.feed, ref.item.uid): ref for ref in observations(raw, [], feeds=feeds)}
        # The range decides, with or without a title. Only an article handed out in a task file
        # is still expected back after the range has moved on.
        also = every.keys() & set(exported)
        if late_since:
            also |= every.keys() & judge.late(raw, late_since, plan.start, {"wechat"})
        with judge.screened(directory, create=False) as db:
            known = judge._known(db, feeds=feeds)
        offices = wechat.official_accounts() if audit else set()
        scope = set()
        for m in judge.materials(raw, [], plan.start, plan.end, {"wechat"}, also=also):
            scope.add(m.id)
            row, stale = judge.current(known, m, plan.version)
            if judge._settled(row, stale):
                plan.labels[row["label"]] += 1
                # A publisher announcing its own release is exempt from the marketing rule.
                # Official accounts also post tutorials. The title is a cue to check, not a verdict.
                if (row["label"] == "M" and row["source"] == "model" and m.feed.partition("/")[2] in offices
                        and re.search(r"发布|上线|推出|开源|升级|更新", m.title)):
                    plan.check_releases.append(f"- {m.day} · {m.origin} · {m.title}（{m.id}）")
            elif _bare(m):
                plan.bare.append(m)
            else:
                plan.jobs.append(Job(m, _cached_brief(raw, m, cache)))
    plan.jobs.sort(key=lambda job: job.m.id)
    plan.jobs.sort(key=lambda job: job.m.day, reverse=True)
    plan.jobs.sort(key=lambda job: bool(job.brief))
    never = {key: ref.day for key, ref in every.items()
             if key not in scope and (ref.feed, ref.item.uid) not in known}
    plan.outside, plan.earliest = len(never), min(never.values(), default="")
    plan.titled = len(never.keys() & cache.keys())
    return plan


def _cached_brief(raw, m, cache):
    """Only articles with a saved brief need the untrimmed body that the reader hashed."""
    brief = cache.get(m.id)
    if not brief:
        return None
    row = raw.execute("SELECT body FROM channel_bodies WHERE feed=? AND uid=?", (m.feed, m.uid)).fetchone()
    if not row:
        return None
    body = row["body"]
    preview = reader_zh.preview(body, m.level, feed=m.feed, title=m.title)
    detail = dict(id=m.id, origin=m.origin, url=m.url, published=m.published, level=m.level,
                  title=m.title, preview=preview, body=body)
    return brief if brief["digest"] == reader_zh.brief_digest(detail) else None


def _tasks(jobs, rules, oversize):
    """Whole articles only. One that cannot fit a task is set aside, never cut."""
    batch, used, mode = [], 0, None
    for job in jobs:
        item = job.item()
        size = len(json.dumps(item, ensure_ascii=False).encode("utf-8"))
        if size + len(rules.encode("utf-8")) + 4096 > agent_files.MAX_BYTES:
            oversize.append(job)
            continue
        # A batch is either all new articles or all judgment-only, so one sentence of the prompt applies to it.
        if batch and (len(batch) == MAX_ARTICLES or used + size > BATCH_BYTES or job.mode != mode):
            yield dict(instructions=rules, schema=OUTPUT, items=batch)
            batch, used = [], 0
        batch.append(item)
        used += size
        mode = job.mode
    if batch:
        yield dict(instructions=rules, schema=OUTPUT, items=batch)


def _complete(jobs):
    """Keep the exact byte and mode boundaries. Only the last batch could still grow."""
    batches = list(_tasks(jobs, instructions(), []))
    if batches and len(batches[-1]["items"]) < MAX_ARTICLES:
        batches.pop()
    tokens = {item["id"] for batch in batches for item in batch["items"]}
    return brief_clients.streamed([j for j in jobs if j.token in tokens])


def prompt(task) -> str:
    """Plain instructions followed by one JSON array, the shape the screening prompts were tested with."""
    return task["instructions"] + "\n" + json.dumps(task["items"], ensure_ascii=False, indent=1)


def _reader(client, model, effort):
    if client == "local":
        path = brief_clients.local_reader(LOCAL)
        if path is None:
            raise ValueError(f"没有安装本机公众号处理程序 ~/.config/my-ai-news/briefs/{LOCAL}，"
                             "任务格式见 docs/sources/wechat/review.md")
        return (lambda task: brief_clients.local(path, task, timeout=TIMEOUT)), LOCAL_WORKERS, "本机程序"
    name, level = MODELS[client]
    model, effort = model or name, effort or level
    call = brief_clients.claude if client == "claude" else brief_clients.codex

    def read(task):
        try:
            result = call(prompt(task), model, effort, output_schema=task["schema"], timeout=TIMEOUT)
        except CollectionError as exc:
            raise InvalidOutput("result", str(exc)) from exc
        return result, f"{model} {effort}", {}

    return read, WORKERS, f"{model} {effort}"


def _key(text):
    """The characters that are compared, each with the place it came from.

    Spacing, case, width and the style of quote marks and dashes are not compared. A reader copying
    Chinese that has spaces around Latin words tends to drop or add them.
    """
    key, places = [], []
    for at, char in enumerate(text):
        for c in unicodedata.normalize("NFKC", char).translate(judge._PLAIN).casefold():
            if not c.isspace():
                key.append(c)
                places.append(at)
    return "".join(key), places


class _Source:
    """One article as its quotes are looked up: the body, the title and the account name."""

    def __init__(self, m):
        self.parts = [(text, *_key(text)) for text in (m.text, m.title, m.origin)]

    def span(self, claimed, parts=3):
        """The publisher's own characters for what a reader copied, or None if it is not there."""
        wanted = _key(claimed)[0] if isinstance(claimed, str) else ""
        for text, key, places in self.parts[:parts] if wanted else ():
            at = key.find(wanted)
            if at >= 0:
                return text[places[at]:places[at + len(wanted) - 1] + 1]
        return None

    def subject(self, name):
        """Use a cited work's main title only if the publisher explicitly gives the entire title."""
        literal = self.span(name)
        if not literal or len(literal) <= judge.SUBJECT_LENGTH:
            return literal or name
        # Never cut an arbitrary string at character 80 or rescue an invented subtitle.
        main, sep, subtitle = literal.partition(": ")
        if (sep and 2 <= len(main) <= judge.SUBJECT_LENGTH and main == main.strip()
                and subtitle.strip() and "\n" not in literal):
            lines = self.parts[0][0].splitlines()
            for number, line in enumerate(lines):
                field = re.fullmatch(r"(?:论文标题|论文题目|书名)\s*[:：]\s*(.+)", line.strip())
                if field and field[1] == literal:
                    return main
                # Another explicit citation format is a standalone title immediately
                # followed by a paper link. A sentence containing the name won't do.
                if line.strip() == literal and number + 1 < len(lines):
                    link = lines[number + 1].strip()
                    if re.fullmatch(r"https://(?:arxiv\.org|huggingface\.co)/[^\s?#]+", link) and paper_id(link):
                        return main
        return literal


def _check(job, row):
    """The judgment as it will be stored, and the sentence it rests on."""
    if not isinstance(row, dict) or set(row) != set(ROW["properties"]):
        raise InvalidOutput("result", "字段和约定不符")
    if row["id"] != job.token:
        raise InvalidOutput("id", "与输入编号不符")
    m, quote = job.m, row["quote"]
    if not isinstance(quote, str) or not quote.strip() or len(quote) > 300:
        raise InvalidOutput("quote", "判断依据为空或超过 300 字")
    value = {key: row[key] for key in ("label", "role", "subjects", "facts", "points_to", "need_more", "reason")}
    # Wherever what was copied can be found in the article, the article's own characters are kept.
    # What cannot be found is left as it came, and is refused below.
    source = _Source(m)
    quote = clean(source.span(quote, 2) or quote)  # One line, like the quotes kept with each fact.
    if isinstance(value["subjects"], list):
        value["subjects"] = [source.subject(name) for name in value["subjects"]]
    if isinstance(value["facts"], list):
        value["facts"] = [dict(fact, quote=source.span(fact["quote"], 2) or fact["quote"])
                          if isinstance(fact, dict) and "quote" in fact else fact for fact in value["facts"]]
    if job.brief:
        # Whatever came back for these two is ignored. The earlier title and summary stand.
        title, summary = job.brief["title_zh"], job.brief["summary_zh"]
        value["what"] = summary[:200]
    else:
        title, summary = row["title_zh"], row["summary_zh"]
        for key, most in LIMITS.items():
            text = row[key]
            if (not isinstance(text, str) or not text.strip() or len(text) > most
                    or len(text.strip().splitlines()) != 1 or not _HAN.search(text)):
                raise InvalidOutput(key, f"应为一行中文，{most} 字以内")
        value.update(what=summary, title_zh=title)
    try:
        checked = judge._check(dict(value, id=m.id, quote=quote), {m.id: m.record()})
    except (ValueError, TypeError, KeyError) as exc:
        raise InvalidOutput("judgment", str(exc)) from exc
    checked.update(what=clean(summary), title_zh=clean(title))
    return checked, quote


def _fail(db, m, attempt, field, reason, model):
    db.execute("INSERT INTO wechat_failures (feed, uid, material, title, attempt, field, reason, model, prompt, "
               "created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
               (m.feed, m.uid, m.digest, m.title, attempt, field, reason[:500], model, VERSION, _now()))


def _store(db, plan, job, row, model):
    checked, quote = _check(job, row)
    number = judge._store(db, judge._snapshot(job.m), plan.version, "model", f"{model} · 公众号 {VERSION}",
                          _now(), None, checked)
    db.execute("INSERT INTO wechat_analysis VALUES (?,?,?,?) ON CONFLICT(judgment_id) DO UPDATE SET "
               "quote=excluded.quote, mode=excluded.mode, prompt=excluded.prompt", (number, quote, job.mode, VERSION))
    return checked["label"]


def _settle(db, plan):
    """Nothing to read is not a reason to call a reader. The article comes back once its text arrives."""
    with db:
        for m in plan.bare:
            judge._store(db, judge._snapshot(m), plan.version, "rule", "规则预筛", _now(), None, dict(
                label="?", role="", subjects=[], what="", facts=[], points_to=[], need_more=True, reason=NO_BODY))
    return len(plan.bare)


def _counts(labels):
    return "，".join(f"{name} {labels[key]}" for key, name in judge.LABELS.items() if labels[key]) or "无"


def _scope(plan):
    new = sum(not job.brief for job in plan.jobs)
    settled = sum(plan.labels.values())
    total = settled + len(plan.jobs) + len(plan.bare)
    return (f"范围 {plan.start} 至 {plan.end} UTC，共 {total} 篇。已处理 {settled}，"
            f"待处理 {len(plan.jobs)}（一次写完 {new}，只补判断 {len(plan.jobs) - new}），"
            f"缺正文待规则记录 {len(plan.bare)}。")


def _run(db, plan, jobs, client, model, effort):
    read, workers, name = _reader(client, model, effort)
    by_token = {job.token: job for job in jobs}
    labels, problems, broken, oversize = Counter(), {}, [], []
    done = 0

    def guarded(task):
        try:
            result, used, tokens = read(task)
        except InvalidOutput:
            raise  # Recorded below, row by row.
        except (OSError, ValueError, CollectionError) as exc:
            broken.append((task, str(exc)))
            raise
        return brief_clients.in_order(task, result), used, tokens

    def check(task, result):
        _check(by_token[task["items"][0]["id"]], result["items"][0])

    def write(task, result, used):
        nonlocal done
        # The digest of what was read is stored too, so an article collected again meanwhile only becomes stale.
        with db:
            for item, row in zip(task["items"], result["items"], strict=True):
                labels[_store(db, plan, by_token[item["id"]], row, used)] += 1
                problems.pop(item["id"], None)
        done += len(task["items"])
        print(f"已处理 {done}/{len(jobs)}", file=sys.stderr, flush=True)
        return len(task["items"])

    def record(task, issues, used, attempt):
        with db:
            for item in task["items"]:
                if issue := issues.get(item["id"]):
                    problems[item["id"]] = issue
                    _fail(db, by_token[item["id"]].m, attempt, getattr(issue, "field", "result"),
                          getattr(issue, "reason", str(issue)), used or name)

    rules = instructions()

    def rebatch(rows):
        return _tasks((by_token[row["id"]] for row in rows), rules, oversize)

    failed = None
    try:
        summary = brief_clients.run_batches(_tasks(jobs, rules, oversize), guarded, workers, write, check,
                                            "公众号全文处理", defer_invalid=True, on_invalid=record, rebatch=rebatch)
    except brief_clients.InvalidItems as exc:
        failed = summary = str(exc)
    finally:
        with db:
            for task, reason in broken:
                for item in task["items"]:
                    _fail(db, by_token[item["id"]].m, 0, "client", reason, name)
            for job in oversize:
                _fail(db, job.m, 0, "text", "超过单个任务的大小上限，没有截断送出", name)
    lines = [summary, "本次判断：" + _counts(labels)]
    lines += [f"  没通过校验：{by_token[key].m.title}（{key[:12]}） {issue}" for key, issue in problems.items()]
    lines += [f"  太长没有送出：{job.m.title}（{job.m.id}）" for job in oversize]
    if failed or oversize:
        raise brief_clients.InvalidItems("\n".join(lines))
    return "\n".join(lines)


def _outstanding(path):
    task = agent_files.read(path, {"instructions", "schema", "items"}, "待导入任务")
    items = task["items"]
    if (not isinstance(items, list) or not 1 <= len(items) <= MAX_ARTICLES
            or not all(isinstance(item, dict) and isinstance(item.get("id"), str) for item in items)):
        raise ValueError("待导入任务损坏")
    return task


def _export(directory, db, plan, limit):
    from .briefs import _save
    oversize = []
    task = next(_tasks(plan.jobs[:limit], instructions(), oversize), None)
    with db:
        for job in oversize:
            _fail(db, job.m, 0, "text", "超过单个任务的大小上限，没有截断送出", "导出")
    if not task:
        return "没有待处理的文章，未导出。"
    path = directory / TASK
    _save(path, task)
    return (f"已导出 {len(task['items'])} 篇，另有 {len(plan.jobs) - len(task['items'])} 篇待处理。\n"
            f"把这个文件交给模型：{path}\n"
            "模型按 instructions 处理 items，只输出 JSON。结果另存到仓库外，再运行 "
            "./news wechat-review --import 结果文件 --model \"实际模型和推理强度\"。放弃这批用 --cancel。")


def _import(directory, db, plan, path, model):
    target = directory / TASK
    task = _outstanding(target)
    output = agent_files.read(path, {"items"}, "公众号处理结果")
    used = agent_files.text(model, limit=90)
    by_token = {job.token: job for job in plan.jobs}
    for item in task["items"]:
        if item["id"] in by_token and by_token[item["id"]].item() != item:
            raise ValueError("任务文件和现在的素材对不上，请核对任务文件有没有被改动")
    # An article revised or settled since the export is simply left out. It is asked again if still waiting.
    live = dict(task, items=[item for item in task["items"] if item["id"] in by_token])
    gone = len(task["items"]) - len(live["items"])
    rows = output["items"]
    if not isinstance(rows, list) or len(rows) > len(task["items"]):
        raise ValueError("结果应为 items 数组，且不多于导出的篇数")
    wanted = {item["id"] for item in live["items"]}
    passed = {item["id"] for item in task["items"]} - wanted
    kept = [row for row in rows if not (isinstance(row, dict) and isinstance(row.get("id"), str)
                                        and row["id"] in passed)]
    output = brief_clients.in_order(live, dict(items=kept))

    def check(one, result):
        _check(by_token[one["items"][0]["id"]], result["items"][0])

    accepted, result, _, issues = brief_clients._partition(live, output, check, "公众号全文处理")
    labels = Counter()
    with db:
        for item, row in zip(accepted["items"], result["items"], strict=True):
            labels[_store(db, plan, by_token[item["id"]], row, used)] += 1
        for key, issue in issues.items():
            _fail(db, by_token[key].m, 1, getattr(issue, "field", "result"), getattr(issue, "reason", str(issue)), used)
    target.unlink()
    lines = [f"已写入 {len(accepted['items'])} 篇，素材已变或已处理而跳过 {gone} 篇。本次判断：{_counts(labels)}"]
    lines += [f"  没通过校验：{by_token[key].m.title}（{key[:12]}） {issue}" for key, issue in issues.items()]
    if issues:
        raise ValueError("\n".join([*lines, "没通过的文章仍待处理，下次导出或运行时会再处理。"]))
    return "\n".join(lines)


def results(db) -> dict[int, dict]:
    """What a whole-article reading adds to a judgment, by judgment id, for the reader."""
    if not db.execute("PRAGMA table_info(wechat_analysis)").fetchone():
        return {}
    return {row["judgment_id"]: dict(row) for row in db.execute("SELECT * FROM wechat_analysis")}


def _history(db):
    if not db.execute("PRAGMA table_info(wechat_failures)").fetchone():
        return []
    return [(f"{r['created_at']} · {r['feed'].partition('/')[2]} · {r['title']}（{judge.item_id(r['feed'], r['uid'])}） · "
             f"{r['model']} · " + ("调用失败" if r["field"] == "client" else "没有送出" if r["field"] == "text"
                                   else f"第 {r['attempt']} 次 · {r['field']}") + f" · {r['reason']}")
            for r in db.execute("SELECT * FROM wechat_failures ORDER BY id")]


def _status(directory, plan, db):
    lines = [f"公众号全文处理，提示词 {VERSION}，判断标准第 {plan.version} 版。", _scope(plan),
             "当前生效：" + _counts(plan.labels)]
    if plan.check_releases:
        lines.append("官方号中判为营销教程、标题提到发布或更新的文章，请核对是否为自家产品公告。未改判断。")
        lines.extend(sorted(plan.check_releases, reverse=True))
    if plan.outside:
        titled = f"其中 {plan.titled} 篇已有标题、只差判断，" if plan.titled else ""
        lines.append(f"范围外还有 {plan.outside} 篇从没处理过，{titled}最早的是 {plan.earliest}。"
                     "要处理时用 --since 放宽范围。")
    if (directory / TASK).exists():
        lines.append(f"手动导出待导入 {len(_outstanding(directory / TASK)['items'])} 篇。")
    lines.append(f"失败记录 {len(_history(db))} 次，含后来补跑通过的，用 --failures 查看。")
    lines.append(f"提示词 SHA-256 {fingerprint()}")
    return "\n".join(lines)


def execute(directory, *, client=None, model=None, effort=None, since=None, limit=None, status=False,
            failures=False, export=False, result=None, cancel=False, late_since=None):
    if limit is not None and limit < 1:
        raise ValueError("--limit 必须为正整数")
    reading = not (status or failures or export or result or cancel)
    if not reading and (client or effort):
        raise ValueError("--client 和 --effort 只在调用模型处理时使用")
    if reading and client not in CLIENTS:
        raise ValueError("请用 --client 指定这次用哪一种：claude、codex 或 local。每次只用指定的一种，不会自动换。"
                         "只看进度用 --status")
    if reading and client == "local" and (model or effort):
        raise ValueError("本机程序自己决定模型和推理强度，不接受 --model 和 --effort")
    if reading and model is not None and not _MODEL.fullmatch(model):
        raise ValueError("模型名称无效")
    if result and not model:
        raise ValueError("导入时请用 --model 写明实际使用的模型和推理强度")
    if not result and not reading and model:
        raise ValueError("--model 只在调用模型或导入结果时使用")
    if status or failures:
        plan = _plan(directory, since, late_since=late_since, audit=True) if status else None
        with judge.screened(directory, create=False) as db:
            if status:
                return _status(directory, plan, db) + "\n未调用模型。"
            history = _history(db)
            return "\n".join([f"公众号全文处理失败 {len(history)} 次，含后来补跑通过的。", *history])
    if not (directory / "news.sqlite3").is_file():
        raise OSError(f"没有采集库，请核对数据目录：{directory}")
    # One reader at a time, so no article is ever handed to two clients.
    with (directory / ".wechat-review.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("已有公众号全文处理任务在运行") from exc
        task = directory / TASK
        if cancel:
            task.unlink(missing_ok=True)
            return "已取消手动导出，文章仍待处理。"
        if task.exists() and not result:
            return f"已导出过一批还没导入，这次没有处理。请先用 --import 导入或 --cancel 取消。文件在 {task}"
        if result and not task.exists():
            raise ValueError("没有待导入的任务，请先用 --export 导出一批")
        handed = {item["id"].partition(".")[0] for item in _outstanding(task)["items"]} if result else ()
        plan = _plan(directory, since, handed, late_since)
        with judge.screened(directory) as db:
            db.executescript(SCHEMA)
            if result:
                return _import(directory, db, plan, result, model)
            ruled = _settle(db, plan)
            head = f"判断标准第 {plan.version} 版，提示词 {VERSION}。{_scope(plan)}"
            if ruled:
                head += f"已按规则记录 {ruled} 篇。"
            if export:
                return head + "\n" + _export(directory, db, plan, limit)
            if window := brief_clients.review_window():
                failed = set(map(tuple, db.execute(
                    "SELECT feed,uid,material FROM wechat_failures WHERE attempt=2 AND created_at>=? AND prompt=?",
                    (window, VERSION))))
                plan.jobs[:] = brief_clients.after_failures(plan.jobs, failed, lambda j: (j.m.feed, j.m.uid, j.m.digest))
            if not plan.jobs:
                return head + "未调用模型。"
            # Keep the planned order for ties. A failed login says nothing about the article.
            if limit and len(plan.jobs) > limit:
                misses = Counter(tuple(row) for row in db.execute(
                    "SELECT feed,uid,material FROM wechat_failures WHERE prompt=? AND (attempt=2 OR field='text')",
                    (VERSION,)))
                if misses:
                    plan.jobs.sort(key=lambda job: misses[job.m.feed, job.m.uid, job.m.digest])
            if brief_clients.collecting():
                jobs = _complete(plan.jobs[:limit])
                if not jobs:
                    return head + "等采集完成后处理余下文章，未调用模型。"
            else:
                jobs = brief_clients.limited(plan.jobs, limit)
            print(f"{head}\n本次用 {client} 处理 {len(jobs)} 篇，每批最多 {MAX_ARTICLES} 篇。中途停下也会保留已处理的。",
                  file=sys.stderr, flush=True)
            later = len(plan.jobs) - len(jobs)
            note = f"\n还有 {later} 篇没处理，去掉 --limit 可以接着跑完。" if later else ""
            try:
                return _run(db, plan, jobs, client, model, effort) + note
            except brief_clients.InvalidItems as exc:
                raise brief_clients.InvalidItems(str(exc) + note) from exc
