"""Rules that keep written instructions true: links, commands, counts, file references and record layout.

Each rule is a plain function over text and returns its problems as strings, so small good and bad
samples can test the rule itself. test_docs.py applies them to the real files.
"""

import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from io import StringIO
from itertools import takewhile
import json
import re
import shlex
import unicodedata
from urllib.parse import unquote

_LINK = re.compile(r"\[[^\[\]]*\]\(\s*(?:<([^>]+)>|([^)\s]+))[^)]*\)")
_CODE = re.compile(r"(`+).+?\1")
_REFERENCE = re.compile(r"(?<![\w/.-])((?:docs|config|scripts)/[\w./-]*\w\.(?:md|txt|toml|swift)|README(?:\.md)?)"
                        r"(?:#([\w-]+))?(?: 的“([^”]+)”)?")
_PLACEHOLDERS = {"YYYY-MM-DD": "2026-01-01", "N": "1"}


def lines(text):
    """(number, line, block). block is None outside code, else the language named by the opening fence."""
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        mark = re.match(r"\s*(`{3,}|~{3,})\s*([^`]*)$", line)
        if fence is None and mark:
            fence = mark[1], mark[2].strip()
        elif fence and mark and mark[1].startswith(fence[0]) and not mark[2]:
            fence = None  # Only an equal or longer bare fence closes a block, so one can show another.
        else:
            yield number, line, fence and fence[1]


def anchors(text) -> set[str]:
    """Heading anchors as GitHub makes them. A repeated heading gets a number."""
    seen, found = {}, set()
    for _, line, block in lines(text):
        if block is None and (match := re.match(r" {0,3}#{1,6}\s+(.+?)(?:\s+#+)?\s*$", line)):
            title = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", match[1]).replace("`", "").replace("*", "").lower()
            slug = "".join(c for c in title if c in "-_ " or unicodedata.category(c)[0] in "LNM").replace(" ", "-")
            count = seen[slug] = seen.get(slug, -1) + 1
            found.add(f"{slug}-{count}" if count else slug)
    return found


def link_problems(path, text, root) -> list[str]:
    """Relative links must reach a file in the repository, and a heading that exists."""
    problems = []
    for number, line, block in lines(text):
        for link in _LINK.finditer(_CODE.sub("", line)) if block is None else ():
            target = link[1] or link[2]
            if re.match(r"[a-z][a-z0-9+.-]*:", target, re.I):
                continue
            name, _, anchor = target.partition("#")
            file = path.parent / unquote(name) if name else path
            if not file.exists():
                problems.append(f"第 {number} 行 找不到 {target}")
            elif not file.resolve().is_relative_to(root.resolve()):
                problems.append(f"第 {number} 行 {target} 在仓库外")
            elif anchor and file.suffix == ".md":
                other = text if file == path else file.read_text(encoding="utf-8")
                if unquote(anchor).lower() not in anchors(other):
                    problems.append(f"第 {number} 行 {target} 没有这个标题")
    return problems


def commands(text):
    """(line, command, whole) for each ./news call. A line in a block is meant to run exactly as written."""
    pending, start = "", 0
    for number, line, block in lines(text):
        if block is None:
            yield from ((number, call, False) for call in re.findall(r"(?<!`)`(\./news [^`]+)`(?!`)", line))
            continue
        part = line.strip()
        if pending or part.startswith("./news "):
            start = start if pending else number
            pending += part.removesuffix("\\") + " "
            if not part.endswith("\\"):
                yield start, pending.strip(), True
                pending = ""


