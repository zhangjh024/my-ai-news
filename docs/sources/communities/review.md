# 社区正文补采和复核

本流程使用已有的 `gather` 社区记录和 `./news judge run` 的初筛结果，用 `judge import` 导入的也可以。它不在日常采集时自动运行，适合需要补充正文并重新判断社区内容时手动执行。支持 hn、reddit、v2ex、forum、linuxdo、producthunt、jike。

默认处理含今天在内的最近七个 UTC 日的记录。可以用 `--since YYYY-MM-DD` 指定起始日期，也可以多次传入 `--channel` 缩小渠道范围。所有步骤沿用相同的 `--data-dir`。

把 `DATA_DIR` 换成初筛库所在的目录。下面先查看进度，再自动补采，并把仍缺正文的条目导出到新的任务文件。

```sh
./news community-review --data-dir DATA_DIR --status
./news community-review --data-dir DATA_DIR --collect-only --tasks tasks.json
```

复核有效模型标签 V 和 ?。加 `--include-flagged` 后，也处理其他被标为 `need_more` 的记录。人工、规则和过期记录不进入复核，原标签不会交给模型。`--limit` 可分别限制各阶段的条数。`--status` 只读，不会写入或触发补采。

## 补采范围

- 即刻复用已入库的完整文字。若旧记录只有摘录，先从原渠道补齐。
- V2EX、Google AI 开发者论坛和 Grok 社区论坛读取主帖，核对地址和标题。
- Hacker News 有站内文字帖时只读作者正文。Hacker News 和 Reddit 的外链只自动读取程序允许的公开原始地址，不跟随跳转。模型卡、README、论文摘要或文章开头按实际内容标明来源。
- 其余任务按 [本机浏览器采集约定](../../../AGENTS.md#本机浏览器采集)只读核对。Reddit 核对版块和帖子编号，Linux.do 只读楼主，Product Hunt 核对同一次发布。产品首页已换版本时，查对应的发布页。评论、图片文件名和纯链接不能代替正文。遇到访问限制就停止该站，需人工验证时保留标签页并通知用户。

## 导入和复核

导出的任务是 JSON 数组。浏览器补采结果另存为新文件，保留原任务文件。每条只写 `id`、`base_digest`、`url`、`observed`、`body`。照抄原任务的 `id` 和素材校验值，核对主帖或原文 URL。`observed` 填带时区的读取时间，`body` 只放有效正文文字。不要加入评论、图片文件名或推测性描述。

```sh
./news community-review --data-dir DATA_DIR --bodies bodies.json --offline --client codex
```

`--bodies` 可重复传入。以上命令导入补采内容并复核。没有浏览器文件时省略 `--bodies bodies.json`。也可去掉 `--offline`，让程序自动尝试补采和复核。`--offline` 只阻止请求信源，模型仍可能联网。

`--client codex` 是默认值，也可选 `claude`，分别使用对应 CLI 订阅。`--client local` 调用仓库外的可执行文件 `~/.config/my-ai-news/briefs/community`，只在配置过的机器上可用。程序通过标准输入发送含 `instructions` 和 `items` 的 JSON，客户端通过标准输出返回 `model`、`items` 和可选的 `usage`。接口配置和正文均留在仓库外。

补采内容写入 `news.sqlite3` 的 `community_bodies`，按 `feed`、`uid`、`base_digest` 保存。两轮判断保留在 `screened.sqlite3` 的 `judgments`，中文标题保存在 `community_analysis`。复核要求引用正文原句，详见[复核提示词](review-body-v1.txt)。单条引文等校验未通过时，程序单独重试一次，处理完其余批次后报告仍失败的编号。

人工判断优先。正文缺失或复核失败时，继续显示有效的初筛，重新运行只处理未完成项。素材变化后，旧版本的模型判断不再生效。

## 查看结果

用 `./news web --data-dir DATA_DIR` 打开同一目录。在社区的“筛选结果”中默认看当前生效的 V，筛选菜单里选择“正文复核”。日期按本机首次入库日显示。切回“原始数据”清除复核参数，保留信源和日期。

| 想看什么 | 在 `?source=@community&tab=screened` 后追加 |
|---|---|
| 已完成复核并入选 | `&review=done&label=V` |
| 新入选、移出入选 | `&review=added` 或 `&review=removed` |
| 标签有变化，含从看不出改为未入选 | `&review=changed` |
| 未完成复核 | `&review=pending` |
| 全部复核对象 | `&review=all` |
