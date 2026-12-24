"""The written instructions still match the repository, and each rule that says so tells good from bad.

doc_lint.py holds the rules. Repository applies them to the real files, Rules tests the rules on small samples.
"""

import argparse
import ast
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent
from unittest import TestCase
from unittest.mock import patch
import re

import doc_lint
from my_ai_news import (agent_files, arena, catalog, community_review, github_review, judge, linuxdo, news_chrome,
                        news_review, official_review, paper_prompts, producthunt, wechat, wechat_review)
from my_ai_news import __main__ as cli

ROOT = catalog.ROOT
DOCS = ROOT / "docs"
# Records keep the commands of their day. Only what is meant to be followed now has to run.
HISTORY = {DOCS / "decisions", DOCS / "research"}
IMPORTERS = {"https://linux.do/": linuxdo.load, "https://www.producthunt.com/": producthunt.load,
             "https://arena.ai/": arena.load}
# Every session reads AGENTS.md whole. Methods and details belong in docs/, linked from its table.
ALWAYS_READ_BYTES = 7500


def build_parser():
    """The parser main() builds, taken at the moment it would read the command line."""
    class Built(Exception):
        pass

    def stop(parser, *args, **options):
        raise Built(parser)

    with patch.object(argparse.ArgumentParser, "parse_args", stop):
        try:
            cli.main()
        except Built as built:
            return built.args[0]


