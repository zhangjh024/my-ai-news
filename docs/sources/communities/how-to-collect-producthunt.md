# 怎么采 Product Hunt

> 什么时候用：要把 Product Hunt 某一天的产品榜收进采集库时。原因和没选的方案见[社区决定记录](../../decisions/communities.md)。
> 依赖：要有能操作本机 Chrome 的 agent。Claude Code 用的是 Claude in Chrome 扩展，换别的 agent 要用它自己的浏览器控制方式，步骤不变。这条渠道不能无人值守，不在默认采集里。

## 分工

- **agent**：在本机 Chrome 里读一天的“全部发布榜”，把票数够的产品写成一个 JSON 文件。
- **程序**：只校验这个文件并入库，不请求 producthunt.com。程序直接请求会遇到 Cloudflare 验证。

## 前提

- Product Hunt 按太平洋时间分日，只采已经结束的一天。比如北京时间 12-15 下午，可以采太平洋时间的 12-14。冬令时一天在 UTC 次日 08:00 结束，夏令时在 07:00 结束。
- 打开页面后如果出现验证页，先等它自动通过。要求手动验证就停下，请用户在 Chrome 里通过后再继续。不处理验证码，不登录。
- 只读。不投票、不评论，不打开产品外链。

## 步骤

1. 在新标签页打开 `https://www.producthunt.com/leaderboard/daily/年/月/日/all`，月和日不补零，比如 `.../2026/12/14/all`。默认的“Featured”页签只有编辑精选，要用“All”页签。
2. 列表是滚动加载的，而且加载顺序不按名次。用键盘的 End 键反复滚到底，直到名次从 1 起连续、并且已经出现一个票数低于 50 的名次。用脚本改滚动位置不会触发加载。
3. 只看带名次的产品（标题前面有“1.”“2.”这样的序号）。没有名次的是推广位，不要。同一产品可能渲染两次，按产品地址去重。
4. 按名次排序，取票数不少于 50 的产品，它们应该正好是第 1 名到第 k 名。再记下第 k+1 名的票数，用来证明名单没有截断。
5. 把结果保存成下面格式的 JSON 文件，放在仓库外，比如 `~/.local/share/my-ai-news/trials/` 下。
6. 运行 `./news gather --channel producthunt --producthunt-file 文件路径`，看输出的项数和“下一名”的票数是否和自己读到的一致。
7. 关掉自己打开的标签页。

## 文件格式

```json
{
  "source": "https://www.producthunt.com/leaderboard/daily/2026/12/14/all",
  "day": "2026-12-14",
  "observed": "2026-12-15T08:33:16Z",
  "next_votes": 40,
  "launches": [
    {
      "rank": 1,
      "name": "own.page 2.0",
      "tagline": "Paste one link. AI builds your bento link in bio",
      "topics": ["Productivity", "Website Builder", "No-Code"],
      "url": "https://www.producthunt.com/products/own-page",
      "votes": 406,
      "comments": 99
    }
  ]
}
```

- `day` 是太平洋时间的日期，`source` 必须是这一天的“All”页地址。
- `observed` 是在浏览器里读取的时间，要带时区。
- `next_votes` 是最后一项之后那一名的票数；当天发布的产品全都过线时填 `null`。
- 每个产品只能有上面 7 个字段。不要写制作者、评论内容等其他字段，多一个字段程序就拒收整个文件。

## 程序会检查什么

- 这一天按太平洋时间已经结束，读取时间不在未来，也不晚于这一天结束后 30 天。
- 名次从 1 开始连续，票数随名次不增，每项都不少于 50 票，`next_votes` 低于 50。
- 产品地址在 `producthunt.com/products/` 下，同一产品不出现两次。
- 有一处通不过就拒收整个文件，并在采集库里记一次失败。
- 同一天同一产品再次导入时按“日期/产品标识”更新票数，不会重复入库。

## 已知的限制

- 只收票数不少于 50 的产品。按 2026-12-14 的实测，当天 359 个发布里有 25 个过线，第 26 名 40 票。
- 同一产品换一天再次发布，会作为新的一项入库。
- 票数是读取时的数，读得越晚越接近最终结果。
