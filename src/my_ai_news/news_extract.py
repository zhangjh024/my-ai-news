"""Compare two readings of the same public HTML. Only the site reader supplies the article body."""

from dataclasses import dataclass
import hashlib
import json
import re
import shutil
import subprocess
import unicodedata

from . import article
from .catalog import ROOT

SCRIPT = ROOT / "scripts/webxtract/extract.mjs"
SCHEMA = """
CREATE TABLE IF NOT EXISTS news_extraction_reviews (
    key TEXT PRIMARY KEY REFERENCES news_articles(key),
    version TEXT NOT NULL UNIQUE,
    reason TEXT NOT NULL,
    alternative TEXT NOT NULL,
    review TEXT NOT NULL DEFAULT ''
);
"""


@dataclass(frozen=True)
class Comparison:
    reason: str
    alternative: str


def _run(batch):
    node = shutil.which("node")
    if not node or not (SCRIPT.parent / "node_modules/webxtract/dist/index.js").is_file():
        raise RuntimeError("缺少 Node.js 或 webxtract，按 README 安装")
    pages = [dict(url=r.key, html=article.decode(r.page)) for r in batch]
    proc = subprocess.run([node, str(SCRIPT)], input=json.dumps(pages, ensure_ascii=False).encode(),
                          capture_output=True, timeout=30, check=True)
    rows = json.loads(proc.stdout)
    if not isinstance(rows, list) or len(rows) != len(batch):
        raise ValueError("结果条数不符")
    return rows


def _tokens(text):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold().replace("’", "").replace("'", ""))


def _headline(page, title, candidate):
    """Use the actual heading, not a generated title. Disambiguate pages with multiple H1s."""
    doc = article._visible(article._news_page(page))
    headings = [article._text(h) for h in doc.xpath("//h1")]
    headings = list(dict.fromkeys(h for h in headings if h and len(h) < 400 and not h.startswith("Go to /")))
    for source in (candidate, title):
        if source:
            for heading in headings:
                if _tokens(heading) == _tokens(source):
                    return heading
    if len(headings) == 1 and len(headings[0]) >= 15:
        return headings[0]
    return title


def _phrases(text):
    words = _tokens(text)
    return set(zip(*(words[i:] for i in range(5))))


def _compare(record, row):
    # Missing blocks in either direction matter. Headers, a few captions and short
    # snippets alone should not trigger a second review or promote a teaser.
    first, other = _phrases(record.body), _phrases(row["body"])
    shared = len(first & other)
    if len(first) - shared >= 40 and shared < 0.8 * len(first):
        reason = "webxtract 缺少原提取结果的大片段"
    elif row["isArticle"] and len(other) - shared >= 80 and shared < 0.7 * len(other):
        reason = "webxtract 多出大片段，需排除作者介绍、推荐等"
    else:
        return Comparison("", "")
    return Comparison(reason, row["body"])


def _version(record, alternative):
    return hashlib.sha256(json.dumps([record.key, record.body, alternative],
                                     ensure_ascii=False).encode()).hexdigest()


def compare(records, *, strict=False):
    """Run once per small batch, never request the page again or replace its date, links or access level."""
    pages = [r for r in records if r.page]
    failed, error = 0, ""
    for start in range(0, len(pages), 12):
        batch = pages[start:start + 12]
        try:
            rows = _run(batch)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            if strict:
                raise ValueError("webxtract 不可用，已取消导入") from exc
            failed += len(pages) - start
            error = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
            break
        for record, row in zip(batch, rows):
            if (not isinstance(row, dict) or row.get("url") != record.key or row.get("error")
                    or not isinstance(row.get("body"), str) or not isinstance(row.get("title"), str)
                    or type(row.get("isArticle")) is not bool):
                if strict:
                    raise ValueError(f"webxtract 未返回有效结果：{record.key}")
                failed += 1
                continue
            record.title = _headline(record.page, record.title, row["title"])
            record.comparison = _compare(record, row)
    return f"webxtract 有 {failed} 篇未能对照，保留原提取结果。{error}" if failed else ""


def save(db, record):
    """Only retain a second text for discrepancies. Replaying identical inputs preserves the review."""
    check = record.comparison
    if check is None:
        if record.page:
            old = db.execute("SELECT version, alternative FROM news_extraction_reviews WHERE key=?",
                             (record.key,)).fetchone()
            if old and _version(record, old[1]) != old[0]:
                db.execute("DELETE FROM news_extraction_reviews WHERE key=?", (record.key,))
        return
    if not check.reason:
        db.execute("DELETE FROM news_extraction_reviews WHERE key=?", (record.key,))
        return
    digest = _version(record, check.alternative)
    db.execute("""
        INSERT INTO news_extraction_reviews(key, version, reason, alternative) VALUES (?,?,?,?)
        ON CONFLICT(key) DO UPDATE SET version=excluded.version, reason=excluded.reason,
            alternative=excluded.alternative, review=''
        WHERE news_extraction_reviews.version != excluded.version
    """, (record.key, digest, check.reason, check.alternative))


def pending(db, sites):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='news_extraction_reviews'").fetchone():
        return []
    allowed = {s.id for s in sites}
    return [dict(row) for row in db.execute("""
        SELECT a.site, a.url, a.title, a.level, a.body, r.alternative, r.reason, r.version
        FROM news_extraction_reviews r JOIN news_articles a USING(key)
        WHERE r.review='' ORDER BY a.site,a.key
    """) if row["site"] in allowed]


def confirm(db, version, reason):
    if not reason.strip():
        raise ValueError("请写明核对依据")
    if db.execute("UPDATE news_extraction_reviews SET review=? WHERE version=? AND review=''",
                  (reason.strip(), version)).rowcount != 1:
        raise ValueError("未找到此版本的待核对记录，请重新查看差异")
