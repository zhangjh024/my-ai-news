"""Explainable first-pass triage of events. Never treat popularity as verification."""

from collections import defaultdict
from dataclasses import dataclass
import re
from statistics import median
import unicodedata

from . import github_search
from .events import Event, _launch, _utc_day
from .x_timeline import OUTSIDE

LEVELS = {"priority": "优先", "keep": "保留", "review": "待核对", "skip": "略过"}
_AI_BENCHMARK = re.compile(r"\b(?:SWE[- ]?bench|Terminal[- ]Bench|HumanEval)\b", re.I)
_PUBLISHER = re.compile(r"\b(?:OpenAI|Anthropic|Hugging Face)\b", re.I)
_AI = re.compile(
    r"(?<![a-z])(?:ai|agi|llms?|vlms?|ml|mcp|gpt|rag|asr|tts|mlops|generative ai|open[- ]weights?|"
    r"(?:coding|personal|autonomous) agents?|agent (?:swarms?|skills?|frameworks?|harness(?:es)?|memory)|"
    r"agents?(?=[\u4e00-\u9fff])|agentic|chatbots?|"
    r"diffusion models?|frontier models?|transformers?|neural networks?|machine learning|"
    r"deep learning|language models?|prompt injection|prompt engineering|coding assistants?)(?![a-z])"
    r"|OpenAI|ChatGPT|Anthropic|Claude|DeepSeek|Gemini|Hugging Face|AlphaFold|"
    r"(?<![a-z])(?:Codex|Copilot|Qwen|Grok|Llama|Gemma|GLM|OpenCode|LangChain|LangGraph|"
    r"Cursor|Ollama|Kimi|Mistral|Midjourney|Stable Diffusion|TensorFlow|PyTorch|Nano Banana|Antigravity)(?![a-z])"
    r"|\b(?:Opus|Sonnet|Fable)\s*\d|Opus and Sonnet|人工智能|机器学习|大模型|语言模型|多模态|提示词|智能体|具身智能|"
    r"(?:推理|世界|多|视频|图像|视觉|循环|状态空间|基础|开源|\d+[BT])模型|模型训练|异构推理|"
    r"参数基模|激活参数|深度学习|视频生成|语音识别|语音合成|生成式|编程助手|强化学习|千问|智谱|混元|模型推理", re.I)
_PROMOTION = re.compile(r"招聘|直招|[送抽]码|拼车|中转站|代充|代购|优惠码|抽奖|折扣码|招募体验|限时优惠"
                        r"|保号|接码平台|推广码|\b(?:we.re hiring|is hiring|coupon code|referral code|giveaway)\b", re.I)
_LOW_SIGNAL = re.compile(r"\b(?:typo|bug ?fix(?:es)?|patch notes|quickstart|beginner.s guide|tutorial|"
                         r"webinar|register now|customer story|hands-on lab|recap)\b|入门教程|报名|参会攻略|活动预告|"
                         r"大会.{0,5}(?:倒计时|还有|明天见)|修复错别字|修复小问题|修复文案|岗位推荐", re.I)
_RISK = re.compile(r"\b(?:system card|model card|risk assessments?|safety evaluations?|safety report|"
                   r"security incident|security advisory|data breach|vulnerabilit(?:y|ies)|"
                   r"incident report|malicious campaign|prompt injection)\b"
                   r"|系统卡|模型卡|风险评估|风险报告|安全事件|数据泄露|安全通告|安全评估", re.I)
_CHANGE = re.compile(r"\b(?:introduc(?:es?|ing)|announc(?:es?|ing)|launch(?:es|ing|ed)?|release[sd]?|unveils?|"
                     r"generally available|now available|open[- ]sources?|deprecat\w*|shutting down|"
                     r"adds?|new features?|new models?|now supports?|expands?|expanding|now ships?)\b"
                     r"|发布|上线|推出|开源|新增|下线|停用|正式开放|首发|支持接入", re.I)
_RESEARCH = re.compile(r"\b(?:research|study|benchmark\w*|evaluation|findings|paper|training|"
                       r"fine[- ]tuning|reasoning|inference|architecture|engineering|alignment|"
                       r"policy|governance|legislation|regulation|bill|act|economics)\b"
                       r"|基准|评测|研究|论文|训练|数据集|架构|技术报告|实验|实测|监管|法案|综述", re.I)
_UNCERTAIN = re.compile(r"\b(?:rumou?rs?|reportedly|allegedly|unconfirmed)\b|疑似|传闻|网传|曝光|据传|爆料|或将|"
                        r"猜想.{0,24}证明|宣称|首曝", re.I)
_MODEL = re.compile(r"foundation model|inference (?:engine|framework|runtime)|model weights|"
                    r"base model|推理框架|基础模型|模型权重", re.I)
_COLLECTION = re.compile(r"\b(?:curated (?:list|collection)|awesome[- ]|list of resources)\b|资源合集", re.I)


