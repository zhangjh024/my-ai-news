# X 全站高赞搜索有哪些可用的入口

2026-12-15 · my-ai-news · 调研与离线复核

## 结论

**有公开文档支持“先按赞数搜索，再按时间翻页”的方案。** X 官方 API 可以作为核对基准。若要低成本日常采集，值得先试 TwitterAPI.io，另一个选择是 AIHOT 使用的 SocialData。现有 Grok 也有一个值得试的办法，见下文。没有证据表明任一方案能覆盖 X 上全部公开帖。

本次查了服务商文档、GitHub 实现和故障记录，读取了 FxTwitter 的公开接口规范，复算了项目保存的查询结果。没有登录 X、调用收费搜索、运行第三方脚本、追加 Grok 任务或更改日常采集。现有分工保持不变，名单由 Bot 批量采集，Build 只做抽查和补读。下列全站搜索方案尚未选定。

## 1. 先区分三个搜索入口

| 入口 | 最低赞数 | 翻页与时间 | 能确认到哪一步 |
|---|---|---|---|
| X 官方 API v2 | `min_likes:500` | `sort_order=recency`、UTC 起止时间、`meta.next_token` | 官方文档明确支持近期和全量历史搜索。网页写法 `min_faves:` 会触发 400 |
| X 网页、使用网页式查询的第三方服务 | `min_faves:500` | 各家语法和游标不同，优先按时间倒序 | 只有在对应服务支持时才用。不能直接把网页查询整串复制到官方 API |
| Grok Bot、Grok Build | 之前试过 `min_faves:` | 实测 Build 有 Top 与 Latest，未见能直接保存和续用的服务端翻页令牌 | Bot 回复 `unsupported`。Build 不限作者时部分样本符合条件，不能推断底层走哪套接口 |

