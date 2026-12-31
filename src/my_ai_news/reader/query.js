// One filter model drives shared links, the feed request and the controls.
// Switching to an unrelated view must never silently keep a hidden constraint.
export const periods = { 1: "今天", 2: "昨天", 7: "近 7 天", 30: "近 30 天", all: "全部时间" };
export const orders = { smart: "综合排序", collected: "最近入库", newest: "原文最新", oldest: "原文最早" };
export const eventKinds = {
  "": "全部事件",
  top: "重点关注",
  multiple: "多个出处",
  firsthand: "有一手出处",
  updates: "跨日新增出处",
  late: "跨日入选",
  ready: "已整理",
  pending: "待合并",
};
export const paperTypes = { "": "全部价值类型", A: "学术", B: "实用", C: "资讯" };
export const levels = ["全文", "开头", "导语", "标题", "结构化", "摘要"];
export const states = ["待判断", "已判断", "待重判", "无日期的基线", "衍生模型"];
export const reviews = {
  all: "全部复核对象",
  done: "已复核",
  changed: "标签有变化",
  added: "新入选",
  removed: "移出入选",
  pending: "未完成复核",
  failed: "正文未取得",
  unverified: "待核实",
};
export const readmes = {
  all: "全部复核对象",
  changed: "标签有变化",
  added: "新入选",
  removed: "移出入选",
  category: "入选分类变化",
  pending: "未完成复核",
};
export const tiers = {
  selected: "推荐",
  重点关注: "重点关注",
  普通收录: "普通收录",
  待核对: "待核对",
  略过: "略过",
};

export const papers = k => k === "@papers" || k === "papers";
const editionView = model => papers(model.source) && model.tab !== "events";
export const github = k => ["@github", "trending", "github-search"].includes(k);
export const community = k =>
  ["@community", "@reddit", "@jike", "v2ex", "hn", "producthunt", "linuxdo"].includes(k) ||
  /^(reddit|jike|forum)\//.test(k);
export function scope(k) {
  if (papers(k)) return "papers";
  if (k === "@official" || /^(company|official)\//.test(k)) return "official";
  if (k === "@news" || k.startsWith("news/")) return "news";
  return "";
}
export function validDate(input) {
  if (!/^\d{4}-\d\d-\d\d$/.test(input)) return false;
  const d = new Date(input + "T00:00:00Z");
  return Number.isFinite(d.getTime()) && d.toISOString().slice(0, 10) === input;
}
const one = (set, s, fallback = "") => (Object.hasOwn(set, s) ? s : fallback);
const value = s => (typeof s === "string" ? s : "");
const flag = s => (s === "1" ? "1" : "");

export function view(input = {}) {
  const source = value(input.source);
  const paper = editionView(input);
  const tier = scope(source);
  const tab = ["raw", "screened", "events"].includes(input.tab)
    ? input.tab
    : tier
      ? "auto"
      : "screened";
  const start = input.date || input.start,
    end = input.date || input.end;
  const custom = validDate(start) && validDate(end) && start <= end;
  const result = {
    source,
    tab,
    q: value(input.q).trim(),
    days: custom ? "custom" : one(periods, input.days, source === "@github" || input.briefs === "1" ? "all" : "1"),
    start: custom ? start : "",
    end: custom ? end : "",
    order: one(orders, input.order, "smart"),
    related: input.related === "flat" ? "flat" : "",
    nonempty: flag(input.nonempty),
  };
  if (paper) {
    result.paper_day = input.paper_day === "all" || validDate(input.paper_day) ? input.paper_day : "";
    if (!result.paper_day && validDate(input.paper_collected)) result.paper_collected = input.paper_collected;
  } else if (tab === "events") {
    result.event_kind = one(eventKinds, input.event_kind);
  } else {
    result.level = levels.includes(input.level) ? input.level : "";
    result.more = flag(input.more);
    result.briefs = flag(input.briefs);
    if (tab === "raw" && states.includes(input.state)) result.state = input.state;
  }
  if (tab === "screened") {
    if (!tier) {
      if (github(source)) result.readme = one(readmes, input.readme);
      if (community(source)) result.review = one(reviews, input.review);
    } else if (paper) result.paper_type = one(paperTypes, input.paper_type);
    result.label = value(input.label);
  }
  return result;
}
export function urlParams(model) {
  const p = { ...model };
  if (p.days !== "custom") {
    delete p.start;
    delete p.end;
  } else {
    delete p.days;
    if (p.start === p.end) {
      p.date = p.start;
      delete p.start;
      delete p.end;
    }
  }
  if (editionView(model)) {
    delete p.days;
    delete p.start;
    delete p.end;
    delete p.date;
    delete p.order;
  }
  if (p.tab === "auto") delete p.tab;
  if (p.tab !== "events") delete p.related;
  if (p.order === "smart") delete p.order;
  return Object.fromEntries(Object.entries(p).filter(([, s]) => s !== ""));
}
export function periodRange(model, ago) {
  if (model.days === "all") return {};
  if (model.days === "custom") return { start: model.start, end: model.end };
  return { start: ago(Number(model.days) - 1), end: ago(model.days === "2" ? 1 : 0) };
}
export function apiParams(model, ago) {
  const p = urlParams(model);
  delete p.days;
  delete p.date;
  delete p.nonempty;
  if (!editionView(p)) Object.assign(p, periodRange(model, ago));
  return p;
}
export function switchTab(current, tab) {
  const next = { ...current, tab };
  for (const key of ["label", "review", "readme", "state", "event_kind", "paper_type"]) delete next[key];
  return view(next);
}
export function selectScope(current, source, lastOrdinary) {
  // Narrowing an event search must preserve the query, even for sources with their own reading view.
  if (current.tab === "events") return view({ ...current, source });
  const from = scope(current.source),
    to = scope(source);
  let next = { ...current, source };
  if (from !== to) {
    if (to) next = { ...switchTab(current, "auto"), source, tab: "auto" };
    else next = { ...next, ...lastOrdinary };
    if (papers(source)) delete next.paper_day;
  }
  if ((current.review && !community(source)) || (current.readme && !github(source))) delete next.label;
  return view(next);
}
