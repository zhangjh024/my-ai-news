"""An opt-in daily browser helper for Linux.do and Product Hunt, without a model or browser secrets."""

from datetime import date, datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from . import board_browser, catalog, daily, linuxdo, producthunt
from .board_browser import Stopped, Unavailable
from .http import CollectionError

SCRIPTS = catalog.ROOT / "scripts" / "chrome-boards"
STATUS = r"""() => {
    const text = document.title + "\n" + (document.querySelector("h1")?.innerText || "");
    const code = performance.getEntriesByType('navigation')[0]?.responseStatus;
    const topic = location.hostname === "linux.do" && location.pathname.startsWith("/t/topic/");
    if (topic && [404, 410].includes(code)) return {missing: code};
    if ([401, 429].includes(code) || /access denied|拒绝访问|too many requests/i.test(text)
        || document.querySelector('iframe[src*="challenges.cloudflare.com"], #challenge-stage input[type=checkbox]'))
        return {blocked: true};
    if (location.hostname === "linux.do" && document.querySelector("button.login-button")) return {login: true};
    if (document.querySelector(topic ? '#post_1 .cooked' : 'tr.topic-list-item, main [data-test="leaderboard-title"]'))
        return {ready: true};
    const notice = text + "\n" + (document.body?.innerText || "").slice(0, 500);
    const checking = /just a moment|checking your browser|安全检查|请稍候/i.test(notice);
    return {blocked: (code === 403 && !checking) || /verify you are human|captcha|请验证您是真人|请完成人机验证/i.test(notice),
            checking};
}"""


def ready(page):
    """Wait on the original page only. Never refresh or interact with verification controls."""
    for n in range(11):
        status = page.read(STATUS)
        if status.get("blocked") or status.get("login"):
            raise Stopped("页面要求验证、登录或限制访问，已保留标签页")
        if status.get("ready") or status.get("missing"):
            return status
        if n < 10:
            sleep(3)
    if status.get("checking"):
        raise Stopped("自动检查等待 30 秒后仍未通过，已保留标签页")
    raise Unavailable("等了 30 秒仍未读到榜单")


def _linux(page):
    data = page.read((SCRIPTS / "linuxdo.js").read_text(encoding="utf-8"))
    if data.get("blocked"):
        raise Stopped("榜单分页要求登录、验证或被限制，已停止请求")
    if data.get("incomplete"):
        raise Unavailable("话题分页或类别不完整")
    return data


def _ranked(rows, day, observed):
    """Rows may be out of order and appear twice. A tied rank skips a place."""
    records = {(row["rank"], row["url"]): row for row in rows}
    ordered = sorted(records.values(), key=lambda row: row["rank"])
    # Low-vote cards can arrive hundreds of places ahead of time. Only a continuous
    # prefix can prove coverage, and no qualifying card we saw may be outside it.
    gap = next((i for i, row in enumerate(ordered) if row["rank"] > i + 1), len(ordered))
    if any(row["votes"] >= producthunt.MIN_VOTES for row in ordered[gap:]):
        return
    ordered = ordered[:gap]
    launches = [r for r in ordered if r["votes"] >= producthunt.MIN_VOTES]
    below = [[r["rank"], r["votes"]] for r in ordered if r["votes"] < producthunt.MIN_VOTES]
    if launches and sum(rank > launches[-1]["rank"] for rank, _ in below) >= producthunt.AFTER:
        return dict(source=producthunt.source(day), day=str(day), observed=observed, launches=launches, below=below)


def _hunt(page, day):
    script = (SCRIPTS / "producthunt.js").read_text(encoding="utf-8")
    for n in range(21):
        view = page.read(script)
        if view.get("incomplete"):
            raise Unavailable("无法可靠读取票数或评论数")
        if result := _ranked(view["rows"], day, view["observed"]):
            return result
        if n == 20:
            break
        for key in ("End", "PageUp"):
            ready(page)
            page.client.call("press_key", pageId=page.number, key=key)
        sleep(2.1)
    raise Unavailable("名次不连续或未读到足够的后续名次")


def _save(directory, name, data):
    """Validate before importing. Only retry writing the local file, never the browser requests."""
    with TemporaryDirectory(dir=directory) as tmp:
        path = Path(tmp) / "reading.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        (linuxdo if name == "linuxdo" else producthunt).load(path, datetime.now(timezone.utc))
        argv = [str(catalog.ROOT / "news"), "gather", "--channel", name, f"--{name}-file", str(path),
                "--data-dir", str(directory)]
        end = monotonic() + 600
        while True:
            run = subprocess.run(argv, text=True, capture_output=True, timeout=90)
            if not run.returncode:
                return
            if daily.BUSY not in run.stdout + run.stderr or monotonic() >= end:
                raise Unavailable("榜单未能导入采集库")
            sleep(5)


def _switch(page, target, day):
    """Prefer the board's own date link. No arbitrary destination supplied by the task or the page."""
    changed = page.read("""() => {
        const link = document.querySelector('[data-test="day-""" + str(day.day) + """-link"]');
        if (!link || link.href !== """ + json.dumps(target) + """) return {ok:false};
        link.click();
        return {ok:true};
    }""")
    if not changed.get("ok"):
        return False
    sleep(2.5)
    page.url = target
    return True


def collect(client, task):
    directory, name = Path(task["data_dir"]), task["task"]
    if not directory.is_absolute() or not directory.is_dir() or name not in ("linuxdo", "producthunt"):
        raise Unavailable("只支持日常流程交来的两家榜单")
    days = [None] if name == "linuxdo" else [date.fromisoformat(day) for day in task["detail"]["days"]]
    today = datetime.now(producthunt.PACIFIC).date()
    if not days or len(days) > 8 or any(day and not 1 <= (today - day).days <= 30 for day in days):
        raise Unavailable("只读太平洋时间已经结束的日榜")
    page = None
    for day in days:
        url = producthunt.source(day) if day else linuxdo.SOURCE
        try:
            if page and not _switch(page, url, day):
                page.close()
                page = None
            if not page:
                page = client.open(url)
            ready(page)
            data = _hunt(page, day) if day else _linux(page)
            _save(directory, name, data)
        except Stopped as exc:
            daily.note_todo(directory, name, block=True, page=url, note=str(exc))
            raise
    if page:
        page.close()


def main(executable):
    try:
        task = json.load(sys.stdin)
        if task["task"] == "community-bodies":
            from . import chrome_posts

            chrome_posts.collect(executable, task, ready)
            return 0
        if task["task"] not in ("linuxdo", "producthunt"):
            raise Unavailable("未授权该任务访问浏览器")
        with board_browser.connect(executable) as client:
            collect(client, task)
    except Unavailable as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError, CollectionError):
        print("浏览器任务未完成，请检查连接、榜单结构和文件校验", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
