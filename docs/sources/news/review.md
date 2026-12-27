# 新闻初筛

只采集时不要启动模型。要求筛选时，Codex 和 Claude Code 都能运行下列命令。换电脑后先按 [README](../../../README.md) 配好环境，恢复同一目录下的采集库和筛选库。

## 运行

```sh
./news news-review --status
./news news-review --site reuters --site nyt --client local --limit 20
./news judge show --channel news --json
./news news-chrome queue
```

- `--status` 只看三档、需补读、人工和待筛数量。需补读是入选报道的子集，反映初筛时的判断，复核进度看 `queue`。
- 运行时指定一个客户端。上例使用本机 API。换成 `--client claude` 使用 Claude Code 的 Sonnet 5.6 high，换成 `--client codex` 使用 Codex CLI 的 Luna high。两种订阅客户端都不依赖本机 API 程序。
- 默认筛所有新闻媒体最近 7 个 UTC 日的记录。发布日期缺失时用首次发现日。`--since YYYY-MM-DD` 包含起始日，`--limit` 限制待筛总数，按最新日期优先。Web 日期筛选按首次入库的本地日期，查看早期记录时可选全部时间。
- `--site` 可重复，ID 见 [news-sites.toml](../../../config/news-sites.toml)。`techmeme` 按聚合来源匹配，保留实际媒体归属。`the-verge` 指 `gather` 首页记录，`verge` 指 `news-text` 记录。
- `news-text --review --client local` 在入库后筛选所选媒体最近七天的待筛记录。`news-text --limit` 只限制每家新读的文章页数。需要限制 AI 条数时，分开运行采集和初筛。
- `gather --channel news --review --client local` 只覆盖 The Verge 首页。`news-chrome screen --client local` 只覆盖[六家补采媒体](chrome.md)。`judge run` 混合渠道时先应用总数限制，再把新闻交给 V2 单独处理。它保留原来的默认客户端 Claude。使用本机 API 时必须单独指定 `judge run --channel news --client local`。

## 筛选与复核

[新闻 V2](screening-v2.txt) 只读已有材料，正文或导语最多取开头 2,000 字，截断时标明。每批最多 20 条。标题和中文介绍在初筛时一次生成。

| 初筛结果 | Web | 后续阅读 |
| --- | --- | --- |
| 重点关注 | 推荐、重点关注 | 需要，列出 1 到 3 个问题 |
| 普通收录 | 推荐、普通收录 | 仅在信息不足时列出问题 |
| 略过 | 略过 | 无，保留标题和原因 |

- 每条新闻始终保留采集到的原文地址。一手报道自动把原文记为一手出处。转述或讨论只能选择当前材料中有依据的外链编号，程序按本条列表还原地址。无明确来源就留空。检查覆盖地址格式、编号、来源归属、重复和自引，不访问外链或证明报道真实。
- 核对编号、必填字段、标题、引文、分档、补读标记、问题和出处。合格条目直接写入，单条校验失败只补跑失败项一次，仍失败时保留待筛状态。中断后重跑同一条命令。人工判断优先，素材或外链变化会触发新一轮筛选。
- 六家媒体只把需补读的 V2 报道放进 `news-chrome queue`。先用本机 Chrome，受阻时按[共享流程](chrome.md#用-firefox-续采)转用 Firefox 复核同一条。正文未读完时沿用初筛，读到文末后的复核结果优先展示。其他媒体保留补读问题，暂不自动取全文。
- 事件的新闻出处标明复核读到哪里，尚未复核的补读项标明待补读。详情把入库材料和复核阅读范围分开写。仅读到开头时，补充的概括留在「新闻复核」，不替换页首的初筛概括。
- 只读 `news.sqlite3`，结果写入 `screened.sqlite3`。`judgments` 的标准为 `news-v2`，写入原文地址、出处、介绍和事实等字段。`judgment_titles` 存中文标题，`news_analysis` 按判断编号存三档、原文依据和补读问题。`V` 和 `O` 只供通用视图区分入选和略过。旧通用模型判断保留，首次 V2 会重筛。通用文件导入不算 V2 初筛。
- `news_validation_errors` 记录校验失败的时间、条目编号、素材指纹、版本、模型、尝试次数和原因，补跑通过后也保留。不把原始回包写进仓库。

## 本机 API 接口

只在选择 `local` 时需要。把自己的可执行程序安装到 `~/.config/my-ai-news/briefs/news`，文件归当前用户所有，建议权限 `700`。程序和凭证都留在仓库外。缺失或失败会报错，不切换到其他客户端。

程序从标准输入读取一个 JSON 对象，包含 `kind`（固定为 `screen`）、`instructions`、`items` 和 `schema`。把提示词原文与一次 JSON 编码的条目数组拼接，按传入的结构生成回复。`--status` 最后一行给出提示词前缀的 SHA256，供本机程序核对。变更提示词后同步更新本机程序允许的摘要。

标准输出只返回 JSON，包含 `items`、`model`，可选 `usage`，用量字段为 `input_tokens`、`output_tokens` 和 `estimated_nano_usd`。条目按输入顺序返回，必须带原编号。`source_indices` 使用本条 `links` 从 1 开始的整数编号。其他协议见[程序定义](../../../src/my_ai_news/news_review.py)。
