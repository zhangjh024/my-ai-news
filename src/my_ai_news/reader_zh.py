"""Offline translation and separately cached editorial briefs for the local reader."""
from collections import Counter
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import zipfile

from .http import CollectionError

MODEL = Path.home() / ".cache/my-ai-news/translate-en_zh-1_9"
PACKAGE_SHA256 = "433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab"
CACHE = "reader-zh.json"
BRIEFS = "reader-briefs.json"
BATCH = 24
_HAN = re.compile(r"[\u3400-\u9fff]")
_NON_LATIN = re.compile(r"[\u0400-\u052f\u0600-\u0fff\u3040-\u30ff\uac00-\ud7af]")
# Model and repository identifiers have to remain searchable verbatim.
_IDENTIFIERS = {"github", "models", "producthunt"}
_TERMS = {
    "agentic AI": "智能体 AI", "AI agents": "AI 智能体", "AI agent": "AI 智能体",
    "agents": "智能体", "agent": "智能体", "agentic": "智能体", "prompt injection": "提示词注入",
    "prompts": "提示词", "prompt": "提示词", "large language models": "大语言模型",
    "large language model": "大语言模型", "machine learning": "机器学习", "generative AI": "生成式 AI",
    "AI research": "AI 研究", "deep learning": "深度学习", "AI safety": "AI 安全",
    "model router": "模型路由器", "model routing": "模型路由", "open-source": "开源",
    "open source": "开源", "AI models": "AI 模型", "AI model": "AI 模型",
    "language models": "语言模型", "language model": "语言模型", "foundation models": "基础模型",
    "foundation model": "基础模型", "fine-tuning": "微调", "reasoning models": "推理模型",
    "reinforcement learning": "强化学习", "inference": "推理", "benchmarks": "基准测试",
    "benchmark": "基准测试", "workflows": "工作流", "workflow": "工作流", "AI-powered": "AI 驱动的",
    "datasets": "数据集", "dataset": "数据集", "context window": "上下文窗口",
    "AI coding": "AI 编程", "multimodal": "多模态", "frontier AI": "前沿 AI",
    "superintelligence": "超级智能", "AI-assisted": "AI 辅助的", "coding agent": "编程智能体",
    "coding agents": "编程智能体", "AI adoption": "AI 的应用", "data centers": "数据中心",
    "world models": "世界模型", "world model": "世界模型", "human oversight": "人工监督",
    "model card": "模型卡", "system card": "系统卡", "AI infrastructure": "AI 基础设施",
    "AI inference": "AI 推理", "evaluations": "评估", "evaluation": "评估",
}
_TERMS = {key.lower(): value for key, value in _TERMS.items()}
_NAMES = ("Anthropic|Claude Enterprise|Claude Code|Claude Partner Network|Claude|ChatGPT|Codex|OpenAI Five|OpenAI|"
          "Gemini|Gemma|Google DeepMind|DeepMind|Google Cloud|Google Workspace|Google|Android|Pixel|"
          "Meta AI|Meta|Llama|Grok|xAI|Mistral|DeepSeek|Qwen|Kimi|Apple|Mac|Microsoft|Azure|"
          "GitHub Copilot|GitHub|Hugging Face|Skydive|NVIDIA|Amazon|Reddit|YouTube|Slack|Docker|"
          "PyTorch|TensorFlow|Python|Rust|TypeScript|JavaScript|Chrome|Gmail|Vertex AI|NotebookLM|"
          "Astra|Fable|Opus|Sora|Composer|Dota|OpenCode|WebGPU|SQLite|macOS|iOS|GPTs")
_KEYWORDS = "|".join(re.escape(word) for word in sorted(_TERMS, key=len, reverse=True))
_MONTHS = "January February March April May June July August September October November December".split()
_MONTH = re.compile(r"\b(" + "|".join(_MONTHS) + r") (\d{4})\b")
_PROTECT = re.compile(
    r"https?://[^\s<>]+|" + _MONTH.pattern + r"|(?<!\w)(?:"
    r"[A-Za-z]+[-‑][Vv]?\d+(?:\.\d+)*(?:[-‑]\w+)*|"
    r"(?i:" + _KEYWORDS + "|" + _NAMES + r")|"
    r"[A-Z]{2,}(?:s|[-.]\w+)*|[A-Za-z]*[a-z][A-Z][a-zA-Z0-9]*|[A-Za-z]+[-.]\d[\w.-]*)(?![\w])"
)
_WITH_NUMBERS = re.compile(
    _PROTECT.pattern + r"|(?<!\w)[$£€₹]?\d+(?:[.,]\d+)*(?:[%×²]|[kKMmBb])?(?!\w)"
)
_TOKEN = re.compile(r"\bX\s*(\d+)\b", re.I | re.ASCII)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*%?")


