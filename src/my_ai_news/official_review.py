"""Screen official articles by title and lead, and by their page when that says too little. One verdict per original."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import fcntl
from hashlib import sha256
import json
import re
from urllib.parse import quote, urlsplit

from . import brief_clients, catalog, judge, official_body, state
from .brief_clients import InvalidOutput
from .catalog import Source
from .community_body import WHOLE, outline
from .events import _utc_day
from .http import CollectionError
from .paper_prompts import TEXT, _array, _object, _require, _shape
from .report import _full_lead, _safe, _story_link, _verified_articles

VERSION = "screening-v3"
PROMPT = catalog.ROOT / "docs/sources/official-sites" / (VERSION + ".txt")
# Claude by default. On the same articles Codex kept several flagship releases out of the top tier.
MODELS = {"claude": ("claude-sonnet-5-6", "high"), "codex": ("gpt-6.3-astra", "medium")}
DECISIONS = ("重点关注", "普通收录", "待核对", "略过")
# Evidence and reason come before the decision, the order the prompt was tested with.
ROW = _object(id=TEXT, quote=TEXT, reason=TEXT, decision=dict(TEXT, enum=DECISIONS), title_zh=TEXT,
              summary=TEXT, significance=TEXT, need_more={"type": "boolean"}, check_points=_array(TEXT))
# Well above anything seen in trials. These only stop a runaway answer.
LIMITS = {"title_zh": 100, "summary": 400, "significance": 200, "reason": 500}
BATCH, WORKERS = 25, 3
PAGES = 8  # Articles in one request when their pages go along.
LISTED, PAGE = "标题和导语", "原文"  # What a verdict rests on.
LATE = timedelta(days=30)  # A site that lists an article later than this is filing it, not announcing it.

SCHEMA = """
CREATE TABLE IF NOT EXISTS official_screenings (
    id INTEGER PRIMARY KEY,
    link TEXT NOT NULL,
    material TEXT NOT NULL,
    quote TEXT NOT NULL,
    reason TEXT NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('重点关注','普通收录','待核对','略过')),
    title_zh TEXT NOT NULL,
    summary TEXT NOT NULL,
    significance TEXT NOT NULL,
    need_more INTEGER NOT NULL CHECK(need_more IN (0,1)),
    check_points TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    basis TEXT NOT NULL DEFAULT '标题和导语'
);
CREATE INDEX IF NOT EXISTS official_by_link ON official_screenings(link,material,id);
CREATE TABLE IF NOT EXISTS official_validation_failures (
    id INTEGER PRIMARY KEY,
    link TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    field TEXT NOT NULL,
    reason TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Article:
    link: str
    url: str
    day: str
    input: dict
    listings: tuple[tuple[Source, str], ...]  # Each source and entry key. The one that is read comes first.

    @property
    def material(self) -> str:
        """Another listing or label is not new material. A longer lead is."""
        seen = json.dumps([self.input["title"], self.input["lead"]], ensure_ascii=False)
        return sha256(seen.encode()).hexdigest()[:16]


def _texts(source, item):
    """Event cards and publication lists show a date, place or venue where an article has its lead."""
    lead = _full_lead(item)
    return ("", lead) if source.review_only or source.id.endswith("-events") else (lead, "")


def _section(source):
    return re.sub(r"（.*?）", "", source.name)


def _last_day(published):
    """The latest day a stated date can mean. A bare '2025-11' may still be the 30th."""
    if re.fullmatch(r"\d{4}(-\d{2})?", published):
        return (published + "-12")[:7] + "-31"
    return _utc_day(published)


def _discovered(day, listings):
    """The day a check reported this as new, unless the site itself dates it well before."""
    stated = max(_last_day(item["published"]) for _, item, _ in listings)
    return "" if day and stated and stated < (date.fromisoformat(day) - LATE).isoformat() else day


def articles(db, sources, since: str) -> dict[str, Article]:
    """Everything published or first found since that UTC day, merged by original. An empty day means all."""
    active = {s.id: s for s in sources if s.rule}
    rank = {sid: n for n, sid in enumerate(active)}
    verified = _verified_articles(db, active)
    groups = defaultdict(list)
    for row in db.execute("SELECT source,key,link,item FROM entries WHERE eligible_news(source,item)"):
        if row["source"] in active:
            groups[_story_link(row["link"], verified)].append(
                (active[row["source"]], json.loads(row["item"]), row["key"]))
    # Undated or late articles count only if a check reported them. An initial import is not a discovery.
    found = {}
    for link, observed in db.execute("""SELECT c.link, r.observed FROM changes c JOIN runs r ON r.id=c.run
                                        WHERE c.kind IN ('new','review') ORDER BY c.run DESC"""):
        found[_story_link(link, verified)] = _utc_day(observed)
    result = {}
    for link, listings in groups.items():
        listings.sort(key=lambda listing: rank[listing[0].id])
        days = [day for _, item, _ in listings if (day := _utc_day(item["published"]))]
        new = _discovered(found.get(link, ""), listings)
        if max([*days, new]) < since:
            continue
        # Read the fullest listing. On a tie the company's main outlet comes first.
        ordered = sorted(listings, key=lambda listing: -len(_texts(*listing[:2])[0]))
        source, item, _ = ordered[0]
        lead, info = _texts(source, item)
        if all(i.get("review") for _, i, _ in listings):
            info = "；".join(filter(None, (info, "发布时间没有核实，可能是较早的内容")))
        key = sha256(link.encode()).hexdigest()[:12]
        result[key] = Article(
            link, verified[link]["url"] if link in verified else source.reader_url(item["url"]),
            days[0] if days else new,
            dict(id=key, company=source.company, section=_section(source), title=item["title"],
                 lead=lead, tags=list(dict.fromkeys(tag for _, i, _ in listings for tag in i["tags"])),
                 published=item["published"][:10] or (days[0] if days else ""), info=info),
            tuple((s, key) for s, _, key in ordered))
    return result


def _reader(client):
    template = PROMPT.read_text(encoding="utf-8")
    model, effort = MODELS[client]
    call = brief_clients.claude if client == "claude" else brief_clients.codex

    def read(task):
        prompt = template.replace("{{items}}", json.dumps(task["items"], ensure_ascii=False, indent=1))
        try:
            result = call(prompt, model, effort, output_schema=_object(items=_array(ROW)), timeout=600)
        except CollectionError as exc:
            raise InvalidOutput("result", str(exc)) from exc
        return brief_clients.in_order(task, result), f"{model} {effort}", {}

    return read


_VARIANTS = {c: f"[{group}]" for group in ("'’‘ʼ", '"“”', "\\-‐‑–—−") for c in group if c != "\\"}


def _source_text(item, claimed):
    """Models retype case, quote marks and dashes. Accept those, but keep the publisher's characters."""
    pattern = r"\s+".join("".join(_VARIANTS.get(c) or re.escape(c) for c in word) for word in claimed.split())
    for text in (item["lead"], item["title"]):
        if match := re.search(pattern, text, re.I):
            return match.group()
    raise InvalidOutput("quote", "在标题和导语里找不到这段原文")


def validate(item, row):
    _shape(row, ROW, blank=("summary", "significance"))
    row = {key: value.strip() if isinstance(value, str) else value for key, value in row.items()}
    _require(row["id"] == item["id"], "id", "与输入编号不符")
    shown = row["decision"] in ("重点关注", "普通收录")
    more = row["decision"] in ("重点关注", "待核对")
    _require(bool(row["summary"]) == shown, "summary", "只有重点关注和普通收录要写介绍")
    _require(shown or not row["significance"], "significance", "待核对和略过应为空")
    _require(row["need_more"] == more, "need_more", "与分档不符")
    _require(bool(row["check_points"]) == more and len(row["check_points"]) <= 3, "check_points",
             "只有重点关注和待核对要列 1 到 3 个问题")
    for field, most in LIMITS.items():
        _require(len(row[field]) <= most, field, f"超过 {most} 字")
    for field in ("title_zh", "summary"):
        _require(not row[field] or re.search(r"[\u4e00-\u9fff]", row[field]), field, "没有中文")
    for field in ("title_zh", "summary", "significance"):
        _require("导语" not in row[field], field, "对读者提到了导语")
    return dict(row, quote=_source_text(item, row["quote"]))


# The prompt has a pending verdict name the case in its own section five. A reader cannot look that up.
_CASE = re.compile(r"(?:属于)?第五节第\s*[一二三1-3]\s*种情况[：:。，,]?\s*")


def _plain_reason(reason):
    return _CASE.sub("", reason, count=1) or reason if _CASE.match(reason) else reason


def results(db) -> dict[tuple[str, str], dict]:
    """The latest screening for each version of an article, as shown. The stored reason stays as written."""
    if not db.execute("PRAGMA table_info(official_screenings)").fetchone():
        return {}
    return {(r["link"], r["material"]): dict({"basis": LISTED}, **dict(
                r, need_more=bool(r["need_more"]), reason=_plain_reason(r["reason"]),
                check_points=json.loads(r["check_points"])))
            for r in db.execute("SELECT * FROM official_screenings ORDER BY id")}


def reading_results(raw, sources, known) -> dict[tuple[str, str], tuple[int, dict]]:
    """The screening in force behind every listing, for the reader. An original has one, however often it is listed."""
    rows = {}
    for article in articles(raw, sources, "").values():
        # Without a day of its own an article was never news, even if an earlier version screened it.
        if article.day and (row := known.get((article.link, article.material))):
            # The saved excerpt can end before the quote, so the reader shows the lead that was screened.
            row = dict(row, lead=article.input["lead"], sections=[_section(s) for s, _ in article.listings])
            for place, (source, key) in enumerate(article.listings):
                rows["official/" + source.id, key] = (place, row)
    return rows


def _insert(db, table, values):
    db.execute(f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join('?' for _ in values)})",
               tuple(values.values()))


