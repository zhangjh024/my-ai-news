# 用 WeRSS 收集指定公众号的新文章

WeRSS 适合跟踪固定公众号。它通过微信读书查询最近发布的文章，保存标题、发布时间和微信原文链接，也可以保存正文。文章列表可用时能一次收多篇；如果只能取到封面，就可能漏掉同次推送的其他文章。

## 首次接入一个公众号

1. 按 [WeRSS 部署说明](https://github.com/rachelos/we-mp-rss) 启动服务，选择公众号采集模式 `GATHER.MODEL=weread_mp`。进入「微信读书管理」，点「扫码授权」，用微信完成登录。
2. 确认目标公众号在微信读书中的 `bookId`，形式为 `MP_WXS_数字`。可以在微信读书网页版打开该公众号，在浏览器开发者工具的网络面板查看 `/web/mp/articles` 请求的 `bookId`。量子位的 ID 是 `MP_WXS_3236757533`。
3. 调用 WeRSS 的采集接口。下面的例子使用本地实例地址和 WeRSS 管理端访问令牌，`gather_content` 控制是否采正文。换公众号时，同时替换两处 ID 和名称。

   ```sh
   curl --fail-with-body -X POST "$WERSS_URL/api/v1/wx/weread/collect" \
     -H "Authorization: Bearer $WERSS_TOKEN" \
     -H 'Content-Type: application/json' \
     -d '{"mp_id":"MP_WXS_3236757533","faker_id":"MP_WXS_3236757533","mp_name":"量子位","gather_content":true}'
   ```

4. 查看响应中的 `articles`，打开一条微信原文，核对公众号、标题和正文。首轮采集后也可以从本地订阅读取已保存的文章，量子位的路径是 `/feed/MP_WXS_3236757533.rss`。

## 日常追新

- 每轮先触发采集，再读取结果。只读本地 RSS 得到的是上次已入库的内容。
- 保存公众号、标题、发布时间和原文链接，用文章 ID 或原文链接去重。微信长链接里的 `idx` 区分同次推送中的不同文章，按链接去重时要保留它。
- 如果日志显示文章列表失败、已回退到封面，把这轮标为「仅检查到头条」。需要收齐本次推送时，打开微信里的公众号消息，对照同批的文章逐篇补录。提高轮询频率也可能一直读到同一条头条。

## 本机实测

2026-12-09 用量子位测试，扫码后采到了[当天的头条原文](https://mp.weixin.qq.com/s/0sppo-A3TmbpVVbhMR3QYw)，正文约 2,100 字，本地 RSS 也能读到。当天列表接口返回 `-2041`，WeRSS 回退到封面。[量子位公开订阅](https://wechat2rss.xlab.app/feed/7131b577c61365cb47e81000738c10d872685908.xml)当时列出了同批 4 篇，本次只采到第 1 篇。美国节点长期运行的成功率仍待验证。对应版本见 [WeRSS 采集实现](https://github.com/rachelos/we-mp-rss/blob/8fe5bf93874383b5956026f3747885e3674b1857/core/wx/model/weread_mp.py#L505)。
