"""News V2. The reader identifies sources by position, never by writing a URL."""

from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from urllib.parse import urlsplit

from . import article, brief_clients, judge, state
from .http import CollectionError
from .paper_prompts import TEXT, _array, _object

PROMPT = judge.DOC.parent / "sources/news/screening-v2.txt"
DECISIONS = ("重点关注", "普通收录", "略过")
MODELS = {"codex": ("gpt-6-luna", "high"), "claude": ("claude-sonnet-5-6", "high")}
ROW = _object(id=TEXT, quote=TEXT, reason=TEXT, decision=dict(TEXT, enum=list(DECISIONS)),
              title_zh=TEXT, what=TEXT, role=dict(TEXT, enum=[*judge.ROLES, ""]), subjects=_array(TEXT),
              facts=_array(_object(fact=TEXT, quote=TEXT)), source_indices=_array({"type": "integer"}),
              need_more={"type": "boolean"}, check_points=_array(TEXT))
SCHEMA = _object(items=_array(ROW))
TABLES = """
CREATE TABLE IF NOT EXISTS news_analysis (
    judgment_id INTEGER PRIMARY KEY REFERENCES judgments(id),
    decision TEXT NOT NULL,
    quote TEXT NOT NULL,
    check_points TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS news_validation_errors (
    at TEXT NOT NULL, item_id TEXT NOT NULL, material TEXT NOT NULL,
    standard TEXT NOT NULL, model TEXT, attempt INTEGER NOT NULL, reason TEXT NOT NULL
);
"""


def instructions():
    text = PROMPT.read_text(encoding="utf-8").rstrip()
    if text.count("{{items}}") != 1 or not text.endswith("{{items}}"):
        raise ValueError("新闻 V2 提示词末尾需要唯一的 {{items}}")
    return text.removesuffix("{{items}}")


def codex_schema():
    """Apply the V2 decision rules while decoding, before spending a retry."""
    cases = []
    for decisions, more in ((["重点关注", "普通收录"], True), (["普通收录"], False), (["略过"], False)):
        fields = dict(ROW["properties"])
        fields["decision"] = dict(TEXT, enum=decisions)
        fields["need_more"] = dict(type="boolean", enum=[more])
        fields["check_points"] = dict(_array(TEXT), minItems=int(more), maxItems=3 if more else 0)
        fields["what"] = dict(TEXT, enum=[""]) if decisions == ["略过"] else dict(TEXT, minLength=1, maxLength=200)
        cases.append(_object(**fields))
    return _object(items=_array({"anyOf": cases}))


def reader(client):
    rules = instructions()
    if client == "local":
        path = brief_clients.local_reader("news")
        if not path:
            raise ValueError("未安装 ~/.config/my-ai-news/briefs/news，未调用其他客户端")

        def local(task):
            return brief_clients.local(path, dict(task, kind="screen", instructions=rules, schema=SCHEMA), timeout=1200)
        return local
    model, effort = MODELS[client]
    call = brief_clients.claude if client == "claude" else brief_clients.codex
    schema = codex_schema() if client == "codex" else SCHEMA

    def read(task):
        prompt = rules + json.dumps(task["items"], ensure_ascii=False, indent=1)
        try:
            return call(prompt, model, effort, output_schema=schema, timeout=1200), f"{model} {effort}", {}
        except CollectionError as exc:
            raise brief_clients.InvalidOutput("result", str(exc)) from exc
    return read


def _key(url):
    """Validate without visiting the link. Keep the original URL, normalize only for comparisons."""
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 or c in '<>"\\' for c in url):
        return None
    try:
        ref = urlsplit(url)
        if (not ref.hostname or ref.scheme not in ("http", "https") or ref.username is not None
                or ref.port == 0 or ref.hostname.strip(".") == ""):
            return None
        port = ref.port or (443 if ref.scheme == "https" else 80)
    except ValueError:
        return None
    return ref.hostname, port, ref.path.rstrip("/"), ref.query


def record(item):
    data = item.record()
    # Self is linked through the snapshot, never a candidate for a report citing somebody else.
    raw = data.pop("url")
    original = article.article_key(raw) if _key(raw) else None
    seen = set()
    data["links"] = []
    for link in item.links:
        key = _key(link)
        if key and key not in seen and article.article_key(link) != original:
            seen.add(key)
            data["links"].append(link)
    return data


def _sources(item, data, role, indices):
    if not _key(item.url):
        raise ValueError("采集记录中的原文地址无效")
    links = data["links"]
    if (not isinstance(indices, list) or len(indices) > 5
            or any(type(n) is not int or not 1 <= n <= len(links) for n in indices)
            or len(set(indices)) != len(indices)):
        raise ValueError("source_indices 含重复或无效的本条外链编号")
    if role in ("一手", "") and indices:
        raise ValueError("一手或空角色不能选择其他出处")
    return [item.url] if role == "一手" else [links[n - 1] for n in indices]


