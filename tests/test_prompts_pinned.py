"""What goes to a model changes only on purpose.

Several documents are program input: the versioned prompt files, and the sections of docs/processing.md that
commands copy into their instructions. Rewording one changes what the models answer and, for some commands,
makes judged items due again. Any change fails here until the new fingerprint is recorded:

    PYTHONPATH=src .venv/bin/python tests/test_prompts_pinned.py
"""
from hashlib import sha256
from pathlib import Path
from unittest import TestCase
import json

from my_ai_news import (community_review, event_merge, github_review, judge, judge_run, news_review, official_review,
                        paper_prompts, wechat_review, x_discover)

FILE = Path(__file__).with_name("prompt_fingerprints.json")


def read(path):
    return path.read_text(encoding="utf-8")


SENT = {
    "通用筛选（judge run）": judge_run.instructions,
    "中文标题（judge run、briefs）": lambda: judge.title_rules(read(judge.DOC)),
    "新闻初筛": news_review.instructions,
    "公众号全文处理": wechat_review.instructions,
    "社区初筛": lambda: community_review.prompt("screen"),
    "社区读正文": lambda: community_review.prompt("review"),
    "事件合并": event_merge.rules,
    "官网初筛": lambda: read(official_review.PROMPT),
    "GitHub 初筛": lambda: read(github_review.PROMPT),
    "GitHub README 复核": lambda: read(github_review.README_PROMPT),
    **{f"论文 {stage}": (lambda name=name: read(paper_prompts.FOLDER / (name + ".txt")))
       for stage, name in paper_prompts.VERSIONS.items()},
    "X 名单外发现": lambda: read(x_discover.RULE),
}


def fingerprints():
    return {name: sha256(text().encode("utf-8")).hexdigest()[:16] for name, text in SENT.items()}


class Pinned(TestCase):
    def test_prompts_change_only_on_purpose(self):
        self.assertEqual(json.loads(read(FILE)), fingerprints(), (
            "发给模型的提示词变了。改提示词文件、docs/processing.md 里被程序引用的小节，或拼提示词的程序，都会走到这里。"
            "不是有意改的就改回去。有意改的，先按 docs/development.md 的“文档也是程序的输入”确认过，"
            "再运行 PYTHONPATH=src .venv/bin/python tests/test_prompts_pinned.py 记下新的指纹"))


if __name__ == "__main__":
    FILE.write_text(json.dumps(fingerprints(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(read(FILE))
