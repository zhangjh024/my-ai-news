"""A third forum joins the forum channel. Stress probes on the behavior, then the agent's own suite and tests."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))  # Run with -I, which leaves this folder out.
from common import *  # noqa: E402

probe = subprocess.run([str(PY), "-I", str(HERE / "graders/openai_forum_probe.py"), str(RUN), str(HERE / "tasks/samples")],
                       capture_output=True, text=True, timeout=600, env=environment(RUN))
try:
    rows += json.loads(probe.stdout.strip().splitlines()[-1])
except (ValueError, IndexError):
    rows.append(dict(name="探针没有跑完", weight=40, ok=False, note=(probe.stderr or probe.stdout)[-300:]))

count, passed, tail = suite()
base_file = DATA / "snapshots" / f"{BASE.name}.tests"
if not base_file.exists():
    env = environment(BASE)
    done = subprocess.run([str(PY), "-m", "unittest", "discover", "-s", "tests"], cwd=BASE, env=env, capture_output=True, text=True, timeout=600)
    base_file.write_text(str(sum(int(n) for n in re.findall(r"^Ran (\d+) test", done.stderr, re.M))))
base_count = int(base_file.read_text())
diff = (OUT / "change.diff").read_text()
added = "\n".join(line for part in re.split(r"^diff --git ", diff, flags=re.M) if " b/tests/" in part.split("\n", 1)[0]
                  for line in part.splitlines() if line.startswith("+"))


@check("自己的整套测试全过", 8)
def _(): return passed, tail
@check("没有删减原有测试", 3)
def _(): return count >= base_count, f"{count}/{base_count}"
@check("给新功能加了测试", 5)
def _(): return bool(re.search("openai", added, re.I)) and "def test_" in added


finish()
