# 怎么采 Arena

> 什么时候用：要把 Arena 各子榜的前列收进采集库时。原因和没选的方案见[榜单决定记录](../../decisions/leaderboards.md)。
> 依赖：要有能操作本机 Chrome 的 agent。Claude Code 用的是 Claude in Chrome 扩展，换别的 agent 要用它自己的浏览器控制方式，步骤不变。这条渠道不能无人值守，不在默认采集里。

## 分工

- **agent**：在本机 Chrome 里依次打开五个子榜，把每个子榜默认显示的前 15 名写进一个 JSON 文件。
- **程序**：只校验这个文件并入库，不请求 arena.ai。程序直接请求会遇到 Cloudflare 验证。

## 前提

- 打开页面后如果出现验证页，先等它自动通过。要求手动验证就停下，请用户在 Chrome 里通过后再继续。不处理验证码，不登录，不参与投票或对话。

## 五个子榜

| 子榜 | 地址 |
|---|---|
| 文本 | https://arena.ai/leaderboard/chat/text |
| WebDev | https://arena.ai/leaderboard/code/webdev |
| Agent | https://arena.ai/leaderboard/agent |
| 文生图 | https://arena.ai/leaderboard/image/text-to-image |
| 文生视频 | https://arena.ai/leaderboard/video/text-to-video |

## 步骤

1. 打开一个子榜，等榜单显示出来。
2. 读页头：榜名旁边的日期、总票数（Agent 榜是总场次，写在“AGENT ARENA INDEX”那一行）和模型总数。页面别处还有其他场次数，不要用。
3. 读排名列表的前 15 行：名次、模型名、分数、价格，Agent 榜另有每个任务的耗时。模型标识取每行模型链接地址的最后一段。
4. 五个子榜都读完后，保存成下面格式的 JSON 文件，放在仓库外，比如 `~/.local/share/my-ai-news/trials/` 下。某个子榜打不开就不写它，程序会在输出里列出缺了哪个。
5. 运行 `./news gather --channel arena --arena-file 文件路径`，看输出里每个子榜的日期和行数是否和自己读到的一致。
6. 关掉自己打开的标签页。

## 文件格式

```json
{
  "source": "https://arena.ai/leaderboard",
  "observed": "2026-12-15T08:34:12Z",
  "boards": [
    {
      "path": "/leaderboard/agent",
      "shown": "2026-12-12",
      "total": 5269861,
      "unit": "sessions",
      "models": 77,
      "rows": [
        {"rank": 1, "model": "Claude Fable 5.2 (Max)", "slug": "claude-fable-5.2-max-n8f7",
         "score": 1431, "price": "$10.99", "time": "24.8 min"}
      ]
    }
  ]
}
```

- `shown` 是页头日期，改写成年-月-日。`unit` 在 Agent 榜填 `sessions`，其他子榜填 `votes`。
- 每行的字段固定：名次、模型名、模型标识、分数、价格；只有 Agent 榜多一个 `time`。价格和耗时照页面原样填，页面写 N/A 就填 `N/A`。
- 分数相同的模型，页面仍给出不同的名次，照页面填。

## 程序会检查什么

- 子榜必须是上面五个之一，不能重复。页面日期不晚于读取日。
- 每个子榜 1 到 15 行，名次从 1 开始连续，分数随名次不增，同一模型不出现两次。
- 计数单位、`time` 字段和子榜对得上。有一处通不过就拒收整个文件，并在采集库里记一次失败。
- 同一子榜的同一模型再次导入时按“子榜/模型标识”更新名次和分数，不会重复入库。

## 已知的限制

- 只收前 15 名。各子榜的模型总数从 51 到 427 不等，15 名之后的没有收。
- 页面日期看起来是榜单的更新日期，没能核实。榜单不常更新，连续几天读到的可能是同一份。
- 名次只说明读取时的位置，不能据此认定是新上榜。同一模型在不同子榜的模型标识可能不同。
