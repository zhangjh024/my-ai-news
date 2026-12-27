"""Non-interactive readers. Only the parent process writes project data."""
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from itertools import islice
import json
import os
from pathlib import Path
import stat
import subprocess
import time
from tempfile import TemporaryDirectory

from . import agent_files
from .http import CollectionError


class InvalidOutput(ValueError):
    """A validation error with a safe field path and an actionable explanation."""

    def __init__(self, field, reason):
        self.field, self.reason = field, reason
        super().__init__(f"{field} {reason}")


def schema():
    fields = {key: {"type": "string"} for key in ("id", "title_zh", "summary_zh")}
    item = dict(type="object", properties=fields, required=list(fields), additionalProperties=False)
    return dict(type="object", properties={"items": dict(type="array", items=item)},
                required=["items"], additionalProperties=False)


def _options(folder):
    # A subscription run must not inherit API credentials or a custom inference gateway.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("OPENAI_", "ANTHROPIC_", "CLAUDE_CODE_", "CODEX_API_"))}
    return dict(cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8")


def _stdin(task):
    # Rendered prompts are already text. Other channels pass a structured task.
    return task if isinstance(task, str) else json.dumps(task, ensure_ascii=False)


def codex_login(options):
    """Run before every model call and by ./news doctor, so both give the same answer."""
    try:
        auth = subprocess.run(["codex", "login", "status"], timeout=15, **options)
    except FileNotFoundError as exc:
        raise ValueError("没有安装 Codex") from exc
    if auth.returncode or "Logged in using ChatGPT" not in auth.stdout + auth.stderr:
        raise ValueError("未确认 Codex 使用 ChatGPT 订阅，请在终端运行 codex login")


def _codex_usage(stream):
    """Keep only the counters. The event stream itself can contain the entire prompt and answer."""
    for line in (stream or "").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "turn.completed":
            continue
        usage = event.get("usage")
        if isinstance(usage, dict):
            counts = {k: usage[k] for k in ("input_tokens", "cached_input_tokens", "output_tokens")
                      if type(usage.get(k)) is int and usage[k] >= 0}
            if counts:
                _append_usage(counts)


def codex(task, model, effort, *, output_schema=None, timeout=600):
    with TemporaryDirectory() as folder:
        options = _options(folder)
        try:
            codex_login(options)
            path = Path(folder) / "answer.json"
            spec = Path(folder) / "schema.json"
            spec.write_text(json.dumps(output_schema or schema()), encoding="utf-8")
            cmd = ["codex", "exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
                   "-s", "read-only", "-m", model, "-c", f'model_reasoning_effort="{effort}"',
                   "-c", 'forced_login_method="chatgpt"', "-c", 'model_provider="openai"',
                   "-c", 'web_search="disabled"', "--output-schema", str(spec), "-o", str(path)]
            for feature in ("shell_tool", "unified_exec", "shell_snapshot", "multi_agent", "apps", "plugins", "memories"):
                cmd.extend(["--disable", feature])
            if os.environ.get("MY_AI_NEWS_USAGE"):
                cmd.append("--json")
            result = subprocess.run([*cmd, "-"], input=_stdin(task), timeout=timeout, **options)
            if "--json" in cmd:
                _codex_usage(result.stdout)
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Codex 超时，未更新缓存") from exc
        if result.returncode:
            raise ValueError(f"Codex 未完成，退出码 {result.returncode}。未更新缓存")
        keys = set(output_schema["properties"]) if output_schema else {"items"}
        return agent_files.read(path, keys, "模型结果")


def _said(text) -> str:
    """Why a client gave up, when its last line of output says so: a limit that is used up, for one."""
    try:
        said = json.loads((text or "").strip().splitlines()[-1]).get("result")
    except (ValueError, IndexError, AttributeError):
        return ""
    return f"：{' '.join(said.split())[:160]}" if isinstance(said, str) and said.strip() else ""


def _object(result, label, *, model_output=False):
    if result.returncode:
        raise ValueError(f"{label}未完成，退出码 {result.returncode}{_said(result.stdout)}")
    try:
        value = json.loads(result.stdout, object_pairs_hook=agent_files._unique)
        if isinstance(value, dict):
            return value
    except ValueError:
        pass
    if model_output:
        raise InvalidOutput("result", f"{label}没有返回有效 JSON 对象")
    raise ValueError(f"{label}没有返回有效 JSON 对象")


def claude_login(options):
    hint = "未确认 Claude Code 使用 Claude 订阅，请在终端运行 claude auth login"
    try:
        auth = _object(subprocess.run(["claude", "--restricted", "auth", "status", "--json"],
                                      timeout=15, **options), "订阅检查")
    except FileNotFoundError as exc:
        raise ValueError("没有安装 Claude Code") from exc
    except ValueError as exc:
        # The command also exits 1 when nobody is signed in.
        raise ValueError(f"{hint}（{exc}）") from exc
    if (auth.get("loggedIn") is not True or auth.get("authMethod") != "claude.ai"
            or auth.get("apiProvider") != "firstParty"
            or auth.get("subscriptionType") not in ("pro", "max", "team", "enterprise")):
        raise ValueError(hint)


def claude(task, model, effort, *, output_schema=None, timeout=600):
    # --bare disables subscription login. Restricted mode keeps it while ignoring user settings.
    with TemporaryDirectory() as folder:
        options = _options(folder)
        try:
            claude_login(options)
            cmd = ["claude", "-p", "--model", model, "--effort", effort, "--output-format", "json",
                   "--json-schema", json.dumps(output_schema or schema()), "--restricted", "--tools", "",
                   "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"]
            result = _object(subprocess.run(cmd, input=_stdin(task), timeout=timeout, **options),
                             "Claude Code", model_output=True)
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Claude Code 超时，未更新缓存") from exc
        if result.get("is_error"):
            raise ValueError("Claude Code 未完成，未更新缓存")
        if not isinstance(result.get("structured_output"), dict):
            raise InvalidOutput("result", "Claude Code 缺少结构化结果，未更新缓存")
        return result["structured_output"]


def local_reader(channel):
    # Only a deliberately installed, user-owned executable. Never look in the checkout,
    # a supplied data directory, or PATH for a default reader.
    if channel not in ("wechat-review", "github", "github-readme", "community", "news", "events"):
        raise ValueError("未知的本机处理渠道")
    path = Path.home() / ".config" / "my-ai-news" / "briefs" / channel
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022
            or not os.access(path, os.X_OK)):
        raise ValueError(f"本机 {channel} 处理程序必须归当前用户所有、可执行，且不可由其他用户写入")
    return path


