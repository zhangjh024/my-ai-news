"""What scripts/unmerged.py says about work that has not reached main. Everything happens in throwaway repositories."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
import importlib.util
import os
import shutil
import subprocess

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/unmerged.py"
spec = importlib.util.spec_from_file_location("unmerged", SCRIPT)
unmerged = importlib.util.module_from_spec(spec)
spec.loader.exec_module(unmerged)


class Unmerged(TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        kept = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        person = {f"GIT_{who}_{key}": value for who in ("AUTHOR", "COMMITTER")
                  for key, value in dict(NAME="dev", EMAIL="dev@example.com").items()}
        self.enterContext(mock.patch.dict(os.environ, {**kept, **person, "GIT_CONFIG_GLOBAL": os.devnull,
                                                       "GIT_CONFIG_NOSYSTEM": "1"}, clear=True))
        self.hub, self.repo = base / "hub.git", base / "repo"
        self.git("init", "-q", "--bare", "-b", "main", str(self.hub), where=base)
        self.git("init", "-q", "-b", "main", str(self.repo), where=base)
        self.git("remote", "add", "origin", str(self.hub))
        self.commit("start", day="2026-12-01")
        self.git("push", "-q", "origin", "main")

    def git(self, *args, where=None):
        return subprocess.run(["git", *args], cwd=where or self.repo, check=True, capture_output=True, text=True).stdout

    def commit(self, name, day="2026-12-20", where=None):
        (Path(where or self.repo) / name).write_text(name)
        self.git("add", name, where=where)
        with mock.patch.dict(os.environ, GIT_AUTHOR_DATE=day + "T12:00:00Z", GIT_COMMITTER_DATE=day + "T12:00:00Z"):
            self.git("commit", "-q", "-m", name, where=where)

    def report(self):
        return unmerged.report(self.repo)

    def test_a_pushed_branch_is_reported_until_it_is_merged(self):
        self.assertIn("要合的都合进 main 了", self.report())
        self.git("switch", "-q", "-c", "work")
        self.commit("one", day="2026-12-12")
        self.commit("two")
        self.git("push", "-q", "origin", "work")
        said = self.report()
        self.assertIn("分支 work：2 个提交，最早的是 2026-12-12\n", said)
        self.assertIn("要不要开 PR", said)
        self.commit("three")
        self.assertIn("分支 work：3 个提交，最早的是 2026-12-12，其中 1 个只在这台电脑上", self.report())
        # Merged on GitHub with a merge commit. The branch goes on, and only what is new is reported.
        self.git("push", "-q", "origin", "work")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "work")
        self.git("push", "-q", "origin", "main")
        self.assertIn("要合的都合进 main 了", self.report())
        self.git("switch", "-q", "work")
        self.commit("four", day="2026-12-23")
        self.assertIn("分支 work：1 个提交，最早的是 2026-12-23，其中 1 个只在这台电脑上", self.report())

    def test_content_that_main_already_has_is_not_reported(self):
        self.git("switch", "-q", "-c", "work")
        self.commit("one")
        self.commit("two")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--squash", "work")
        self.git("commit", "-q", "-m", "squashed")
        self.assertIn("分支 main：1 个提交", self.report())  # Committed here on main, and not pushed yet.
        self.git("push", "-q", "origin", "main")
        self.assertIn("要合的都合进 main 了", self.report())

    def test_work_outside_any_pushed_branch_is_found(self):
        self.git("switch", "-q", "-c", "gone")
        self.commit("one")
        self.git("push", "-q", "origin", "gone")
        self.git("switch", "-q", "main")
        self.git("branch", "-q", "-D", "gone")
        self.git("--git-dir", str(self.hub), "branch", "-q", "-D", "gone")  # Deleted on GitHub without a merge.
        loose = self.repo.parent / "loose"
        self.git("worktree", "add", "-q", "--detach", str(loose))
        self.commit("two", where=loose)
        (loose / "draft").write_text("draft")
        (self.repo / "start").write_text("shelved")
        self.git("stash", "-q")
        said = self.report()
        self.assertIn("分支 gone：1 个提交", said)
        self.assertIn(f"目录 {loose}：1 个提交不属于任何分支，只在这台电脑上", said)
        self.assertIn(f"目录 {loose}：1 个文件", said)
        self.assertIn("git stash 里有 1 份", said)
        self.assertNotIn(f"目录 {self.repo}：", said)

    def test_a_branch_left_out_on_purpose_and_a_lost_connection(self):
        for name in ("work", "experiment"):
            self.git("switch", "-q", "-c", name, "main")
            self.commit(name)
        shutil.rmtree(self.hub)
        with mock.patch.dict(unmerged.NOT_MERGING, {"experiment": "没有采用"}, clear=True):
            said = self.report()
        self.assertIn("没连上 GitHub", said)
        self.assertIn("分支 work：1 个提交", said)
        self.assertNotIn("分支 experiment", said)
        self.assertIn("定了不合并，不用再问：experiment（没有采用）", said)
        before = self.git("for-each-ref"), self.git("status", "--porcelain")
        self.report()
        self.assertEqual(before, (self.git("for-each-ref"), self.git("status", "--porcelain")))
