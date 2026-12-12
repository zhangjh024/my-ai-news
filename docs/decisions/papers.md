# 决定记录：论文

## 2026-12-12 试读 Hugging Face Daily Papers 按日榜单

- **怎么试的**：打开[每日论文首页](https://huggingface.co/papers)和它展示的[日期页](https://huggingface.co/papers/date/2026-12-11)，逐项比对卡片和页面提供的论文 ID。两个入口的 50 篇顺序一致，没有重复。
- **日期**：本机已经是 2026-12-12，榜单仍标为 2026-12-11。这 50 篇的提交上榜日都是 2026-12-11，论文发表日全部更早。按论文发表日等于榜单日筛选，这一整页都会漏掉。
- **热度和仓库**：页面数据里 36 篇有 GitHub 链接。抽查[榜首论文](https://huggingface.co/papers/2612.17181)，详情页也写着 12 月 10 日发表、12 月 11 日提交。榜单上的 125 是论文点赞数，188 是 GitHub star 数。打开[所链接的仓库](https://github.com/Halley-Lab/Awesome-3D-Coding)，README 将它介绍为资料合集。有链接并不能证明提供了复现实验的代码，也没能核实投票真伪。

## 2026-12-12 对照相邻日期的网页与公开接口

- **分页**：[12 月 10 日页面](https://huggingface.co/papers/date/2026-12-10)有 68 篇，[默认请求](https://huggingface.co/api/daily_papers?date=2026-12-10)只返回前 50 篇，[下一页](https://huggingface.co/api/daily_papers?date=2026-12-10&p=1)还有 18 篇，其中 13 篇带 GitHub 链接。[12 月 11 日页面](https://huggingface.co/papers/date/2026-12-11)有 50 篇，[默认请求](https://huggingface.co/api/daily_papers?date=2026-12-11)也有 50 篇，[下一页](https://huggingface.co/api/daily_papers?date=2026-12-11&p=1)为空。只看第一页无法区分这两种情况。
- **核对**：逐项比较页面卡片和接口结果，拼完分页后两天各自的 ID、顺序、标题、点赞数和仓库链接均一致。两天共 118 个不同 ID，上榜日都与页面日期相同，发表日都早于上榜日。
- **同日变化**：与较早打开的 12 月 11 日榜单比较，50 个 ID 没变，14 个位置的论文不同，6 篇点赞数变化。带 GitHub 链接的论文从 36 篇变为 37 篇。新增的 [Steer-S1 仓库](https://github.com/hanyangyu1021/Steer-S1)在 README 标的论文 ID 与榜单一致。详情页没能核实，未判断代码是否完整。

## 待定

- 可只保留每日首次快照，也可在下一次打开时补查上期、刷新点赞和仓库链接。建议以日期页为准，接口补齐分页后核对 ID。已有论文只更新附加信息，避免按名次变化重报或错过后来补上的仓库。

- 可按论文发表日查新，或按上榜日检查、用论文 ID 去重。建议按上榜日检查，发表日另存。跨日看到同一榜单时不重复报，补查从上一次有记录的榜单开始。
