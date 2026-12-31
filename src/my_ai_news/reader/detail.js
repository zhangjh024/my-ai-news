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
  repositoryName,
  seenTime,
  shortName,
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
function sourceDate(item) {
  const label = publication(item);
  if (item.channel !== "producthunt" || !label) return label;
  const board = external(label, item.leaderboard || item.fields?.leaderboard, "inlineLink");
  if (board) board.title = "查看 Product Hunt 当日榜单（太平洋时间）";
  return board || label;
}
function linkedText(value, bare = true) {
  // Always render the original text. Neither HTML nor link labels can supply markup.
  const line = String(value || "");
  if (!/https?:/i.test(line)) return [line];
  const plain = text => bare
    ? text.split(/(https?:\/\/[^\s<>"，。；）】]+)/g).map(part => external(part, part, "inlineLink") || part)
    : [text];
  if (!line.includes("](")) return plain(line);
  // Skip inline code. For [label](url), link only the visible URL. Allow a bracketed paper id
  // in a label and one level of parentheses in a URL.
  const links = /`[^`\n]*`|(\[(?:[^\[\]\n]|\[[^\[\]\n]*\])*\]\()(https?:\/\/(?:[^\s<>"()\\]|\([^\s<>"()\\]*\))+)\)/g;
  const parts = [];
  let start = 0;
  for (const match of line.matchAll(links)) {
    const [whole, label, url] = match;
    if (!url || line[match.index - 1] === "!" || line[match.index - 1] === "\\") continue;
    parts.push(...plain(line.slice(start, match.index)), label, external(url, url, "inlineLink") || url, ")");
    start = match.index + whole.length;
  }
  return parts.concat(plain(line.slice(start)));
}
function redditPostLinks() {
  // Long posts and late arrivals use the saved-body path. Leave bare URLs and code examples alone.
  let fence = "";
  return line => {
    if (fence) {
      if (line.trim().startsWith(fence)) fence = "";
      return line;
    }
    const marker = line.match(/^ {0,3}(`{3,}|~{3,})/);
    if (marker) fence = marker[1];
    if (fence || /^(    |\t)/.test(line)) return line;
    return linkedText(line, false);
  };
}
function rawBody(value, render = linkedText) {
  const lines = value.split(/\n+/).filter(s => s.trim());
  return el(
    "div",
    "bodyCopy",
    lines.map(line => el("p", "", render ? render(line) : line))
  );
}
function officialBody(value) {
  if (!value.includes("\t")) return rawBody(value, null);
  return el("div", "bodyCopy", value.split(/\n\n+/).flatMap(part => {
    const rows = part.split("\n").map(line => line.split("\t"));
    const label = rows.length >= 3 && rows[0].length === 1 ? rows.shift()[0] : "";
    if (rows.length < 2 || rows[0].length < 2 || rows.some(row => row.length !== rows[0].length)) {
      return part.split("\n").filter(line => line.trim()).map(line => el("p", "", line));
    }
    const [head, ...body] = rows;
    const table = el("table", "",
      label && el("caption", "", label),
      el("thead", "", el("tr", "", head.map(s => Object.assign(el("th", "", s), { scope: "col" })))),
      el("tbody", "", body.map(row => el("tr", "", row.map(s => el("td", "", s)))))
    );
    const frame = el("div", "bodyTable", table);
    frame.tabIndex = 0;
    frame.setAttribute("role", "region");
    frame.setAttribute("aria-label", "官网原表，可滚动查看");
    return frame;
  }));
}
function feedBody(blocks) {
  const contents = blocks.map(([kind, value]) => {
    if (kind === "table") return officialBody(value);
    if (kind === "code") {
      const pre = el("pre", "feedCode", el("code", "", value));
      pre.tabIndex = 0;
      return pre;
    }
    return el("p", "", value);
  });
  return block("官网订阅正文", el("div", "bodyCopy", contents));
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
function pageLinks(item, label) {
  if (item.channel === "producthunt") {
    const listed = item.fields?.listed_url || item.listed_url || item.members?.[0]?.listed_url;
    const latest = listed && listed !== item.url && external("新址", listed);
    if (latest) {
      const original = external("原址", item.url);
      if (original) original.title = "首次采集时的产品页";
      latest.title = "上次核对日榜时的产品页";
      return [original, latest];
    }
  }
  // Name the destination beside the discussion. The event keeps its main link label.
  if (item.discussion && (item.channel === "hn" || item.channel === "reddit")) {
    const host = el("span");
    const page = external(host, item.url, "sourceLink sharedPage");
    if (!page) return null;
    host.textContent = page.host;
    page.title = label + " · " + page.host;
    page.setAttribute("aria-label", page.title);
    return page;
  }
  return external(label, item.url);
}
function byline(item) {
  const time = seenTime(item);
  time.classList.add("middle");
  if (item.channel === "producthunt" && item.seen) time.textContent += " 入库";
  const page = item.channel === "producthunt" ? "产品页" : "原文";
  return el(
    "div",
    "sourcehead",
    logo(item),
    sourceName(item),
    time,
    pageLinks(item, (item.event === true && item.count > 1 ? "主出处" : "查看") + page)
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
function separateLead(item) {
  const lead = item.screening?.lead;
  return lead && !item.official_body.includes(lead) ? lead : "";
}
// Use only the material shown under the decision. Don't join separate posts
// or pick an arbitrary match when the author repeats the same sentence.
function quoted(item, quote) {
  const block = el("blockquote", "", quote);
  if (!item || !quote) return block;
  const sources = item.post?.posts?.length
    ? item.post.posts.map(post => post.text)
    : item.official_body
      ? [item.official_body, separateLead(item)]
      : [item.screening?.lead || item.body];
  let match;
  for (const source of sources) {
    if (!source) continue;
    const start = source.indexOf(quote);
    if (start < 0) continue;
    if (match || source.indexOf(quote, start + 1) >= 0) return block;
    match = { source, start };
  }
  if (!match) return block;
  const { source, start } = match;
  const end = start + quote.length;
  // Bound work on long articles and keep supplementary Unicode characters intact.
  const n = 180;
  const left = Array.from(source.slice(Math.max(0, start - 2 * n), start)).slice(-n).join("");
  const right = Array.from(source.slice(end, end + 2 * n)).slice(0, n).join("");
  if (left.trim().length + right.trim().length < 10) return block;
  const before = (left.length < start ? "…" : "") + left;
  const after = right + (end + right.length < source.length ? "…" : "");
  const toggle = button("quoteToggle", "看前后文", () => {
    const open = toggle.getAttribute("aria-expanded") !== "true";
    toggle.setAttribute("aria-expanded", String(open));
    toggle.textContent = open ? "收起前后文" : "看前后文";
    if (open) block.replaceChildren(before, el("mark", "", quote), after);
    else block.textContent = quote;
  });
  toggle.setAttribute("aria-expanded", "false");
  return el("div", "quoteContext", block, toggle);
}
function citedLink(url) {
  if (!externalURL(url)) return null;
  return external("报道引用 · " + new URL(url).hostname, url, "sourceLink citedLink");
}
function evidence(review, summary, item) {
  const facts = review.facts || [];
  const extras = [];
  if (review.quote && !facts.some(f => f.quote === review.quote)) {
    extras.push(quoted(item, review.quote));
  }
  for (const f of facts) {
    if (f.fact && f.fact !== summary) extras.push(text(f.fact, "assertion"));
    if (f.quote) extras.push(quoted(item, f.quote));
  }
  for (const url of review.points_to || []) {
    if (url === item?.cited_url) continue;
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
    evidence(review, summary, review.stale ? null : item)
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
    evidence(s, summary, item)
  );
}
const listingNames = new Map([
  ["ai", "AI"], ["technology", "科技"], ["companies", "公司"], ["markets", "市场"],
  ["news", "新闻流"], ["business", "商业"], ["finance", "金融"], ["politics", "政治"], ["nyregion", "纽约本地"],
  ["sitemap", "站点地图"], ["archive", "新闻档案"], ["opinions", "观点"], ["world", "国际"],
  ["policy", "美国政策"], ["latest", "最新"], ["search", "查漏"]
]);
function listingLinks(sources) {
  const unique = new Map();
  for (const [title, url] of sources || []) {
    const href = externalURL(url);
    if (!href) continue;
    if (!unique.has(href)) unique.set(href, []);
    unique.get(href).push(title);
  }
  const names = [...unique.values()].map(([name]) => listingNames.get(name) || name);
  return [...unique].map(([url, titles], i) => {
    const name = names[i];
    const { hostname, pathname, searchParams } = new URL(url);
    const page = searchParams.get("page");
    const feed = hostname === "rss.nytimes.com" && pathname.match(/\/([\w-]+)\.xml$/i);
    const section = feed && listingNames.get(feed[1].toLowerCase());
    const title = section ? section + "订阅" : name;
    const label = /^[1-9]\d{0,5}$/.test(page) ? title + " 第" + page + "页" : title;
    const expand = label !== title && names.indexOf(name) !== names.lastIndexOf(name);
    const link = external(expand ? label : title, url, expand ? "sourceLink listingPage" : "sourceLink");
    if (label !== title && !expand) link.setAttribute("aria-label", label);
    link.title = [...new Set([label, ...titles])].join(" · ");
    return link;
  });
}
function newsReview(item, summary) {
  const r = item.news_review,
    meta = item.chrome;
  if (!r && !meta) return null;
  const check = r || meta;
  const sources = listingLinks(meta?.sources);
  const feedOnly = sources.length > 0 && sources.every(link => link.hostname === "rss.nytimes.com");
  return block(
    r ? ["新闻复核", badge(r.decision)] : feedOnly ? "官方订阅补采" : "浏览器补采",
    r?.summary !== summary && text(r?.summary),
    text(r?.analysis),
    note([check.access, check.evidence].filter(Boolean).join(" · ")),
    links(sources)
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
  if (item.official_body) {
    const lead = separateLead(item);
    return el(
      "div",
      "",
      lead && block("原始导语", rawBody(lead)),
      block("补读的官网正文", note("补采于 " + displayTime(item.official_at)), officialBody(item.official_body))
    );
  }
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
  const post = item.channel === "reddit" && item.body_kind === "主帖";
  const render = !saved ? linkedText : post ? redditPostLinks() : null;
  return block(
    heading,
    saved && note("补采于 " + displayTime(saved)),
    item.has_lead && item.preview && !body.includes(item.preview) && text(item.preview, "muted"),
    rawBody(body, render)
  );
}

function paperAnalysis(item) {
  const a = item.analysis;
  const parts = [el("h2", "sr", "论文解读"), text(a.takeaway, "summary")];
  function section(title, values) {
    if (!values?.length) return;
    parts.push(el("h3", "", title), ...values.map(v => text(v)));
  }
  if (a.background) parts.push(text(a.background));
  if (a.innovation) parts.push(el("h3", "", "研究方法与创新"), text(a.innovation));
  if (a.findings.length) parts.push(el("h3", "", "研究发现"));
  for (const f of a.findings) parts.push(text(f.finding), disclosure("查看原句", quoted(item, f.quote)));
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
// Search can annotate a folded quote before its tab is selected. Reuse that panel on selection.
const paperPanels = new WeakMap();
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
  function select(tab) {
    for (const node of tabs.children) node.setAttribute("aria-pressed", node === tab);
    body.replaceChildren(paperPanels.get(tab)());
  }
  function add(title, render) {
    const tab = button("tab", title, () => select(tab));
    let panel;
    paperPanels.set(tab, () => (panel ??= render()));
    tabs.append(tab);
  }
  if (item.analysis) add("论文解读", () => paperAnalysis(item));
  if (item.screening) add("初筛", () => screening(item, ""));
  add("原始摘要", () => (item.body ? rawBody(item.body) : note("本地尚未保存论文摘要。")));
  select(language === "original" ? tabs.lastElementChild : tabs.firstElementChild);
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
const parentLabels = { 评测: "评测对象", 评论: "评论对象", 后续: "跟进对象", 衍生: "衍生自", 预告: "预告对象" };
function relatedLink(label, event, go) {
  const [first] = (event.source_dates || [])
    .map(d => ({ basis: d.basis, day: displayTime(d.value).slice(0, 10) }))
    .sort((a, b) => a.day.localeCompare(b.day));
  if (first) {
    const earliest = event.count > 1 && first.basis !== "首次发现" ? "最早" : "";
    const date = el("time", "", earliest + first.basis + " " + first.day);
    date.dateTime = first.day;
    label = [label, " · ", date];
  }
  return drillLink(label, event.title, event.id, go);
}
const matchLabels = {
  url: "原文匹配", discussion: "讨论匹配", post: "单帖匹配",
  project: "仓库匹配", citation: "引用匹配", mention: "文字提及"
};
function eventStatus(item) {
  if (item.pending) {
    if (item.count > 1) return "根据链接或编号把这些出处先列在一起，仍待跨来源比对。标题和概括取自主出处。";
    return "尚未参与跨来源比对，此处暂按单条消息展示。";
  }
  if (item.synthesized) {
    if (item.members.some(m => m.pending)) return "标题和概括由模型整理，尚未根据标有「待合并」的出处更新。";
    return "标题和概括由模型整理，细节以原文为准。";
  }
  return item.count > 1 ? "标题和概括取自主出处。" : "";
}
function eventArticle(item, go) {
  const source = el("div", "eventSources");
  let target, priority = 0;
  for (const [i, m] of item.members.entries()) {
    const product = m.channel === "producthunt";
    let match = matchLabels[m.link_match?.kind];
    if (product && m.link_match?.kind === "url") {
      match = m.listed_url ? (m.link_match.url === m.listed_url ? "新址匹配" : "原址匹配") : "产品页匹配";
    }
    const scope = m.news_access
      ? "复核 · " + m.news_access
      : m.more && (m.level === "标题" ? "仅有标题 · 待补读" : "待补读");
    const header = el(
      "div",
      "sourcelabel",
      sourceName(m),
      match && el("span", "tag linkMatch", match),
      m.term_match
        ? el("span", "tag termMatch", i === 0 ? "主出处" : "", m.term_match === "all" ? "匹配" : "部分匹配")
        : i === 0 && item.count > 1 && smallTag("主出处"),
      m.added && smallTag("新入库 · " + displayTime(m.seen, true)),
      m.pending && smallTag("待合并"),
      m.after_summary && smallTag("概括后加入"),
      m.later_review && smallTag("概括后复核"),
      smallTag(m.role),
      m.top && badge("重点关注"),
      smallTag(scope)
    );
    const body = el(
      "span",
      "memberCopy",
      el("span", "memberTitle", m.title),
      repositoryName(m, m.title),
      m.adds && el("span", "copy", "补充 · " + m.adds),
      m.later_review && el("span", "copy", "原文复核 · " + m.summary)
    );
    const inThread = m.link_match?.kind === "post";
    const actions = links(
      pageLinks(m, product ? "产品页" : inThread ? "首帖" : "原文"),
      inThread && external("匹配的单帖", m.link_match.url),
      m.link_match?.kind === "citation" && citedLink(m.link_match.url),
      external("讨论", m.discussion),
      (m.projects || []).map(p => external("提到的仓库 · " + p.repo, p.url)),
      note(heat(m.heat))
    );
    const open = button("addition", [logo(m), header, body, icon("chevron-right")], () => go(m.id));
    open.title = "查看出处 · " + m.title;
    if (m.firsthand_match) open.classList.add("firsthandMatch");
    if (m.link_match || m.term_match) {
      const rank = { mention: 1, project: 2, citation: 2 }[m.link_match?.kind] || 3;
      if (rank > priority) {
        priority = rank;
        target = i && m.link_match?.kind !== "citation" ? open : null;
      }
    }
    const copy = m.copy_at && note("补采 " + displayTime(m.copy_at) + " · 同页补采文本有差异");
    source.append(
      el("div", "member", open, el("div", "sourceMeta", sourceDate(m) || displayTime(m.seen), copy, actions))
    );
  }
  const related = item.near.map(e =>
    relatedLink(e.parent === item.id ? e.relation || "关联事件" : "间接关联", e, go)
  );
  const relatedSection = related.length > 0 && block("关联事件", related);
  const locate = item.members.some(m => m.term_match) ? "locateSource words" : "locateSource";
  return el(
    "div",
    "eventContent",
    item.above && relatedLink(parentLabels[item.relation] || "关联事件", item.above, go),
    text(item.summary, "summary"),
    note(eventStatus(item)),
    block([
      item.count > 1 ? "出处对照" : "出处",
      el("small", "", item.count),
      target && button(locate, "定位匹配出处", () => {
        target.focus({ preventScroll: true });
        target.scrollIntoView({ block: "center" });
      }),
      relatedSection && button("locateRelated", "关联事件 " + count(related.length) + " ↓", () => {
        related[0].focus({ preventScroll: true });
        relatedSection.scrollIntoView({ block: "start" });
      }, "跳到关联事件 " + count(related.length) + " 件"),
    ], source),
    relatedSection
  );
}

// Check after insertion so innerText excludes folded sections. Leave the reader's folds alone.
export function markSearchContext(article, item, query) {
  if (!query || item.event === true || (!item.project_mention && /^https?:\/\/\S+$/i.test(query))) return;
  const visible = article.innerText.toLowerCase();
  let missing = (item.project_mention || query).toLowerCase().split(/\s+/).filter(w => w && !visible.includes(w));
  if (!missing.length) return;
  function explains(value) {
    if (!value || !missing.length) return false;
    const text = value.toLowerCase();
    const before = missing.length;
    missing = missing.filter(w => !text.includes(w));
    return missing.length < before;
  }
  // Match the same text nodes we highlight. Adjacent paragraphs don't form a word.
  function markText(root) {
    const before = missing.length;
    const folds = new Set();
    const nodes = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node = nodes.nextNode(); node && missing.length; node = nodes.nextNode()) {
      if (!explains(node.data)) continue;
      const fold = node.parentElement.closest(".disclosure");
      if (fold) folds.add(fold);
    }
    for (const fold of folds) fold.querySelector("summary").append(smallTag("含搜索词"));
    return missing.length < before;
  }
  for (const hidden of article.querySelectorAll(".disclosure > .disclosed")) {
    if (!missing.length) break;
    markText(hidden);
  }
  for (const tab of article.querySelectorAll('.paperTabs button[aria-pressed="false"]')) {
    if (!missing.length) break;
    if (markText(paperPanels.get(tab)())) tab.append(smallTag("匹配"));
  }
  const extra = [];
  // A full reading can supersede the preview while both are still searchable.
  const fields = [
    ["来源全名", item.origin],
    ["采集预览", item.preview],
    ["预览译文", !item.paper && item.zh_preview],
    ["中文标题", item.community_title || item.brief?.title_zh || (!item.paper && item.zh_title)],
    ["论文初筛", item.paper?.decision],
    ["arXiv 编号", item.paper?.id],
    ["GitHub 仓库", item.paper?.repo],
    ["GitHub 星数", item.paper?.stars?.toString()],
    ["HF 票数", item.paper?.votes?.toString()],
    ...(item.post?.posts || []).filter(p => /^https:\S+$/.test(p.text)).map(p => ["帖内链接", p.text]),
  ];
  for (const [label, value] of fields) {
    if (explains(value)) extra.push(note(label + " · " + value));
  }
  if (item.paper && explains(item.zh_preview)) {
    extra.push(disclosure(["预览译文", smallTag("含搜索词")], text(item.zh_preview), note(item.preview)));
  }
  // The saved translation remains searchable even when a new headline supersedes it.
  if (explains(item.zh_title)) {
    const original = item.title && !visible.includes(item.title.toLowerCase()) && note(item.title);
    extra.push(disclosure(["标题译文", smallTag("含搜索词")], text(item.zh_title), original));
  }
  if (extra.length) article.querySelector("h1").after(...extra);
}

// Reuse the displayed highlight. The matching text can be deep inside one long paragraph.
export function offerMatchJump(article, item, query, marks) {
  const scroll = article.parentElement;
  const top = () => scroll.getBoundingClientRect().top - scroll.scrollTop;
  if (item.event === true) {
    const citation = article.querySelector(".citedLink");
    const source = citation || article.querySelector(".firsthandMatch");
    const row = citation || source?.querySelector(".sourcelabel");
    if (row && row.getBoundingClientRect().bottom - top() > scroll.clientHeight) {
      const label = citation ? "定位报道引用" : "定位一手出处";
      const jump = button("matchJump", [icon("chevron-down"), label], () => {
        source.focus({ preventScroll: true });
        source.scrollIntoView({ block: "center" });
      });
      if (citation) {
        const count = article.querySelector(".eventContent .boxTitle small");
        count.after(jump);
        if (jump.getBoundingClientRect().bottom - top() <= scroll.clientHeight) return;
      }
      article.querySelector(".sourcehead").before(jump);
    }
    return;
  }
  if (!marks?.size || item.paper) return;
  if (!item.project_mention && /^https?:\/\/\S+$/i.test(query)) return;
  for (const mark of marks) {
    // Even collapsed details can return nonempty range rectangles.
    const parent = mark.startContainer.parentElement;
    if (parent.closest("details:not([open]) .disclosed")) continue;
    const rect = mark.getClientRects()[0];
    if (!rect?.width || !rect.height) continue;
    const table = parent.closest(".bodyTable");
    const code = parent.closest(".feedCode");
    if (!table && !code && rect.bottom - top() < 1.5 * scroll.clientHeight) return;
    article.querySelector(".sourcehead").before(button("matchJump", [icon("chevron-down"), "定位搜索词"], () => {
      let hit = mark.getClientRects()[0];
      if (!hit) return;
      if (table) {
        // Center the text in the space left by the sticky heading and first column.
        const box = table.getBoundingClientRect();
        const corner = table.querySelector("th").getBoundingClientRect();
        table.scrollLeft += hit.left - box.left - (box.width + corner.width - hit.width) / 2;
        table.scrollTop += hit.top - box.top - (box.height + corner.height - hit.height) / 2;
        hit = mark.getClientRects()[0];
      } else if (code) {
        const box = code.getBoundingClientRect();
        if (hit.width > box.width) {
          code.classList.add("wrapHit");
          hit = mark.getClientRects()[0];
        } else {
          code.scrollLeft += hit.left - box.left - (box.width - hit.width) / 2;
        }
      }
      scroll.focus({ preventScroll: true });
      scroll.scrollTop = hit.top - top() - scroll.clientHeight / 2;
    }));
    return;
  }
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
      : (item.news_review?.access === "读到文末" && item.news_review.summary) ||
        item.brief?.summary_zh ||
        (!item.review?.stale && item.review?.what) ||
        item.zh_preview ||
        "";
  const saved = [original(item, title), item.feed_blocks && feedBody(item.feed_blocks)];
  const review = verdict(item, names, summary);
  const extras = (fields.references || []).map(r =>
    external([r.repo, r.kind].filter(Boolean).join(" · ") || "参考链接", r.url)
  );
  const level = item.news_review
    ? "入库 " + item.level + " · 复核 " + item.news_review.access
    : item.official_body
      ? "已补读正文"
      : item.feed_blocks ? "含订阅正文" : item.level;
  const date = sourceDate(item);
  const meta = [level, heat({ ...fields, ...item.heat })].filter(Boolean).join(" · ");
  const other = item.other_reading;
  const scope = { 原文: "正文", 开头: "正文开头", 新闻复核: "新闻复核" }[other?.kind];
  const reading = (scope || other?.at) && button(
    "sourceLink",
    [
      other.at ? "另看 " + displayTime(other.at) + " 补采的内容" : "查看同一链接的" + scope + " · " + shortName(other),
      icon("chevron-right")
    ],
    () => go(other.id)
  );
  const details = el(
    "div",
    "itemContent",
    note(date && meta ? [date, " · ", meta] : date || meta),
    links(external("查看讨论", item.discussion), citedLink(item.cited_url), reading, extras),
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
  const parts = tab === "raw" || language === "original" ? [...saved, ...judged] : [...judged, ...saved];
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