class Repository(TestCase):
    maxDiff = None

    def setUp(self):
        self.files = [*ROOT.glob("*.md"), *DOCS.rglob("*.md"), *(ROOT / "evals").rglob("*.md")]
        self.guides = [path for path in self.files if not HISTORY.intersection(path.parents)]
        self.assertIn(ROOT / "AGENTS.md", self.guides)

    def check(self, files, rule):
        self.assertEqual([], [f"{path.relative_to(ROOT)} {problem}" for path in files
                              for problem in rule(path, path.read_text(encoding="utf-8"))])

    def test_links_and_headings_exist(self):
        self.check(self.files, lambda path, text: doc_lint.link_problems(path, text, ROOT))

    def test_documented_commands_are_accepted(self):
        parser = build_parser()
        self.check(self.guides, lambda _, text: doc_lint.command_problems(text, parser) + doc_lint.option_problems(text, parser))

    def test_stated_counts_match_the_tables(self):
        self.check(self.guides, lambda _, text: doc_lint.count_problems(text))
        for count in re.findall(r"目前 (\d+) 个", (ROOT / "README.md").read_text(encoding="utf-8")):
            self.assertEqual(int(count), len(wechat.default_subscriptions()), "README 里默认采集的公众号数")

    def test_code_and_configuration_name_existing_documents(self):
        files = [path for folder in ("src", "config", "scripts") for path in (ROOT / folder).rglob("*")
                 if path.suffix in (".py", ".toml", ".swift", ".js")]
        self.check(files, lambda _, text: doc_lint.reference_problems(text, ROOT))

    def test_folders_and_decision_records_keep_their_layout(self):
        self.assertEqual([], doc_lint.layout_problems(DOCS))
        self.check((folder / f"{folder.name}.md" for folder in (DOCS / "sources").iterdir() if folder.is_dir()),
                   lambda _, text: doc_lint.list_problems(text))
        self.check((DOCS / "decisions").glob("*.md"), lambda _, text: doc_lint.decision_problems(text))

    def test_every_agent_gets_the_same_short_instructions(self):
        # Claude Code only looks for CLAUDE.md. Everything else reads AGENTS.md itself.
        self.assertEqual((ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines()[0], "@AGENTS.md")
        size = len((ROOT / "AGENTS.md").read_bytes())
        self.assertLessEqual(size, ALWAYS_READ_BYTES, "AGENTS.md 每次会话都要读，方法和细节请写进 docs/ 再从它链接过去")

    def test_the_manual_links_the_prompts_in_use(self):
        active = {path.name for path in (official_review.PROMPT, *community_review.PROMPTS, wechat_review.PROMPT,
                                         github_review.PROMPT, github_review.README_PROMPT, news_review.PROMPT)}
        active |= {name + ".txt" for name in paper_prompts.VERSIONS.values()}
        self.check([ROOT / "README.md"], lambda _, text: doc_lint.prompt_link_problems(text, active))

    def test_documented_json_is_what_the_importers_accept(self):
        # Material from which the sample judgments could have been made.
        record = dict(title="Acme 今天发布 Model X，上下文 100 万", url="https://acme.example/",
                      links=["https://acme.example/docs/model-x"])
        with TemporaryDirectory() as folder:
            file = Path(folder) / "sample.json"
            for path in self.guides:
                text = path.read_text(encoding="utf-8")
                for line, sample in doc_lint.json_blocks(text):
                    with self.subTest(path=path.name, line=line):
                        if "label" in sample:
                            judge._check(sample, {sample["id"]: record})
                        elif sample.get("type") == "judgments":
                            self.assertEqual(set(sample), judge._HEADER)
                        elif "site" in sample:
                            file.write_text(text.split("```json\n")[1].split("```")[0], encoding="utf-8")
                            news_chrome.load_files([file], agent_files.utc(sample["seen"]) + timedelta(minutes=1))
                        else:
                            load = next(load for url, load in IMPORTERS.items() if sample["source"].startswith(url))
                            file.write_text(text.split("```json\n")[1].split("```")[0], encoding="utf-8")
                            load(file, agent_files.utc(sample["observed"]) + timedelta(minutes=1))

    def test_every_module_says_what_it_is_for(self):
        # `grep -m1 '"""' src/my_ai_news/*.py` is the map of the code. A module without a first line is missing from it.
        modules = sorted((ROOT / "src/my_ai_news").glob("*.py"))
        silent = [path.name for path in modules if not ast.get_docstring(ast.parse(path.read_text(encoding="utf-8")))]
        self.assertEqual([], silent)
        unmapped = [path.name for path in modules if not path.read_text(encoding="utf-8").startswith('"""')]
        self.assertEqual([], unmapped, "说明要从文件第一行写起，上面那条 grep 才列得出来")

    def test_the_development_guide_places_every_module(self):
        guide = (DOCS / "development.md").read_text(encoding="utf-8")
        named = set(re.findall(r"`(\w+\.py)`", guide.split("## 代码在哪")[1].split("\n## ")[0]))
        modules = {path.name for path in (ROOT / "src/my_ai_news").glob("*.py")} - {"__init__.py"}
        self.assertEqual((sorted(modules - named), sorted(named - modules)), ([], []),
                         "docs/development.md 的“代码在哪”要和 src/my_ai_news/ 里的模块对得上：前面是表里缺的，后面是已经不存在的")


class Rules(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve() / "repo"
        (self.root / "docs").mkdir(parents=True)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dedent(text), encoding="utf-8")
        return path

    def links(self, text):
        path = self.write("docs/page.md", text)
        return doc_lint.link_problems(path, path.read_text(encoding="utf-8"), self.root)

    def test_links_that_work(self):
        self.write("docs/公众号 v1.2-beta.md", "# 说明\n\n## 怎么跑：`run` 和 *导出*\n\n## 重复\n\n## 重复\n\n## A · B（C）\n")
        self.write("docs/image.png", "")
        self.assertEqual([], self.links("""
            # 本页

            [网页](https://example.org/#nowhere) [信](mailto:a@example.org) [本页](#本页) ![图](image.png) [文件夹](../docs/)
            [编码](%E5%85%AC%E4%BC%97%E5%8F%B7%20v1.2-beta.md#怎么跑run-和-导出) [空格](<公众号 v1.2-beta.md#a--bc>)
            [`代码`](<公众号 v1.2-beta.md#重复-1> "标题")，`[示例](missing.md)` 不算链接。

            ````markdown
            ```
            [示例](missing.md)
            ```
            [还在外层代码块里](missing.md)
            ````
            """))

    def test_links_that_do_not(self):
        self.write("docs/other.md", "# 标题\n\n```\n# 代码里的注释\n```\n")
        (self.root.parent / "outside.md").write_text("# 外面\n")
        for link, reason in (("missing.md", "找不到"), ("other.md#没有", "没有这个标题"), ("other.md#标题-1", "没有这个标题"),
                             ("other.md#代码里的注释", "没有这个标题"), ("#没有", "没有这个标题"), ("../../outside.md", "在仓库外")):
            with self.subTest(link=link):
                problem, = self.links(f"第一行\n[链接]({link})")
                self.assertIn(reason, problem)
                self.assertIn("第 2 行", problem)

    def test_commands_that_run_as_written(self):
        parser = build_parser()
        self.assertEqual([], doc_lint.command_problems(dedent("""
            先看 `./news judge`，再加 `./news gather --channel hn --hn-date`，日期写成 `./news report --saved YYYY-MM-DD`。
            别的程序 `grok -p --permission-mode auto` 不归这里管。

            ```sh
            trial="$(mktemp -d)"
            ./news gather --data-dir "$trial" \\
              --channel official --source anthropic-news \\
              --channel wechat --account 智谱
            ./news github-review --readme --on 2026-12-20 --recheck 作者/仓库名  # 只复核一个
            ./news paper-review --show 2612.29160 > "$trial/paper.json" && ./news web
            ./news judge run --limit N | tail -1
            ```
            """), parser))

    def test_commands_that_would_fail(self):
        parser = build_parser()
        for text, reason in (("`./news weekly`", "没有子命令 weekly"), ("`./news judge redo --limit 2`", "没有子命令 redo"),
                             ("`./news gather --chanel hn`", "没有选项 --chanel"), ("`./news web --since=2026-01-01`", "没有选项"),
                             ("```sh\n./news judge export\n```", "--output"), ("```\n./news gather --channel tiktok\n```", "tiktok"),
                             ("```sh\n./news gather \\\n  --hn-date 昨天\n```", "--hn-date"), ('```sh\n./news web "x\n```', "第 2 行")):
            with self.subTest(text=text):
                problem, = doc_lint.command_problems(text, parser)
                self.assertIn(reason, problem)

    def test_options_named_on_their_own(self):
        parser = build_parser()
        good = "加 `--status`、`--client codex` 或 `--data-dir`，`--x-*` 只用于 X。`codex exec --ephemeral` 是别的程序。\n```\n--none\n```"
        self.assertEqual([], doc_lint.option_problems(good, parser))
        for bad in ("`--dry`", "`--papers-day 2026-12-18`", "`--ephemeral`"):
            with self.subTest(bad=bad):
                self.assertEqual(1, len(doc_lint.option_problems(f"加 {bad} 试试", parser)))

    def test_counts(self):
        table = "| 名称 |\n|:---|\n| 甲 |\n| 乙 |\n"
        for good in (f"## 官方号（2 个）\n\n{table}", f"## 官方号\n\n{table}", f"## 从 3 个里挑（2 个）\n{table}\n说明\n",
                     f"## 示例（2 个）\n\n{table}\n```\n| 丙 |\n```\n", f"## 前 10 个的（说明）\n{table}"):
            with self.subTest(good=good):
                self.assertEqual([], doc_lint.count_problems(good))
        for bad in (f"## 官方号（3 个）\n\n{table}## 媒体号\n", f"## 官方号（1 个）\n{table}", "## 官方号（2 个）\n\n还没有表格\n"):
            with self.subTest(bad=bad):
                self.assertEqual(1, len(doc_lint.count_problems(bad)))

    def test_references_from_code(self):
        self.write("README.md", "## 中文阅读\n")
        self.write("docs/a-v1.2.md", "## 第一遍：逐条读\n")
        good = '''"见 docs/a-v1.2.md 的“第一遍：逐条读”" "README 的“中文阅读”" "README 没有标注论文" f"docs/a-v1.2.md 的“{title}”一节"
                  docs/a-v1.2.md#第一遍逐条读 https://example.org/docs/other.md ROOT / "docs" / "missing.md"'''
        self.assertEqual([], doc_lint.reference_problems(good, self.root))
        for bad in ("见 docs/missing.md", "docs/a-v1.2.md 的“第一遍”", "docs/a-v1.2.md#第二遍", "README 的“安装”",
                    "config/none.toml"):
            with self.subTest(bad=bad):
                self.assertEqual(1, len(doc_lint.reference_problems(bad, self.root)))

    def test_layout_and_decision_records(self):
        for name in ("sources/x/x.md", "sources/x/method.md", "decisions/x.md", "decisions/general.md"):
            self.write("docs/" + name, "")
        (self.root / "docs/sources/.cache").mkdir()
        self.assertEqual([], doc_lint.layout_problems(self.root / "docs"))
        self.write("docs/sources/news/list.md", "")
        self.write("docs/decisions/weibo.md", "")
        self.assertEqual(["sources/news/ 里没有 news.md", "decisions/weibo.md 不对应任何平台文件夹"],
                         doc_lint.layout_problems(self.root / "docs"))
        entry = "## 2026-12-09 定了一件事（12-14 补记）\n\n### 细节\n"
        later = "## 2026-12-10 又定了一件\n"
        for good in ("# 决定记录\n", entry, entry + entry + later, entry + "```\n## 命令输出\n```\n## 待定\n"):
            self.assertEqual([], doc_lint.decision_problems(good))
        for bad in ("## 定了一件事\n", "## 2026-02-30 没有这一天\n", "## 12-09 没写年份\n", "## 20261209 少了横线\n", "## \n",
                    "## 待定\n" + entry, later + entry):
            with self.subTest(bad=bad):
                self.assertEqual(1, len(doc_lint.decision_problems(bad)))

    def test_source_lists(self):
        good = ("# 平台\n\n<!-- 生成的 -->\n\n> 12-09 核对过。\n\n## T1\n\n| 名称 | 地址 | 备注 |\n|---|---|---|\n"
                "| 甲 | https://a.example/ | 分类 A \\| B |\n| 乙 | https://b.example/ | |\n\n"
                "## T2\n\n| 名称 | 网站 |\n|:---|---:|\n| 乙 | c.example |\n")
        self.assertEqual([], doc_lint.list_problems(good))
        for extra, reason in (("先用浏览器打开。\n", "只放信源"), ("```sh\n./news gather\n```\n", "只放信源"),
                              ("- 每天看一次\n", "只放信源"), ("| 丁 | d.example | 多一列 |\n", "3 列，表头是 2 列"),
                              ("| 乙 | e.example |\n", "乙 和第 18 行重复"), ("| 戊 | https://a.example/ |\n", "和第 11 行重复"),
                              ("\n| 地址 | 名称 |\n|---|---|\n", "第一列应为名称")):
            with self.subTest(extra=extra):
                problem, = doc_lint.list_problems(good + extra)
                self.assertIn(reason, problem)

    def test_prompt_versions(self):
        active = {"screening-v3.txt", "review-v1.txt"}
        self.assertEqual([], doc_lint.prompt_link_problems("[现行](docs/a/screening-v3.txt) [说明](docs/a/v2.md)", active))
        for bad in ("screening-v2.txt", "screening-v3-draft.txt", "screening-v3.1.txt", "screening-v30.txt"):
            self.assertEqual(1, len(doc_lint.prompt_link_problems(f"[提示词](docs/a/{bad})", active)))