def _words(command):
    """The arguments up to a pipe, redirect, second command or comment, with metavars filled in."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    words = takewhile(lambda word: not set(word) <= set("|&;<>()"), lexer)
    return [_PLACEHOLDERS.get(word, word) for word in words][1:]


def _unknown(words, parser):
    """A mention may leave out values and required options. Its names must still exist."""
    for word in words:
        choices = next((a.choices for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)
        if re.match(r"--?[a-z]", word):
            if word.split("=")[0] not in parser._option_string_actions:
                return f"没有选项 {word}"
        elif choices is not None and word not in ("...", "…"):
            if word not in choices:
                return f"没有子命令 {word}"
            parser = choices[word]
    return ""


def command_problems(text, parser) -> list[str]:
    problems = []
    for number, command, whole in commands(text):
        try:
            words = _words(command)
        except ValueError as exc:
            problems.append(f"第 {number} 行 {command}：{exc}")
            continue
        issue = "" if whole else _unknown(words, parser)
        if whole:
            error = StringIO()
            try:
                with redirect_stderr(error), redirect_stdout(StringIO()):
                    parser.parse_args(words)
            except SystemExit as exc:
                issue = exc.code and error.getvalue().strip().splitlines()[-1]
        if issue:
            problems.append(f"第 {number} 行 {command}：{issue}")
    return problems


def option_problems(text, parser) -> list[str]:
    """An option named on its own, such as `--status`, has to belong to some ./news command."""
    known, parsers = set(), [parser]
    while parsers:
        parser = parsers.pop()
        known.update(parser._option_string_actions)
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                parsers.extend(action.choices.values())
    return [f"第 {number} 行 {name} 不是 ./news 的选项。别的程序的选项请连程序名一起写"
            for number, line, block in lines(text) if block is None
            for name in re.findall(r"(?<!`)`(--[a-z][a-z-]*[a-z])(?![\w*-])[^`]*`(?!`)", line) if name not in known]


def count_problems(text) -> list[str]:
    """A heading that ends in （46 个） needs exactly 46 table rows before the next heading."""
    problems, section, rows, table = [], None, 0, False

    def close():
        if section and rows != section[1]:
            problems.append(f"第 {section[0]} 行 标题写了 {section[1]} 个，表格里是 {rows} 个")

    for number, line, block in lines(text):
        if block is None and re.match(r"#{1,6} ", line):
            close()
            stated = re.search(r"（(\d+) 个）\s*$", line)
            section, rows, table = stated and (number, int(stated[1])), 0, False
        elif not line.startswith("|"):
            table = False
        elif re.fullmatch(r"[|\s:-]+", line):
            table = True
        else:
            rows += table
    close()
    return problems


def reference_problems(text, root) -> list[str]:
    """Documents named in code and configuration, such as 见 docs/a.md 的“标题”, must exist."""
    problems = []
    for name, anchor, heading in _REFERENCE.findall(text):
        file = root / ("README.md" if name.startswith("README") else name)
        if not file.is_file():
            if not name.startswith("README"):  # The word README usually means some other project's.
                problems.append(f"找不到 {name}")
        elif (anchor or heading) and "{" not in heading:  # Filled in when the message is printed.
            known = anchors(file.read_text(encoding="utf-8"))
            if not known & anchors("# " + (heading or anchor)):
                problems.append(f"{name} 没有“{heading or anchor}”")
    return problems


def layout_problems(docs) -> list[str]:
    """Every platform folder holds a list of its own name. A decision file is general or named after a platform."""
    platforms = {path.name for path in (docs / "sources").iterdir() if path.is_dir() and path.name[0].isalnum()}
    return ([f"sources/{name}/ 里没有 {name}.md" for name in sorted(platforms)
             if not (docs / "sources" / name / f"{name}.md").is_file()]
            + [f"decisions/{path.name} 不对应任何平台文件夹" for path in sorted((docs / "decisions").glob("*.md"))
               if path.stem not in platforms | {"general"}])


def list_problems(text) -> list[str]:
    """A source list holds tables under headings, with notes only as quotes. The program and the reader parse it."""
    problems, width, names, addresses = [], 0, {}, {}
    for number, line, block in lines(text):
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
        if block is not None or (line.strip() and not line.startswith(("#", ">", "|", "<!--"))):
            problems.append(f"第 {number} 行 清单里只放信源，方法和说明写进同一文件夹的其他文档")
        elif not line.startswith("|"):
            width, names = 0, {}  # Two companies can both have a Newsroom. One address is always one source.
        elif not width:
            width = len(cells)
            if cells[0] != "名称":
                problems.append(f"第 {number} 行 表格第一列应为名称")
        elif len(cells) != width:
            problems.append(f"第 {number} 行 有 {len(cells)} 列，表头是 {width} 列")
        elif not re.fullmatch(r":?-+:?", cells[0]):
            for value, seen in zip(cells, (names, addresses)):
                if value and (first := seen.setdefault(value, number)) != number:
                    problems.append(f"第 {number} 行 {value} 和第 {first} 行重复")
    return problems


def decision_problems(text) -> list[str]:
    """Each entry opens with the day it was decided, oldest first. Open questions, if any, come last.

    One order everywhere means a new entry always goes right above the open questions, and of two entries
    on the same matter the lower one is the one in force.
    """
    titles = [(number, line[3:].strip()) for number, line, block in lines(text)
              if block is None and line.startswith("## ")]
    problems, latest = [], date.min
    for place, (number, title) in enumerate(titles, 1):
        if title == "待定":
            if place < len(titles):
                problems.append(f"第 {number} 行 “待定”要放在最后")
            continue
        try:
            day = date.fromisoformat(title[:10] if re.match(r"\d{4}-\d\d-\d\d( |$)", title) else "")
        except ValueError:
            problems.append(f"第 {number} 行 “{title}”没有以日期开头")
            continue
        if day < latest:
            problems.append(f"第 {number} 行 “{title}”排在更晚的条目后面，条目按日期从早到晚排")
        latest = max(latest, day)
    return problems


def prompt_link_problems(text, active) -> list[str]:
    """A guide that links a prompt file should show the version the program loads."""
    return [f"{target} 不是程序现在用的版本" for target in re.findall(r"\]\(([^)\s]+\.txt)\)", text)
            if unquote(target).rsplit("/", 1)[-1] not in active]


def json_blocks(text):
    """(line, value) for each ```json block. A block with one object per line gives each object."""
    blocks = []
    for number, line, language in lines(text):
        if language == "json":
            if not blocks or number != blocks[-1][0] + len(blocks[-1][1]):
                blocks.append((number, []))
            blocks[-1][1].append(line)
    for start, rows in blocks:
        try:
            yield start, json.loads("\n".join(rows))
        except ValueError:
            yield from ((start + offset, json.loads(row)) for offset, row in enumerate(rows))