def _stamp(model):
    return dict(model=model, prompt_version=VERSION,
                created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def _run(db, rows, client, limit, recheck):
    if recheck:
        if recheck not in rows:
            raise ValueError("这段时间里没有这个编号，请核对编号或用 --since 放宽范围")
        pending = [rows[recheck]]
    else:
        known = results(db)
        pending = [a for a in rows.values() if (a.link, a.material) not in known]
    if not pending:
        return ""
    pending = brief_clients.limited(sorted(pending, key=lambda a: a.day, reverse=True), limit)
    return _judge(db, {a.input["id"]: (a, a.input) for a in pending}, client, LISTED, BATCH, "官网初筛")


def _with_page(lead, body):
    """What stands in for the lead once the page was read. A lead that only the listing has still goes first."""
    if len(body) > WHOLE and "\t" in body:
        # Reserve space for the original prose. Never split a row from its headings.
        parts = body.split("\n\n")
        body = "\n\n".join(p for p in parts if "\t" not in p)
        text, cut = outline(body)
        room = WHOLE - len(text)
        kept = [text] if cut else []
        previous = ""
        for part in parts:
            if "\t" not in part:
                if not cut:
                    kept.append(part)
                previous = part
                continue
            # A table moved to the end of an outline needs its introductory line.
            if cut and previous and "\t" in part.split("\n", 1)[0]:
                part = previous + "\n" + part
            if len(part) + 2 <= room:
                kept.append(part)
                room -= len(part) + 2
        text = "\n\n".join(kept)
    else:
        text, _ = outline(body)
    return text if " ".join(lead.split()) in " ".join(body.split()) else f"{lead}\n\n{text}"


def _reread(directory, db, rows, client, limit, said):
    """Judge the undecided once more with the page itself, as the prompt promises. Each material gets one such look."""
    known = results(db)
    waiting = [a for a in sorted(rows.values(), key=lambda a: a.day, reverse=True)
               if (row := known.get((a.link, a.material))) and row["decision"] == "待核对" and row["basis"] != PAGE]
    waiting = brief_clients.limited(waiting, limit)
    if waiting:
        _pages(directory, db, waiting, client, said, "待核对")


def _read_one(directory, db, rows, client, said, key):
    """A named, already selected article only. Do not enqueue the usual screening or review work."""
    if key not in rows:
        raise ValueError("这段时间里没有这个编号，请核对编号或用 --since 放宽范围")
    article = rows[key]
    result = results(db).get((article.link, article.material))
    if not result or result["decision"] not in DECISIONS[:2]:
        raise ValueError("只能补读当前版本已入选的官网文章，用 --list 查看")
    if result["basis"] == PAGE:
        said.append("当前版本已读过原文，不再请求或调用模型")
        return
    _pages(directory, db, [article], client, said, "指定入选文章")


def _pages(directory, db, waiting, client, said, group):
    hosts = {urlsplit(source.url).hostname for source in catalog.load() if source.rule}
    pages = official_body.collect(directory, waiting, hosts)
    ready, lines = {}, []
    for article in waiting:
        page = pages.get((article.link, article.material), {})
        if page.get("body"):
            ready[article.input["id"]] = article, dict(article.input, lead=_with_page(article.input["lead"], page["body"]))
        else:
            lines.append(f"没读到 {article.input['title']}（{page.get('reason') or '同一网站刚拒绝过访问，先不请求'}）")
    said.append("\n".join([f"补读原文：{group} {len(waiting)} 篇，读到 {len(ready)} 篇", *lines]))
    if ready:
        said.append(_judge(db, ready, client, PAGE, PAGES, "读原文后再判"))


def _judge(db, chosen, client, basis, batch, label):
    """Have the chosen articles judged and store what holds up. Each id maps to its article and what is handed over of it."""
    # Neutral order, so that neighbours are not all from one company or day.
    items = sorted((given for _, given in chosen.values()), key=lambda item: item["id"])
    parts = -(-len(items) // batch)
    tasks = (dict(items=items[n * len(items) // parts:(n + 1) * len(items) // parts]) for n in range(parts))

    def check(task, result):
        validate(task["items"][0], result["items"][0])

    def write(task, result, model):
        # The key includes the exact material read, so a collection in the meantime cannot be mislabelled.
        with db:
            for item, row in zip(task["items"], result["items"], strict=True):
                article, checked = chosen[item["id"]][0], validate(item, row)
                checked["check_points"] = json.dumps(checked["check_points"], ensure_ascii=False)
                del checked["id"]
                _insert(db, "official_screenings",
                        dict(link=article.link, material=article.material, basis=basis, **checked, **_stamp(model)))
        return len(task["items"])

    def record(task, issues, model, attempt):
        with db:
            for item in task["items"]:
                if issue := issues.get(item["id"]):
                    _insert(db, "official_validation_failures", dict(
                        link=chosen[item["id"]][0].link, attempt=attempt, field=getattr(issue, "field", "result"),
                        reason=getattr(issue, "reason", str(issue)), **_stamp(model or " ".join(MODELS[client]))))

    return brief_clients.run_batches(tasks, _reader(client), WORKERS, write, check, label,
                                     defer_invalid=True, on_invalid=record)


def _failures(db, rows, after=0):
    if not db.execute("PRAGMA table_info(official_validation_failures)").fetchone():
        return []
    names = {a.link: a.input for a in rows.values()}
    return [f"{r['created_at']} · {names[r['link']]['title']}（{names[r['link']]['id']}） · {r['model']} "
            f"第 {r['attempt']} 次 · {r['field']} {r['reason']}"
            for r in db.execute("SELECT * FROM official_validation_failures WHERE id>? ORDER BY id", (after,))
            if r["link"] in names]


def _report(db, rows, since, pages):
    known = results(db)
    left = [a for a in rows.values() if known.get((a.link, a.material), {}).get("decision") == "待核对"]
    read = sum(known[a.link, a.material]["basis"] == PAGE for a in left)
    missed = sum(not pages.get((a.link, a.material), {"body": True})["body"] for a in left)
    more = [f"{label} {n} 篇" for label, n in (("读过原文的", read), ("原文没读到的", missed)) if n]
    counts = Counter(known[a.link, a.material]["decision"] if (a.link, a.material) in known else "待初筛"
                     for a in rows.values())
    return (f"{since} 起发布或新发现的官网文章共 {len(rows)} 条，"
            + "，".join(f"{name} {counts[name]}" for name in ("待初筛", *DECISIONS)) + "。"
            + (f"待核对里{'，'.join(more)}。" if more else ""))


def _missing_result(row):
    """An inspection hint, never a screening rule or a reason to fetch a page automatically."""
    if row["basis"] == PAGE or row["decision"] not in DECISIONS[:2]:
        return False
    text = row["summary"]
    if not (re.search(r"测试|实测|评测|对比|基准", text)
            and re.search(r"显存|内存|吞吐|延迟|时延|速度|耗时|响应时间|用时|成本|开销|功耗", text)):
        return False
    return not re.search(r"\d\s*(?:[%％倍万亿]|[毫微纳]?秒|分钟|小时|[GMT]i?B|ms\b|tokens?\b|美元|元)"
                         r"|每秒.{0,10}\d|没有明显|基本不变|变化很小|未(?:公开|披露|提供)", text, re.I)


def _listing(db, rows, since, pages):
    known = results(db)
    groups = defaultdict(list)
    for article in sorted(rows.values(), key=lambda a: a.day, reverse=True):
        if row := known.get((article.link, article.material)):
            groups[row["decision"]].append((article, row))
    lines = [f"# 官网初筛结果 · {since} 起", "", _report(db, rows, since, pages)]
    for decision in DECISIONS:
        if groups[decision]:
            lines.extend(["", f"## {decision}　{len(groups[decision])} 条", ""])
        for article, row in groups[decision]:
            item = article.input
            link = quote(article.url, safe=":/#?&=%+,;@~-._")
            lines.append(f"- [{_safe(row['title_zh'])}]({link})")
            lines.append(f"  - {_safe(item['company'])} · {article.day} · {_safe(item['title'])} · `{item['id']}`")
            lines.extend(f"  - {label}{_safe(row[key])}" for label, key in
                         (("", "summary"), ("适合谁：", "significance"), ("理由：", "reason")) if row[key])
            lines.extend(f"  - 要核对：{_safe(question)}" for question in row["check_points"])
            page = pages.get((article.link, article.material), {})
            if row["basis"] == PAGE:
                lines.append("  - 读过原文后判断")
            elif page and not page["body"]:
                lines.append(f"  - 原文没读到：{_safe(page['reason'])}")
            elif _missing_result(row):
                lines.append(f"  - 提到性能或成本测试，可核对有无结论：`--read-page {item['id']}`")
    return "\n".join(lines)


def execute(directory, *, since=None, client=None, limit=None, recheck=None, stage="both",
            status=False, listing=False, failures=False, read_page=None):
    if read_page is not None and (not read_page or recheck or listing or status or failures or stage != "both"):
        raise ValueError("--read-page 只用于按编号补读一篇已入选文章")
    if stage not in ("screen", "review", "both") or stage != "both" and (status or listing or failures or recheck):
        raise ValueError("--stage 只用于正常初筛或复核，不与查看进度、列清单或重判合用")
    if limit is not None and limit < 1:
        raise ValueError("--limit 必须为正整数")
    today = datetime.now(timezone.utc).date()
    if since and since > today:
        raise ValueError("不能从未来开始")
    start = (since or today - timedelta(days=6)).isoformat()
    with state.read_database(directory) as raw:
        rows, pages = articles(raw, catalog.load(), start), official_body.known(raw)
    if status or listing or failures:
        with judge.screened(directory, create=False) as db:
            if failures:
                history = _failures(db, rows)
                return "\n".join([f"{start} 起的文章校验失败 {len(history)} 次，包含后来已通过的。", *history])
            return (_listing if listing else _report)(db, rows, start, pages)
    with (directory / ".official-review.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("已有官网初筛任务在运行") from exc
        with judge.screened(directory) as db:
            db.executescript(SCHEMA)
            if "basis" not in {column["name"] for column in db.execute("PRAGMA table_info(official_screenings)")}:
                db.execute(f"ALTER TABLE official_screenings ADD COLUMN basis TEXT NOT NULL DEFAULT '{LISTED}'")
            before = db.execute("SELECT coalesce(max(id),0) FROM official_validation_failures").fetchone()[0]
            said, stuck, client = [], False, client or "claude"
            steps = []
            if read_page is not None:
                steps.append(lambda: _read_one(directory, db, rows, client, said, read_page))
            elif stage != "review":
                steps.append(lambda: said.append(_run(db, rows, client, limit, recheck)))
            if read_page is None and stage != "screen":
                steps.append(lambda: _reread(directory, db, {recheck: rows[recheck]} if recheck else rows,
                                             client, limit, said))
            for step in steps:
                try:
                    step()
                except brief_clients.InvalidItems as exc:
                    said.append(str(exc))
                    stuck = True
            with state.read_database(directory) as raw:
                pages = official_body.known(raw)
            problems = _failures(db, rows, before)
            if problems:
                problems.insert(0, f"本次校验失败 {len(problems)} 次，含补跑后通过的")
            report = "\n".join(filter(None, [*said, *problems, _report(db, rows, start, pages)]))
            if stuck:
                raise brief_clients.InvalidItems(report)
            return report
