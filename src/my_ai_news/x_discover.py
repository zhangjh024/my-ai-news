"""One named X discovery. The Bot webhook and Build CLI never see each other's results."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import html
import http.client
import json
import os
import re
import secrets
import stat
import time
from urllib.parse import urlsplit

from . import grok_build
from .catalog import ROOT
from .http import CollectionError
from .x_posts import _STATUS, _unique, listed_accounts

MODE = "x-discover-v1"
RULE = ROOT / "docs/sources/x/grok-webhook-routine.txt"
DUAL = "bot+build:"
HEX_ID = re.compile(r"[0-9a-f]{32}")
MIN_LIKES = re.compile(r"\bmin_(?:faves|likes|favorites)\s*:", re.I)
ENDPOINT = re.compile(r"https://api2\.cursor\.sh/automations/webhook/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.I)


def _private_directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise CollectionError("需要当前用户独占的普通目录（700）")


def _read(path, *, private=False, limit=4_000_000):
    # Never follow a symlink or block on a pipe, even for files left by the Bot.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as src:
        info = os.fstat(src.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or (private and info.st_mode & 0o077)):
            raise CollectionError("文件类型、属主或权限不符合要求")
        data = src.read(limit + 1)
        if len(data) > limit:
            raise CollectionError("文件超过允许大小")
        return data


def _decode(raw):
    def reject(_):
        raise ValueError

    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=reject)
        if not isinstance(doc, dict):
            raise ValueError
        return doc
    except (ValueError, RecursionError):
        raise CollectionError("需要有效的 UTF-8 JSON 对象，字段不能重复") from None


def _connection(root):
    # Only a locally selected profile may send. Never guess among old echo trials.
    try:
        _private_directory(root)
        name = _read(root / "profile", private=True).decode("ascii").strip()
        if not re.fullmatch(r"bot-webhook-private(?:-[a-zA-Z0-9_-]+)?", name):
            raise ValueError
        profile = root.parent / name
        _private_directory(profile)
        config = _decode(_read(profile / "endpoint.json", private=True))
        url, key = config.get("url"), config.get("key")
        if not isinstance(url, str) or not ENDPOINT.fullmatch(url):
            raise ValueError
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_.~+/=-]{32,256}", key):
            raise ValueError
        if not os.access(root, os.W_OK | os.X_OK):
            raise ValueError
        return urlsplit(url), key
    except (ValueError, OSError, CollectionError):
        raise CollectionError("本机 Webhook 配置或权限无效，未发送。见 docs/sources/x/x-discover.md") from None


def _write(path, data):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as dst:
        dst.write(data)


def _timestamp(dt):
    return dt.isoformat(timespec="seconds").replace("+00:00", "Z")


def _parts(rule):
    # Paragraphs 3 and 4 belong to both engines. Only transport instructions differ.
    lines = rule.splitlines()
    try:
        search, = (s[3:] for s in lines if s.startswith("3. "))
        output, = (s.split("顶层按顺序为", 1)[1] for s in lines if s.startswith("4. "))
    except (ValueError, IndexError):
        raise CollectionError("例程缺少唯一的搜索段落或结果格式") from None
    if "[start, stop)" not in search or "低赞新项目" not in search:
        raise CollectionError("请核对英文 X 搜索范围和选题规则")
    return search, "顶层按顺序为" + output


def _binding(target, rule):
    # This is a local record of a read-back, not a live assertion about the service.
    return hashlib.sha256((target.geturl() + "\n" + rule).encode()).hexdigest().encode()


def _record_rule(root, source):
    target, _ = _connection(root)
    rule = RULE.read_text(encoding="utf-8")
    _parts(rule)
    if source.samefile(RULE):
        raise CollectionError("请核对从已保存的 Grok Bot 例程读回的正文，不能用仓库模板自行确认")
    text = _read(source).decode("utf-8").strip()
    # The app collapses blank lines between paragraphs. Ignore the local echo appendix.
    text = text.split("附录（只适用于第 1 条的单字段回声分支", 1)[0].strip()
    if [s for s in text.splitlines() if s.strip()] != [s for s in rule.splitlines() if s.strip()]:
        raise CollectionError("Bot 例程与仓库模板不一致，未登记。请核对第 3 段及回传规则")
    temp = root / (secrets.token_hex(16) + ".tmp")
    _write(temp, _binding(target, rule))
    temp.replace(root / "bot-rule.sha256")
    print("已记录本机 Webhook 对应的例程版本。未联网。")


def _preflight(root):
    target, key = _connection(root)
    binary = grok_build.discovery_executable()
    rule = RULE.read_text(encoding="utf-8")
    _parts(rule)
    marker = root / "bot-rule.sha256"
    if not marker.exists() or _read(marker, private=True) != _binding(target, rule):
        raise CollectionError("PENDING_BOT_RULE 尚未核对当前 Webhook 的新版例程。"
                              "两端均未提交。见 docs/sources/x/x-discover.md")
    return target, key, binary, rule


def _build_prompt(rule, envelope, window):
    search, output = _parts(rule)
    params = {**window, "request": envelope["request"], "nonce": envelope["nonce"]}
    return (f"{search}\n\n本次参数为 {json.dumps(params, separators=(',', ':'))}\n"
            f"只返回一个 UTF-8 JSON 对象，不写文件，不使用其他工具。{output}")


def _prepare(root, name, rule):
    known = listed_accounts()
    request = secrets.token_hex(16)
    envelope = dict(mode=MODE, request=request, nonce=secrets.token_hex(16))
    body = json.dumps(envelope).encode()
    # Reserve before any network I/O. Neither a timeout nor a crash releases the name.
    try:
        _write(root / (name + ".job"), (DUAL + request).encode())
    except FileExistsError:
        raise CollectionError(f"任务名已用过，未重发。请运行 ./news x-discover --verify {name}") from None
    task = root / request
    task.mkdir(mode=0o700)
    (task / "outbox").mkdir(mode=0o700)
    (task / "build").mkdir(mode=0o700)
    stop = datetime.now(timezone.utc).replace(microsecond=0)
    window = dict(start=_timestamp(stop - timedelta(hours=48)), stop=_timestamp(stop), lang="en")
    # Replaying a completed task should not change its counts when x.md evolves.
    _write(task / "accounts.json", json.dumps(known).encode())
    _write(task / "window.json", json.dumps(window).encode())
    _write(task / "request.json", body)
    _write(task / "bot-rule.txt", rule.encode())
    prompt = _build_prompt(rule, envelope, window)
    _write(task / "build/prompt.txt", prompt.encode())
    print(f"任务目录 {task}\n只读恢复命令 ./news x-discover --verify {name}", flush=True)
    return task, body, prompt


def _post_bot(task, target, key, body):
    start = time.monotonic()

    def log(event, **fields):
        record = dict(event=event, time_utc=_timestamp(datetime.now(timezone.utc)),
                      elapsed_s=round(time.monotonic() - start, 3), **fields)
        line = json.dumps(record)
        with (task / "status.jsonl").open("a", encoding="utf-8") as dst:
            dst.write(line + "\n")
        print(line, flush=True)

    # HTTPSConnection does not follow redirects, retry POSTs, or log response bodies.
    conn = http.client.HTTPSConnection(target.hostname, timeout=25)
    log("submit", request=task.name)
    try:
        conn.request("POST", target.path, body,
                     {"Content-Type": "application/json", "Authorization": "Bearer " + key})
        status = conn.getresponse().status
    except (http.client.HTTPException, OSError):
        log("uncertain")
        print("提交状态未知，只等待本地文件，不重发。", flush=True)
    else:
        log("response", status=status)
        if not 200 <= status < 300:
            raise CollectionError(f"Webhook 返回 HTTP {status}，未重发。请检查原任务")
    finally:
        conn.close()


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _json(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2).encode()


def _run_build(task, prompt, binary, timeout):
    folder = task / "build"
    start = time.monotonic()
    print("Build 已开始独立搜索", flush=True)
    text, evidence = grok_build._run(prompt, timeout, discovery_binary=binary)
    data, tools = text.encode(), _json(evidence)
    if len(data) > 4_000_000 or len(tools) > 4_000_000:
        raise CollectionError("Build 回复或工具记录超过 4 MB")
    _write(folder / "reply.json", data)
    _write(folder / "tools.json", tools)
    # Publish this last. Hash the exact CLI payload, not a re-serialized JSON object.
    receipt = dict(request=task.name, elapsed_s=round(time.monotonic() - start, 3),
                   prompt_sha256=_digest(prompt.encode()), tools_sha256=_digest(tools),
                   sha256=_digest(data), bytes=len(data))
    _write(folder / "receipt.json", _json(receipt))


def _attempt(task, name, call, *args):
    try:
        call(task, *args)
    except (CollectionError, OSError, ValueError) as exc:
        # Never persist arbitrary stderr, HTTP response bodies, or environment variables.
        reason = str(exc) if isinstance(exc, CollectionError) else type(exc).__name__
        _write(task / (name + "-error.json"), _json(dict(error=reason)))
        print(f"{name} 本次未完成，{reason}", flush=True)


def _submit(root, name, timeout):
    target, key, binary, rule = _preflight(root)
    if not grok_build.signed_in(binary):
        raise CollectionError("Grok Build 没有登录，两端均未提交，没有消耗额度。"
                              "本人在终端运行 grok login 后，用原来的任务名再试")
    task, body, prompt = _prepare(root, name, rule)
    deadline = time.monotonic() + timeout
    # The HTTP request is short. Keep the CLI on the main thread for Ctrl-C cleanup.
    with ThreadPoolExecutor(max_workers=1) as pool:
        bot = pool.submit(_attempt, task, "bot", _post_bot, target, key, body)
        _attempt(task, "build", _run_build, prompt, binary, timeout)
        bot.result()
    return max(0, deadline - time.monotonic())


def _utc(value):
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", value):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    raise CollectionError("时间格式错误，需要 UTC 时间和 Z")


def _post_id(event, start, stop):
    if not isinstance(event, dict) or not all(isinstance(event.get(k), str) and event[k].strip()
                                             for k in ("title", "what", "why", "author", "url", "text")):
        raise CollectionError("候选缺少标题、说明、作者、链接或正文")
    match = _STATUS.fullmatch(event["url"])
    if not match or match[1].lower() != event["author"].removeprefix("@").lower():
        raise CollectionError("原帖链接和作者不匹配")
    stamp = _utc(event.get("published"))
    created = datetime.fromtimestamp(((int(match[2]) >> 22) + 1288834974657) / 1000, timezone.utc)
    if not (start <= created < stop and start <= stamp < stop) or abs((created - stamp).total_seconds()) >= 1:
        raise CollectionError(f"帖子 ID、发帖时间与 48 小时窗口不匹配（ID 推算 {created.isoformat()}，"
                              f"回执填写 {stamp.isoformat()}）")
    if (not isinstance(event.get("full"), bool) or not isinstance(event.get("links"), list)
            or not all(isinstance(link, str) for link in event["links"])):
        raise CollectionError("正文完整标记或链接列表无效")
    for field in ("likes", "replies", "reposts"):
        n = event.get(field)
        if field not in event or n is not None and (type(n) is not int or n < 0):
            raise CollectionError("互动数据缺失或无效")
    return match[2]


def _inputs(task):
    request = _decode(_read(task / "request.json"))
    nonce = request.get("nonce")
    if (not isinstance(nonce, str) or not HEX_ID.fullmatch(nonce)
            or request != dict(mode=MODE, request=task.name, nonce=nonce)):
        raise CollectionError("本地请求与任务目录不符")
    window = _decode(_read(task / "window.json"))
    start, stop = _utc(window.get("start")), _utc(window.get("stop"))
    if window.get("lang") != "en" or stop - start != timedelta(hours=48):
        raise CollectionError("任务不符合英文社区 48 小时的范围")
    return request, window


def _bot_data(task, request):
    out = task / "outbox"
    started = _decode(_read(out / "started.json"))
    manifest = _decode(_read(out / "manifest.json"))
    data = _read(out / "reply.json")
    sha = hashlib.sha256(data).hexdigest()
    files = manifest.get("files")
    if not isinstance(files, list):
        raise CollectionError("未收到云端文件清单")
    matches = [f for f in files if isinstance(f, dict) and f.get("name") == "reply.json"]
    if (len(matches) != 1 or matches[0].get("cloud_bytes") != len(data)
            or matches[0].get("cloud_sha256") != sha):
        raise CollectionError("reply.json 的字节数或 SHA-256 与云端清单不符")

    for obj in (started, manifest):
        if obj.get("request") != task.name or obj.get("nonce") != request["nonce"]:
            raise CollectionError("回执编号或随机码与本次请求不符")
    return data, manifest


def _build_data(task, prompt):
    folder = task / "build"
    receipt = _decode(_read(folder / "receipt.json"))
    data, tools = _read(folder / "reply.json"), _read(folder / "tools.json")
    if (receipt.get("request") != task.name or receipt.get("sha256") != _digest(data)
            or receipt.get("bytes") != len(data) or receipt.get("tools_sha256") != _digest(tools)
            or receipt.get("prompt_sha256") != _digest(prompt)):
        raise CollectionError("Build 提示词、工具记录或结果与本机回执不一致")
    calls = _decode(tools).get("calls")
    if not isinstance(calls, list) or not all(isinstance(c, dict) and isinstance(c.get("args"), dict)
                                             for c in calls):
        raise CollectionError("Build 工具记录格式错误")
    queries = [c["args"] for c in calls if c.get("tool") in ("x_keyword_search", "x_semantic_search")]
    if not queries or not all(isinstance(q.get("query"), str) and q["query"].strip() for q in queries):
        raise CollectionError("缺少 Build 的 X 查询记录")
    return data, queries


def _skip_line(issue):
    where = "、".join(f"{src.title()} 第 {rank} 条" for src, rank in issue["ranks"].items())
    post = f"（帖子 {issue['post_id']}）" if issue["post_id"] else ""
    return f"跳过 {where}{post}，{issue['reason']}"


def _record_skips(task, source, skipped, kept):
    # --save also works without --verify. Keep diagnostics even if the other receipt is missing.
    if skipped:
        path = task / f"{source}-skipped.json"
        _save(path, _json(skipped))
        if not kept:
            raise CollectionError(f"{_skip_line(skipped[0])}。没有可用候选，详见 {path.name}")


def _checked_posts(task, source, events, start, stop):
    """Keep the original positions, even when an earlier post cannot be used."""
    kept, skipped = {}, []
    for rank, row in enumerate(events, 1):
        ranks = {source: rank}
        try:
            post_id = _post_id(row, start, stop)
            if post_id in kept:
                raise CollectionError("主帖 ID 重复，已保留第一条通过校验的候选")
        except CollectionError as exc:
            url = row.get("url") if isinstance(row, dict) else None
            match = isinstance(url, str) and _STATUS.fullmatch(url)
            skipped.append(dict(ranks=ranks, post_id=match[2] if match else None, reason=str(exc)))
            continue
        kept[post_id] = dict(row, ranks=ranks)
    _record_skips(task, source, skipped, kept)
    return list(kept.values()), skipped


def _validate(task, source="bot"):
    request, window = _inputs(task)
    start, stop = _utc(window["start"]), _utc(window["stop"])
    nonce = request["nonce"]
    if source == "bot":
        data, manifest = _bot_data(task, request)
    else:
        rule = _read(task / "bot-rule.txt").decode("utf-8")
        prompt = _read(task / "build/prompt.txt")
        if prompt != _build_prompt(rule, request, window).encode():
            raise CollectionError("Build 搜索指令或时间窗口与本次任务不一致")
        data, actual = _build_data(task, prompt)
    reply = _decode(data)
    if reply.get("request") != task.name or reply.get("nonce") != nonce:
        raise CollectionError("结果编号或随机码与本次请求不符")
    if reply.get("end") != nonce or next(reversed(reply)) != "end":
        raise CollectionError("结果末尾校验失败")
    events, queries = reply.get("events"), reply.get("queries")
    counts = [reply.get("count")]
    if source == "bot":
        counts.append(manifest.get("count"))
    if not isinstance(events, list) or any(type(n) is not int or n != len(events) for n in counts):
        raise CollectionError("候选数量与清单不符")
    if not events or not isinstance(queries, list) or not queries:
        raise CollectionError("未收到有效候选或检索记录，请查看 reply.json 的 gaps，不要重发")
    if (not all(isinstance(q, str) and q.strip() for q in queries)
            or not all(isinstance(reply.get(k), list) for k in ("accounts", "gaps"))):
        raise CollectionError("检索记录、推荐账号或缺口格式无效")
    events, skipped = _checked_posts(task, source, events, start, stop)
    known = _decode(_read(task / "accounts.json"))
    authors = [row["author"].removeprefix("@").lower() for row in events]
    summary = dict(request=task.name, window=window, count=len(events), authors=len(set(authors)),
                   outside_list=sum(a not in known for a in authors), queries=len(queries),
                   incomplete=sum(not e["full"] for e in events), gaps=len(reply["gaps"]),
                   like_filters=sum(bool(MIN_LIKES.search(q)) for q in queries),
                   bytes=len(data), chars=len(data.decode("utf-8")), sha256=_digest(data))
    if skipped:
        summary.update(received=reply["count"], skipped=skipped)
    if source == "build":
        summary["tool_queries"] = len(actual)
        summary["tool_like_filters"] = sum(
            bool(MIN_LIKES.search(q["query"]))
            or any(k in q for k in ("min_faves", "min_likes", "min_favorites")) for q in actual)
        summary["search_sha256"] = _digest(_parts(rule)[0].encode())
    return summary, events


def _combine(rows):
    # Each source has already passed the URL, author, time and ID checks.
    # Keep a whole original text. Never splice two possible threads together.
    by_source = {source: row for source, (rank, row) in rows.items()}
    source = next(iter(rows))
    review = []
    if len(rows) == 2:
        bot, build = by_source["bot"], by_source["build"]
        if bot["author"].lstrip("@").lower() != build["author"].lstrip("@").lower():
            raise CollectionError("两端同一帖子 ID 的作者不一致，请核对两份原始结果")
        a, b = (" ".join(e["text"].split()) for e in (bot, build))
        if a != b:
            review.append("正文或续帖有差异")
        if set(bot["links"]) != set(build["links"]):
            review.append("链接有差异")
        if a != b and (a.startswith(b) or b.startswith(a)):
            source = "bot" if len(a) > len(b) else "build"
        elif build["full"] and not bot["full"]:
            source = "build"
    if any(not e["full"] for e in by_source.values()):
        review.append("有来源标记正文不全")
    result = dict(by_source[source], ranks={s: rank for s, (rank, _) in rows.items()},
                  text_source=source, review=review)
    result["links"] = list(dict.fromkeys(link for e in by_source.values() for link in e["links"]))
    for metric in ("likes", "replies", "reposts"):
        if result[metric] is None:
            result[metric] = next((e[metric] for e in by_source.values() if e[metric] is not None), None)
    return result


def _merge(task, bot, build):
    if bot[0]["window"] != build[0]["window"]:
        raise CollectionError("两端搜索时间窗不同，无法合并")
    grouped = {}
    for source, (_, events) in (("bot", bot), ("build", build)):
        for event in events:
            post_id = _STATUS.fullmatch(event["url"])[2]
            grouped.setdefault(post_id, {})[source] = event["ranks"][source], event
    events, conflicts = [], []
    for post_id, rows in grouped.items():
        try:
            events.append(_combine(rows))
        except CollectionError as exc:
            ranks = {src: rank for src, (rank, _) in rows.items()}
            conflicts.append(dict(ranks=ranks, post_id=post_id, reason=str(exc)))
    _record_skips(task, "merge", conflicts, events)
    events.sort(key=lambda e: min(e["ranks"].values()))
    both = sum(len(e["ranks"]) == 2 for e in events)
    known = _decode(_read(task / "accounts.json"))
    authors = [e["author"].lstrip("@").lower() for e in events]
    summary = dict(request=task.name, window=bot[0]["window"], count=len(events),
                   authors=len(set(authors)), outside_list=sum(a not in known for a in authors),
                   overlap=both, bot_only=sum("build" not in e["ranks"] for e in events),
                   build_only=sum("bot" not in e["ranks"] for e in events),
                   needs_review=sum(bool(e["review"]) for e in events),
                   incomplete=sum(not e["full"] for e in events), bot=bot[0], build=build[0])
    if conflicts:
        summary["conflicts"] = conflicts
    return summary, events


def _issues(summary):
    if "overlap" not in summary:
        return summary.get("skipped", [])
    return (summary["bot"].get("skipped", []) + summary["build"].get("skipped", [])
            + summary.get("conflicts", []))


def _report(summary, events, source="Bot"):
    def plain(s):
        # Only validated X URLs become links. Treat all generated prose as data.
        return re.sub(r"([\\|\[\]*_\x60])", r"\\\1", html.escape(" ".join(s.split()), quote=False))

    w = summary["window"]
    merged = "overlap" in summary
    if merged:
        source = "Bot 和 Build"
    lines = ["# X 英文社区候选", "", f"UTC {w['start']} 至 {w['stop']}，含起不含止。",
             f"共 {len(events)} 条，{summary['outside_list']} 条的作者在固定名单外。"
             f"以下内容和互动数来自 {source}，尚未独立核实。", ""]
    if merged:
        lines += [f"共同发现 {summary['overlap']} 条，Bot 独有 {summary['bot_only']} 条，"
                  f"Build 独有 {summary['build_only']} 条，待核对 {summary['needs_review']} 条。",
                  "按两端给出的较高名次排列，同一主帖只列一次。", ""]
    if summary.get("like_filter_warning"):
        lines += ["**检索记录中发现最低点赞条件，可能漏掉低赞帖子。**", ""]
    for issue in _issues(summary):
        lines += [_skip_line(issue), ""]
    for i, event in enumerate(events, 1):
        author = plain(event["author"].removeprefix("@"))
        likes = event["likes"] if event["likes"] is not None else "未知"
        flag = "" if event["full"] else " · 正文待补"
        if merged:
            ranks = [f"{s.title()} 第 {rank} 名" for s, rank in event["ranks"].items()]
            flag = " · " + " · ".join(ranks + event["review"])
        else:
            i = event["ranks"][source.lower()]
        lines += [f"## {i}. {plain(event['title'])}", "", f"[@{author}]({event['url']}) · "
                  f"{plain(event['published'])} · 点赞 {likes}{flag}", "",
                  plain(event["what"]), "", plain(event["why"]), ""]
    return "\n".join(lines)


def _save(path, data):
    try:
        _write(path, data)
    except FileExistsError:
        if _read(path, limit=len(data)) != data:
            raise CollectionError("本次核对与已有报告不同，已保留原件，请检查原始文件") from None


def _verified_sources(task, name, dual, timeout):
    receipts = {"bot": task / "outbox/manifest.json"}
    if dual:
        receipts["build"] = task / "build/receipt.json"
    deadline = time.monotonic() + timeout
    valid, failures = {}, []
    for src, path in list(receipts.items()):
        try:
            _private_directory(path.parent)
        except (CollectionError, OSError):
            failures.append(f"{src} 回执目录丢失或权限异常")
            del receipts[src]
    while any(not path.exists() and not (task / f"{src}-error.json").exists()
              for src, path in receipts.items()):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(remaining, 2))

    for src, path in receipts.items():
        try:
            if not path.exists():
                if (task / f"{src}-error.json").exists():
                    raise CollectionError(f"调用失败，见 {src}-error.json")
                if src == "build":
                    raise CollectionError("未收到本机 Build 回执")
                stage = "已收到启动回执" if (task / "outbox/started.json").exists() else "未收到启动回执"
                raise CollectionError(f"{stage}，仍缺云端校验清单")
            summary, events = _validate(task, src)
            if dual:
                summary["like_filter_warning"] = bool(summary["like_filters"] or summary.get("tool_like_filters"))
                _save(task / f"{src}-results.md", _report(summary, events, src.title()).encode())
            valid[src] = (summary, events)
        except (CollectionError, OSError, ValueError) as exc:
            reason = str(exc) if isinstance(exc, CollectionError) else type(exc).__name__
            failures.append(f"{src} {reason}")
    if failures:
        if valid:
            src = next(iter(valid))
            print(f"PARTIAL 已保留 {src} 的候选 {task / (src + '-results.md')}")
        raise CollectionError("。".join(failures) + f"。仅用 ./news x-discover --verify {name} --timeout 600 复核，勿重发")
    return valid


def _task(root, name):
    """The folder of a named job, and whether both searches were asked."""
    _private_directory(root)
    try:
        job = _read(root / (name + ".job"), private=True).decode("ascii")
    except FileNotFoundError:
        raise CollectionError("未找到该任务，未发送请求") from None
    # Earlier Bot-only jobs contain exactly the request ID. A missing Build file
    # in a new job must never silently turn it into a successful legacy job.
    dual = job.startswith(DUAL)
    request = job.removeprefix(DUAL)
    if not HEX_ID.fullmatch(request):
        raise CollectionError("任务编号无效")
    task = root / request
    _private_directory(task)
    return task, dual


def _candidates(root, name):
    """Checked results for saving. One side is enough here, because every post is read again."""
    task, dual = _task(root, name)
    valid, missing = {}, []
    for src in ("bot", "build") if dual else ("bot",):
        try:
            valid[src] = _validate(task, src)
        except (CollectionError, OSError, ValueError) as exc:
            missing.append(f"{src} 的结果用不了：{exc if isinstance(exc, CollectionError) else type(exc).__name__}")
    if not valid:
        raise CollectionError("没有可以入库的候选。" + "。".join(missing))
    if len(valid) == 2:
        summary, events = _merge(task, valid["bot"], valid["build"])
    else:
        (summary, events), = valid.values()
    for issue in _issues(summary):
        print(_skip_line(issue), flush=True)
    return events, missing


def _keep(root, name, directory):
    """Grok only names the posts. Their text, threads and links are read again before anything is stored."""
    from .x_found import save

    events, missing = _candidates(root, name)
    for reason in missing:
        print(reason + "。先存另一边的", flush=True)
    if not save(directory, name, events) or missing:
        raise CollectionError(f"没有全部入库。稍后用 ./news x-discover --save {name} 补，已存的不会重复")


def _verify(root, name, timeout):
    task, dual = _task(root, name)
    sources = _verified_sources(task, name, dual, timeout)
    if dual:
        summary, events = _merge(task, sources["bot"], sources["build"])
        summary["like_filter_warning"] = any(s["like_filter_warning"] for s, _ in sources.values())
        _save(task / "merged.json", _json(dict(summary=summary, events=events)))
        print(f"Bot {summary['bot']['count']} 条，Build {summary['build']['count']} 条，"
              f"重合 {summary['overlap']} 条，合并后 {summary['count']} 条，"
              f"其中 {summary['needs_review']} 条需核对正文或链接。")
    else:
        summary, events = sources["bot"]
    _save(task / "results.md", _report(summary, events).encode())
    _save(task / "validation.json", json.dumps(summary, indent=2).encode())
    if n := len(_issues(summary)):
        print(f"已跳过 {n} 条有问题的候选，原因见 {task / 'results.md'}")
    if summary.get("like_filter_warning"):
        raise CollectionError(f"REVIEW 检索记录含最低点赞条件，已保留候选 {task / 'results.md'}，请核对，不重发")
    print("VERIFIED", json.dumps(summary, ensure_ascii=False))
    print(f"候选清单 {task / 'results.md'}\nBot 原始文件 {task / 'outbox/reply.json'}")
    if dual:
        print(f"Build 原始文件 {task / 'build/reply.json'}\n合并候选 {task / 'merged.json'}")


def execute(args):
    from .state import DEFAULT_DIR

    root = DEFAULT_DIR / "x-discover"
    if args.preview:
        print(_parts(RULE.read_text(encoding="utf-8"))[0])
        return 0
    if args.record_bot_rule is not None:
        _record_rule(root, args.record_bot_rule)
        return 0
    if args.check:
        _preflight(root)
        print("READY 本机 Webhook、上次核对的例程和 Build 路径检查通过。未联网，未检查在线状态或登录。")
        return 0
    name = next(n for n in (args.once, args.verify, args.save) if n is not None)
    if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,63}", name):
        raise CollectionError("任务名用 1 至 64 个小写字母、数字、短横线或下划线，以字母或数字开头")
    timeout = args.timeout if args.timeout is not None else (1500 if args.once else 0)
    if timeout < 0 or args.once and timeout == 0:
        raise CollectionError("--once 的超时需大于 0 秒，--verify 可为 0 秒")
    if args.save:
        _keep(root, name, args.data_dir or DEFAULT_DIR)
        return 0
    if not args.once:
        _verify(root, name, timeout)
        return 0
    timeout = _submit(root, name, timeout)
    try:
        _verify(root, name, timeout)
    except CollectionError as problem:
        # Whatever arrived is still worth keeping. The job itself stays unfinished.
        try:
            _keep(root, name, args.data_dir or DEFAULT_DIR)
        except CollectionError as exc:
            raise CollectionError(f"{problem}\n{exc}") from exc
        raise
    _keep(root, name, args.data_dir or DEFAULT_DIR)
    return 0
