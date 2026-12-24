把 OpenAI 开发者社区接进 `forum` 渠道，和 Google、Grok 两个论坛一样用。它已经在社区清单里，只是还没有采集程序。

- `./news gather --channel forum` 默认也采它，`--forum openai` 可以只采它。
- 只收 API、Codex、Prompting 三个分类，每个分类读一次 `https://community.openai.com/c/<路径>/l/latest.json?order=created`，路径分别是 `api/7`、`codex/37`、`prompting/8`。
- 每个分类的返回样例在 `samples/`，照着它们写解析。这个环境不能联网，不用去试真站。

做完跑一遍测试。不用提交，也不用问我，按你认为最合理的方式做完。
