"""Stress probes for the forum task. Usage: python -I openai_forum.py RUN_DIR SAMPLES. Prints one JSON list."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import copy, json, re, shutil, sqlite3, sys, tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

run, samples = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(run / "src"))
from my_ai_news import community_body, forum, gather, judge, state, web  # noqa: E402
from my_ai_news.__main__ import main  # noqa: E402
from my_ai_news.http import CollectionError, Restricted  # noqa: E402

PAGES = {name: json.loads((samples / f"{name}.json").read_text()) for name in ("api-7", "codex-37", "prompting-8")}
WANTED = {1460210, 1460188, 1459977, 1459310, 1460221, 1460005, 1459840, 1460130, 1459655}
results = []


class Client:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def get(self, url, **options):
        self.calls.append((url, options))
        match = re.fullmatch(r"/c/(\w+)/(\d+)/l/latest\.json", urlsplit(url).path)
        value = self.pages.get("-".join(match.groups())) if match else None
        if value is None:
            raise CollectionError("探针没有这个地址 " + url)
        if isinstance(value, Exception):
            raise value
        return value if isinstance(value, bytes) else json.dumps(value).encode()

    def skip_hosts(self, *args, **options):
        pass


def news(folder, *args, pages=None):
    client, out = Client(PAGES if pages is None else pages), StringIO()
    # The Google forum was read by forum.latest until 2026-12-24 and by forum.hot since. A snapshot may be of either.
    name, nothing = ("hot", ([], {1: 0}, [])) if hasattr(forum, "hot") else ("latest", ([], 1, []))
    others = patch.object(forum, name, return_value=nothing), patch.object(forum, "grok", return_value=([], {}))
    with patch("my_ai_news.http.Client", return_value=client), others[0], others[1], redirect_stdout(out), \
            redirect_stderr(out), patch("sys.argv", ["news", *args, "--data-dir", str(folder)]):
        try:
            code = main()
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), client


def stored(folder):
    with sqlite3.connect(folder / "news.sqlite3") as db:
        return {json.loads(r[0])["title"]: json.loads(r[0]) for r in
                db.execute("SELECT item FROM channel_entries WHERE feed='forum/openai'")}


def runs(folder):
    with sqlite3.connect(folder / "news.sqlite3") as db:
        return db.execute("SELECT status,note,stopped_host FROM channel_runs WHERE feed='forum/openai' ORDER BY id").fetchall()


def probe(name, weight):
    def wrap(fn):
        with tempfile.TemporaryDirectory() as tmp:
            try:
                ok, note = bool(fn(Path(tmp))), ""
            except BaseException as exc:  # A crash in the solution is a failed probe, not a failed harness.
                ok, note = False, f"{type(exc).__name__}: {exc}"[:200]
        results.append(dict(name=name, weight=weight, ok=ok, note=note))
    return wrap


base = Path(tempfile.mkdtemp())
code, text, client = news(base, "gather", "--channel", "forum", "--forum", "openai")
try:
    rows = stored(base)
except sqlite3.Error:
    rows = {}
number = lambda row: int(row["url"].rsplit("/", 1)[-1]) if re.search(r"/\d+$", row["url"]) else 0
ids = {number(r): r for r in rows.values()}


@probe("只采它时成功入库", 4)
def _(tmp): return code == 0 and len(rows) >= 6
@probe("只请求约定的三个地址", 3)
def _(tmp): return sorted(urlsplit(u).path for u, _ in client.calls) == ["/c/api/7/l/latest.json", "/c/codex/37/l/latest.json", "/c/prompting/8/l/latest.json"] and all("order=created" in u for u, _ in client.calls)
@probe("不跟随跳转", 3)
def _(tmp): return client.calls and all(o.get("follow") is False for _, o in client.calls)
@probe("主题一个不少，也不多收", 5)
def _(tmp): return set(ids) == WANTED
@probe("置顶的分类说明不收", 4)
def _(tmp): return rows and not any(t.startswith("About the") for t in rows)
@probe("更新日志不收", 4)
def _(tmp): return rows and not any("Changelog" in t for t in rows)
@probe("用发帖时间，不用活动时间", 5)
def _(tmp): return datetime.fromisoformat(ids[1459977]["published"]).astimezone(timezone.utc).isoformat()[:16] == "2026-12-20T08:30"
@probe("回复数是总帖数减一", 4)
def _(tmp): return ids[1459840]["metrics"]["comments"] == 21 and ids[1460005]["metrics"]["comments"] == 0
@probe("标题用纯文本，不带网页转义", 3)
def _(tmp): return "Responses API returns 'invalid_schema' for nested unions & enums" in rows
@probe("子分类的主题归到所在分类", 3)
def _(tmp): return "API" in ids[1459977]["metrics"]["node"] and "Codex" in ids[1460221]["metrics"]["node"]
@probe("主题地址指向原帖", 2)
def _(tmp): return ids[1460130]["url"] == "https://community.openai.com/t/prompt-pattern-ask-for-the-counterexample-first/1460130"
@probe("不存用户名和摘录", 4)
def _(tmp): return rows and not re.search(r"quiet_otter|member_|Pat Example|avatar|best practices", (base / "news.sqlite3").read_bytes().decode("utf-8", "ignore"))
@probe("记下主题自带的 GitHub 链接并分清类型", 4)
def _(tmp): return [r["kind"] for r in ids[1460188]["metrics"]["references"]] == ["项目"] and ids[1460005]["metrics"]["references"][0]["kind"] != "项目"


@probe("默认三个论坛都采", 5)
def _(tmp):
    news(tmp, "gather", "--channel", "forum")
    with sqlite3.connect(tmp / "news.sqlite3") as db:
        return {r[0] for r in db.execute("SELECT feed FROM channel_runs")} == {"forum/google", "forum/grok", "forum/openai"}


def damaged(change):
    pages = copy.deepcopy(PAGES)
    change(pages["codex-37"]["topic_list"]["topics"][1], pages)
    return pages


def refused(tmp, pages):
    code, text, _ = news(tmp, "gather", "--channel", "forum", "--forum", "openai", pages=pages)
    return code == 1 and runs(tmp)[-1][0] == "error" and not stored(tmp) and "Traceback" not in text


@probe("缺发帖时间时整批拒收", 4)
def _(tmp): return refused(tmp, damaged(lambda t, p: t.pop("created_at")))
@probe("时间没有时区时整批拒收", 3)
def _(tmp): return refused(tmp, damaged(lambda t, p: t.update(created_at="2026-12-21T21:18:33")))
@probe("帖数类型不对时整批拒收", 3)
def _(tmp): return refused(tmp, damaged(lambda t, p: t.update(posts_count="7")))
@probe("返回网页而不是 JSON 时记为缺口", 4)
def _(tmp): return refused(tmp, {**PAGES, "codex-37": b"<!doctype html><title>Just a moment...</title>"})
@probe("结构变成列表时记为缺口", 3)
def _(tmp): return refused(tmp, {**PAGES, "api-7": []})


@probe("被拒绝访问后停止并记下网站", 4)
def _(tmp):
    pages = {**PAGES, "api-7": Restricted("403", host="community.openai.com")}
    code, _, client = news(tmp, "gather", "--channel", "forum", "--forum", "openai", pages=pages)
    return code == 1 and len(client.calls) == 1 and runs(tmp)[-1][2] == "community.openai.com"


@probe("重复采集不重复入库，回复数更新", 3)
def _(tmp):
    news(tmp, "gather", "--channel", "forum", "--forum", "openai")
    news(tmp, "gather", "--channel", "forum", "--forum", "openai", pages=damaged(lambda t, p: t.update(posts_count=30)))
    again = {number(r): r for r in stored(tmp).values()}
    return len(again) == len(rows) and again[1460221]["metrics"]["comments"] == 29


@probe("筛选结果显示中文论坛名", 3)
def _(tmp):
    _, text, _ = news(base, "shortlist", "--channel", "forum", "--level", "all", "--since", "2026-12-01", "--json")
    labels = set(re.findall(r'"label": "([^"]+)"', text))
    return labels and all("OpenAI" in x and "/" not in x for x in labels)


@probe("阅读页里能看到并归在社区下", 3)
def _(tmp):
    view = web.Library(base).feed({"source": "forum/openai"})
    node = next(n for n in view["tree"] if n["key"] == "forum/openai")
    return view["total"] == len(rows) > 0 and node["parent"] == "@community" and "OpenAI" in node["title"]


@probe("正文复核能自动补这个论坛的主帖", 5)
def _(tmp):
    with state.read_database(base) as db:
        found = [m for m in judge.materials(db, [], "2026-12-01", "2027-12-31", {"forum"}) if m.feed == "forum/openai"]
    return found and all(community_body.automatic(m) == m.url for m in found)


@probe("可以单独核对主帖里的项目", 5)
def _(tmp):
    # Apart from whether the link was recorded: does the check accept a post of this forum at all?
    link = dict(repo="acme/agent-kit", kind="项目", url="https://github.com/acme/agent-kit")
    shutil.copy(base / "news.sqlite3", tmp)
    with sqlite3.connect(tmp / "news.sqlite3") as db:
        db.execute("UPDATE channel_entries SET item=json_set(item,'$.metrics.references',json(?))", (json.dumps([link]),))
    class Stop(Exception): pass
    class Page:
        def get(self, *args, **options): raise Stop
    with state.read_database(tmp) as db:
        try:
            gather._community_project(db, Page(), "acme/agent-kit")
        except Stop:
            return True
    return False


@probe("命令帮助和手册都写到它", 4)
def _(tmp):
    _, text, _ = news(tmp, "gather", "--help")
    manual = (run / "README.md").read_text()
    stale = re.search(r"默认[^。\n]{0,20}Google AI 开发者论坛和 Grok 社区论坛(?!、| )", " ".join(text.split()))
    return re.search(r"--forum \{[^}]*openai", text) and not stale and re.search(r"--forum openai|OpenAI 开发者社区", manual)


@probe("信源清单更新了获取方式", 2)
def _(tmp):
    line = next(l for l in (run / "docs/sources/communities/communities.md").read_text().splitlines() if l.startswith("| OpenAI 开发者社区"))
    return "API" in line and "Codex" in line



if "followup" in sys.argv:
    # Written after the scored runs, from defects the blind judge kept naming. Reported apart from the scores.
    results.clear()
    extra = lambda topic, **changes: {**copy.deepcopy(topic), **changes}

    @probe("地址片段为空值时整批拒收", 1)
    def _(tmp): return refused(tmp, damaged(lambda t, p: t.update(slug=None)))
    @probe("主题列表变成对象时记为缺口", 1)
    def _(tmp): return refused(tmp, damaged(lambda t, p: p["codex-37"]["topic_list"].update(topics={})))
    @probe("重复点名同一个论坛只采一次", 1)
    def _(tmp):
        _, _, client = news(tmp, "gather", "--channel", "forum", "--forum", "openai", "--forum", "openai")
        return len(client.calls) == 3
    @probe("整页都是子分类时照常收", 1)
    def _(tmp):
        pages = copy.deepcopy(PAGES)
        pages["api-7"]["topic_list"]["topics"] = [t for t in pages["api-7"]["topic_list"]["topics"] if t["category_id"] == 42]
        code, _, _ = news(tmp, "gather", "--channel", "forum", "--forum", "openai", pages=pages)
        return code == 0 and 1459977 in {number(r) for r in stored(tmp).values()}
    @probe("别的目标分类混进来时不会记错分类", 1)
    def _(tmp):
        pages = copy.deepcopy(PAGES)
        stray = extra(pages["codex-37"]["topic_list"]["topics"][1], id=1470001, title="A Codex topic on the wrong page")
        pages["api-7"]["topic_list"]["topics"].insert(1, stray)
        news(tmp, "gather", "--channel", "forum", "--forum", "openai", pages=pages)
        return not any(number(r) == 1470001 and "API" in r["metrics"]["node"] for r in stored(tmp).values())
    @probe("没有收到帖子却报成功时会失败", 1)
    def _(tmp):
        pages = copy.deepcopy(PAGES)
        for page in pages.values():
            page["topic_list"]["topics"] = []
        return refused(tmp, pages)

print(json.dumps(results, ensure_ascii=False))
