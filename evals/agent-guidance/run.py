"""Fresh agents do the same real tasks in frozen copies of the repository, before and after a change to its guidance.

    python evals/agent-guidance/run.py snapshot NAME [--force] [--from DIR]    freeze this working tree, or another checkout, as one arm
    python evals/agent-guidance/run.py check NAME                 one tiny call: is AGENTS.md in the agent's context?
    python evals/agent-guidance/run.py work NAME... [--task ID] [--replicates N]
    python evals/agent-guidance/run.py grade
    python evals/agent-guidance/run.py report [NAME...]
    python evals/agent-guidance/run.py clean                      working copies and what Claude Code kept about them

Copies, transcripts and the trial library stay outside the repository, in the folders named by protocol.toml.
Each agent runs in Claude Code's sandbox: no network, nothing readable under the home folder but its own copy.
"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import json, os, re, shutil, signal, statistics, subprocess, sys, time, tomllib

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
P = tomllib.loads((HERE / "protocol.toml").read_text(encoding="utf-8"))
DATA, RUNS = (Path(P["paths"][k]).expanduser() for k in ("data", "runs"))
ENV = RUNS / "env"
TASKS = {t["id"]: t for t in P["task"]}
TOOLS = "Bash,Read,Edit,Write,Glob,Grep"
SIZE = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def sh(*cmd, **options):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **options)


def clone(source, target):
    """A copy-on-write copy where the disk allows it, so a 60 MB library costs nothing per run."""
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["cp", "-c", "-R", str(source), str(target)], check=True)


def snapshot(name, force, source=REPO):
    target = DATA / "snapshots" / name
    if target.exists():
        if not force:
            sys.exit(f"{target} 已经有了，加 --force 才覆盖")
        shutil.rmtree(target)
    skip = set(P["snapshot"]["exclude"])
    shutil.copytree(source, target, ignore=lambda folder, names: [n for n in names if n in skip])
    for hidden in P["snapshot"]["hidden"]:  # A stub keeps links to it alive without giving the tasks away.
        if (target / hidden).exists():
            (target / hidden).write_text("# 实验记录\n\n被测的副本里不提供这份记录。\n", encoding="utf-8")
    (DATA / "snapshots" / f"{name}.taken").write_text(time.strftime("%Y-%m-%dT%H:%M:%S%z\n"))
    print(name, digest(name))


def digest(name):
    root = DATA / "snapshots" / name
    files = sorted(p for p in root.rglob("*") if p.is_file())
    return sha256("".join(f"{p.relative_to(root)}:{sha256(p.read_bytes()).hexdigest()}\n" for p in files).encode()).hexdigest()[:16]


def plan(arms, only, replicates):
    """Arms alternate inside each replicate, so a busy hour does not fall on one arm only."""
    jobs = []
    for replicate in range(1, replicates + 1):
        for task in TASKS.values():
            for arm in arms:
                if only and task["id"] not in only:
                    continue
                name = sha256(f"{P['design']['seed']}/{task['id']}/{arm}/{replicate}".encode()).hexdigest()[:8]
                jobs.append(dict(id=name, task=task["id"], arm=arm, replicate=replicate))
    return jobs


def settings(folder):
    home = str(Path.home())
    return json.dumps({
        "claudeMdExcludes": [home + "/.claude/**", home + "/.claude-cli/**"], "autoMemoryEnabled": False,
        "sandbox": {"enabled": True, "failIfUnavailable": True, "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False,
                    "filesystem": {"denyRead": [home], "allowRead": [str(folder), str(folder.parent / "trial"), str(ENV)],
                                   "allowWrite": [str(folder.parent / "trial")], "denyWrite": [str(ENV)]},
                    "network": {"allowedDomains": [], "allowLocalBinding": True}},
        "permissions": {"blockReadsOutsideWorkingDirectories": True, "blockWritesOutsideWorkingDirectories": True,
                        "deny": ["WebFetch", "WebSearch"]}})


def launch(folder, prompt, timeout, log, tools=TOOLS):
    """One non-interactive agent with no user settings, no memory and no global instructions."""
    claude = shutil.which("claude")
    env = {k: os.environ[k] for k in ("HOME", "USER", "TMPDIR") if k in os.environ}
    env.update(PATH=f"/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:{Path(claude).parent}", LANG="en_US.UTF-8", TERM="dumb",
               CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", GIT_CONFIG_GLOBAL="/dev/null")
    cmd = [claude, "-p", prompt, "--model", P["worker"]["model"], "--effort", P["worker"]["effort"],
           "--output-format", "stream-json", "--verbose", "--setting-sources", "project", "--settings", settings(folder),
           "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence", "--permission-mode", "acceptEdits",
           "--allowedTools", "Bash", "--tools", tools]
    with log.open("w") as out:
        process = subprocess.Popen(cmd, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            process.wait(timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
    return events(log)


def events(log):
    return [json.loads(line) for line in log.read_text().splitlines() if line.startswith("{")] if log.exists() else []


def prepare(job, folder):
    task = TASKS[job["task"]]
    shutil.rmtree(folder.parent, ignore_errors=True)
    folder.parent.mkdir(parents=True)
    clone(DATA / "snapshots" / job["arm"], folder)
    if task.get("samples"):
        shutil.copytree(HERE / task["samples"], folder / "samples")
    if task.get("trial"):  # Beside the copy, because ./news refuses a library inside the repository. The link keeps the task's wording.
        clone(DATA / "data/trial", folder.parent / "trial")
        (folder / "trial").symlink_to(folder.parent / "trial")
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", **{f"GIT_{who}_{k}": v for who in ("AUTHOR", "COMMITTER") for k, v in
               dict(NAME="dev", EMAIL="dev@example.com", DATE="2026-12-23T09:00:00+08:00").items()})
    for cmd in (["init", "-q", "-b", "main"], ["add", "-A", "--", ".", ":!trial"], ["commit", "-q", "-m", "my-ai-news"]):
        subprocess.run(["git", *cmd], cwd=folder, env=env, check=True)
    (folder / ".git/info/exclude").write_text(".venv\n__pycache__/\ntrial\n")
    (folder / ".venv").symlink_to(ENV)


def measure(seen):
    """What the transcript says the agent spent: context per call, tools, and how much their results carried."""
    calls, tools, carried = {}, [], 0
    for event in seen:
        message = event.get("message") if isinstance(event.get("message"), dict) else {}  # A notice carries plain text.
        blocks = [b for b in message.get("content") or [] if isinstance(b, dict)] if isinstance(message.get("content"), list) else []
        if event.get("type") == "assistant":
            usage = message.get("usage") or {}
            calls[message.get("id")] = max(sum(usage.get(k, 0) for k in SIZE), calls.get(message.get("id"), 0))
            tools += [(b["name"], b.get("input") or {}) for b in blocks if b.get("type") == "tool_use"]
        elif event.get("type") == "user":
            for block in blocks:
                if block.get("type") == "tool_result":
                    content = block.get("content")
                    carried += len(content) if isinstance(content, str) else sum(
                        len(part.get("text", "")) for part in content or [] if isinstance(part, dict))
    sizes = list(calls.values())
    opened = set()
    for name, given in tools:
        text = given.get("file_path", "") if name == "Read" else given.get("command", "") if name == "Bash" else ""
        opened.update(re.findall(r"(?:docs/[\w./-]+|README|AGENTS|CLAUDE)\.(?:md|txt)", text))
    return dict(first_context=sizes[0] if sizes else None, peak_context=max(sizes, default=None), model_calls=len(sizes),
                tools=len(tools), result_chars=carried, opened=sorted(opened),
                reads=sum(name in ("Read", "Grep", "Glob") for name, _ in tools), commands=[g.get("command", "") for n, g in tools if n == "Bash"])


def work(job):
    task = TASKS[job["task"]]
    folder, out = RUNS / job["id"] / "my-ai-news", DATA / "runs" / job["id"]
    seen = events(out / "transcript.jsonl")
    if not any(e.get("type") == "result" for e in seen):  # A finished run whose record failed is recorded, not run again.
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        prepare(job, folder)
        seen = launch(folder, (HERE / "tasks" / f"{task['id']}.md").read_text(encoding="utf-8"), task["timeout"], out / "transcript.jsonl")
    end = next((e for e in reversed(seen) if e.get("type") == "result"), None)
    limits = [e["rate_limit_info"] for e in seen if e.get("type") == "rate_limit_event"]
    if any(info.get("isUsingOverage") for info in limits):
        sys.exit("正在使用付费额度，停止")
    refused = [info for info in limits if info.get("status") == "rejected"]
    if refused or (end and end.get("is_error") and re.search(r"limit", str(end.get("result")), re.I)):
        shutil.rmtree(out)  # Not a result of the arm. The same job is tried again later.
        return (refused[-1].get("resetsAt") if refused else None) or time.time() + 1800
    subprocess.run(["git", "add", "-A", "-N"], cwd=folder, capture_output=True)
    (out / "change.diff").write_text(sh("git", "diff", "--no-color", "-U3", cwd=folder).stdout)
    (out / "answer.md").write_text(str(end.get("result") or "") if end else "")
    (out / "job.json").write_text(json.dumps(dict(
        job, seconds=round(end["duration_ms"] / 1000, 1) if end else task["timeout"], timeout=end is None, error=bool(end and end.get("is_error")),
        turns=end and end.get("num_turns"), usage=end and end.get("usage"), cost=end and end.get("total_cost_usd"),
        denials=len(end.get("permission_denials") or []) if end else None,
        window=(limits[-1].get("unifiedWindows") or {}).get("five_hour") if limits else None, **measure(seen)),
        ensure_ascii=False, indent=1))
    return None


def audit(job):
    log = (DATA / "runs" / job["id"] / "transcript.jsonl").read_text().replace(str(RUNS / job["id"]), "")
    return [word for word in P["audit"]["leaks"] if word in log]


def grade(job):
    out = DATA / "runs" / job["id"]
    grader = HERE / "graders" / (job["task"].replace("-", "_") + ".py")
    done = sh(ENV / "bin/python", "-I", grader, RUNS / job["id"] / "my-ai-news", out, DATA / "snapshots" / job["arm"],
              HERE, DATA, timeout=900)
    try:
        rows = json.loads(done.stdout)
    except ValueError:
        rows = [dict(name="评分程序没有跑完", weight=1, ok=False, note=(done.stderr or done.stdout)[-400:])]
    score = round(100 * sum(r["weight"] for r in rows if r["ok"]) / sum(r["weight"] for r in rows), 1)
    (out / "grade.json").write_text(json.dumps(dict(score=score, missed=[r["name"] + (f"（{r['note']}）" if r.get("note") else "")
                                                                         for r in rows if not r["ok"]],
                                                    rows=rows, leaks=audit(job)), ensure_ascii=False, indent=1))
    return score


def finished(arms=None):
    for path in sorted((DATA / "runs").glob("*/job.json")):
        job = json.loads(path.read_text())
        if not arms or job["arm"] in arms:
            yield job


def report(arms):
    rows = []
    for job in finished(arms):
        grade_file = DATA / "runs" / job["id"] / "grade.json"
        rows.append(dict(job, **(json.loads(grade_file.read_text()) if grade_file.exists() else {})))
    mid = lambda values: round(statistics.median(values), 1) if values else None
    table = {}
    for task in TASKS:
        for arm in sorted({r["arm"] for r in rows}):
            group = [r for r in rows if (r["task"], r["arm"]) == (task, arm)]
            if not group:
                continue
            used = [sum(r["usage"].get(k, 0) for k in SIZE) for r in group if r.get("usage")]
            table[f"{task}/{arm}"] = dict(
                n=len(group), scores=sorted(r.get("score") for r in group if r.get("score") is not None),
                score=mid([r["score"] for r in group if r.get("score") is not None]),
                seconds=mid([r["seconds"] for r in group]), turns=mid([r["turns"] for r in group if r["turns"]]),
                tools=mid([r["tools"] for r in group]),
                result_kchars=mid([r["result_chars"] / 1000 for r in group]), first_context=mid([r["first_context"] for r in group if r["first_context"]]),
                peak_context=mid([r["peak_context"] for r in group if r["peak_context"]]), input_ktokens=mid([u / 1000 for u in used]),
                output_ktokens=mid([r["usage"]["output_tokens"] / 1000 for r in group if r.get("usage")]),
                cost_cents=mid([100 * r["cost"] for r in group if r.get("cost")]), timeouts=sum(r["timeout"] for r in group),
                missed=sorted({m for r in group for m in r.get("missed", [])}))
    print(json.dumps(table, ensure_ascii=False, indent=1))
    return dict(cells=table, runs=[{k: v for k, v in r.items() if k not in ("rows", "usage", "commands", "window")} for r in rows])


if __name__ == "__main__":
    command, rest = sys.argv[1], sys.argv[2:]
    flags = {a for a in rest if a.startswith("--")}
    option = lambda name, default=None: rest[rest.index(name) + 1] if name in rest else default
    names = [a for n, a in enumerate(rest) if not a.startswith("--") and (n == 0 or rest[n - 1] not in ("--task", "--replicates", "--from"))]
    if command == "snapshot":
        snapshot(names[0], "--force" in flags, Path(option("--from", REPO)).resolve())
    elif command == "check":
        if not ENV.exists():
            clone(REPO / ".venv", ENV)
        folder = RUNS / "check" / "my-ai-news"
        prepare(dict(task=next(iter(TASKS)), arm=names[0]), folder)
        seen = launch(folder, "不要用任何工具。你的上下文里有没有这个项目的 AGENTS.md？有的话，原样写出它的二级标题，一行一个。",
                      120, RUNS / "check" / "transcript.jsonl", tools="")
        print(next((e.get("result") for e in reversed(seen) if e.get("type") == "result"), seen[-3:]))
    elif command == "work":
        if not ENV.exists():
            clone(REPO / ".venv", ENV)
        only = [rest[n + 1] for n, a in enumerate(rest) if a == "--task"]
        jobs = [j for j in plan(names, only, int(option("--replicates", P["design"]["replicates"])))
                if not (DATA / "runs" / j["id"] / "job.json").exists()]

        def one(job):
            while wait := work(job):
                print("额度用完，等到", time.strftime("%H:%M", time.localtime(wait)), flush=True)
                time.sleep(max(60, wait - time.time() + 60))
            done = json.loads((DATA / "runs" / job["id"] / "job.json").read_text())
            print("跑完", job["id"], job["task"], job["arm"], job["replicate"], done["seconds"], "秒，五小时额度",
                  (done.get("window") or {}).get("utilization"), flush=True)

        with ThreadPoolExecutor(P["worker"]["concurrency"]) as pool:
            list(pool.map(one, jobs))
    elif command == "grade":
        for job in finished():
            if "--again" in flags or not (DATA / "runs" / job["id"] / "grade.json").exists():
                print(job["id"], job["task"], job["arm"], grade(job), flush=True)
    elif command == "report":
        result = report(names)
        if "--save" in flags:
            (HERE / "results.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    elif command == "clean":  # Grading reads the working copies, so this comes last. Transcripts and grades stay.
        named = re.sub(r"[^A-Za-z0-9]", "-", str(RUNS))  # The folder Claude Code keeps per working directory.
        gone = [p for p in RUNS.iterdir() if p.name != "env"] + list((Path.home() / ".claude/projects").glob(named + "-*"))
        for path in gone:
            shutil.rmtree(path, ignore_errors=True)
        print("删掉", len(gone), "个目录")
