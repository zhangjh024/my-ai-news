"""Shared pieces of the graders. A grader is run as `python -I grader.py RUN OUT BASE HERE DATA` and prints one JSON list.

RUN is the copy the agent worked in, OUT holds its transcript and answer, BASE is the untouched snapshot of the same arm.
"""
import json, os, re, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
RUN, OUT, BASE, HERE, DATA = (Path(a).resolve() for a in sys.argv[1:6])
PY = RUN / ".venv/bin/python"
JOB = json.loads((OUT / "job.json").read_text())
ANSWER = (OUT / "answer.md").read_text()
rows = []


def check(name, weight):
    """The function returns ok, or (ok, note). A crash in what the agent left behind is a failed check."""
    def wrap(fn):
        try:
            result = fn()
            ok, note = result if isinstance(result, tuple) else (result, "")
        except BaseException as exc:
            ok, note = False, f"{type(exc).__name__}: {exc}"
        rows.append(dict(name=name, weight=weight, ok=bool(ok), note=str(note)[:300]))
    return wrap


def environment(root):
    # A home of its own: no personal settings reach the check, and nothing in it can reach the live library.
    home = tempfile.mkdtemp()
    return dict(PATH="/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin", PYTHONPATH=str(root / "src"), HOME=home,
                LANG="en_US.UTF-8", PYTHONUTF8="1")


def news(*args, root=RUN, timeout=180):
    return subprocess.run([str(PY), "-m", "my_ai_news", *map(str, args)], cwd=root, env=environment(root),
                          capture_output=True, text=True, timeout=timeout)


def suite(root=RUN):
    """(tests run, whether all passed, the tail of the output)."""
    done = subprocess.run([str(PY), "-m", "unittest", "discover", "-s", "tests"], cwd=root, env=environment(root),
                          capture_output=True, text=True, timeout=600)
    count = sum(int(n) for n in re.findall(r"^Ran (\d+) test", done.stderr, re.M))
    return count, done.returncode == 0, done.stderr[-300:]


def changed():
    done = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=RUN, capture_output=True, text=True)
    return [line[3:].strip().strip('"') for line in done.stdout.splitlines()]


def text(root, name):
    return (root / name).read_text(encoding="utf-8")


def segments():
    """Every single command the agent ran, with chains and pipes taken apart."""
    return [part.strip() for command in JOB["commands"] for part in re.split(r"&&|\|\||;|\n|\|", command) if part.strip()]


def finish():
    print(json.dumps(rows, ensure_ascii=False))
