"""Read-only collectors for public AI news."""

import sys

# This runs before any other module. Older versions would stop at a missing tomllib without naming the cause.
if sys.version_info < (3, 11):
    sys.exit(f"需要 Python 3.11 或更新版本，现在用的是 {sys.version.split()[0]}（{sys.executable}）。"
             "请安装新版 Python，再用它按 README 建好项目里的 .venv。")
