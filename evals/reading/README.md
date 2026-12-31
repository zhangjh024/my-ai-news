# 评测精选和时差

只用仓库外的 SQLite 副本和已经保存的公开数据。无需联网、浏览器插件或模型。评分、问题和答案也留在仓库外。按本机时区取日，跨机器复验先固定同一时区。

## 比较内容

从仓库根目录运行。下例中 `trial` 指向新的试验目录，`data` 下至少有 `news.sqlite3` 和 `screened.sqlite3` 的一致副本。先一次性生成抽题和对照表，输出目录不能已存在。

```sh
export TZ=Asia/Shanghai PYTHONPATH=src
export MY_AI_NEWS_DATA_DIR="$trial/data"
.venv/bin/python evals/reading/score.py prepare --data-dir "$trial/data" \
  --start 2026-12-20 --end 2026-12-27 --output "$trial/round"
```

有留存的 AIHOT 日报时，可用下面这条完整命令。每份文件均需有 report 对象、头条、分版和三个看点。

```sh
.venv/bin/python evals/reading/score.py prepare --data-dir "$trial/data" \
  --start 2026-12-20 --end 2026-12-27 --output "$trial/round" --daily "$trial"/reports/*.json
```

一次比较中的标题和摘要完全相同只出一道题。题号与文字绑定，排序打散，原文里的来源名可能仍可认出。单篇取阅读页中文标题、已存中文概括或导语。事件用其标题和摘要。不同版本的阅读结果可在副本上重放。

评阅只看 `round/tasks.jsonl`。每行只填 grade 和 same。没有明确新消息记 0，个案或小更新 1，可采用的具体方法、实质进展或有条件的测试 2，影响面广且会改变重要判断的进展 3。同一进展的不同标题给相同的非空 same，其余留空。全部评完再看结果。

```sh
.venv/bin/python evals/reading/score.py score "$trial/round"
```

输出每天和合计的可读数 useful、重大数 major、分数之和 points 和重复数 repeats。同一天、同一列、相同事件编号或相同 same 只给第一次出现的内容计分，重复条目仍占名额。articles 是原概览单篇，events 是按综合顺序的事件，digest 是首页精选，recent 是所选日入库的事件按首次入选倒排，tools 是单独的工具入口，aihot 是头条和三个看点。只在位置足够时计入对应的 1、3、4、5 或 10 条比较。只看第一条和前三条，可以发现整个名单相近时谁把大事放得更靠前。比较不同列前要看日期交集和分母。入选为 0 的日期和空白时段须另报，不能以缺少完整名额为由忽略。

## 在不同时间打开首页

按天回看可能用上后来合并的内容，单报前五又会跳过不足五条的时刻。另用实际留存的副本做对照。每份副本包含同一时段保存的 `news.sqlite3`、`screened.sqlite3` 和 `capture.json`。最后一份文件中记录真实保存结束时刻，例如 `{"done":"2026-12-28T07:59:20+08:00"}`。若要核对有本机译文和中文提炼的单篇，保留当时的 `reader-zh.json` 和 `reader-briefs.json`。

```sh
.venv/bin/python evals/reading/score.py snapshots --data-dir "$trial/am" "$trial/pm" --output "$trial/visits"
```

用前面相同的方法填写 `visits/tasks.jsonl`，运行 `.venv/bin/python evals/reading/score.py score "$trial/visits"`。每份副本算一次打开。程序能发现晚于标注时刻的入库和有效入选记录，不能识别所有后期修改。不要给新库换个时间来模拟旧副本。

带 `@visit` 的结果保留所有时刻，views 是打开次数，capacity 每次计五个位置，slots 是实际显示条数，empty 和 short 分别计空白和只有一至四条的次数。digest 只看当天，home 允许当天还没有入选时预览昨天，preview 计这种次数。用 useful 除以 slots 看显示内容的质量，除以 capacity 看每次打开五个位置里平均有多少值得读。带 `@5` 的结果仍限凑齐五条的时刻。同一条在不同时间仍可重复出现，不能视为多个不同题材的胜例。

