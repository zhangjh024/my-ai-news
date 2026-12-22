"""Local, atomic digests. A preview never consumes a change."""

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from html import escape
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile
from urllib.parse import quote

from .catalog import RETIRED_LOGS, Source
from .items import Item, clean


def _safe(value: str) -> str:
    return re.sub(r"([\\\[\]_*!|\x60~])", r"\\\1", escape(clean(value), quote=False))


def _elapsed(now: datetime, observed: str) -> timedelta:
    return now.astimezone(timezone.utc) - datetime.fromisoformat(observed).astimezone(timezone.utc)


def _published_day(value: str) -> str:
    """Only full dates or timestamps normalized by the reader can identify a day."""
    if not re.match(r"^\d{4}-\d{2}-\d{2}(?:T|$)", value or ""):
        return ""
    try:
        return datetime.fromisoformat(value).date().isoformat()
    except ValueError:
        return ""


def _model_coverage(db: sqlite3.Connection, source: Source, now: datetime, *, gaps_only=False) -> str:
    if source.rule != "prompts":
        return ""
    last = db.execute("""
        SELECT anchors FROM runs WHERE source=? AND status IN ('baseline','ok','partial')
        ORDER BY id DESC LIMIT 1
    """, (source.id,)).fetchone()
    if not last or not last["anchors"]:
        return ""
    # The current queue includes unvisited models with pending: or new:
    # prefixes. They count towards the total, never as completed visits.
    queue = {key.removeprefix("retry:") for key in json.loads(last["anchors"])}
    rows = db.execute("SELECT link, last_seen FROM entries WHERE source=?", (source.id,))
    recent = {link.partition("#")[0] for link, seen in rows
              if timedelta(0) <= _elapsed(now, seen) <= timedelta(days=1)}
    checked = len(queue & recent)
    if not queue or (gaps_only and checked == len(queue)):
        return ""
    return f"近 24 小时核对模型页 {checked} / {len(queue)}"


