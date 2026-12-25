import {
  button,
  count,
  displayTime,
  el,
  external,
  externalURL,
  icon,
  logo,
  publication,
  seenTime,
  sourceName,
  titleText,
} from "./common.js";

const kinds = { A: "学术", B: "实用", C: "资讯" };
const stats = {
  points: "分",
  votes: "票",
  likes: "赞",
  comments: "评论",
  replies: "回复",
  reposts: "转发",
  quotes: "引用",
  views: "浏览",
  stars: "星",
  today: "今日新增星",
  growth: "新增星",
  downloads: "次下载",
};

function block(title, ...children) {
  return el("section", "articleBlock", el("h2", "boxTitle", title), ...children);
}
function text(value, cls = "") {
  return value ? el("p", cls, value) : null;
}
function note(value) {
  return text(value, "muted");
}
function smallTag(value) {
  return value ? el("span", "tag", value) : null;
}
function disclosure(title, ...parts) {
  return el("details", "disclosure", el("summary", "", title, icon("chevron-down")), el("div", "disclosed", parts));
}
function list(lines = []) {
  return lines.length
    ? el(
        "ul",
        "facts",
        lines.map(line => el("li", "", line))
      )
    : null;
}
function links(...nodes) {
  const items = nodes.flat().filter(Boolean);
  return items.length ? el("div", "textLinks", items) : null;
}
function heat(m) {
  return Object.entries(stats)
    .filter(([k]) => Number.isFinite(m?.[k]) && m[k] > 0)
    .map(([k, v]) => count(m[k]) + " " + v)
    .join(" · ");
}
function linkedText(value) {
  // Never interpret stored HTML, README markdown or a URL supplied by an article as inline markup.
  return String(value || "")
    .split(/(https?:\/\/[^\s<>"，。；）】]+)/g)
    .map(part => (externalURL(part) ? external(part, part, "inlineLink") : part));
}
function rawBody(value, linkify = true) {
  const lines = value.split(/\n+/).filter(s => s.trim());
  return el(
    "div",
    "bodyCopy",
    lines.map(line => el("p", "", linkify ? linkedText(line) : line))
  );
}
export function decision(item, names) {
  if (item.event === true) return item.top ? "重点关注" : "";
  if (item.unverified) return "待核实";
  return (
    item.paper?.decision || item.official?.decision || item.news_decision || names[item.label] || item.state || ""
  );
}
export function badge(label) {
  if (!label) return null;
  if (label === "重点关注") return el("span", "pin", icon("star"), "重点");
  const node = smallTag(label);
  if (["有价值", "普通收录", "一手", "已复核"].includes(label)) node.classList.add("positive");
  if (["待重判", "看不出", "待核对", "待核实", "正文未取得"].includes(label)) node.classList.add("caution");
  return node;
}
function byline(item) {
  const time = seenTime(item);
  time.classList.add("middle");
  return el(
    "div",
    "sourcehead",
    logo(item),
    sourceName(item),
    time,
    external(item.event === true && item.count > 1 ? "主出处原文" : "查看原文", item.url)
  );
}

function provenance(review) {
  return note(
    [
      review.judge || review.model,
      review.standard && "标准 v" + review.standard,
      displayTime(review.judged_at || review.created_at),
    ]
      .filter(Boolean)
      .join(" · ")
  );
}
function evidence(review, summary) {
  const facts = review.facts || [];
  const extras = [];
  if (review.quote) extras.push(el("blockquote", "", review.quote));
  for (const f of facts) {
    if (f.fact && f.fact !== summary) extras.push(text(f.fact, "assertion"));
    if (f.quote) extras.push(el("blockquote", "", f.quote));
  }
  for (const url of review.points_to || []) {
    if (externalURL(url)) extras.push(external("出处 · " + new URL(url).hostname, url));
  }
  if (review.subjects?.length) extras.push(note(review.subjects.join(" · ")));
  if (!extras.length) return provenance(review);
  return disclosure(
    facts.length ? "事实与原句 · " + facts.length : "查看原句和出处",
    ...extras,
    provenance(review)
  );
}
function verdict(item, names, summary) {
  const review = item.review;
  if (!review) return null;
  const first = item.initial_review;
  const title = review.stale
    ? "上次判断"
    : review.decision || item.news_review
      ? "新闻初筛"
      : item.body_reviewed
        ? "正文复核"
        : item.readme_reviewed
          ? "README 复核"
          : review.source === "human"
            ? "人工判断"
            : review.source === "rule"
              ? "规则预筛"
              : "判断依据";
  const labels = el(
    "div",
    "articleTags",
    badge(review.decision || names[review.label]),
    smallTag(review.role),
    smallTag(item.category),
    smallTag(review.whole ? "已读全文" : item.reading === "读全文定案" ? "已读主帖" : item.reading)
  );
  const old = first
    ? disclosure(
        "对照初筛结果",
        text(
          [names[first.label], item.initial_category].filter(Boolean).join(" · ") +
            " → " +
            [names[review.label], item.category].filter(Boolean).join(" · ")
        ),
        text(first.reason),
        provenance(first)
      )
    : null;
  return block(
    [title, labels],
    review.stale && text("判断后素材已变化，下列判断仅供对照。", "attention"),
    item.reading === "正文未取得" &&
      text(
        ["未取得正文，沿用初筛结果", item.body_problem, item.body_problem_detail].filter(Boolean).join(" · "),
        "attention"
      ),
    item.unverified && text("现有材料不足以定案，需人工核实。", "attention"),
    item.more && !item.unverified && text("还需补充材料", "attention"),
    review.what !== summary && text(review.what),
    review.reason !== summary && text(review.reason),
    list(review.check_points),
    old,
    evidence(review, summary)
  );
}
function screening(item, summary) {
  const s = item.screening;
  if (!s) return null;
  return block(
    ["初筛依据", badge(s.decision)],
    s.sections?.length > 0 && note(s.sections.join(" · ")),
    s.basis === "原文" && note("读过原文后判断"),
    s.summary !== summary && text(s.summary),
    text(s.significance),
    text(s.reason),
    list(s.check_points),
    evidence(s, summary)
  );
}
function newsReview(item, summary) {
  const r = item.news_review,
    meta = item.chrome;
  if (!r && !meta) return null;
  const check = r || meta;
  return block(
    r ? ["新闻复核", badge(r.decision)] : "浏览器补采",
    r?.summary !== summary && text(r?.summary),
    text(r?.analysis),
    note([check.access, check.evidence].filter(Boolean).join(" · ")),
    links((meta?.sources || []).map(([title, url]) => external(title, url)))
  );
}
function threadPost(prefix, p) {
  return el("blockquote", "threadQuote", external(prefix + " @" + p.author, p.url), text(linkedText(p.text)));
}
function thread(item) {
  const { posts, parent } = item.post,
    f = item.fields;
  const parts = [];
  if (parent) parts.push(threadPost(f.continues ? "接续" : "回复", parent));
  else if (f.reply_url) parts.push(external("回复 @" + f.reply_to, f.reply_url));
  for (const [i, p] of posts.entries()) {
    const heading =
      posts.length > 1 ? external(i + 1 + " / " + posts.length + " · " + displayTime(p.published), p.url) : null;
    const bare = p.quoted?.some(
      q => /^https:\S+$/.test(p.text) && p.text.split("/").pop() === q.url.split("/").pop()
    );
    parts.push(
      el(
        "div",
        "threadPost",
        heading,
        !bare && rawBody(p.text),
        (p.quoted || []).map(q => threadPost("引用", q))
      )
    );
  }
  if (f.quoted_url && !f.quoted_author) parts.push(external("查看引用的帖子", f.quoted_url));
  if (f.media) parts.push(note("原帖含 " + f.media + " 张图片或视频。"));
  const shown = posts.map(p => p.text).join("\n");
  const hidden = (f.links || []).filter(
    url => externalURL(url) && !shown.includes(url) && !f.references?.some(r => r.url === url)
  );
  parts.push(links(hidden.map(url => external(new URL(url).hostname, url))));
  return block("原帖", ...parts);
}
function original(item, displayedTitle) {
  if (item.post?.posts?.length) return thread(item);
  const body = item.screening?.lead || item.body;
  if (!body || body === displayedTitle) {
    return item.level === "标题" ? note("本地仅收录标题，完整内容可查看原文。") : null;
  }
  if (item.channel === "jike") return displayedTitle === "即刻原帖" ? rawBody(body) : block("原帖", rawBody(body));
  if (body === item.title) return null;
  const heading = item.readme_at
    ? "项目 README"
    : item.screening?.lead
      ? "原始导语"
      : item.body_kind ||
        { 全文: "原始正文", 导语: "原始导语", 开头: "正文片段", 标题: "标题", 摘要: "原始摘要" }[item.level] ||
        "原始内容";
  const saved = item.body_at || item.readme_at;
  return block(
    heading,
    saved && note("补采于 " + displayTime(saved)),
    item.has_lead && item.preview && !body.includes(item.preview) && text(item.preview, "muted"),
    rawBody(body, !saved)
  );
}

function paperAnalysis(a) {
  const parts = [el("h2", "sr", "论文解读"), text(a.takeaway, "summary")];
  function section(title, values) {
    if (!values?.length) return;
    parts.push(el("h3", "", title), ...values.map(v => text(v)));
  }
  if (a.background) parts.push(text(a.background));
  if (a.innovation) parts.push(el("h3", "", "研究方法与创新"), text(a.innovation));
  if (a.findings.length) parts.push(el("h3", "", "研究发现"));
  for (const f of a.findings) parts.push(text(f.finding), disclosure("查看原句", el("blockquote", "", f.quote)));
  section("这些发现意味着什么", a.implications);
  if (a.applications.length) parts.push(el("h3", "", "实际应用"));
  for (const app of a.applications)
    parts.push(
      el("p", "", smallTag(app.basis), " ", el("strong", "", app.audience), " · ", app.scenario),
      text(app.insight)
    );
  section("研究局限", a.limitations);
  section("待验证的问题", a.open_questions);
  return el("div", "paperBody", parts, provenance(a));
}
function paperArticle(item, language) {
  const p = item.paper;
  const tags = el(
    "div",
    "articleTags",
    badge(p.decision),
    p.types.map(k => smallTag(kinds[k])),
    p.rank > 0 && smallTag("HF #" + p.rank),
    p.listed && smallTag(p.listed + " 上榜")
  );
  const actions = links(
    external("arXiv", "https://arxiv.org/abs/" + encodeURIComponent(p.id)),
    p.repo && external("GitHub", externalURL(p.repo) || "https://github.com/" + p.repo)
  );
  const body = el("div", "paperPanel");
  const tabs = el("div", "paperTabs");
  const sections = [];
  if (item.analysis) sections.push(["论文解读", () => paperAnalysis(item.analysis)]);
  if (item.screening) sections.push(["初筛", () => screening(item, "")]);
  sections.push(["原始摘要", () => (item.body ? rawBody(item.body) : note("本地尚未保存论文摘要。"))]);
  function select(i) {
    Array.from(tabs.children).forEach((node, j) => node.setAttribute("aria-pressed", i === j));
    body.replaceChildren(sections[i][1]());
  }
  sections.forEach(([title], i) => tabs.append(button("tab", title, () => select(i))));
  select(language === "original" ? sections.length - 1 : 0);
  return el(
    "div",
    "paperContent",
    tags,
    note([p.organization, heat(item.heat)].filter(Boolean).join(" · ")),
    actions,
    language !== "original" && item.analysis && text(item.screening?.summary, "summary"),
    tabs,
    body
  );
}

function drillLink(label, title, id, go) {
  return button(
    "jumpLink",
    [icon("layers"), el("span", "", el("small", "", label), title), icon("chevron-right")],
    () => go(id)
  );
}
function eventArticle(item, go) {
  const source = el("div", "eventSources");
  for (const [i, m] of item.members.entries()) {
    const header = el(
      "div",
      "sourcelabel",
      sourceName(m),
      i === 0 && item.count > 1 && smallTag("主出处"),
      smallTag(m.role),
      m.top && badge("重点关注")
    );
    const body = el(
      "span",
      "memberCopy",
      el("span", "memberTitle", m.title),
      m.adds && el("span", "copy", "补充 · " + m.adds)
    );
    const actions = links(external("原文", m.url), external("讨论", m.discussion), note(heat(m.heat)));
    const open = button("addition", [logo(m), header, body, icon("chevron-right")], () => go(m.id));
    open.title = "查看出处 · " + m.title;
    source.append(
      el("div", "member", open, el("div", "sourceMeta", publication(m) || displayTime(m.seen), actions))
    );
  }
  const related = item.near.map(e => drillLink(e.relation || "关联事件", e.title, e.id, go));
  const status = item.pending
    ? "尚未参与跨来源比对，此处暂按单条消息展示。"
    : item.made === "model"
      ? "标题和概括由模型综合各出处生成，细节以原文为准。"
      : item.count > 1
        ? "这些出处指向同一原文，摘要取自主出处。"
        : "";
  return el(
    "div",
    "eventContent",
    item.above && drillLink(item.relation || "关联事件", item.above.title, item.above.id, go),
    text(item.summary, "summary"),
    note(status),
    block([item.count > 1 ? "出处对照" : "出处", el("small", "", item.count)], source),
    related.length > 0 && block("关联事件", related)
  );
}

export function renderDetail(item, { language, tab, names, go, back, backLabel }) {
  const headline = titleText(item, language);
  // Jike stores the entire post in both fields. Keep the post in the body even
  // when a shorter Chinese headline replaces it in the screened list.
  const title = item.channel === "jike" && headline === item.body ? "即刻原帖" : headline;
  const article = el(
    "article",
    "",
    back && button("backlink", [icon("arrow-left"), backLabel], back),
    byline(item),
    el("h1", "", title)
  );
  if (item.event === true) {
    if (item.top) article.querySelector(".sourcehead time")?.after(badge("重点关注"));
    article.append(eventArticle(item, go));
    return article;
  }
  const duplicate = item.title === item.body || (item.post?.posts?.length && !item.fields?.article);
  if (item.title !== title && !duplicate && (language === "both" || item.paper || item.category)) {
    article.append(el("p", "original", item.title));
  }
  if (item.event?.id && !back) article.append(drillLink("查看所属事件", item.event.title, item.event.id, go));
  if (item.paper) {
    article.append(paperArticle(item, language));
    return article;
  }
  const fields = item.fields || {};
  const summary =
    language === "original"
      ? ""
      : item.news_review?.summary ||
        item.brief?.summary_zh ||
        (!item.review?.stale && item.review?.what) ||
        item.zh_preview ||
        "";
  const saved = original(item, title);
  const review = verdict(item, names, summary);
  const extras = (fields.references || []).map(r =>
    external([r.repo, r.kind].filter(Boolean).join(" · ") || "参考链接", r.url)
  );
  const meta = [publication(item), item.level, heat({ ...fields, ...item.heat })].filter(Boolean).join(" · ");
  const details = el(
    "div",
    "itemContent",
    note(meta),
    links(external("查看讨论", item.discussion), extras),
    tab === "raw" &&
      !item.review &&
      !item.screening &&
      el("div", "articleTags", badge(item.state), note(item.note)),
    summary !== title && text(summary, "summary"),
    item.title !== title &&
      language === "zh" &&
      !duplicate &&
      !item.category &&
      disclosure("原始标题", text(item.title)),
    item.description && block("原始简介", text(item.description))
  );
  const judged = [newsReview(item, summary), review, screening(item, summary)].filter(Boolean);
  // On a raw record the saved material comes first. Screened records lead with the decision.
  const parts = tab === "raw" || language === "original" ? [saved, ...judged] : [...judged, saved];
  details.append(...parts.filter(Boolean));
  if (fields.grok) {
    const g = fields.grok;
    details.append(
      disclosure("发现时的推荐 · 未核实", text(g.title), text(g.what), text(g.why), list(g.unseen_links))
    );
  }
  const via = { fxtwitter: "经 FxTwitter 采集", grok: "经 Grok 采集，正文待核对" }[fields.entry];
  details.append(
    el(
      "footer",
      "",
      [
        "首次入库 " + (displayTime(item.seen) || "未知"),
        via,
        fields.read_at && "互动数据 " + displayTime(fields.read_at),
      ]
        .filter(Boolean)
        .join(" · ")
    )
  );
  article.append(details);
  return article;
}
