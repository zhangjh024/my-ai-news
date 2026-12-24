"""Where the libraries live: the everyday default, and the override that keeps a trial on its copy."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import os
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