def status(db: sqlite3.Connection, sources: list[Source], now: datetime | None = None) -> str:
    """Summarize source health independently of the delivery checkpoint."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    rows = db.execute("""
        WITH history AS (
            SELECT source, max(id) AS attempt,
                   max(CASE WHEN status IN ('baseline','ok') THEN id END) AS good
            FROM runs GROUP BY source
        )
        SELECT a.source, a.observed, a.status, a.note, g.observed AS success,
               g.scanned, g.filtered, g.duplicates, g.accepted
        FROM history h JOIN runs a ON a.id=h.attempt LEFT JOIN runs g ON g.id=h.good
    """)
    attempts = {row["source"]: row for row in rows}
    totals = defaultdict(int)
    dated = defaultdict(int)
    latest = {}
    missing = defaultdict(Counter)
    for sid, value, review, updated in db.execute("""
        SELECT source, json_extract(item,'$.published'), json_extract(item,'$.review'), json_extract(item,'$.updated')
        FROM entries WHERE eligible_news(source,item)
    """):
        totals[sid] += 1
        if review:
            missing[sid]["待核对"] += 1
        elif day := _published_day(value):
            dated[sid] += 1
            latest[sid] = max(latest.get(sid, ""), day)
        elif value:
            missing[sid]["发布日期不完整或无法解析"] += 1
        elif updated:
            missing[sid]["仅有更新时间"] += 1
        else:
            missing[sid]["未取得日期"] += 1

    def stamp(value):
        if not value:
            return "—"
        return datetime.fromisoformat(value).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M")

    states = {"baseline": "基线", "ok": "成功", "error": "失败", "partial": "部分失败", "running": "尚未完成"}
    active = [s for s in sources if s.rule]
    good = sum(s.id in attempts and attempts[s.id]["status"] in ("baseline", "ok") for s in active)
    ages = {s.id: _elapsed(now, attempts[s.id]["success"]) for s in active
            if s.id in attempts and attempts[s.id]["success"]}
    recent = sum(timedelta(0) <= age <= timedelta(days=1) for age in ages.values())
    scanned, filtered, duplicates, accepted = (
        sum(attempts[sid][field] for sid in ages)
        for field in ("scanned", "filtered", "duplicates", "accepted")
    )
    lines = ["# 官网采集状态", "",
             f"截至 {now:%Y-%m-%d %H:%M} UTC，过去 24 小时内有成功记录 **{recent} / {len(active)}**。",
             f"最近一次检查成功 **{good} / {len(active)}**，尚未接入 {len(sources) - len(active)} 个。",
             f"各来源上次成功采集合计解析 {scanned} 条，筛掉 {filtered} 条，"
             f"合并重复 {duplicates} 条，保留 {accepted} 条。按来源分别计数，未跨来源去重。",
             "", "采集时间按 UTC 显示。保留数取自上次成功采集。日期覆盖为库中有完整发布日期的条数与总条数，"
             "不计待核对和仅给出更新时间的条目。最晚日期只代表库中所见，无法据此断定停更。",
             "", "| 来源 | 状态 | 上次尝试 | 上次成功 | 保留数 | 最晚发布日期 | 日期覆盖 | 说明 |",
             "|---|---|---|---|---:|---|---:|---|"]
    for source in sources:
        sid = source.id
        row = attempts.get(sid)
        state = states.get(row["status"], "未知") if row else "未采集"
        if sid in ages and ages[sid] > timedelta(days=1):
            state += "（距上次成功超过 24 小时）"
        elif sid in ages and ages[sid] < timedelta(0):
            state += "（成功时间在未来，请核对时钟）"
        note = source.deferred or (row["note"] if row else "")
        coverage = _model_coverage(db, source, now)
        dates = "，".join(f"{reason} {n} 条" for reason, n in missing[sid].items())
        selection = ""
        if sid in ages and (row["filtered"] or row["duplicates"]):
            selection = (f"上次成功解析 {row['scanned']} 条，筛掉 {row['filtered']} 条，"
                         f"合并重复 {row['duplicates']} 条")
        cells = [source.label, state if source.rule else "未接入",
                 stamp(row["observed"]) if row else "—", stamp(row["success"]) if row else "—",
                 str(row["accepted"]) if row and row["success"] else "—",
                 latest.get(sid, "—"), f"{dated[sid]}/{totals[sid]}" if totals[sid] else "—",
                 "；".join(filter(None, (note, coverage, selection, dates)))]
        lines.append("| " + " | ".join(map(_safe, cells)) + " |")
    return "\n".join(lines) + "\n"


def _lead(item):
    if item["summary"] and item["summary"] not in (item["title"], *item["tags"]):
        return item["summary"]
    return item.get("article_lead", "")


def _full_lead(item):
    """For screening. Existing judgments identify their material by _lead, which must not change."""
    return item.get("full_lead") or _lead(item)


def _only_tags(item, previous):
    # Records from before 2026-12-22 have no full lead, and it is not compared for revisions.
    return (previous is not None and set(previous["tags"]) != set(item["tags"])
            and dict(previous, tags=item["tags"], full_lead="") == dict(item, full_lead=""))


def _story(item: dict, labels: list[str], source: Source | None, previous: dict | None = None) -> list[str]:
    url = source.reader_url(item["url"]) if source else item["url"]
    link = quote(url, safe=":/#?&=%+,;@~-._")
    when = item["published"] or ("更新于 " + item["updated"] if item.get("updated") else "日期未知")
    if item.get("first_seen"):
        when += " · 本机首次发现 " + item["first_seen"]
    meta = " · ".join(filter(None, [*labels, when, *item["tags"]]))
    lines = [f"- [{_safe(item['title'])}]({link})", f"  - {_safe(meta)}"]
    if item.get("reverted"):
        lines.append("  - 本期曾有改动，采集到的内容已恢复到本期首次修订前的版本。")
    elif previous and previous["title"] != item["title"]:
        lines.append(f"  - 原标题为「{_safe(previous['title'])}」")
    elif _only_tags(item, previous):
        old = _safe("、".join(previous["tags"]))
        prior = f"原分类为「{old}」" if old else "此前未标分类"
        lines.append(f"  - 采集到的字段中，只有分类变化。{prior}。")
    if (previous and previous.get("reference_hash") and item.get("reference_hash")
            and previous["reference_hash"] != item["reference_hash"]):
        lines.append("  - 页面中的引用链接有变化，链接指向的文件内容未核对。")
    if (previous and item["summary"] and
            previous.get("content_hash") and item.get("content_hash") and
            previous["content_hash"] != item["content_hash"] and
            previous["summary"] == item["summary"] and previous["title"] == item["title"] and
            sorted(previous["tags"]) == sorted(item["tags"])):
        lines.append("  - 摘录未变，完整内容有修改，请打开原文核对。")
    if lead := _lead(item):
        lines.append(f"  - {_safe(lead)}")
    return lines


def _verified_articles(db, catalog):
    """A proof is usable only while both original records and their dates still agree."""
    if not ({"deepmind-news", "cursor-blog"} & catalog.keys()):
        return {}
    tables = {r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE name IN ('verified_articles','verified_google_articles')")}
    if not tables:
        return {}
    table = "verified_articles" if "verified_articles" in tables else "verified_google_articles"
    rows = db.execute(f"""
        SELECT v.origin, v.target, v.title, v.day, d.source AS origin_source, g.source,
               json_extract(g.item,'$.url') AS url
        FROM {table} v
        JOIN entries d ON d.link=v.origin
        JOIN entries g ON g.link=v.target
        WHERE ((d.source='deepmind-news' AND g.source IN ('google-innovation','google-ai'))
            OR (d.source='cursor-blog' AND g.source='spacexsi-news' AND json_extract(g.item,'$.title')=v.title))
          AND json_extract(d.item,'$.title')=v.title
          AND substr(json_extract(d.item,'$.published'),1,10)=v.day
          AND substr(json_extract(g.item,'$.published'),1,10)=v.day
          AND eligible_news(d.source,d.item) AND eligible_news(g.source,g.item)
          AND NOT json_extract(d.item,'$.review') AND NOT json_extract(g.item,'$.review')
    """)
    return {link: row for row in rows if row["source"] in catalog and row["origin_source"] in catalog
            for link in (row["origin"], row["target"])}


def _story_link(link, verified):
    return verified[link]["target"] if link in verified else link


def _reported_partner(db, link, proof, through):
    """A late verification may connect a pending new listing to an earlier edition."""
    from .state import reported_article

    partner = proof["target"] if link == proof["origin"] else proof["origin"]
    return reported_article(db, partner, proof["day"], through)


def _original(item, link, verified):
    if link in verified:
        proof = verified[link]
        # A feed's posting time may differ from the article's. Only the day was verified.
        return dict(item, title=proof["title"], url=proof["url"], published=proof["day"])
    return item


def _listings(db, link, verified):
    origin = verified[link]["origin"] if link in verified else None
    return db.execute("""
        SELECT source, item FROM entries
        WHERE link IN (?,?) AND eligible_news(source,item) ORDER BY source
    """, (link, origin)).fetchall()


def _combined(item, link, verified, rows):
    """Combine only compatible metadata for display. Never change revision comparisons."""
    item = _original(item, link, verified)
    day = _published_day(item["published"])
    if len(rows) < 2 or not day or item.get("review"):
        return item
    tags = dict.fromkeys(item["tags"])
    leads = set()
    for row in rows:
        other = json.loads(row["item"])
        if other.get("review") or _published_day(other["published"]) != day:
            continue
        if other["title"] == item["title"]:
            if lead := _lead(other):
                leads.add(lead)
        elif link not in verified or row["source"] != verified[link]["source"]:
            continue
        tags.update(dict.fromkeys(other["tags"]))
    if not _lead(item) and len(leads) == 1:
        item = dict(item, article_lead=next(iter(leads)))
    return dict(item, tags=list(tags))


def published_on(db: sqlite3.Connection, sources: list[Source], day: date) -> str:
    """Inspect the current archive without creating a delivery checkpoint."""
    selected = day.isoformat()
    rows = db.execute("""
        SELECT link, source, item, json_extract(item,'$.published') AS published FROM entries
        WHERE substr(json_extract(item,'$.published'),1,10)=?
          AND NOT json_extract(item,'$.review')
          AND eligible_news(source,item)
        ORDER BY json_extract(item,'$.published') DESC, source, rowid
    """, (selected,))
    catalog = {s.id: s for s in sources}
    verified = _verified_articles(db, catalog)
    stories = defaultdict(list)
    for row in rows:
        if _published_day(row["published"]) != selected:
            continue
        link = _story_link(row["link"], verified)
        stories[link].append(row)
    companies = defaultdict(list)
    for link, listings in stories.items():
        bylines = [r["source"] for r in listings]
        first = catalog.get(bylines[0])
        labels = []
        for sid in dict.fromkeys(bylines):
            source = catalog.get(sid)
            if source and first and source.company == first.company:
                labels.append(source.name)
            else:
                labels.append(source.label if source else sid)
        item = _combined(json.loads(listings[0]["item"]), link, verified, listings)
        companies[first.company if first else "其他"].extend(_story(item, labels, first))
    lines = [f"# AI 官网发布回看 · {selected}", "",
             f"本地记录中有 **{len(stories)}** 条标注了这一天的发布日期。"
             "按当前库回看，不能代表当天实际收到的消息或全部发布。",
             "", "带时区的发布时间按 UTC 取日。日期不完整、只有更新时间或待核对的内容不计入。"]
    for company, stories_in_group in companies.items():
        lines.extend(["", "## " + _safe(company), "", *stories_in_group])
    return "\n".join(lines) + "\n"


def _publication_dates(db):
    """A second listing is evidence only for an identical title and original."""
    rows = db.execute("""
        SELECT u.link, json_extract(u.item,'$.title') AS title, min(d.source) AS origin,
               min(json_extract(d.item,'$.published')) AS published
        FROM entries u JOIN entries d ON u.link=d.link AND u.source != d.source
        WHERE length(json_extract(u.item,'$.published')) IN (0, 4, 7)
          AND json_extract(d.item,'$.published')!=''
          AND NOT coalesce(json_extract(u.item,'$.review'), 0)
          AND NOT coalesce(json_extract(d.item,'$.review'), 0)
          AND json_extract(u.item,'$.title')=json_extract(d.item,'$.title')
          AND eligible_news(u.source,u.item) AND eligible_news(d.source,d.item)
        GROUP BY u.link, json_extract(u.item,'$.title')
        HAVING count(DISTINCT json_extract(d.item,'$.published'))=1
    """)
    return {(r["link"], r["title"]): (r["published"], r["origin"])
            for r in rows if _published_day(r["published"])}


def _display_item(row, dates):
    item = json.loads(row["item"])
    known = item["published"]
    match = dates.get((row["link"], item["title"]))
    if match and not item.get("review") and (not known or (
            len(known) in (4, 7) and match[0].startswith(known + "-"))):
        item["published"], item["date_source"] = match
    return item


def _baseline_preview(db, baseline, labels, stories, dates, catalog, verified):
    previews, empty = {}, []
    for sid in baseline:
        rows = db.execute("""
            SELECT link, item
            FROM entries WHERE source=? AND eligible_news(source,item) ORDER BY rowid
        """, (sid,)).fetchall()
        if not rows:
            empty.append(f"- {_safe(labels.get(sid, sid))} · 筛选后没有条目")
            continue
        candidates = [(_display_item(row, dates), link) for row in rows
                      if (link := _story_link(row["link"], verified)) not in stories]
        if not candidates:
            continue
        # A partial date like "November 19" cannot be sorted against a prior year.
        if all(not i["published"] or re.match(r"^\d{4}\b", i["published"]) for i, _ in candidates):
            item, link = max(candidates, key=lambda pair: pair[0]["published"])
        else:
            item, link = candidates[0]
        if link not in previews:
            previews[link] = _combined(item, link, verified, _listings(db, link, verified)), [], catalog.get(sid)
        _, bylines, _ = previews[link]
        bylines.append(labels.get(sid, sid))
        if link in verified:
            bylines.extend([labels[verified[link][key]] for key in ("origin_source", "source")])
    lines = []
    for item, bylines, source in previews.values():
        if origin := item.get("date_source"):
            bylines.append(labels.get(origin, origin))
        lines.extend(_story(item, list(dict.fromkeys(bylines)), source))
    return lines + empty


def _collection_gaps(db: sqlite3.Connection, rows, after: int) -> set[str]:
    # Sleep and skipped invocations leave no error row. Include the last success
    # before the report boundary, then inspect every consecutive pair in order.
    previous = dict(db.execute("""
        SELECT source, observed FROM runs WHERE id IN (
            SELECT max(id) FROM runs WHERE id<=? AND status IN ('ok','baseline') GROUP BY source
        )
    """, (after,)))
    gaps = set()
    for row in rows:
        if row["status"] in ("ok", "baseline"):
            sid, observed = row["source"], row["observed"]
            if sid in previous and _elapsed(datetime.fromisoformat(observed), previous[sid]) > timedelta(days=1):
                gaps.add(sid)
            previous[sid] = observed
    return gaps


def render(db: sqlite3.Connection, sources: list[Source], now: datetime, *,
           edition: date | None = None, verified_draft: sqlite3.Row | None = None,
           schedule_note: str = "") -> str:
    last = db.execute("SELECT * FROM reports ORDER BY through_run DESC, written DESC LIMIT 1").fetchone()
    if verified_draft is not None and (last is None or (
            verified_draft["through_run"], verified_draft["written"]) > (last["through_run"], last["written"])):
        last = verified_draft
    after = last["through_run"] if last else 0
    catalog = {s.id: s for s in sources}
    labels = {s.id: s.label for s in sources}
    rows = [r for r in db.execute("SELECT * FROM runs WHERE id>? ORDER BY id", (after,))
            if r["source"] not in RETIRED_LOGS]
    # Configuration can change between collection and publication. Use the
    # current scope for coverage, but keep changes observed under the old one.
    active = {s.id for s in sources if s.rule}
    current = [r for r in rows if r["source"] in active]
    inactive = {r["source"] for r in rows} - active
    latest = {r["source"]: r for r in current}
    failures = [r for r in latest.values() if r["status"] in ("error", "partial")]
    running = [r for r in latest.values() if r["status"] == "running"]
    stale = [labels.get(sid, sid) for sid, r in latest.items()
             if r["status"] in ("baseline", "ok") and _elapsed(now, r["observed"]) > timedelta(days=1)]
    future = [labels.get(sid, sid) for sid, r in latest.items() if _elapsed(now, r["observed"]) < timedelta(0)]
    gaps = _collection_gaps(db, current, after)
    checked = len(latest) - len(failures) - len(running)
    pending = [s.label + (f"（{s.deferred}）" if s.deferred else "") for s in sources if not s.rule]
    missed = [s.label for s in sources if s.rule and s.id not in latest]
    baseline = [r["source"] for r in rows if r["status"] == "baseline"]
    notes = [r for r in latest.values() if r["status"] in ("baseline", "ok") and r["note"]]
    empty = [r for r in latest.values() if r["status"] in ("baseline", "ok")
             and r["filtered"] and r["filtered"] == r["scanned"]]
    partial = [(s.label, info) for s in sources
               if (info := _model_coverage(db, s, now, gaps_only=True))]
    # A failure may have been the final observation in an earlier edition.
    failed = {r["source"] for r in rows if r["status"] in ("error", "partial")}
    if after:
        failed.update(r[0] for r in db.execute("""
            SELECT source FROM runs WHERE status IN ('error','partial')
              AND id IN (SELECT max(id) FROM runs WHERE id<=? GROUP BY source)
        """, (after,)))
    recovered = {sid for sid, r in latest.items()
                 if sid in failed and r["status"] in ("baseline", "ok")}

    # A corrected URL or date alone doesn't trigger a revision. Use live metadata
    # for pending items without modifying the history or an already saved report.
    events = {}
    verified = _verified_articles(db, catalog)
    for row in db.execute("""
        SELECT c.run, c.source, c.key, c.kind, e.first_seen,
               CASE WHEN c.previous IS NOT NULL AND eligible_news(c.source,c.previous)
                    THEN c.previous END AS previous, e.fingerprint,
               coalesce(e.link, c.link) AS link, coalesce(e.item, c.item) AS item
        FROM changes c LEFT JOIN entries e ON e.source=c.source AND e.key=c.key
        WHERE c.run>? AND eligible_news(c.source,c.item)
          AND (e.item IS NULL OR eligible_news(e.source,e.item))
        ORDER BY c.run, c.rowid
    """, (after,)):
        # Leave both observations intact. A withdrawn proof must restore the
        # pending item, and any subsequent edits still belong in this edition.
        if (after and row["kind"] == "new" and row["link"] in verified
                and _reported_partner(db, row["link"], verified[row["link"]], after)):
            continue
        key = (row["source"], row["key"])
        first = events.get(key, (row, row))[0]
        events[key] = first, row
    # Keep the initial kind, but take the most recent actual edit across listings.
    # Dict order reflects the first observation of each key, not its last edit.
    stories = {}
    for first, row in events.values():
        link = _story_link(row["link"], verified)
        original, latest = stories.get(link, (first, row))
        if row["run"] > latest["run"]:
            latest = row
        stories[link] = original, latest
    groups = defaultdict(list)
    dates = _publication_dates(db) if stories or baseline else {}
    for link, (first, row) in stories.items():
        others = _listings(db, link, verified)
        bylines = list(dict.fromkeys([first["source"], *(r["source"] for r in others)]))
        item = _display_item(row, dates)
        if first["kind"] == "new":
            item = _combined(item, link, verified, others)
        elif first["kind"] == "review":
            item["first_seen"] = first["first_seen"]
        # An article can have different titles and excerpts on two listings.
        # Compare against the same listing before its first edit this period.
        initial, _ = events[row["source"], row["key"]]
        previous = initial["previous"] if first["previous"] else None
        old = json.loads(previous) if previous else None
        if old and initial["run"] != row["run"] and Item.from_record(old).fingerprint == row["fingerprint"]:
            item["reverted"] = True
        groups[first["kind"]].append((row["source"], item, bylines, old))

    day = (edition or now.date()).isoformat()
    since = f"自上次出报（{last['written']}）以来" if last else "自开始采集以来"
    in_progress = f"尚未完成 {len(running)} 个，" if running else ""
    retagged = sum(_only_tags(item, old) for _, item, _, old in groups["revised"])
    detail = f"修订中有 **{retagged}** 条只观察到分类变化。" if retagged else ""
    lines = [f"# AI 官网日报 · {day}", "",
             f"{since}，新增 **{len(groups['new'])}** 条，修订 **{len(groups['revised'])}** 条，"
             f"待核对 **{len(groups['review'])}** 条。{detail}", "",
             f"已检查 {checked} / {len(sources)} 个来源，失败 {len(failures)} 个，"
             f"{in_progress}本期未查 {len(missed)} 个，尚未接入 {len(pending)} 个。"]
    if not checked and any(r["status"] == "partial" for r in failures):
        lines.extend(["", "**本期只有部分页面可核实，仍可能漏收。**"])
    elif not checked:
        lines.extend(["", "**本期没有成功采集的来源，无法判断是否有更新。**"])
    if (failures or notes or missed or recovered or running or stale or future or gaps or partial
            or inactive or empty or schedule_note):
        lines.extend(["", "## 覆盖提醒", ""])
        if schedule_note:
            lines.append("- " + _safe(schedule_note))
        for r in empty:
            lines.append(f"- {_safe(labels[r['source']])} · 本次解析的 {r['scanned']} 条全部被筛掉，请核对分类")
        if inactive:
            names = "、".join(labels.get(sid, sid) for sid in sorted(inactive))
            lines.append("- 已停用来源不计入本期覆盖，先前采到的变更仍保留 · " + _safe(names))
        if stale:
            lines.append("- 超过 24 小时未成功采集 · " + _safe("、".join(stale)))
        if future:
            lines.append("- 采集时间在未来，请核对时钟 · " + _safe("、".join(future)))
        if gaps:
            names = "、".join(labels.get(sid, sid) for sid in sorted(gaps))
            lines.append("- 两次成功采集间隔超过 24 小时，短列表可能漏收 · " + _safe(names))
        for label, info in partial:
            lines.append(f"- 轮查未覆盖全部模型 · {_safe(label)}。{info}")
        for r in running:
            lines.append(f"- 采集尚未完成 · {_safe(labels.get(r['source'], r['source']))}")
        for r in failures + notes:
            prefix = {"error": "未核实", "partial": "部分失败"}.get(r["status"], "范围有限")
            lines.append(f"- {prefix} · {_safe(labels.get(r['source'], r['source']))}。{_safe(r['note'])}")
        for sid in sorted(recovered):
            lines.append(f"- 曾失败，已恢复 · {_safe(labels.get(sid, sid))}")
        if missed:
            lines.append("- 本期未查 · " + _safe("、".join(missed)))

    for kind, title in [("new", "新增消息"), ("revised", "修订"), ("review", "待核对")]:
        if not groups[kind]:
            continue
        lines.extend(["", "## " + title, ""])
        for sid, item, bylines, old in sorted(groups[kind], key=lambda x: x[0]):
            lines.extend(_story(item, [labels.get(s, s) for s in bylines], catalog.get(sid), old))

    preview = _baseline_preview(db, baseline, labels, stories, dates, catalog, verified)
    if preview:
        lines.extend(["", "## 首次接入预览", "",
                      "以下是首次接入来源的样本，只作对照，不计入新增。", ""])
        lines.extend(preview)
    if pending:
        lines.extend(["", "<details>", "<summary>尚未接入的来源</summary>", "",
                      *("- " + _safe(name) for name in pending), "", "</details>"])
    return "\n".join(lines) + "\n"


def report_path(day: date) -> Path:
    return Path("reports") / f"{day.isoformat()}.md"


def _matches(path: Path, body: str) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    expected = body.encode()
    return path.stat().st_size == len(expected) and path.read_bytes() == expected


def _publish(path: Path, body: str) -> None:
    """Publish a complete file without replacing any existing user content."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError:
            # An interruption between publication and commit can leave an
            # identical file. It is safe to register only that exact content.
            if not _matches(path, body):
                raise OSError(f"已有同名文件，未覆盖，请检查：{path}") from None
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def _register(db, day, written, end, body):
    rel = report_path(date.fromisoformat(day))
    db.execute("INSERT INTO reports VALUES (?, ?, ?, ?)", (day, written, end, str(rel)))
    db.execute("INSERT INTO report_copies VALUES (?, ?)", (day, body))
    db.execute("DELETE FROM report_drafts WHERE day=?", (day,))


