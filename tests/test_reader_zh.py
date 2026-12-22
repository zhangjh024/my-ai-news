"""No model, network or user data required."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from my_ai_news import reader_zh as zh


class ReaderTranslationTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def test_protect_terms_dates_and_model_numbers(self):
        text = "Anthropic and GPT‑6.3 agents in December 2026"
        masked, terms = zh._protect(text)
        self.assertEqual(masked, "X1 and X2 X3 in X4")
        self.assertEqual(zh._restore(text, "X4 的 X1 和 X2 X3", terms),
                         "2026年12月的 Anthropic 和 GPT‑6.3 智能体")
        for bad in ("X1 和 X2", "X1 X2 X3 X3 X4", "X1 X2 X3 X4 编造了 42"):
            self.assertEqual(zh._restore(text, bad, terms), "")
        self.assertEqual(zh._restore("The rate was 2.5%", "比率为 2.5", []), "")

    def test_ignore_existing_chinese_and_identifiers(self):
        for text in ("新模型 GPT-3", "https://example.org/ai", "org/Model-V4", "3.14", "日本語の AI",
                     "Grok 4.1", "GPT‑6.3", "OpenAI API", "DeepSeek-V4.1-Flash-1214"):
            self.assertFalse(zh.needs_translation(text))
        for channel in ("github", "models", "arena", "skills", "terminal-bench", "producthunt"):
            info = dict(channel=channel, title="Model Pro", preview="A new tool")
            self.assertEqual(list(zh.translate_fields(info, {})), [("preview", "A new tool", None)])

    def test_repeated_and_changed_text(self):
        with patch.object(zh, "Engine") as model:
            model.return_value.translate.return_value = ["中文标题", ""]
            self.assertEqual(zh.populate(self.root, ["Title", "Title", "Lead"]), 2)
            model.return_value.translate.assert_called_once_with(["Title", "Lead"])
            self.assertEqual(zh.populate(self.root, ["Title", "Lead"]), 0)
            model.return_value.translate.return_value = ["新标题"]
            self.assertEqual(zh.populate(self.root, ["New title"]), 1)
            model.return_value.translate.return_value = ["导语"]
            self.assertEqual(zh.populate(self.root, ["Title", "Lead"], retry=True), 1)
            model.return_value.translate.assert_called_with(["Lead"])
        values = zh.read_cache(self.root)
        self.assertEqual(values[zh.fingerprint("Title")], "中文标题")
        self.assertEqual(values[zh.fingerprint("Lead")], "导语")
        self.assertEqual(values[zh.fingerprint("New title")], "新标题")

    def test_incomplete_second_sentence_must_not_publish_partial_lead(self):
        engine = object.__new__(zh.Engine)
        engine._render = Mock(return_value={"A sentence.": "一句话。", "Second sentence.": ""})
        self.assertEqual(engine.translate(["A sentence. Second sentence."]), [""])

    def test_retry_when_a_number_changed(self):
        engine = object.__new__(zh.Engine)
        text = "New tools for 1,000 people"
        engine._render = Mock(side_effect=[{text: ""}, {text: "为 1,000 人推出新工具"}])
        self.assertEqual(engine.translate([text]), ["为 1,000 人推出新工具"])
        engine._render.assert_called_with([text], numbers=True)

    def test_missing_and_failed_entries_are_distinguishable(self):
        item = SimpleNamespace(info=dict(channel="official", title="Title", preview="Preview"),
                               sort_key=lambda order: 1)
        cache = {zh.fingerprint("Title"): ""}
        self.assertEqual(zh.pending([item, item], cache), ["Preview"])
        self.assertEqual(zh.pending([item, item], cache, retry=True), ["Title", "Preview"])

    def test_bad_package_is_not_installed(self):
        fake = self.root / "bad-model"
        fake.write_bytes(b"invalid package")
        with patch.object(zh, "MODEL", self.root / "model"):
            with self.assertRaisesRegex(ValueError, "校验失败"):
                zh.install(fake)
            self.assertFalse(zh.MODEL.exists())