def needs_translation(text):
    if (len(text) > 800 or not re.search(r"[A-Za-z]{2,}", text) or _HAN.search(text)
            or _NON_LATIN.search(text) or re.fullmatch(r"(?:https?://\S+|[\w.+-]+/[\w.+-]+)", text)):
        return False
    # A model name and version alone provide no context for the translator.
    if len(text) < 70:
        masked, terms = _protect(text)
        if 0 < len(terms) <= 2 and not re.search(r"[a-zA-Z]", _TOKEN.sub("", masked)):
            return any(_HAN.search(term) for term in terms)
    return True


def fingerprint(text):
    return sha256(text.encode("utf-8")).hexdigest()


def preview(excerpt, level, dek="", *, feed="", title=None):
    """The saved lead used in both the reader and the digest for a cached brief."""
    if feed.startswith("wechat/") and "\n" in excerpt:
        first, rest = excerpt.split("\n", 1)
        if first.startswith(feed.partition("/")[2] + " ") and re.search(r"\d{4}-\d\d-\d\d", first):
            excerpt = rest
    if excerpt == title:
        return ""
    text = " ".join((dek or excerpt).split())
    limit = 420 if dek or level == "导语" else 200
    if len(text) <= limit:
        return text
    ends = list(re.finditer(r"[。！？]|[.!?](?=\s)", text[:limit]))
    if ends and ends[-1].end() >= 60:
        return text[:ends[-1].end()]
    last_space = text.rfind(" ", limit * 2 // 3, limit)
    return text[:last_space if last_space > 0 else limit].rstrip() + "…"


def brief_digest(detail):
    """A repeated title, a different prompt date or a changed lead needs its own brief."""
    fields = ("id", "origin", "url", "published", "level", "title", "preview", "body")
    return fingerprint(json.dumps([detail[key] for key in fields], ensure_ascii=False))


def read_briefs(directory):
    path = directory / BRIEFS
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("中文提炼缓存格式错误")
    fields = ("digest", "title_zh", "summary_zh", "model")
    for key, row in data.items():
        if not isinstance(row, dict) or not all(
                isinstance(row.get(k), str) and row[k].strip() for k in fields):
            raise ValueError(f"中文提炼缺少必要字段：{key}")
    return data


def install(package):
    """Only unpack known model data. No archive code or pickle files are loaded."""
    if sha256(package.read_bytes()).hexdigest() != PACKAGE_SHA256:
        raise ValueError("英译中模型校验失败，未安装。请使用 Argos en_zh 1.9。")
    MODEL.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if MODEL.is_dir():
        return
    with tempfile.TemporaryDirectory(dir=MODEL.parent) as tmp, zipfile.ZipFile(package) as archive:
        folder = Path(tmp) / MODEL.name
        for rel in ("sentencepiece.model", "model/config.json", "model/shared_vocabulary.json",
                    "model/model.bin", "README.md"):
            dest = folder / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(MODEL.name + "/" + rel) as source, dest.open("wb") as output:
                shutil.copyfileobj(source, output)
        folder.rename(MODEL)


def _month(match):
    return f"{match[2]}年{_MONTHS.index(match[1])+1}月"


def _protect(text, *, numbers=False):
    terms = []

    def mask(match):
        original = match[0]
        if match[1]:
            term = _month(match)
        elif original in {"US", "UK", "EU"}:
            term = {"US": "美国", "UK": "英国", "EU": "欧盟"}[original]
        else:
            term = _TERMS.get(original.lower(), original)
        terms.append(term)
        return f"X{len(terms)}"

    if _TOKEN.search(text):
        return text, []
    return (_WITH_NUMBERS if numbers else _PROTECT).sub(mask, text), terms


def _restore(source, value, terms):
    value = value.replace("▁", " ").strip()
    if terms:
        found = Counter(int(n) for n in _TOKEN.findall(value))
        if found != Counter(range(1, len(terms) + 1)):
            return ""
        value = _TOKEN.sub(lambda m: " " + terms[int(m[1])-1] + " ", value)
    value = re.sub(r"(?<=\d) +%", "%", value)
    value = re.sub(r"(?<=\d)\. +(?=\d)", ".", value)
    value = re.sub(r"(?<=\d) +(?=\d{3}(?!\d))", ",", value)
    # Reject missing or changed numeric tokens, allowing December 2026 -> 2026年12月.
    if Counter(_NUMBER.findall(value)) != Counter(_NUMBER.findall(_MONTH.sub(_month, source))):
        return ""
    if not _HAN.search(value) or re.search(r"[\ue000-\uf8ff�]|<unk>", value):
        return ""
    value = re.sub(r"\s+", " ", value).strip()
    value = re.sub(r"(?<=[\u3400-\u9fff]) +(?=[\u3400-\u9fff])", "", value)
    value = re.sub(r"(?<!\d),|,(?!\d)", "，", value)
    value = re.sub(r" *([，。！？、]) *", r"\1", value)
    value = re.sub(r"(?<=[\u3400-\u9fff])\.$", "。", value)
    value = re.sub(r" *(?<!\d):(?![/\d]) *", "：", value)
    value = re.sub(r"(?<=[\u3400-\u9fff])\?$", "？", value)
    if source.endswith("…") and not value.endswith("…"):
        value = value.rstrip("，。. ") + "…"
    return value.replace(" — — ", "，").replace("— —", "，").strip()


class Engine:
    def __init__(self):
        if not MODEL.is_dir():
            raise CollectionError("尚未安装本地英译中模型，请按 README 的中文阅读说明安装。")
        try:
            import ctranslate2
            import sentencepiece
        except ImportError as exc:
            raise CollectionError("请先安装 requirements-translate.txt 中的可选依赖。") from exc
        self.tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(MODEL / "sentencepiece.model"))
        self.model = ctranslate2.Translator(str(MODEL / "model"), device="cpu", compute_type="auto",
                                         intra_threads=4)

    def _render(self, parts, *, numbers=False):
        masked, terms = zip(*(_protect(part, numbers=numbers) for part in parts))
        inputs = self.tokenizer.encode(list(masked), out_type=str)
        results = self.model.translate_batch(inputs, beam_size=2, replace_unknowns=True,
                                             max_input_length=0, max_decoding_length=384,
                                             max_batch_size=12, no_repeat_ngram_size=4)
        return {part: _restore(part, self.tokenizer.decode(result.hypotheses[0]), names)
                for part, result, names in zip(parts, results, terms, strict=True)}

    def translate(self, texts):
        # Separate sentences keep the model from merging a long lead into one claim.
        sentences = [re.split(r"(?<!\b[A-Z]\.)(?<!Mr\.)(?<!Dr\.)(?<=[.!?])\s+(?=[A-Z])", text)
                     for text in texts]
        parts = list(dict.fromkeys(part for group in sentences for part in group))
        if not parts:
            return []
        rendered = self._render(parts)
        retry = [part for part in parts if not rendered[part] and _NUMBER.search(part)]
        if retry:
            rendered.update(self._render(retry, numbers=True))
        return ["".join(rendered[part] for part in group) if all(rendered[part] for part in group) else ""
                for group in sentences]