def published_draft(db: sqlite3.Connection, directory: Path, day: date | None = None) -> sqlite3.Row | None:
    """Preview the latest checkpoint a writer could recover without registering it."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='report_drafts'").fetchone():
        return None
    key = day.isoformat() if day else None
    drafts = db.execute("""
        SELECT * FROM report_drafts WHERE ? IS NULL OR day=?
        ORDER BY through_run DESC, written DESC
    """, (key, key))
    for draft in drafts:
        path = directory / report_path(date.fromisoformat(draft["day"]))
        if _matches(path, draft["markdown"]):
            return draft
    return None


def _recover(db: sqlite3.Connection, directory: Path, only: str | None = None) -> None:
    # A crash between os.link and commit leaves a complete file but no
    # checkpoint. Compare to the original draft, not a newer collection.
    drafts = db.execute("SELECT day, written, through_run, markdown FROM report_drafts").fetchall()
    with db:
        for day, written, end, body in drafts:
            if only and day != only:
                continue
            if _matches(directory / report_path(date.fromisoformat(day)), body):
                _register(db, day, written, end, body)
            else:
                db.execute("DELETE FROM report_drafts WHERE day=?", (day,))


def saved_copy(db: sqlite3.Connection, day: date) -> str | None:
    """Read the original, even if the user has since edited the local file."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='report_copies'").fetchone():
        return None
    row = db.execute("SELECT markdown FROM report_copies JOIN reports USING(day) WHERE day=?",
                     (day.isoformat(),)).fetchone()
    return row[0] if row else None