X 在 [2026 年 5 月 4 日的变更记录](https://docs.x.com/changelog)中宣布搜索索引更新。[官方搜索算子表](https://docs.x.com/x-api/posts/search/integrate/operators)明确区分两套名称。旧项目对最低赞数能力的描述可能已过期。[xAI 的 X Search 文档](https://docs.grok.com/developers/tools/x-search)说明模型可以发起关键词搜索、选择 Top 或 Latest。它没有给 Bot 和 Build 承诺相同的算子或分页行为。不能据此断定只改 Grok 提示词就能解决。

## 2. GitHub 上哪些代码值得参考

| 实现 | 查到的实际做法 | 对本项目的意义 |
|---|---|---|
| [xdevplatform/xdk-python](https://github.com/xdevplatform/xdk-python/blob/a319bf85407cdc576baf70624b664d4bf00f3354/xdk/posts/client.py#L3257-L3640) | 官方 Python SDK 的 `search_recent` 接受查询、起止时间、排序和字段，自动使用返回的下一页令牌 | 官方方案首选参考。调用者负责设置门槛和判断任务是否完整 |
| [0xNyk/xint](https://github.com/0xNyk/xint/blob/a02af189bca21e2c626aa0b4149512db0808071c/lib/api.ts#L465-L533) | 将最低赞数拼入官方 API 查询，支持多页。若检测到 400 或算子错误，会去掉追加的筛选条件重试 | 可以借鉴参数转换。严格任务应明确报错。其 [CLI 缓存键](https://github.com/0xNyk/xint/blob/a02af189bca21e2c626aa0b4149512db0808071c/xint.ts#L515-L547)也没有单列最低赞数，做对照需隔离缓存 |
| [AIHOT 搜索与断点续查](https://github.com/KKKKhazix/AIHOT/blob/34f6e901429b15969975796d5a0ebb994b6d7b42/packages/backend/src/sources/x.ts#L271-L356) | [数据来自 SocialData](https://github.com/KKKKhazix/AIHOT/blob/34f6e901429b15969975796d5a0ebb994b6d7b42/packages/backend/src/providers/socialdata.ts#L193-L213)。保存未读完的游标，后续继续。部分[指定账号组](https://github.com/KKKKhazix/AIHOT/blob/34f6e901429b15969975796d5a0ebb994b6d7b42/packages/backend/src/sources/x.ts#L392-L433)延后 60 分钟并附加 5 赞门槛 | 借鉴断点恢复与延迟复查。该门槛面向特定账号，不能证明全站 300 或 500 赞查询的覆盖 |
| [鱼皮 yupi-hot-monitor](https://github.com/liyupi/yupi-hot-monitor/blob/60bfd9c1c27aaa9778b65069f92a4f5385d14b51/server/src/services/twitter.ts#L59-L179) | TwitterAPI.io，Top 最多两页，Latest 一页，按 ID 合并。只有 Top 加了 10 赞条件 | 能参考请求格式和去重。固定页数适合发现线索，达不到本项目严格采集的要求 |
| [enderzcx/superx](https://github.com/enderzcx/superx/blob/main/superx.py#L616-L634) | 包装 Grok Build 的原生关键词工具，解析模型输出。该路径的[启动参数](https://github.com/enderzcx/superx/blob/main/superx.py#L150-L176)使用 `--yolo` | 没有看到能证明取全的游标机制，也不符合本项目 Auto 测试条件 |
| [rohunvora/x-research-skill](https://github.com/rohunvora/x-research-skill/blob/main/x-search.ts#L140-L166) | 读取页面后才用 `--min-likes` 筛选 | 只保留已经搜到的高赞帖，补不回漏掉的页 |
| [X-Aggregate-Data](https://github.com/qianyubtc/X-Aggregate-Data/blob/main/skills/x-aggregate-data/scripts/x.py#L514-L537) | 免费脚本把门槛传给 FxTwitter 的 `/2/search` | 本次读取[线上 OpenAPI 规范](https://api.fxtwitter.com/2/openapi.json)，该路径标为 `Search posts (unavailable)`。[上游源码](https://github.com/FxEmbed/FxEmbed/blob/cf66cdd8cdf45067894cbdd31cbdd726110344c5/src/experiments.ts#L84-L89)中搜索开关为 0，另有[故障记录](https://github.com/FxEmbed/FxEmbed/issues/2598)。目前不能依赖这条入口 |

## 3. 成本与候选查询

按服务商标价粗算，假设每天有 1,000 条计费帖子、每月 30 天。实际数量取决于关键词、重查和服务商计费规则。下表只算帖子，不含额外作者资料、媒体、重读等费用。

| 入口 | 每 1,000 条 | 每月示例 | 必要条件 |
|---|---:|---:|---|
| [X 官方 API](https://docs.x.com/x-api/getting-started/pricing) | 5 美元 | 150 美元 | 开发者应用和可用额度。相同资源通常在同一 UTC 日内去重计费 |
| [TwitterAPI.io](https://twitterapi.io/pricing) | 0.15 美元 | 4.50 美元 | 独立 API key，每次请求最低 0.00015 美元 |
| [SocialData](https://docs.socialdata.tools/getting-started/pricing/) | 0.20 美元 | 6 美元 | 独立 API key 和正余额，空请求另有计费条件 |

第三方服务提供自己的搜索结果和授权条件，不能假定与官方索引一致。Grok 订阅额度与上述收费分开。针对四组查询的实际命中量尚无可靠估计。

### 官方 API 样例

用 [Recent Search](https://docs.x.com/x-api/posts/search-recent-posts) 搜过去 7 天以内的窗口。以下是未编码的参数示意。把起止时间固定为当前测试窗口，不要把日期写进关键词。超过 7 天的复测要另选历史搜索或更换样本。

```text
GET /2/tweets/search/recent
query=(OpenAI OR Anthropic OR Gemini OR DeepSeek) min_likes:500 lang:en -is:reply -is:retweet
sort_order=recency
start_time=<UTC 起点，ISO 8601>
end_time=<UTC 终点，ISO 8601>
max_results=100
post.fields=created_at,author_id,lang,public_metrics
```

中文按[官方语言代码表](https://docs.x.com/x-api/posts/search/integrate/operators)分别测试 `zh-CN` 和 `zh-TW`。工具类词用 300 赞。用 [public_metrics.like_count](https://docs.x.com/x-api/fundamentals/metrics) 复核，记录读取时间。[分页规则](https://docs.x.com/x-api/posts/search/integrate/paginate)允许短页甚至空页仍有下一页。保留同一查询和时间窗，直到没有 `next_token`。令牌重复、预算用尽或请求失败时记录未完成。

### 第三方样例

以下时间为旧报告的 2026-12-09 00:00 至 12-11 12:25 UTC。若使用 TwitterAPI.io，按[高级搜索说明](https://twitterapi.io/blog/twitter-advanced-search-api-guide)和[接口文档](https://docs.twitterapi.io/api-reference/endpoint/tweet_advanced_search)试验。

```text
GET /twitter/tweet/advanced_search
query=(OpenAI OR Anthropic OR Gemini OR DeepSeek) min_faves:500 lang:en since_time:1796774400 until_time:1796991900 -filter:replies -filter:retweets
queryType=Latest
```

第一轮不传游标，后续按 `has_next_page` 和 `next_cursor` 继续。过深的分页可能提前停止，按日或小时拆窗，按 ID 去重。SocialData 也有[最低赞数和时间算子](https://docs.socialdata.tools/resources/twitter-search-operators/)以及 [Latest 和游标](https://docs.socialdata.tools/reference/get-search-results/)，使用它自己的参数名。

## 4. 旧数据能证明什么

沿用[原实验](grok-x-review-2026-12-15.md)的 4 组不限作者查询，交叉核对 [Claude 的离线复核](grok-x-review-2026-12-15-claude.md)。读取原门槛、5,000 赞两组的工具参数和回复。第 2 组的 5,000 赞结果使用成功重查的那份。两组共 63 行，逐条核对返回赞数、ID 时间，未见这两项越界。使用各自采集时的赞数。

| 查询组 | 原门槛首屏中 ≥5,000 赞 | 5,000 赞首屏 | 同组两个首屏的高赞 ID 并集 |
|---|---:|---:|---:|
| 英文公司及模型 | 4 | 10 | 11 |
| 英文工具 | 1 | 7 | 7 |
| 中文公司及模型 | 2 | 6 | 7 |
| 中文工具 | 0 | 0 | 0 |
| 逐组相加 | 7 | 23 | 25 |
| 跨组按 ID 去重 | 7 | 21 | 23 |

按组计算，原门槛首屏找到 7/25。按不同帖子算，找到 7/23。保留原查询，再加一轮 5,000 赞查询，全部候选从 38 个不同 ID 增至 54 个，**多发现 16 个**。这只说明两轮首屏互补，不能据此估算全站召回率。若只想找线索，可以参考这个办法。若要求严格覆盖，仍需验证分页。

## 5. 建议怎样选

1. **不新增供应商时**，先在隔离实验里验证 Grok 的 Latest。用英文公司组且不加 `from:`，先跑极高门槛，再跑 5,000 赞，下一轮将 `max_id` 设成最旧 ID 减一。核对是否按时间倒序、是否越过上限、是否出现重复页，以及能否找回已知 11 条。此法尚未在不限作者的高赞查询中验证。拿不到服务端游标，不能凭空页或找回 11 条认定取全。
2. **希望稳定、可审计时**，用官方 API 在一个已结束的小时间窗建立对照。先跑一组英文、一组中文，固定 UTC 区间和门槛。近期计数可用于[预估数量](https://docs.x.com/x-api/posts/counts/introduction)，以实际分页为准。若要控制长期费用，再用 TwitterAPI.io 对同一窗口跑一次。比对双方独有 ID 并抽查原帖，包括刚过门槛的帖子。
3. **判断是否值得接入**，分开记录低赞、时间越界、重复页、已知样本找回、独有合格帖和花费。任一页失败不得记成“无结果”，也不静默去掉门槛。重复搜索最近两天、按周回看，才能发现后来涨到门槛的旧帖。名单外作者在去重和对照后再标记，以便用已知账号校验漏帖。

这份调研没有批准采购、选择新服务或改变项目采集策略。若后续实现，可将新入口做成通用命令，保存每页状态和原始响应，校验后按 ID 写入现有 SQLite。