def local(path, task, *, timeout=600):
    with TemporaryDirectory() as folder:
        try:
            result = subprocess.run([str(path)], cwd=folder, input=json.dumps(task, ensure_ascii=False),
                                    capture_output=True, text=True, encoding="utf-8", timeout=timeout,
                                    env={"HOME": str(Path.home()), "PATH": os.defpath})
        except subprocess.TimeoutExpired as exc:
            raise ValueError("本机处理程序超时") from exc
    output = _object(result, "本机处理程序")
    model = agent_files.text(output.pop("model", None), limit=90)
    usage = output.pop("usage", {})
    fields = {"input_tokens", "output_tokens", "estimated_nano_usd"}
    if (not isinstance(usage, dict) or not usage.keys() <= fields
            or any(type(n) is not int or n < 0 for n in usage.values())):
        raise ValueError("本机处理程序返回的用量无效")
    return output, model, usage


def in_order(task, result):
    """For reviews that accept reordered rows. Leave malformed IDs for _partition to reject individually."""
    rows = result.get("items") if isinstance(result, dict) else None
    if isinstance(rows, list):
        places = {item["id"]: n for n, item in enumerate(task["items"])}

        def position(row):
            key = row.get("id") if isinstance(row, dict) else None
            return places.get(key, len(places)) if isinstance(key, str) else len(places)

        rows.sort(key=position)
    return result