def read_cache(directory):
    file = directory / CACHE
    if not file.exists():
        return {}
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValueError("中文阅读缓存不是有效的文本映射")
    return data


def save_cache(directory, values):
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False, encoding="utf-8") as stream:
        json.dump(values, stream, ensure_ascii=False)
    os.replace(stream.name, directory / CACHE)


def translate_fields(info, cache):
    """Return only the two English news fields, leaving the originals intact."""
    for key in ("title", "preview"):
        if key == "title" and info["channel"] in _IDENTIFIERS:
            continue
        source = info[key]
        if source and needs_translation(source):
            yield key, source, cache.get(fingerprint(source))


def pending(entries, cache, *, retry=False):
    # New items and reviewed articles first. Identical stories share one translation.
    ordered = sorted(entries, key=lambda e: e.sort_key("smart"), reverse=True)
    return list(dict.fromkeys(source for entry in ordered
                              for _, source, value in translate_fields(entry.info, cache)
                              if value is None or (retry and not value)))


def populate(directory, texts, *, progress=None, retry=False):
    """A single writer prepares a replaceable, content-addressed local display cache."""
    if not texts:
        return 0
    with (directory / ".reader-zh.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cache = read_cache(directory)
        todo = [text for text in dict.fromkeys(texts)
                if fingerprint(text) not in cache or (retry and not cache[fingerprint(text)])]
        if not todo:
            return 0
        engine = Engine()
        for start in range(0, len(todo), BATCH):
            batch = todo[start:start+BATCH]
            for text, translated in zip(batch, engine.translate(batch), strict=True):
                cache[fingerprint(text)] = translated
            done = start + len(batch)
            if start == 0 or done == len(todo) or done % (BATCH * 8) == 0:
                save_cache(directory, cache)
                if progress:
                    progress(done, len(todo))
        return len(todo)
