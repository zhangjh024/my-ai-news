# GitHub 与 Hugging Face

## GitHub

| 名称 | 地址 | 获取方式 | 备注 |
|---|---|---|---|
| GitHub Trending | https://github.com/trending | 直接请求 | 官方热门榜，每个仓库显示当期新增 star 数，可按日、周、月和编程语言筛选。每天存一份日榜快照，自己统计每个仓库的上榜次数，用来发现持续走热的第三方仓库 |
| Trendshift | https://trendshift.io/ | 曾能直接请求。2026-12-13 复查历史榜返回 HTTP 403，最新上榜记录没能核实 | 第三方网站，记录 GitHub Trending 的历史，能看到仓库上过多少次榜、最高排第几，另有日、周、月、年榜和按话题分类。只作参考：它是个人项目，可能停掉，上榜次数以我们自己的快照为准 |
| GitHub 搜索：新建且涨得快的仓库 | https://github.com/search?q=created%3A%3E2026-11-28+stars%3A%3E100&type=repositories&s=stars&o=desc | 直接请求 | 主力。每天查一次，地址里的日期换成 7 天前。具体做法见 discover-new-projects.md |
| HelloGitHub 月刊 | https://hellogithub.com/periodical | 浏览器等目录加载后选期，单期页面可直接请求 | 补充。每月一期，人工挑选的开源项目，只看和 AI 相关的 |
| 科技爱好者周刊 | https://github.com/ruanyf/weekly | 直接请求 | 补充。阮一峰的周刊，每周五一期。内容是综合科技，只看其中介绍工具和项目的部分里和 AI 相关的条目 |

## Hugging Face

| 名称 | 地址 | 获取方式 | 备注 |
|---|---|---|---|
| 热门模型 | https://huggingface.co/models?sort=trending | 直接请求；有公开 JSON 接口 | 补上官网那 6 家以外厂商的开源模型。量化版、去审查版、FP8 版这类衍生版本合并到原模型下，只看原模型。官网 6 家自己的模型以官网的消息为准，这里不重复 |
| 官方博客 | https://huggingface.co/blog | 直接请求；RSS：https://huggingface.co/blog/feed.xml | 关注 Hugging Face 自己的新功能、开源发布和技术文章。主列表和订阅也包含外部团队署名的文章 |