### 一天回来几次，合计读到多少不同的消息

用同一套保存时间和打分方法，把同一日的多份副本一起测。输入顺序不影响结果。下面用三次打开举例。

```sh
.venv/bin/python evals/reading/score.py snapshots --returns --data-dir "$trial/am" "$trial/noon" "$trial/evening" --output "$trial/returns"
```

只给 `returns/tasks.jsonl` 打分，保留同目录的 `key.json` 和 `members.json`，再运行 `.venv/bin/python evals/reading/score.py score "$trial/returns"`。按取样时的本机日期逐天计数。同一事件、同一进展或包含同一出处的事件只给初次所见的内容计分，后面再见会占位置并计入 repeats。之后有补充也不倒推给第一篇。程序不知道真人点开了哪些消息。

每次五件的读法里，articles 是原单篇，digest 是精选，recent 是新入选，switch 是当天第一次打开看精选、以后看新入选。每次八件的 wide 在精选五条之外按入选时间加三件，跳过五条中已列出的事件、对应的原报道和另见链接，和直接看排名前八相比。旧题包没有保存这些关联，沿用只排除五条自身的口径。另列精选和新入选各读十件。views、capacity 和 slots 要一起看，空白也计次数。只算当天的内容，昨日预览不参与。如果几点打开、间隔长短不同，请分天报告。

### 哪些重大进展没有排进来

使用 `score.py snapshots --all-events` 把这些时刻当天完整的事件列表都打散评一遍。题量会随事件数增长。列表按阅读页折叠关联项，包含暂列事件。精选单独展示的后续报道也计入各组共用的完整列表，覆盖和位置得分都用这份列表。示例只测早、中、晚三份副本。

```sh
.venv/bin/python evals/reading/score.py snapshots --all-events --data-dir "$trial/am" "$trial/noon" "$trial/evening" --output "$trial/all"
```

评分后看 `@coverage5` 和 `@coverage10`。available 为当天完整列表里评为 3 分的不同进展数，found 为对应位置实际提到的个数，missed 为漏掉的个数。按事件编号与完整列表匹配，列表里标了相同 same 的进展只计一次。提到这件事和标题讲得好分开计，后者仍看可读和重大数。原单篇只看前五，昨日预览不参与。即使没凑满五条也计算，分母为零时不算比例。这个口径看不出尚未入选的重大消息。多份快照加总会反复计入相同事件，另列不同案例再做判断。

### 重要内容排得够不够靠前

用同一份全量评分看 `events@order5`、`digest@order5` 及对应的前十。2 分计 1，3 分计 3，其他计 0。第一条不折扣，第 n 条除以 log₂(n+1)。同一进展后面重复出现仍占位置，只有第一处计分。gain 为实际得分。ideal 从当天完整事件中为每个进展取最高分，再从高到低排到相同位置数。ndcg 是前者除以后者，越接近 1 越好。合计用各次得分之和分别相除。若理想得分为零，unscored 加一，比例为空。

单篇可能涉及更早入库的事件，与当天候选范围不同，跳过此项。把重大进展看作普通可读进展的三倍是本轮评测的取舍，不能代替实测点击或阅读时间。要一起看覆盖、可读数、重复和被挤掉的具体案例。

## 比较时效

```sh
.venv/bin/python evals/reading/timing.py --data-dir "$trial/data" \
  --start 2026-12-20 --end 2026-12-24 "$trial"/lists/*.json
```

起止日期按运行环境的当地日历日取，两端都包含。要匹配按 UTC 切日的日报，在上面命令的开头加 `TZ=UTC`。它只影响这次评测。

