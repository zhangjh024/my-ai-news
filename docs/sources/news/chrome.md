# 六家新闻媒体的 Chrome 补采

在项目根目录给 Codex 或 Claude Code 同一句话就能开始。

> 按 news-chrome 流程用本机 Chrome 增量补采六家媒体，核对日期，和已有新闻统一去重入库。报告每家新增、合并、待核日期和未完成的栏目。

两个客户端共用同一份栏目配置、提取脚本、数据库和断点。Codex 可用已连接本机 Chrome 的 Chrome DevTools，Claude Code 可用 Claude in Chrome。先确认能读取用户授权的浏览器。仅运行 `plan` 会列出任务，打开网页、翻页和核对需要有浏览器权限的 agent。换电脑后按 [README](../../../README.md) 安装，运行 `./news doctor`，再检查目标 Chrome 的授权。续采旧数据时沿用原来的数据目录，包括采集库、筛选库和未完成的列表文件。

## 1. 找到要补的栏目

```sh
./news news-chrome status
./news news-chrome plan
```

- 按 [各站收录范围和翻页规则](how-to-collect-news.md#用用户自己的-chrome) 执行。媒体编号是 `bloomberg reuters wsj ft nyt wapo`。单站或补指定日期可用 `./news news-chrome plan --site wsj --since 2026-12-20 --until 2026-12-23`。日期含首尾，路透用 UTC，FT 用伦敦时间，其他四家用纽约时间。首次默认昨天到今天，之后重查最后完成的那天，防止漏掉晚发稿。
- [配置](../../../config/news-chrome.toml)给出栏目与逐日档案。`search` 是 Google News 查漏起点，按各站规则追加主题和相关机构。回媒体原站确认原址和日期，搜索摘要、索引时间和网址日期只能作线索。
- 需要一起更新常规订阅时，可先运行 `./news news-text --site bloomberg --site reuters --site wsj --site ft --site nyt --site wapo --site techmeme`。Techmeme 按原有规则覆盖整个新闻清单。只做六家补采可跳过这条命令。`gather --channel news` 不执行浏览器补采。

## 2. 在本机 Chrome 读取列表

按 [本机浏览器约定](../../../AGENTS.md#本机浏览器采集)只读操作。保留原有登录状态，不改设置，不代做验证，不绕开访问限制。同站两次开页至少间隔 10 秒。自动检查先等，手动验证保留原标签页并立刻通知用户，暂停该站，继续其他站。页面恢复后先检查可见内容再续采。明确拒绝访问就停该站并记录原因。

```sh
umask 077
root="$HOME/.local/share/my-ai-news/news-chrome"
mkdir -p "$root"
work=$(mktemp -d "$root/run-XXXXXX")
./news news-chrome script --site reuters --section ai
```

1. 按 `plan` 的 `urls` 打开对应栏目，核对页名和日期。将 `script` 的输出作为 JavaScript 表达式在该标签页执行。需要函数的工具用 `() => 表达式`，例如 Chrome DevTools 的 `evaluate_script`。支持表达式的工具可以直接使用。将返回的 JSON 对象按页写到 `$work/page-001.json` 等文件，去掉工具外层说明。每次翻页、展开或切换日期后再取一份。脚本只读可见卡片，不翻页、不发请求、不取正文。
2. 核对首尾、置顶、相邻标题和导语。混排时翻到整批都早于起点或列表结束。脚本若漏掉可见条目，按下方格式手工补。空结果、验证页、卡片缺失不能当成采完。保留原始文件和待核项在库外的工作目录，不保存正文、账号信息或整页 HTML。
3. 日期优先查列表时间、官方订阅、按日档案或原文标注。WSJ 补查 News Archive，FT 补查 News Feed，纽约时报和华盛顿邮报按日查 Site Map。只有日期就存日期，禁止编造时刻。相对时间可能跨日就留待核实。核对出的同一原文可另建一页输入，与原来的页面一起预览。

每份文件是一页或多页组成的数组。例如下列虚构条目只示意字段。

```json
{
  "site": "reuters", "section": "ai",
  "source": "https://www.reuters.com/technology/artificial-intelligence/",
  "seen": "2026-12-23T07:00:00Z",
  "items": [{
    "url": "https://www.reuters.com/technology/example-2026-12-22/",
    "title": "Example company publishes a new model",
    "lead": "The model is available to invited developers.",
    "published": "2026-12-22", "basis": "listing"
  }]
}
```

每条必填原文 `url` 和 `title`。可附可见导语 `lead` 和自己翻译的 `title_zh`。`published` 与 `basis` 同时给出或同时省略。依据用 `listing`、`feed`、`archive`、`article` 或 `relative`，最后一种另带可核验的 `marker` 如 `2 hours ago`。`seen` 和精确发布时间必须带时区。可选抽读字段 `access` 和 `evidence` 同时填写。不要传入正文。

## 3. 预览、去重和正式入库

```sh
./news news-chrome preview "$work"/page-*.json > "$work/preview.json"
# 按各站收录范围把要保留的 id 写入 $work/pick.txt，每行一个。
./news news-chrome import --dry-run --pick "$work/pick.txt" "$work"/page-*.json
./news news-chrome import --pick "$work/pick.txt" "$work"/page-*.json
./news news-chrome status
```

- 指定日期时在预览和两次导入里使用相同的 `--since`、`--until`。试跑可给每个子命令加相同的 `--data-dir 目录`。`--dry-run` 在内存副本里计算。只有文件已按范围选好时才用 `--all` 替代 `--pick 文件`。
- 输入按规范化原文网址合并，去掉跟踪参数、锚点和末尾斜线，与 RSS、Techmeme 复用 `news_articles`。已知链接也可以选，让新入口、导语或更准的时间补进旧记录。保留首次发现和已有正文。不同原文报道同一事件时分别保留。
- `added` 为新增，`merged` 为更新，`unchanged` 为无变化。读到的材料、原文链接和发现入口在 Web 的“新闻媒体 → 原始数据”里检查。只补采时记好下面的进度即可，不启动模型。
- `pending` 中缺日期的条目不入库。将对应的页面记录按输入格式保存在 `$work/pending.json`。`plan` 会列出历次 `pending_files`。续采时对照原窗口复核，和补到日期的页面一起预览，再按编号导入。整份核完后改名归档，保留原始文件。
- 按栏目分别记进度。下例为三种情况，用实际栏目、日期和位置替换。完成日只在覆盖该时段且已核对入库结果后记录。部分完成或验证中不推进完成日，第一次中断用 `--since` 记录原起点，之后 `plan` 会沿用。

```sh
./news news-chrome mark --site wsj --section archive --state done --until 2026-12-23
./news news-chrome mark --site ft --section news --state partial --since 2026-12-20 --cursor "接第 4 页"
./news news-chrome mark --site reuters --section legal --state blocked --since 2026-12-20 --cursor "第 2 页等待用户验证"
```

## 4. 另外要求筛选和复核时

```sh
./news news-chrome screen --client codex
./news news-chrome queue
./news news-chrome review "$work/reviews.json"
```

初筛只选一个客户端。用 Claude Code 时把 `codex` 换成 `claude`，用本机 API 时换成 `local`。默认只处理六家最近七个 UTC 日的待判断文章，支持 `--site`、`--since` 和 `--limit`。与 [news-review](review.md) 共用新闻 V2 和筛选库。人工结论优先，材料或初筛变化后重新取任务。

- V2 只有 `need_more=true` 的报道进入队列。先列 `重点关注`，再列普通收录中需要补读的 `待核对` 任务。逐条查看 `check_points`，核实是否能读到末段及下方署名、版权行或相关阅读。手动验证先暂停，保留任务。材料充分的普通收录和略过项不进队列。
- 旧通用筛选的 `判断是否重点` 任务仍可用 `未打开` 和依据确认普通收录。V2 补读任务不能这样完成。
- `review` 输入 JSON 数组，每项原样带回任务里的 `id`、`version`、`url`，再填 `access`、`evidence`、`decision`、`summary`、`analysis`。`evidence` 只写判断依据、文末标志或限制原因。`decision` 选重点关注、普通收录、待核对或略过。读到文末才写完整概括，重点另用自己的话写解读。未打开时概括和解读都填空字符串。
- 只读到开头填 `仅开头`，最多概括开头。无正文填 `正文未核实`，概括留空。这两种都填待核对，解读留空，保留初筛结论。`queue --retry` 可以重查。浏览器正文只用于当场理解，绝不写入文件或转发全文。
