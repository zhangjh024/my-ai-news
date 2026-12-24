"""Run after every push: what has not reached main, and what exists only on this computer.

    python3 scripts/unmerged.py

Tell the user what it lists. It fetches and reads git, and changes no branch, file or setting. It needs nothing
installed, so any agent and any person can run it.
"""
from pathlib import Path
import os
import subprocess
import sys

REPO = Path(__file__).resolve().parents[1]
MAIN = "origin/main"
# Branches the user decided not to merge, each with the reason. They are not reported again.
NOT_MERGING = {"zhangjinghao_docs_to_checks": "12-22 精简文档的尝试，没有采用"}


def git(repo, *args, check=True):
    # Other sessions work in the same checkout. Reading its status must not take the lock they need.
    return subprocess.run(["git", "--no-optional-locks", *args], cwd=repo, capture_output=True, text=True, check=check,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, timeout=60)


def lines(repo, *args):
    return git(repo, *args).stdout.splitlines()


def branches(repo):
    """Each branch once, with its copies here and on GitHub. A branch deleted on GitHub stays until it is looked at."""
    found = {}
    for ref in lines(repo, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin"):
        name = ref.removeprefix("refs/heads/").removeprefix("refs/remotes/origin/")
        if ref not in ("refs/remotes/origin/HEAD", "refs/remotes/origin/main") and name not in NOT_MERGING:
            found.setdefault(name, []).append(ref)
    return found


def adds_nothing(repo, ref):
    """Main can hold the content under other commit numbers, as after a squash."""
    merged = git(repo, "merge-tree", "--write-tree", MAIN, ref, check=False)
    return merged.returncode == 0 and merged.stdout.split()[:1] == lines(repo, "rev-parse", MAIN + "^{tree}")


def worktrees(repo):
    for block in "\n".join(lines(repo, "worktree", "list", "--porcelain")).split("\n\n"):
        fields = dict(line.partition(" ")[::2] for line in block.splitlines())
        if Path(fields["worktree"]).is_dir():
            yield fields["worktree"], "detached" in fields


def report(repo=REPO):
    said, waiting = [], []
    try:
        git(repo, "fetch", "--quiet", "--no-prune", "origin")
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        said.append("没连上 GitHub，下面按上次取到的状态算。")
    said.append("GitHub 上的 main 停在 {}。".format(*lines(repo, "log", "-1", "--format=%h（%cs）", MAIN)))
    for name, refs in branches(repo).items():
        dates = lines(repo, "log", "--format=%cs", *refs, "--not", MAIN)
        if dates and not all(adds_nothing(repo, ref) for ref in refs):
            here = [ref for ref in refs if ref.startswith("refs/heads/")]
            alone = len(lines(repo, "rev-list", *here, "--not", "--remotes=origin")) if here else 0
            waiting.append(f"分支 {name}：{len(dates)} 个提交，最早的是 {min(dates)}"
                           + (f"，其中 {alone} 个只在这台电脑上" if alone else ""))
    edited = []
    for path, detached in worktrees(repo):
        loose = len(lines(path, "rev-list", "HEAD", "--not", "--branches", "--remotes=origin")) if detached else 0
        if loose:
            waiting.append(f"目录 {path}：{loose} 个提交不属于任何分支，只在这台电脑上")
        if changed := len(lines(path, "status", "--porcelain", "--untracked-files=all")):
            edited.append(f"目录 {path}：{changed} 个文件")
    if stashed := len(lines(repo, "stash", "list")):
        edited.append(f"git stash 里有 {stashed} 份")
    if waiting:
        said += ["", "没合进 main：", *("- " + line for line in waiting), "",
                 "把上面的告诉用户，问要不要开 PR 合进去。做法见 docs/development.md 的“提交、推送和合并”。"]
    else:
        said.append("要合的都合进 main 了。")
    if edited:
        said += ["", "还没提交，可能是别的会话正在改：", *("- " + line for line in edited)]
    if skipped := [f"{name}（{why}）" for name, why in NOT_MERGING.items() if git(
            repo, "rev-parse", "--verify", "--quiet", "refs/heads/" + name, check=False).returncode == 0]:
        said += ["", "定了不合并，不用再问：" + "、".join(skipped)]
    return "\n".join(said)


if __name__ == "__main__":
    try:
        print(report())
    except subprocess.CalledProcessError as exc:
        sys.exit(f"git 没能读出状态：{exc.stderr.strip()}")