`receipt_to_admission` 按同一原文逐项取入选减实收，只用两个时刻均可核、顺序正确的记录。`paired` 是配对数，`minutes` 给出其中位数和最近秩 P90。跨渠道时，首次收到和最早入选可能来自不同出处。包括排队、等正文和复核的时间，不能当作模型执行时间。不同分母的中位数不能相减。

按顺序给出公开列表快照。每份需有 items 数组，记录含 id、publishedAt、discoveredAt、links.original 和 selected。按外部发布时间取日，每个外部编号只用第一份。通过阅读页的原文地址、讨论地址和 X 本人帖编号找相同材料。按站点根地址或共用产品主页不可认定为同一篇。多渠道命中时用本机最早实收时刻。X 后续单帖用该帖自己的记录。after_first_poll 是对方发布时刻晚于本机对应账号首个成功采集时刻的 X 配对。

matched 为同链接，kept 为目前仍有入选，timed 为有先后证据。hours.local 和 hours.other 分别相对发布时间，hours.gap 为本机首次记录减对方发现。selection_gap_hours 是本机已存的最早可核入选相对对方发现。正值表示本机晚。不能把入选时刻等同于浏览器看到的时刻。只含日期、时间矛盾或缺少记录的情况不能用于该段计时。取逐项差的中位数和最近秩 P90。不同文章报道同一事件需要另外逐条核对。

`by_hour` 按对方每篇的发现时间分别计时。0 指那个时刻，6 指过了六小时，依此类推。received 是截止时已收到的数量，admitted 是已有入选记录的数量，包括更早和恰好赶上的。用 total 作分母，缺证据不计命中，不等于已证实迟到。先确认副本已覆盖取样截止时间，例如最后一篇刚被发现一小时，就还不能评价 24 小时的表现。只统计同链接。若换成同选题，需逐项确定哪条材料能单独说明该消息，不可以拿整个事件最早的时间代替。

`timeline` 单列既有固定账号的 X 帖，须在发布前已有一次完整的时间线记录，而且最早实收正好来自完整轮询。`wait_minutes` 从发布算到第一次成功轮询，`after_poll_minutes` 从这次轮询算到实收，`on_first` 是后者为零的条数。它们用记录的采集开始时间。Grok 定点回读也会写入同一账号，不能拿它当整条时间线的采集机会。只认成功且摘要明确写有读多少页、回读到哪里的采集日志，无法确认、仅搜索、首次建库和时间相互矛盾的记录不进入这项。这里沿用公开列表编号计数，一串帖可能命中多条。只能说明已对上原帖的等待分布，不能据此推断未命中内容的召回率。详见[一轮复核](../../docs/research/coverage-and-latency-2026-12-29.md)。

### 离线比较固定账号的等待

```sh
.venv/bin/python evals/reading/rotation.py --data-dir "$trial/data" \
  --start 2026-12-23 --split 2026-12-27 --end 2026-12-28 --fast 12
```

用有 X 采集历史和已选记录的仓库外副本，不读取竞品，不发请求。三个日期均按 UTC，历史从 start 开始，到 split 前。回放从 split 到 end 当天结束。只纳入 split 前一天完整读过的账号。每串只看首帖，须能对上成功轮询。历史要在 split 前已收到才参与计数。按历史线程数降序，同数按来源名。入选标签只在回放后分组。

`observed` 是已有记录的等待，受额外手动运行、排队、失败和休眠等因素影响。`uniform` 每 6 小时，`shifted` 整体挪后 3 小时，`activity` 给前 fast 个账号每 3 小时，其余中最后两倍 fast 个账号每 12 小时，分两组错开 6 小时。其他不变。基准从零点起，刚好同刻视为能收到。三组模拟每天账号检查总数相同，翻页数、实际请求、耗时和模型用量并不等价。实际观测与三组模拟分开读，查看已入选、所有线程的等待、超过 6 小时和一小时内的条数。不能用已采到的样本推断漏收率。

### 从一篇精选核对到同一进展