@dataclass(frozen=True)
class Choice:
    event: Event
    level: str
    reason: str


def assess(events):
    """Use all observed papers in an edition, independent of query filters."""
    votes = defaultdict(list)
    for event in events:
        for ref in event.sources:
            if ref.feed == "papers":
                metrics = ref.item.metrics
                votes[metrics["listed"]].append(metrics["votes"])
    peers = {day: (len(values), median(values)) for day, values in votes.items()}
    for event in events:
        day = event.primary.item.metrics.get("listed")
        yield classify(event, edition=peers.get(day))


def classify(event: Event, *, edition=None) -> Choice:
    ref = event.primary
    item = ref.item
    channel = ref.channel
    title = unicodedata.normalize("NFKC", event.title)
    tags = " ".join(item.metrics.get("tags", ()))
    context = " ".join([title, tags, item.summary])
    channels = {s.channel for s in event.sources}

    def choice(level, reason):
        return Choice(event, level, reason)

    if _PROMOTION.search(title) or item.metrics.get("node") == "promotions":
        return choice("skip", "招聘、促销或交易信息")
    if item.metrics.get("review"):
        return choice("review", "原采集记录待核对，不能据此确认新发布")
    if channel in ("official", "hf-blog", "wechat", "news") and not _utc_day(item.published):
        return choice("review", "只有首次观察时间或不完整日期")
    if channel in ("terminal-bench", "arena"):
        return choice("review", "榜单快照，不能由名次或发布日期判定新上榜")
    if channel == "models":
        return choice("review", "热门模型样本，需核实首次发布和模型归属")
    if channel == "skills":
        return choice("review", "只有技能榜卡片，安装统计窗口和项目归属待核对")
    if channel == "papers":
        if "github" in channels:
            if "hn" in channels:
                return choice("priority", "论文与新仓库相互指向，社区另有同项目讨论，未验证代码")
            return choice("keep", "论文与新仓库相互指向，未验证代码")
        if "hn" in channels:
            return choice("priority", "上榜论文另有社区讨论直接引用同一论文编号")
        votes, repo = item.metrics["votes"], item.metrics["repo"]
        if not repo or not votes:
            return choice("review", "只有论文榜记录，缺少投票或仓库线索")
        if not edition or edition[0] < 2:
            return choice("keep", "上榜论文有投票和仓库链接，同期样本不足以比较")
        size, midpoint = edition
        comparison = f"论文获 {votes} 票，同期样本 {size} 篇，中位数 {midpoint:g}"
        if votes < midpoint:
            return choice("review", comparison + "，有仓库线索但关注度低于同期中位数")
        if re.search(r"/awesome[-_.]", repo, re.I):
            return choice("keep", comparison + "，仓库名提示可能为资料合集，未确认复现代码")
        return choice("keep", comparison + "，有仓库链接，未确认是否含复现代码")
    if channel == "hf-blog" and not item.metrics["all_hf"]:
        return choice("review", "作者标记不全或含外部署名，不能认作平台发布")
    if channel == "github":
        if batch := item.metrics.get("batch"):
            alike = "" if batch.get("accounts") else "同一天建、star 和 fork 数几乎一样，"
            return choice("review", f"疑似成批刷量：{alike}{github_search.describe(batch)}")
        if _MODEL.search(item.summary):
            return choice("skip", "模型或推理框架不按 GitHub 工具收录")
        if _COLLECTION.search(item.summary):
            return choice("skip", "资源列表，未见独立工具用途")
        if not item.summary:
            return choice("review", "缺少项目简介，不能只凭名称或星数判断")
        if not _AI.search(item.summary):
            return choice("review", "项目简介未能确认 AI 用途")
        if item.metrics.get("homepage") is True and channels & {"v2ex", "forum"}:
            return choice("keep", "社区介绍的项目有明确的 AI 用途说明，未验证功能或使用量")
        if channels & {"hn", "v2ex", "reddit", "skills"}:
            return choice("keep", "项目简介与 AI 相关，另有同仓库线索，星数真实性未核实")
        return choice("review", "仅有 GitHub 候选，尚需核对项目用途和独立讨论")

    # A publisher naming itself in the lead may be discussing an unrelated activity.
    topic = " ".join([title, tags, _PUBLISHER.sub("", item.summary)]) if channel == "official" else context
    ai = _AI.search(topic) or _AI_BENCHMARK.search(topic)
    if channel == "forum":
        projects = [r for r in item.metrics.get("references", ()) if r["kind"] == "项目"]
        node = item.metrics.get("node", "")
        if ref.feed == "forum/grok" and node == "Announcements":
            return choice("keep", "Grok 在社区论坛公告区发布的官方公告")
        if _RISK.search(title) or _UNCERTAIN.search(title):
            return choice("review", "论坛风险线索或未确认的说法，需回查原始披露")
        if ai and (re.match(r"^\[Showcase\]", title, re.I) or node.startswith("Showcase")) and projects:
            return choice("keep", "开发者展示 AI 项目并给出 GitHub 链接，尚未独立核实")
        if re.search(r"\b(appeal|suspension|suspended|billing|account|auth loop)\b", title, re.I):
            return choice("skip", "开发者论坛的个人账号、账单或登录求助")
        return choice("review", "开发者论坛讨论，未核实具体影响或发布")
    if channel == "x":
        # Someone or a search picked this author, and a title here is only the opening of a post.
        whose = "名单外账号的帖子，Grok 搜到" if ref.feed == OUTSIDE else "清单账号的帖子"
        if ai and not _UNCERTAIN.search(title) and (_CHANGE.search(title) or _RESEARCH.search(title)):
            return choice("keep", whose + "，开头提到 AI 发布、技术或研究，未独立核实")
        return choice("review", whose + "，单凭开头看不出具体事件，待判断")
    if channel == "producthunt":
        if not (ai or "Artificial Intelligence" in item.metrics.get("tags", ())):
            return choice("skip", "Product Hunt 当日榜上的产品，分类和简介没有 AI 线索")
        return choice("keep", "Product Hunt 当日榜上的 AI 产品，票数真实性和产品功能未核实")
    if not ai and channel in ("hn", "v2ex", "linuxdo", "jike", "news"):
        return choice("skip", "现有标题与说明没有明确 AI 线索")
    if not ai and channel == "reddit":
        # Listed subreddits are about AI, so a plain title is not grounds to drop a post.
        return choice("review", "来自清单里的 AI 版块，标题没有明确线索，待判断")
    if _UNCERTAIN.search(title):
        return choice("review", "标题带有未确认说法，需要一手出处")
    if _RISK.search(title) and channel == "official":
        return choice("priority", "官网安全事件或独立风险评估")
    if _LOW_SIGNAL.search(title) or ref.feed.endswith("-events"):
        return choice("skip", "活动通知、入门教程或琐碎修订")
    if channel == "official":
        if "AI Adoption" in item.metrics.get("tags", ()):
            return choice("skip", "客户采用案例，未见独立发布")
        if _launch(ref) or event.key[0] == "release":
            return choice("priority", "官网明确发布产品或版本")
        if channels & {"hn", "v2ex", "reddit"}:
            return choice("priority", "官网原文另有社区直接讨论")
        if re.search(r"\b(?:named|recognized as) a leader in\b", title, re.I):
            return choice("review", "行业排名宣传，未确认独立发布或技术变化")
        if _CHANGE.search(title) or _RISK.search(context) or _RESEARCH.search(context):
            return choice("keep", "官网发布、技术研究、安全或政策信息")
        if ai or re.search(r"\bagents?\b", context, re.I):
            return choice("keep", "官网标题或导语可确认 AI 主题")
        return choice("review", "官网栏目中未能确认具体 AI 动态")
    if channel == "hf-blog":
        return choice("keep", "博客主列表作者均有 HF 标记，机构归属未独立核实")
    if channel == "news":
        if item.metrics.get("kind") == "quickPost" or title.endswith(("?", "？")):
            return choice("review", "仅有媒体快讯或问题式标题，需回查原始出处")
        return choice("keep", "媒体标题或分类明确涉及 AI，只核对了首页信息")
    if channel == "wechat" and event.key[0] == "release":
        return choice("keep", "多个公众号订阅报道同一发布，正文未核实")
    if not ai:
        if channel == "wechat" and _RESEARCH.search(title):
            return choice("review", "标题提及研究或实测，需核对是否与 AI 相关")
        return choice("skip", "现有标题与说明没有明确 AI 线索")
    if channel == "wechat":
        if _CHANGE.search(title) or _RISK.search(title) or _RESEARCH.search(title) or _AI_BENCHMARK.search(title):
            return choice("keep", "公众号订阅可见发布或研究线索，正文未核实")
        return choice("review", "公众号标题涉及 AI，具体事件尚未核实")
    if channel in ("hn", "v2ex", "reddit", "linuxdo", "jike"):
        if title.endswith(("?", "？")) or title.casefold().startswith("ask hn:"):
            return choice("review", "社区提问，尚未确认具体事件")
        if _RISK.search(title):
            return choice("keep", "社区安全线索，需回查原始披露")
        if channel == "jike" and not _CHANGE.search(title):
            return choice("review", "来自即刻的文字摘录，尚未确认独立发布或原文")
        if (item.metrics.get("references") or title.casefold().startswith("show hn:")
                or _CHANGE.search(title) or _RESEARCH.search(title) or _AI_BENCHMARK.search(title)):
            return choice("keep", "社区中的 AI 项目、技术或政策线索，未独立核实")
        return choice("review", "社区讨论涉及 AI，热度不代表事实已核实")
    return choice("review", "尚未确认具体事件")