def _partition(task, output, validate, label):
    """Keep only unambiguous valid rows. Never infer an ID from position or title."""
    if not isinstance(output, dict) or set(output) != {"items"} or not isinstance(output["items"], list):
        raise InvalidOutput("items", f"{label}结果没有符合要求的 items 数组")
    rows = output["items"]
    if len(rows) > len(task["items"]):
        raise InvalidOutput("items", f"{label}结果多于请求数量")
    keyed = [r for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)]
    counts = Counter(r["id"] for r in keyed)
    by_id = {r["id"]: r for r in keyed if counts[r["id"]] == 1}
    ids = [item["id"] for item in task["items"]]
    if [k for k in by_id if k in ids] != [k for k in ids if k in by_id]:
        raise InvalidOutput("id", f"{label}结果编号顺序不符")
    accepted, valid, missing, issues = [], [], [], {}
    for item in task["items"]:
        token = item["id"]
        if token in by_id:
            try:
                validate({"items": [item]}, {"items": [by_id[token]]})
            except ValueError as exc:
                issues[token] = exc
            else:
                accepted.append(item)
                valid.append(by_id[token])
                continue
        else:
            issues[token] = InvalidOutput("id", "返回了重复编号" if counts[token] else "没有返回对应编号的结果")
        missing.append(item)
    return dict(task, items=accepted), dict(items=valid), missing, issues


class InvalidItems(ValueError):
    """All batches were tried. Some rows failed validation or exceeded the input limit."""


def _log_usage(label, calls, seconds, applied, usage):
    """Whoever started this command may ask what it cost. The file is named by them and only ever added to."""
    if calls:
        record = dict(usage, label=label, calls=calls, seconds=round(seconds, 1))
        if applied is not None:
            record["applied"] = applied
            if applied and batch_slots():
                record["written_at"] = int(time.time())
        _append_usage(record)


def log_failure(exc):
    """Tell the daily runner whether any batches went untried. Keep the public CLI's exit status."""
    _append_usage(dict(review_failure="partial" if isinstance(exc, InvalidItems) else "error",
                       calls=0, seconds=0, applied=0))


def log_limit(remaining):
    """Work held by the configured cap at selection time. It's neither a failure nor a request."""
    if remaining > 0:
        _append_usage(dict(held_by_limit=remaining))


def limited(items, limit):
    selected = items[:limit]
    log_limit(len(items) - len(selected))
    return selected


def review_window():
    """Only the automatic queue postpones a second failed validation until the next sweep."""
    return os.environ.get("MY_AI_NEWS_REVIEW_WINDOW", "")


def collecting():
    """A scheduled collector is still adding accounts. Leave a short last batch for the final pass."""
    return os.environ.get("MY_AI_NEWS_FULL_BATCHES") == "1"


def streamed(items):
    """Charge an early pass against the same item allowance, including attempts that may fail."""
    _append_usage({"streamed": len(items)})
    return items


def after_failures(items, failed, key):
    """Set aside an unchanged input that already failed both tries, never consume a new item's place."""
    if not failed:
        return items
    ready = [item for item in items if key(item) not in failed]
    if len(ready) < len(items):
        _append_usage(dict(held_by_validation=len(items) - len(ready)))
    return ready


def _append_usage(record):
    path = os.environ.get("MY_AI_NEWS_USAGE")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass  # Keeping count must never cost a result.


def batch_slots():
    """How many calls the queue assigned to this stage, or zero for a manual run."""
    cap = os.environ.get("MY_AI_NEWS_BATCH_WORKERS", "")
    return int(cap) if cap in ("1", "2", "3") else 0


def concurrency(workers):
    """Concurrent channels share a subscription. Never exceed either limit."""
    return min(batch_slots() or workers, workers)


def _rounds(tasks, workers, automatic):
    """In scheduled work send unread material before spending another call on individual failures."""
    if automatic:
        yield tasks
    else:
        stream = iter(tasks)
        while wave := list(islice(stream, workers)):
            yield wave


