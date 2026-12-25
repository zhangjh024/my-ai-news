# 三个 Reddit 版块能补到什么

2026-12-24 用本机 Chrome 抽查。建议优先保留 r/LocalLLaMA 找实测和项目，保留 r/StableDiffusion 找图像、视频和三维工具。r/singularity 有跨领域线索，和官网、新闻、公众号重合的例子也多。若要再减一个，先考虑它。当时只去掉了用户指定的 r/opencode。同日后续按[七个版块方案](../decisions/communities.md#2026-12-24-reddit-日常采集用-redlisten-免费版读七个版块周榜)接入日常流程。

## 同两天的帖子

按 UTC 发帖日取 12-22 和 12-23。按编号去重，分数用第一次看到时的值。最后一列只看本次样本中各版得分最高的 10 帖。

| 版块 | 看到的主帖 | ≥50 分 | 其中 22 日 / 23 日 | 前十中能从标题之外再提取具体线索 |
|---|---:|---:|---:|---:|
| [LocalLLaMA](https://www.reddit.com/r/LocalLLaMA/new/) | 155 | 51 | 31 / 20 | 7 |
| [singularity](https://www.reddit.com/r/singularity/new/) | 145 | 75 | 42 / 33 | 5 |
| [StableDiffusion](https://www.reddit.com/r/StableDiffusion/new/) | 86 | 19 | 8 / 11 | 8 |

这里想知道点进去能多读到什么。逐帖看主帖文字或追到的来源，能补出具体的 AI 项目、做法、耗时、结果、功能变化或研究报道就计入。保留发帖人自述和待核实的转述，重复报道也先计入。只看到标题、无细节的演示、观点、玩笑和无关内容不计。没有播放媒体，也不拿评论补证。这是小样本阅读判断，和 [12-20 试跑](reddit-sources-2026-12-23.md#已登录的本机-chrome)里的模型入选率口径不同。

## LocalLLaMA

- 前十中第 1、2、3、4、6、7、8 帖有线索。第 5 和第 10 帖是看法或感想，第 9 帖的美联社原文没能读到。
- [两部旧手机跑 Qwen4](https://www.reddit.com/r/LocalLLaMA/comments/1yrgo3c/)给了设备、连接方式和成本。作者说用两台内屏损坏的一加折叠机，经 2.5GbE 联网，连网卡共 340 美元，生成约 25 词元/秒。[计算器上跑英语对话模型](https://www.reddit.com/r/LocalLLaMA/comments/1yr8ia6/)能找到 [USTM-1 的代码和模型说明](https://github.com/Mingaycat/USTM-1)。
- [骁龙 870 裸机运行 Qwen3.5](https://www.reddit.com/r/LocalLLaMA/comments/1yqrhse/)的[项目](https://github.com/quanliew28/baremetal.llm)在本机 GitHub 采集库里已有。作者补充，视频中的 35 词元/秒是瞬时值，十分钟平均 26.5，Android 下同一引擎测得 35.7，时钟频率不同。即使项目重复，这些限制也值得看。
- 排名第 24 的 [Villanova2 团队帖](https://www.reddit.com/r/LocalLLaMA/comments/1yrzwja/)给出[五种欧洲语言的模型技术报告](https://arxiv.org/abs/2612.35911)。只看最热的几帖会错过这种发布。

## singularity

- 前十中第 2、3、4、5、8 帖有线索。第 5 帖转述了论文配图的争议，给了两处出处，未核实指控。其余包括两条 SpaceX 回收火箭视频、调侃、只给了提示词的演示和[得分最高的游戏模组视频](https://www.reddit.com/r/singularity/comments/1yrbhbl/)。最后一条有 8,553 分，主帖没有补充文字。
- 有价值的个人经验包括[用音频中的指令生成拉力赛道](https://www.reddit.com/r/singularity/comments/1yrkwe7/)和[用 Python 与 Blender 做短片](https://www.reddit.com/r/singularity/comments/1yr3nfh/)。后者作者称交互了 450 多次，和只看到模型写了约四万行代码的标题，含义差别很大。
- [Figure 的 400 台机器人](https://www.reddit.com/r/singularity/comments/1yr9qhz/)可核对[公司原文](https://www.figure.ai/news/introducing-the-loop-real-world-reinforcement-learning-at-fleet-scale)，公众号已有同题。[Mistral Discovery](https://mistral.ai/news/mistral-discovery/) 在 X 和 Hacker News 已有，[Martel](https://worldlabs.ai/blog/martel) 也有公众号报道。
- 第 46 帖是[一组图](https://www.reddit.com/r/singularity/comments/1yryqsx/)，主帖没有配文。按标题找到了 [Epoch AI 的研究](https://epoch.ai/data-insights/laptop-open-models-eci-gap)。该团队估计小于 400 亿参数的开放模型在其综合指标上平均落后前沿约 11 个月，具体任务间差距不一。

## StableDiffusion

- 前十中第 1、2、4、5、6、7、8、9 帖有线索。第 2 帖只多给了约两小时的制作时间。第 3 帖是怀旧图片，第 10 帖缺少配文。
- [CrispVAE 发布帖](https://www.reddit.com/r/StableDiffusion/comments/1yrme3d/)和[模型卡](https://huggingface.co/indhic-ai/MiniMax-H3-CrispVAE)均提到，在 RTX 5090 上给 15 秒的 MiniMax H3 视频解码，从约 29 秒降到 10.4 秒。作者报告的 2.8 倍只指解码环节。
- 还读到了 [iris-360 全景模型](https://huggingface.co/speridlabs/iris-360)、[Zuanfilm 的 ComfyUI 胶片效果工具](https://github.com/zuanfilm/Zuanfilm-Emulsion)、[GameAsset-Tex-4B 三维贴图](https://github.com/studie-tech/GameAsset-Tex-4B)和 [Anima Studio 场景编辑器](https://github.com/ertyased/comfyui-anima-studio)。后两帖仅 70 分和 56 分。版名不足以说明今天的选题，两天也不足以判断长期热度。

## 核对范围和限制

- 03:53 至 04:02 UTC，按[本机浏览器约定](../browser-rules.md)使用本机 Chrome 现有会话，从最新页滚动到 12-22 之前。第一次开页超时，后续正常。三个版块都跨过起始时间，相邻批次有重合，窗口内按页面顺序检查发帖时间没有倒序。无法排除已删、未展示或晚些过线的帖子。145 个过线帖中有 1 帖带成人标记，只计数。
- 前十共 30 帖中，25 帖读详情，另 5 帖沿外链或找原始来源核对。另抽查 3 个排名靠后的详情页。共 28 个详情页，23 个有配文，其中一篇长帖只读前段。没重跑 AI 筛选，没写入正式库，没消耗 Redlisten 额度。
- 两个版块的直接外链去掉网址末尾斜杠后，LocalLLaMA 和 singularity 同时转了 [GLM-5.4](https://huggingface.co/zai-org/GLM-5.4)、[Kimi K3.2 Flash](https://www.kimi.com/en/blog/kimi-k3-2-flash) 和 [Model Specializer](https://research.google/blog/beyond-the-bottleneck-rapid-ai-prototyping-with-model-specializer/)。前两件在 Hacker News 已有，后一件在官网库已有。
- 只读对照本机原始库的非 Reddit 渠道、官网和新闻共 11,285 条记录，按网址、项目名和关键词抽查。USTM-1、Villanova2、CrispVAE、GameAsset-Tex-4B 等未搜到同名记录。没搜到也可能是用词或收录时间不同，不能据此推算独家比例。已有记录也未必入选。
- 本机试跑目录为 `~/.local/share/my-ai-news/trials/reddit-boards-20261224-v9x1Quka/`。分版块文件记录时间、编号、分数等，`review.json` 记录中文题意和前十核对结果。Chrome 读页面依赖能操作本机浏览器的 agent，换工具后可直接用本机样本复核。