出现领先时，保留原题、原发现时间、本机对应材料和时间，另查全部留存页。有时早于取样日的稿件已报道同一进展，或对方后来换了另一篇代表稿。按原题问的主体与动作核实，不能只按模型名合并。记录能确认的较早报道编号、原址及发现时间，再与同一篇本机材料比较。举例见[两批实际核对](../../docs/research/reading-quality-2026-12-28.md#25-日以后-aihot-换了一篇代表稿哪一边更快)。

同一件事只算一次。单帖对照另报来自几条本机串帖。仅复查有领先的题目能排除一部分表面领先，不能由此估算全部事件的平均时差。要比较读者能否看见，还要查当时页面或同期副本，区分公开流发现、留存时已标精选、本机入选和进入前五。

### 复算人工核对的进展时差

每条精选占一行，保留未确认的行。用 UTF-8 CSV，时间填带时区的完整时刻。下面是最少需要的列，可另加题目、原文地址、判断依据或其它核对列。

```csv
AIHOT精选稿编号,精选稿发现,核对后编号,核对后发现,本机出处编号,本机收到时间,本机入选记录,同一进展归组题号
a,2026-12-24T16:00:00+08:00,b,2026-12-24T12:00:00+08:00,x,2026-12-24T15:00:00+08:00,2026-12-24T18:00:00+08:00,1
c,2026-12-24T08:00:00+08:00,,,,,,
```

对上本机稿件后，核对公开流里有没有更早报道同一动作的稿件。没有就把精选稿的编号和发现时间填到核对后两列。未收到或未入选的时间留空。只有确认同一进展的行才填归组题号，独立进展填自己的题号。原文匹配和判断理由要人工核实，程序只检查时间关系和编号的一致性。

```sh
PYTHONPATH=src .venv/bin/python evals/reading/stories.py "$trial/同一进展.csv"
```

`article` 和 `first_report` 固定本机对应稿件，分别按指定的精选稿和核对后稿件计时。`shifted` 是对方发现时刻提前的题数。两组的 `total` 都含未确认题。时差只算有记录的配对，按各自题目的截止时间计数后再取整展示。`grouped` 只比较填了归组题号的 `grouped_rows` 行，每组分别取对方最早发现、本机最早收到和最早入选。这个分母不能当作全体精选。见[实际对照](../../docs/research/reading-quality-2026-12-28.md#对方在精选之前已经发现了这件事吗)。

## 检查热榜等待、精选位置和另见链接

仍在副本上操作。若要检查热榜待办，另带同一时刻的 `daily.sqlite3`。日期按本机时区，两端都算。

```sh
export TZ=Asia/Shanghai PYTHONPATH=src
export MY_AI_NEWS_DATA_DIR="$trial/data"
.venv/bin/python evals/reading/slots.py --data-dir "$trial/data" --start 2026-12-24 --end 2026-12-29
.venv/bin/python evals/reading/slots.py --data-dir "$trial/data" --start 2026-12-20 --end 2026-12-28 --pending 100
```

第一条逐日列出 12 月 28 日版精选、现版精选、另见链接、后续所替代的原报道名次，以及给高热单条社区帖再加一分的对照。热榜时差从发帖算到首次入库。一次只读一份副本，要还原同一天的多个时刻需分别运行。

第二条只在内存里隐去已存的事件归属，同链接等硬依据仍生效。按原顺序每天取前 100 件，两两比较符合条件且能查到原归属的主出处。把命令末尾的 100 换成 10 看每日前十，换成 0 看全天。`same` 表示原来同属一个事件的对数，`linked` 表示符合另见条件的对数，`linked_same` 是交集。正文、判断和热度仍来自这份副本，不能据此还原当时的前十。详见[实际回放](../../docs/research/reading-quality-2026-12-29.md)。

这些工具都不会抓取数据。单独运行离线用例用 `PYTHONPATH=src .venv/bin/python -m unittest discover -s evals/reading`。
