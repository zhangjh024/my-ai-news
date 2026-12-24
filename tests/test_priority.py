from dataclasses import replace
from unittest import TestCase

from my_ai_news.events import Event
from my_ai_news.priority import assess, classify
from test_events import ref


def decision(channel, title, *, support=(), **kwargs):
    item = ref(channel, "https://example.org/item", title=title, **kwargs)
    others = [replace(item, feed=extra) for extra in support]
    result = classify(Event(("url", item.item.url), [item, *others]))
    assert result.reason
    return result.level


class TestPriority(TestCase):
    def test_only_clear_news_and_risk_reporting_get_priority(self):
        for headline in ("Introducing Lab-3", "Lab 3 System Card", "政策与风险报告更新",
                         "New capabilities in AI", "AI customer case", "AI bug fixes"):
            with self.subTest(headline=headline):
                expected = ("skip" if "bug" in headline or "customer" in headline else
                            "keep" if "capabilities" in headline else "priority")
                tags = ["AI Adoption"] if "customer" in headline else []
                self.assertEqual(decision("official/example", headline, tags=tags), expected)
        self.assertEqual(decision("official/example", "New capabilities in AI", support=("hn",)), "priority")
        self.assertEqual(decision("official/example", "Introducing Model 2", review=True), "review")
        self.assertEqual(decision("official/example", "Introducing Model 2", published="2025-10"), "review")
        self.assertEqual(decision("official/example", "Agent harnesses for long tasks"), "keep")
        self.assertEqual(decision("official/example", "Supporting housing",
                                  summary="OpenAI is funding housing."), "review")
        self.assertEqual(decision("official/example", "Supporting students",
                                  summary="Anthropic is providing Claude to students."), "keep")
        self.assertEqual(decision("official/example", "Lab named a leader in AI research"), "review")

    def test_attention_alone_cannot_promote_off_topic_material(self):
        for title in ("New railway opens", "Better email patterns", "Why my travel agent retired",
                      "A proposal for donations to GitHub", "Buying an eSIM to stay connected",
                      "The factory reportedly closed", "A faster workstation benchmark"):
            self.assertEqual(decision("hn", title, points=10000), "skip")
        for title in ("AI 中转站开业！", "保号卡实测可以注册 ChatGPT", "Claude 拼车", "AI应用团队招聘"):
            self.assertEqual(decision("v2ex", title, comments=999), "skip")
        self.assertEqual(decision("v2ex", "AI 应用发布", node="promotions"), "skip")
        self.assertEqual(decision("hn", "Ask HN: How to use Claude?", points=700), "review")
        self.assertEqual(decision("hn", "Lab reportedly releases AI service"), "review")

    def test_relevance_extends_beyond_english_ai_token(self):
        for title in ("世界模型架构研究", "多模型编排开源", "异构推理实测", "具身智能基准",
                      "语音识别开源", "LLM 推理评测", "MCP 插件发布", "千亿参数基模开源"):
            self.assertEqual(decision("wechat/A", title), "keep", title)
        self.assertEqual(decision("wechat/B", "Agent能学会走路吗"), "review")
        self.assertEqual(decision("wechat/B", "Personal Agent 的体验"), "review")
        self.assertEqual(decision("wechat/B", "AI 新模型发布会报名"), "skip")
        self.assertEqual(decision("v2ex", "我做了 Agent Skill 调试工具", comments=0,
                                  references=[{"kind": "项目"}]), "keep")
        self.assertEqual(decision("hn", "Show HN: Chat with a local LLM"), "keep")
        self.assertEqual(decision("hn", "Faster decoding on SWE-bench Verified"), "keep")
        self.assertEqual(decision("hn", "A new score on Terminal-Bench"), "keep")
        self.assertEqual(decision("hn", "Reportedly a new high on SWE-bench"), "review")
        self.assertEqual(decision("hn", "A new bill on frontier AI"), "keep")
        self.assertEqual(decision("hn", "Service reports suspected AI security incident"), "keep")
        self.assertEqual(decision("wechat/A", "AI攻克著名猜想，首次给出证明论文"), "review")

    def test_github_scope_evidence_and_stars(self):
        for text in ("Inference engine for LLMs", "AI foundation model", "Curated list of AI resources"):
            self.assertEqual(decision("trending", "org/app", summary=text, stars=9000), "skip")
        self.assertEqual(decision("trending", "org/app", stars=100000), "review")
        self.assertEqual(decision("github-search", "org/app", summary="AI coding agent"), "review")
        self.assertEqual(decision("trending", "org/app", summary="MCP server",
                                  support=("github-search",)), "review")
        self.assertEqual(decision("trending", "org/app", summary="AI coding agent",
                                  support=("skills",)), "keep")
        # A likely star-farming batch stays for review even with other sightings.
        marked = ref("github-search", "https://example.org/item", title="bot/app", summary="AI coding agent",
                     batch=dict(size=199, stars=[103, 129], forks=[0, 1]))
        result = classify(Event(("url", marked.item.url), [marked, replace(marked, feed="skills")]))
        self.assertEqual(result.level, "review")
        self.assertIn("疑似成批刷量", result.reason)
        self.assertIn("199", result.reason)

    def test_board_positions_and_external_byline_are_not_news(self):
        for name in ("terminal-bench", "models", "skills"):
            self.assertEqual(decision(name, "New AI", rank=1), "review")
        self.assertEqual(decision("hf-blog", "Agents", all_hf=False), "review")
        self.assertEqual(decision("hf-blog", "Agents", all_hf=True), "keep")

    def test_papers_use_evidence_not_votes_alone(self):
        self.assertEqual(decision("papers", "Tools", votes=1500, repo=""), "review")
        self.assertEqual(decision("papers", "Tools", votes=0, repo="org/repo"), "review")
        self.assertEqual(decision("papers", "Tools", votes=1, repo="org/repo"), "keep")
        self.assertEqual(decision("papers", "Tools", votes=0, repo="", support=("hn",)), "priority")

    def test_papers_use_only_their_edition_and_keep_ties_and_cross_platform_evidence(self):
        def paper(pid, votes, repo="lab/tool", day="2026-02-03", discussion=False):
            primary = ref("papers", "https://huggingface.co/papers/" + pid, votes=votes, listed=day, repo=repo)
            sources = [primary, replace(primary, feed="hn")] if discussion else [primary]
            return Event(("paper", pid), sources)

        events = [paper("1", 1), paper("2", 7), paper("3", 7), paper("4", 21, "lab/awesome-studies"),
                  paper("5", 99, ""), paper("6", 0, discussion=True),
                  paper("7", 1, day="2026-02-04"), paper("8", 2, day="2026-02-04")]
        choices = list(assess(events))
        self.assertEqual([c.level for c in choices],
                         ["review", "keep", "keep", "keep", "review", "priority", "review", "keep"])
        self.assertIn("同期样本 6 篇，中位数 7", choices[1].reason)
        self.assertIn("资料合集", choices[3].reason)
        self.assertIn("同期样本 2 篇，中位数 1.5", choices[-1].reason)