# Some syndicated copies insert zero-width layout marks next to spaces.
# Map a model's visible span back to the *original* text before strict validation.
def _restore_spans(item, row):
    sources = []
    for original in (item.title, item.text):
        hidden = {i for m in article.SPACE_MARK.finditer(original) for i in range(*m.span())}
        if hidden:
            positions = [i for i in range(len(original)) if i not in hidden]
            sources.append((original, "".join(original[i] for i in positions), positions))
    if not sources:
        return row

    def restore(text):
        if not isinstance(text, str) or not text or text in item.title or text in item.text:
            return text
        for original, visible, positions in sources:
            start = visible.find(text)
            if start >= 0:
                return original[positions[start]:positions[start + len(text) - 1] + 1]
        return text

    restored = dict(row, quote=restore(row["quote"]))
    if isinstance(row["subjects"], list):
        restored["subjects"] = [restore(s) for s in row["subjects"]]
    if isinstance(row["facts"], list):
        restored["facts"] = [dict(f, quote=restore(f["quote"])) if isinstance(f, dict) and "quote" in f else f
                             for f in row["facts"]]
    return restored


def check(item, data, row):
    if set(row) != set(ROW["properties"]) or row["id"] != item.id or not isinstance(row["title_zh"], str):
        raise ValueError("新闻 V2 编号或字段与约定不符")
    decision, need = row["decision"], row["need_more"]
    if (decision not in DECISIONS or type(need) is not bool or (decision == "重点关注" and not need)
            or (decision == "略过" and (need or row["what"] != ""))):
        raise ValueError("新闻分档、介绍与补读标记不符")
    questions = judge._words(row["check_points"], 3, 300, "check_points")
    if bool(questions) != need:
        raise ValueError("需要补读时必须给出 1～3 个问题，其他情况留空")
    points = _sources(item, data, row["role"], row["source_indices"])
    row = _restore_spans(item, row)
    # V/O are compatibility labels. Only the three news decisions govern selection and rereading.
    common = {k: v for k, v in row.items() if k not in ("decision", "check_points", "source_indices")}
    common.update(label="O" if decision == "略过" else "V", points_to=[])
    result = judge._check(common, {item.id: dict(data, url="", links=[])}, allow_blank_role=True)
    for part in [row, *row["facts"]]:
        quote = part["quote"]
        if quote not in item.title and quote not in item.text:
            raise ValueError(f"引文不在标题或材料的连续原文中：{quote[:40]}")
    for fact, original in zip(result["facts"], row["facts"], strict=True):
        fact["quote"] = original["quote"]
    return dict(result, decision=decision, quote=row["quote"], points_to=points, check_points=questions)


def store(db, item, checked, model, stamp):
    key = judge._store(db, judge._snapshot(item), judge.NEWS_STANDARD, "model", model, stamp, None, checked)
    db.execute("""INSERT INTO news_analysis VALUES (?, ?, ?, ?)
                  ON CONFLICT(judgment_id) DO UPDATE SET decision=excluded.decision,
                  quote=excluded.quote, check_points=excluded.check_points""",
               (key, checked["decision"], checked["quote"], json.dumps(checked["check_points"], ensure_ascii=False)))


def articles(raw, start, end, sites=None, *, also=()):
    """What is waiting to be screened. An article whose page is still to be read waits for it."""
    feeds = {"news/" + site for site in sites or ()}
    # Techmeme clusters are saved under the actual publisher, including articles also found by RSS.
    aggregated = set()
    if "news/techmeme" in feeds and raw.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='news_articles'").fetchone():
        aggregated = {r["key"] for r in raw.execute(
            "SELECT key FROM news_articles WHERE via='Techmeme' OR json_type(related,'$.techmeme')='object'")}
    rows = (judge.materials(raw, [], start, end, ["news"], also=also, ready=True)
            if not feeds or "news/the-verge" in feeds else judge._news(raw, start, end, also=also, ready=True))
    return [item for item in rows if not feeds or item.feed in feeds or item.uid in aggregated]


def status(directory, since=None, sites=None):
    start, end = judge._window(datetime.now(timezone.utc), since)
    with state.read_database(directory) as raw, judge.screened(directory, create=False) as db:
        rows, known = articles(raw, start, end, sites), judge._known(db)
    counts = Counter()
    for item in rows:
        row, stale = judge.current(known, item, judge.NEWS_STANDARD)
        if not judge._settled(row, stale):
            counts["待筛"] += 1
        elif row["source"] == "human":
            counts["人工"] += 1
        else:
            counts[row["news_decision"]] += 1
            counts["需补读"] += row["need_more"]
    names = (*DECISIONS, "需补读", "人工", "待筛")
    return (f"新闻 V2，{start} 至 {end} UTC，共 {len(rows)} 条。\n"
            + "，".join(f"{name} {counts[name]}" for name in names)
            + "\n提示词 SHA256 " + sha256(instructions().encode()).hexdigest())