def file_differs(db: sqlite3.Connection, directory: Path, day: date) -> bool:
    copy = saved_copy(db, day)
    return copy is not None and not _matches(directory / report_path(day), copy)


def restore(db: sqlite3.Connection, directory: Path, day: date) -> Path:
    """Recover only the original edition, never rerender against today's state."""
    key = day.isoformat()
    _recover(db, directory, key)
    if not db.execute("SELECT 1 FROM reports WHERE day=?", (key,)).fetchone():
        raise ValueError(f"没有这一天的出报记录：{key}")
    path = directory / report_path(day)
    if not path.is_file():
        copy = saved_copy(db, day)
        if copy is None:
            raise OSError(f"日报文件丢失，旧记录没有保存副本：{key}")
        _publish(path, copy)
    return path


def save(db: sqlite3.Connection, sources: list[Source], directory: Path, now: datetime,
         *, scheduled: datetime | None = None, schedule_note: str = "") -> Path:
    # Preserve the scheduled date even if a delayed collection ran past midnight.
    scheduled = scheduled or now
    day = scheduled.date().isoformat()
    _recover(db, directory)
    if db.execute("SELECT 1 FROM reports WHERE day=?", (day,)).fetchone():
        return restore(db, directory, scheduled.date())
    path = directory / report_path(scheduled.date())
    body = render(db, sources, now, edition=scheduled.date(), schedule_note=schedule_note)
    end = db.execute("SELECT COALESCE(MAX(id), 0) FROM runs").fetchone()[0]
    written = now.isoformat(timespec="minutes")
    # A draft alone never advances the delivery checkpoint.
    with db:
        db.execute("INSERT INTO report_drafts VALUES (?, ?, ?, ?)", (day, written, end, body))
    _publish(path, body)
    with db:
        _register(db, day, written, end, body)
    return path