def _dispatch(tasks, pool, read, workers, automatic, errors):
    """Refill a free worker without waiting for another slow call. Drain in-flight work on failure."""
    remaining = enumerate(tasks)
    active = {}
    while True:
        if not errors:
            for index, task in islice(remaining, workers - len(active)):
                active[pool.submit(read, task)] = index, task
        if not active:
            return
        done = wait(active, return_when=FIRST_COMPLETED).done if automatic else list(active)
        for job in done:
            index, task = active.pop(job)
            yield index, task, job


def run_batches(tasks, read, workers, write, validate, label, *, defer_invalid=False, on_invalid=None,
                rebatch=None):
    """Read a fixed snapshot, then revalidate and commit on the main thread under the writer lock."""
    start = time.monotonic()
    usage = Counter()
    reported = 0.0
    calls = applied = selected = 0
    rejected = []
    workers = concurrency(workers)
    automatic = bool(batch_slots())
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for wave in _rounds(tasks, workers, automatic):
            for attempt in range(2):
                errors, retry = [], {}
                for index, task, job in _dispatch(wave, pool, read, workers, automatic, errors):
                    if not attempt:
                        selected += len(task["items"])
                    calls += 1
                    model = None
                    tokens, written = {}, 0
                    try:
                        output, model, tokens = job.result()
                        usage.update(tokens)
                        accepted, result, missing, issues = _partition(task, output, validate, label)
                        if issues and on_invalid:
                            on_invalid(task, issues, model, attempt + 1)
                        if accepted["items"]:
                            written = write(accepted, result, model)
                            applied += written
                        if missing:
                            if attempt and defer_invalid:
                                rejected.extend(item["id"] for item in missing)
                            elif attempt:
                                errors.append(f"补跑后仍有 {len(missing)} 条未通过校验")
                            else:
                                retry[index] = dict(task, items=missing)
                    except InvalidOutput as exc:
                        if on_invalid:
                            on_invalid(task, {item["id"]: exc for item in task["items"]}, model, attempt + 1)
                        errors.append(str(exc))
                    except (OSError, ValueError, CollectionError) as exc:
                        errors.append(str(exc))
                    finally:
                        # A later request may time out and take this process with it. Checkpoint each
                        # result, sharing wall time across parallel jobs and rounding only the running total.
                        elapsed = round(time.monotonic() - start, 1)
                        if attempt and automatic:
                            tokens = dict(tokens, retry_calls=1, retry_items=len(task["items"]))
                        _log_usage(label, 1, elapsed - reported, written, tokens)
                        reported = elapsed
                if errors:
                    # Several batches that failed for one reason say it once.
                    told = [f"{text}（{n} 批）" if n > 1 else text for text, n in Counter(errors).items()]
                    raise ValueError("。".join(told) + f"。已写入 {applied} 条，未完成条目下次继续")
                if not retry:
                    break
                wave = [retry[k] for k in sorted(retry)]
                if automatic and rebatch:
                    # Only the channel knows which inputs it can combine, and its item/byte caps.
                    wave = rebatch([row for task in wave for row in task["items"]])
    summary = f"{label}调用 {calls} 次，用时 {time.monotonic()-start:.1f} 秒"
    if "input_tokens" in usage and "output_tokens" in usage:
        total = usage["input_tokens"] + usage["output_tokens"]
        summary += f"，输入 {usage['input_tokens']:,}、输出 {usage['output_tokens']:,}，共 {total:,} token"
    elif "input_tokens" in usage:
        summary += f"，已报告输入 {usage['input_tokens']:,} token"
    elif "output_tokens" in usage:
        summary += f"，已报告输出 {usage['output_tokens']:,} token"
    if "estimated_nano_usd" in usage:
        summary += f"，费用估算 ${usage['estimated_nano_usd'] / 1e9:.6f}"
    if rejected:
        raise InvalidItems(f"{summary}。已写入 {applied} 条，补跑后仍有 {len(rejected)} 条未通过校验，"
                           f"下次继续处理 {'、'.join(rejected)}")
    return summary + f"。已写入 {applied} 条，跳过 {selected - applied} 条"
