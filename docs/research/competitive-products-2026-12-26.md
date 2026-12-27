# 五个竞品的代码、提示词与成品（2026-12-26）

对照源码固定在[首轮记录的版本](competitive-2026-12-26.md)，下列链接也指向当时版本。公开部署可能有另一套参数、信源和代码。样本口径、发布日期、采集时间和验证方式分别说明。这里的比较单位覆盖原文、一次发生、多个进展和对外展示的一条消息。

## AIHOT

| 观察项 | 能核对到什么 | 对照本机 |
| --- | --- | --- |
| 信源 | [初始化样例](https://github.com/KKKKhazix/AIHOT/blob/ade467cff5cd9b5bf71c60c375e8174d3e85b742/industry/sources.json)共 18 项，另有参与方式、归属和间隔。12 月 20 至 24 日的公开输出实见 202 个不同来源名，精选来自其中 57 个。 | 名字不等同于独立作者或独家消息。本机逐帖、逐账号核对，单列从其他来源看到同一件事的情况。 |
| 采集 | [列表读取](https://github.com/KKKKhazix/AIHOT/blob/ade467cff5cd9b5bf71c60c375e8174d3e85b742/packages/backend/src/sources/json-list.ts#L185-L224)按配置处理附加请求头、条件读取和页面中的内嵌数据。公开输出分开给出原文发布时间和发现时间。 | 本机也有发布时间、首次入库和判断时间。以共同原文比较时，入库较晚的问题在 X 尤其明显。 |
| 筛选 | [评分提示词](https://github.com/KKKKhazix/AIHOT/blob/ade467cff5cd9b5bf71c60c375e8174d3e85b742/industry/prompts/selection-score.md#L32-L47)分别估计事件份量、新信息、证据、读者相关度和实用性，权重随稿型而变。[规则](https://github.com/KKKKhazix/AIHOT/blob/ade467cff5cd9b5bf71c60c375e8174d3e85b742/industry/selection.ts#L11-L30)分 60、65、76 分三档，生态与榜单另有 70、76 分下限，取更高者。[常规判定](https://github.com/KKKKhazix/AIHOT/blob/ade467cff5cd9b5bf71c60c375e8174d3e85b742/packages/backend/src/editorial/analyze.ts#L63-L96)在首票距分界不超过 12 分时加第二票，取平均，重判已精选还有容差。 | 一手公告能证明厂商发布了什么，宣传的效果另看证据。不能照分数划一刀。见[第六轮留出验证](competitive-evidence-2026-12-26.md)。 |
| 去重与事件合并 | [关系提示词](https://github.com/KKKKhazix/AIHOT/blob/ade467cff5cd9b5bf71c60c375e8174d3e85b742/industry/prompts/group-definitions.md)和[关系处理](https://github.com/KKKKhazix/AIHOT/blob/ade467cff5cd9b5bf71c60c375e8174d3e85b742/packages/backend/src/events/relate.ts)区分一次发生、同一件事的后续、无关和汇总。发布、公测和上架可以进入同一条时间线。 | 本机保留不同进展的独立事件，再用关联连接。核对时应分别数报道数、不同进展数和读者看到的行数。 |
| 重要性排序 | [热点信号](https://github.com/KKKKhazix/AIHOT/blob/ade467cff5cd9b5bf71c60c375e8174d3e85b742/packages/backend/src/events/hot.ts#L107-L163)按社区作者、媒体矩阵、机构归属或信源判断参与方。窗口 48 小时，半衰期 24 小时。追踪滞后会影响热度变化能否比较。 | 一个公司发了三次、三家媒体转述、三个独立验证的证据价值各异。本机临时按渠道数或热度排，未提高每日前十的同期命中。 |
| 内容提炼 | [单篇写法](https://github.com/KKKKhazix/AIHOT/blob/ade467cff5cd9b5bf71c60c375e8174d3e85b742/industry/prompts/rules-answer-first-summary.md)、[事件概览](https://github.com/KKKKhazix/AIHOT/blob/ade467cff5cd9b5bf71c60c375e8174d3e85b742/industry/prompts/story-digest.md)及[数字处理](https://github.com/KKKKhazix/AIHOT/blob/ade467cff5cd9b5bf71c60c375e8174d3e85b742/packages/backend/src/editorial/figures.ts)把当下结论、进展记录和数值核对分开。85 条精选摘要长度中位 127 字符，最短 30、最长 399。 | 本机的证据可以追到逐条原句。第七轮加了上下文，没把数值重合当成证明。 |
| 产品体验 | [单篇](https://aihot.news/items/wzusuwd43ezotysz17kgi1trm)、[整条进展](https://aihot.news/story/83775c43-729a-46ef-b8c1-93060dbbc79d)、热点和日报分工不同。25 日日报按模型、产品、行业、技巧观点分 2、3、1、1 条。 | 既要能看今天的新消息，也要能找到旧事的新出处。本机已加跨日新增出处的独立筛选。 |
| 实际效果 | 五天 1,064 条中 85 条精选，包含模型 22、行业 21、论文 15、产品 14、技巧 7、观点 6。与本机能核对到同一事件的 57 条对应 47 件事。 | 以原文为单位的 29 条直接命中明显低于按事件核对的 57 条。两者可用于排查不同阶段，详见[逐项覆盖](competitive-coverage-2026-12-26.md)。 |

## Horizon

| 观察项 | 能核对到什么 | 对照本机 |
| --- | --- | --- |
| 信源 | [采集模块](https://github.com/Thysrael/Horizon/tree/0f93905bba27881965b0672abb78ea6ebc736c2f/src/scrapers/)包括 GitHub、HN、Reddit、RSS、Telegram、X、Google News 等。[技术新闻配置](https://github.com/Thysrael/Horizon/blob/0f93905bba27881965b0672abb78ea6ebc736c2f/profiles/tech-news/profile.json)范围还包括软件工程等。 | 代码支持的渠道不能当作作者订阅清单。五期有本机主动排除的普通技术话题。 |
| 采集 | [采集器](https://github.com/Thysrael/Horizon/blob/0f93905bba27881965b0672abb78ea6ebc736c2f/src/scrapers/collector.py#L163-L203)分来源记结果和失败，[窗口](https://github.com/Thysrael/Horizon/blob/0f93905bba27881965b0672abb78ea6ebc736c2f/src/processing/collection_window.py)帮助限定在哪段时间里找消息。 | 本机按渠道各自频率、补读和处理状态检查。一次任务成功，仍可能遗漏当天较晚发布的消息。 |
| 筛选 | [技术新闻提示词](https://github.com/Thysrael/Horizon/blob/0f93905bba27881965b0672abb78ea6ebc736c2f/profiles/tech-news/analysis.md)按 0 至 10 分划分五个价值档，生成 3 至 5 个主题标签，强调软件和技术读者得到什么。 | 本机收录范围涵盖工具、插件、提示词和 MCP，不能仅按通用技术影响力删掉小众实用项目。 |
| 去重与事件合并 | [去重代码](https://github.com/Thysrael/Horizon/blob/0f93905bba27881965b0672abb78ea6ebc736c2f/src/processing/deduplication.py#L38-L177)先按清理跟踪参数、片段后的链接和配置路径区分，再用主题判断连接组，最高分代表，平分保留在前的条目。 | 本机需保留官网、社区的不同补充。直接采用传递合并有把两次发布连成一件事的风险，需用三条及以上的真实样本验证。 |
| 重要性排序 | [选择流程](https://github.com/Thysrael/Horizon/blob/0f93905bba27881965b0672abb78ea6ebc736c2f/src/processing/selection.py#L65-L109)先过门槛和主题去重，扩展部分讨论后可重打分，再按配置做平衡。 | 本机对照了分组限额，前十与竞品一致度没有提高。未验证用户是否觉得更容易读。 |
| 内容提炼 | [提炼提示词](https://github.com/Thysrael/Horizon/blob/0f93905bba27881965b0672abb78ea6ebc736c2f/profiles/tech-news/enrichment.md)把变化、背景、影响和有依据的社区讨论拆开。[历史搜索](https://github.com/Thysrael/Horizon/blob/0f93905bba27881965b0672abb78ea6ebc736c2f/src/processing/history.py#L120-L158)默认 90 天，最多 365 天。提示词最多引用两条直接相关的早期摘要，附编号。 | 可从本机已关联的早期事件找背景，回到原始出处查证。提炼中缺上下文的比例要先量化。 |
| 产品体验 | [中文日报](https://thysrael.github.io/Horizon/)适合逐期读。五期中 43 条出现「背景」，1 条为「版本沿革」，17 条有社区讨论，33 条字面出现「影响」。小标题有别称，不能把字符串计数直接当完整率。 | 本机单篇详情可看到判断、出处和本地材料。事件卡片要让用户看懂这一次的变化，避免看到一段重复的背景。 |
| 实际效果 | 20、21、22、23、25 日依次 7、9、7、13、8 条，共 44 条、43 个不同主链接。24 日在目录未列出。 | 本机可直接对到 23 个不同主链接，12 个出现在事件里。按相同选题另外核对共 16 条，详见[覆盖条件](competitive-coverage-2026-12-26.md)。 |

## ai-news-brief

| 观察项 | 能核对到什么 | 对照本机 |
| --- | --- | --- |
| 信源 | [配置](https://github.com/frankzch/ai-news-brief/blob/3b3e182384b27461ebed8512c9e506c7a2fbb002/config.yaml#L53-L56)选 GitHub 周榜，最多 25 项。[分渠道处理](https://github.com/frankzch/ai-news-brief/blob/3b3e182384b27461ebed8512c9e506c7a2fbb002/src/pipeline_runner.py#L185-L249)含 HN、Reddit 等。 | 本机有日榜和新项目搜索。周榜可能补上慢热项目，须按首次看到的日期查新增。 |
| 采集 | 对 HN 可分开获取话题指向的内容和评论区材料。[已处理检查](https://github.com/frankzch/ai-news-brief/blob/3b3e182384b27461ebed8512c9e506c7a2fbb002/src/pipeline_runner.py#L100-L105)用讨论地址识别这条提交。 | 同一个官网链接挂在不同讨论下面，讨论里的证据可能不同。阅读页搜索已覆盖讨论链接。 |
| 筛选 | [四类提示词](https://github.com/frankzch/ai-news-brief/tree/3b3e182384b27461ebed8512c9e506c7a2fbb002/src/prompts/)分别处理新闻、讨论、账号与开源项目。[管道](https://github.com/frankzch/ai-news-brief/blob/3b3e182384b27461ebed8512c9e506c7a2fbb002/src/pipeline_runner.py#L366-L385)检查摘要是否成功和 AI 评分是否为零。 | 本机按来源、初筛、补材料和复核拆开。可用已知结果回放误删风险。 |
| 去重与事件合并 | [内容指纹](https://github.com/frankzch/ai-news-brief/blob/3b3e182384b27461ebed8512c9e506c7a2fbb002/src/user_db.py#L722-L745)查有指纹的最近 1,000 篇，允许最多 3 位不同。[后续语义去重](https://github.com/frankzch/ai-news-brief/blob/3b3e182384b27461ebed8512c9e506c7a2fbb002/src/pipeline_runner.py#L405-L424)对摘要与标签找最近项，门槛 0.85。 | 这两步的目标是防止重复文章。若用在本机，应另测相同模板下的不同版本及转载新增事实。 |
| 重要性排序 | [最终分](https://github.com/frankzch/ai-news-brief/blob/3b3e182384b27461ebed8512c9e506c7a2fbb002/src/pipeline_runner.py#L424-L430)平均模型、来源与可选的讨论分。 | 有讨论和没有讨论的条目分母不同。套到本机前要分渠道看受影响的条目。 |
| 内容提炼 | [输出检查](https://github.com/frankzch/ai-news-brief/blob/3b3e182384b27461ebed8512c9e506c7a2fbb002/src/ai_engine.py#L95-L115)要求中英文短摘要，原文长度达到 1,000 字符再要求长摘要，缺字段可以重试。 | 本机存在仅有标题或短导语的条目，缺材料时应先找证据，避免强求长文。 |
| 产品体验 | [InBrief 首页](https://inbrief.info/zh/)分新闻、社媒、视频、开源，提供只看未读、热点、知识库和历史入口。 | 本机有筛选、事件及稍后阅读。公开页面能确认入口，没验证登录后的同步和留存效果。 |
| 实际效果 | 首屏可直接读到的两张新闻卡只有一个原文在本机入选。 | 样本太小，仅用于看卡片结构。线上实际去重成功率、模型成本未知。 |

## ai-news-radar

| 观察项 | 能核对到什么 | 对照本机 |
| --- | --- | --- |
| 信源 | [状态快照](https://github.com/LearnPrompt/ai-news-radar/blob/cf887a1ce4700acccc9bc34ee03fa6d6ad96655d/data/source-status.json)区分站点及不同抓取途径，来源里还能见到 BestBlogs 等聚合站。 | 多家竞品转述同一篇内容时，分别数转载与独立证据，防止多算。 |
| 采集 | 快照 21 个站点，18 成功，aibreakfast、iris、aihot 失败。抓到 3,044 行，主题过滤前时间窗内 724 行。 | 失败、成功但零条、被时间窗排除要分开看。另需区分新抓到和首次看到。 |
| 筛选 | [相关性规则](https://github.com/LearnPrompt/ai-news-radar/blob/cf887a1ce4700acccc9bc34ee03fa6d6ad96655d/scripts/ai_relevance.py#L265-L410)依据内容信号和排除条件。[读者视角打分](https://github.com/LearnPrompt/ai-news-radar/blob/cf887a1ce4700acccc9bc34ee03fa6d6ad96655d/scripts/persona_score.py#L317-L325)有规则回退并标模式。 | 本机先排除明显不在范围内的项目，再看实际内容。得分降级时应能从来源或状态辨认。 |
| 去重与事件合并 | [标题比较](https://github.com/LearnPrompt/ai-news-radar/blob/cf887a1ce4700acccc9bc34ee03fa6d6ad96655d/scripts/update_news.py#L6656-L6714)对有足够信息的标题比较序列和词集，至少四个词元且 18 字符，检查厂商或型号冲突。[合并](https://github.com/LearnPrompt/ai-news-radar/blob/cf887a1ce4700acccc9bc34ee03fa6d6ad96655d/scripts/update_news.py#L6965-L7042)同时利用统一后的链接。 | 很短的中文标题、译名不同和型号相近是要分开测的三类风险。 |
| 重要性排序 | [单项分](https://github.com/LearnPrompt/ai-news-radar/blob/cf887a1ce4700acccc9bc34ee03fa6d6ad96655d/scripts/update_news.py#L6774-L6824)按编辑 30%、来源 22%、AI 相关 20%、时效 18%、热度 10%。有 AIHOT 评分时能沿用。[简报](https://github.com/LearnPrompt/ai-news-radar/blob/cf887a1ce4700acccc9bc34ee03fa6d6ad96655d/scripts/update_news.py#L7053-L7122)先看是否有两个来源或达到 0.72，每多取一条同来源便降权，还检查 0.86 以上的标题近似。 | 排序实验要检查上游信号是否重用，避免把相关的推荐当两次独立验证。 |
| 内容提炼 | [简报数据](https://github.com/LearnPrompt/ai-news-radar/blob/cf887a1ce4700acccc9bc34ee03fa6d6ad96655d/data/daily-brief.json)保留主条目、各来源、分项分、选择理由、面向读者的短评和生成方式，20 条均记作模型模式。 | 本机事件摘要中有来源补充，仍要检查能不能追到最初的证据。 |
| 产品体验 | 数据分全量、AI、合并故事、每日简报和读者视角前三。这里核对的是归档文件，不推断每个网页的实际交互。 | 本机三种阅读视图也有不同分母，按视图逐项比较。 |
| 实际效果 | [24 小时文件](https://github.com/LearnPrompt/ai-news-radar/blob/cf887a1ce4700acccc9bc34ee03fa6d6ad96655d/data/latest-24h.json)记 AI 原始 211、列表 200、另一全量口径 215。[故事文件](https://github.com/LearnPrompt/ai-news-radar/blob/cf887a1ce4700acccc9bc34ee03fa6d6ad96655d/data/stories-merged.json)有 190 组。简报 20 条里 11 条以 AIbase 为主，11 条单来源、8 条双来源、1 条三来源。 | 降权仍会有集中。各文件按不同口径导出，不能把这里所有数字串成逐级淘汰率。同期归档可比原文 3,494 个，和本机相交 877 个。 |

## BestBlogs

| 观察项 | 能核对到什么 | 对照本机 |
| --- | --- | --- |
| 信源 | [第 127 期](https://www.bestblogs.dev/newsletter/issue127)的 20 篇里 6 个微信、2 个 YouTube、2 个小宇宙地址，另有官网文章等。 | 音视频暂不在本机收集范围，这 4 个不能归因于采集失败。 |
| 采集 | [工作流说明](https://github.com/ginobefun/BestBlogs/blob/f5aacc0853da608276950483767c3d309a93759d/flows/README.md)明确生产定义在内部。能确认的是成品和公开流程，不能还原其实际取文、失败或补采。 | 本机用独立的材料和采集状态做验证。 |
| 筛选 | [文章初评示例](https://github.com/ginobefun/BestBlogs/blob/f5aacc0853da608276950483767c3d309a93759d/flows/Dify/dsl/v4/BestBlogs%20%E6%96%87%E7%AB%A0%E5%88%9D%E8%AF%84%E6%B5%81%E7%A8%8B.yml)和后续分析分开。 | 可借鉴分阶段看材料，实际初评通过率未知。 |
| 去重与事件合并 | 周报 20 个原文链接均不同。没有足够公开资料证明其后台如何决定同一个故事。 | 不用一份成品推断去重算法。 |
| 重要性排序 | [分析示例](https://github.com/ginobefun/BestBlogs/blob/f5aacc0853da608276950483767c3d309a93759d/flows/Dify/dsl/v4/BestBlogs%20%E6%96%87%E7%AB%A0%E5%88%86%E6%9E%90%E6%B5%81%E7%A8%8B.yml#L305-L325)分内容深度 40、相关 30、实用 20、创新 10 分。成品条目分数为 90 至 94，中位 92，顺序有时后高前低。 | 高质量长文和需立即知道的发布是不同阅读任务，不宜拿一个指标替代另一个。 |
| 内容提炼 | 公开示例有观点、引用和关键词。每条周报正文有一个导读段落，长度 184 至 264 字符，中位 212.5。 | 周报导读可以多提供判断所需的条件。不能根据篇幅判定提炼更好。 |
| 产品体验 | 目录、作者来源、域名、篇幅或时长、分数和原文入口集中呈现。 | 时间成本是否帮助取舍，要先看本机能判断全文长度的比例。 |
| 实际效果 | 13 条在本机找到同一原文且已进事件。 | 还差的 7 条中，至少 4 条属于不同媒介。单期样本不足以外推。 |

## 复查口径

- AIHOT 的时间窗按北京时间发布时间，开头含 20 日 00:00，截止不含 25 日 00:00。按条目编号去重后，以公开字段 `selected`、`source.name` 和 `category` 汇总。日报、热点和故事以各自时点核对，未将热榜参与数混入入选率。
- Horizon 只数作者存档的五份中文报告及各标题对应的原文。InBrief 只数首页能读到的两张新闻卡片。
- Radar 状态、视图和简报使用同一版仓库中的 JSON。BestBlogs 限定第 127 期正文区，每个 `article` 计一篇，导读取其段落文本，分数取元数据最后的数值，排除目录序号。所有长度按 Unicode 码点，标点和空格也计入。
- 公开输出只能说明这次看见了什么。没有重跑对方的模型。在本机做的实验另见[覆盖、排序与项目线索](competitive-coverage-2026-12-26.md)和[复核与原句](competitive-evidence-2026-12-26.md)。
