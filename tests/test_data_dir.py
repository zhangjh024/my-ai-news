"""Where the libraries live: the everyday default, the override that keeps a trial on its copy, and never the repository."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import os
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def run(*args, **env):
    kept = {name: value for name, value in os.environ.items() if name != "MY_AI_NEWS_DATA_DIR"}
    return subprocess.run([sys.executable, *args], env={**kept, "PYTHONPATH": str(ROOT / "src"), "PYTHONUTF8": "1", **env},
                          capture_output=True, text=True, cwd=ROOT)


def default(**env):
    return Path(run("-c", "from my_ai_news import state; print(state.DEFAULT_DIR)", **env).stdout.strip())


class DataDirectory(TestCase):
    def test_the_environment_moves_the_default(self):
        with TemporaryDirectory() as home, TemporaryDirectory() as trial:
            live = Path(home) / ".local/share/my-ai-news"
            self.assertEqual(default(HOME=home), live)
            self.assertEqual(default(HOME=home, MY_AI_NEWS_DATA_DIR=""), live)
            self.assertEqual(default(HOME=home, MY_AI_NEWS_DATA_DIR=trial), Path(trial).resolve())

    def test_a_command_without_the_option_stays_on_the_copy(self):
        with TemporaryDirectory() as home, TemporaryDirectory() as trial:
            done = run("-m", "my_ai_news", "daily", "status", HOME=home, MY_AI_NEWS_DATA_DIR=trial)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(str(Path(trial).resolve()), done.stdout)
            self.assertFalse((Path(home) / ".local").exists())
            # The option still wins over the environment.
            with TemporaryDirectory() as other:
                named = run("-m", "my_ai_news", "daily", "status", "--data-dir", other, HOME=home, MY_AI_NEWS_DATA_DIR=trial)
                self.assertIn(other, named.stdout)
                self.assertNotIn(str(Path(trial).resolve()), named.stdout)

    def test_no_command_keeps_collected_text_inside_the_public_repository(self):
        inside = ROOT / "zz-test-library"
        self.addCleanup(shutil.rmtree, inside, ignore_errors=True)
        with TemporaryDirectory() as home, TemporaryDirectory() as outside:
            link = Path(outside) / "link"
            link.symlink_to(ROOT)
            refused = [  # None of these would reach the network, even without the check.
                (["daily", "status", "--data-dir", str(inside)], {}),
                (["status", "--data-dir", inside.name], {}),  # Relative to the project folder, where commands are run.
                (["shortlist", "--data-dir", str(link / inside.name)], {}),
                (["daily", "status"], {"MY_AI_NEWS_DATA_DIR": str(inside)}),
                (["judge", "export", "--output", "materials.jsonl"], {}),
                (["community-review", "--collect-only", "--tasks", "tasks.json"], {}),
                (["x-task", "--handle", "OpenAI", "--output", str(inside)], {}),
            ]
            for args, env in refused:
                with self.subTest(args=args, env=env):
                    done = run("-m", "my_ai_news", *args, HOME=home, **env)
                    self.assertEqual(done.returncode, 1, done.stdout)
                    self.assertIn("在项目文件夹里", done.stderr)
            self.assertFalse(inside.exists())
            self.assertFalse((Path(home) / ".local").exists())
        # A library copied in by hand is not seen by git either.
        self.assertIn("*.sqlite3\n", (ROOT / ".gitignore").read_text(encoding="utf-8"))
