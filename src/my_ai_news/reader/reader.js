import {
  $,
  button,
  count,
  dayAgo,
  description,
  dismiss,
  displayTime,
  el,
  empty,
  externalURL,
  failure,
  getPref,
  icon,
  init,
  logo,
  nameControl,
  phone,
  readerURL,
  repositoryName,
  request,
  seenTime,
  setPref,
  showDialog,
  sourceName,
  titleText,
  toast,
  watchLibrary,
} from "./common.js";
import { dayParams, leaveOverview, overviewDay, overviewURL, refreshOverview, showOverview, translateOverview } from "./overview.js";
import { apiParams, orders, scope, selectScope, switchTab, urlParams, view } from "./query.js";
import { choices, filterDialog, periodDialog, shortcuts, showTools, sourceTree } from "./controls.js";
import { badge, decision, markSearchContext, offerMatchJump, renderDetail } from "./detail.js";

init();
const nav = $("mobileNav"),
  rail = $("rail"),
  daily = $("daily"),
  desk = $("desk"),
  list = $("feedScroll"),
  article = $("articleScroll");
const narrow = matchMedia("(max-width: 1169px)");
let home;
let model = view(getPref("home", {}));
let language = getPref("language", "zh");
if (!["original", "zh", "both"].includes(language)) language = "zh";
let split = getPref("split", 48);
let sidebar = getPref("sidebar", true);
let density = getPref("density", {});
let listOnly = getPref("listOnly", false);
let font = getPref("font", "16");
let ordinary = { tab: "screened" };
const cards = new Map();
let data,
  rows = [],
  opened = "",
  detail,
  trail = [],
  pending,
  reading;
let saved = getSaved();
let loading = false,
  appending = false,
  pagingPaused = false,
  searchTimer,
  positionTimer,
  peekTimer;
const dense = () => density[model.tab] ?? model.tab === "raw";
const tree = sourceTree(chooseSource, on => {
  model.nonempty = on ? "1" : "";
  sync();
});
$("language").value = language;
$("languageName").textContent = $("language").selectedOptions[0].textContent;
const fontNames = { 14: "小", 16: "标准", 18: "大", 20: "特大" };
function setFont(size) {
  font = Object.hasOwn(fontNames, size) ? size : "16";
  article.style.setProperty("--reading-size", font + "px");
}
setFont(font);

// Full links can be reopened without overwriting preferences for the next visit to the reader.
// Keep the article id and scroll offsets, never the text or a search in localStorage.
function sync(position = null) {
  if (!daily.hidden) return;
  const params = urlParams(model);
  if (home) {
    const { q, ...prefs } = params;
    if (!q) Object.assign(prefs, { id: opened, position, savedOn: dayAgo() });
    setPref("home", prefs);
  }
  const dest = readerURL({ ...params, id: opened });
  const articleEntry = !!opened && !!history.state?.articleEntry;
  history.replaceState({ ...history.state, home, position, articleEntry }, "", dest);
}
function snapshot() {
  clearTimeout(positionTimer);
  if (!daily.hidden) {
    history.replaceState({ ...history.state, top: daily.scrollTop }, "");
    return;
  }
  if (loading || !data) return;
  sync(readingPosition());
}
function readingPosition() {
  return {
    top: list.scrollTop,
    left: $("sources").scrollTop,
    height: article.scrollTop,
    pages: rows.length,
    trail,
    ordinary,
    wide: desk.classList.contains("wide"),
    zen: $("app").classList.contains("zen"),
  };
}
window.addEventListener("pagehide", snapshot);
for (const pane of [article, list, daily]) {
  pane.addEventListener("scroll", () => {
    if (pane.hidden || (pane !== daily && desk.hidden)) return;
    clearTimeout(positionTimer);
    positionTimer = setTimeout(snapshot, 180);
  });
}

function lastReading() {
  const prefs = getPref("home", {});
  // Relative ranges move with the calendar. Don't select yesterday's article in today's list.
  if (prefs.savedOn !== dayAgo() && prefs.days && prefs.days !== "all") {
    delete prefs.id;
    delete prefs.position;
  }
  return prefs;
}

function switchPane(overview) {
  clearTimeout(searchTimer);
  clearTimeout(positionTimer);
  hidePeek();
  if (nav.open) nav.close();
  if ($("modal").open) dismiss();
  daily.hidden = !overview;
  desk.hidden = overview;
  document.body.classList.toggle("summaryPage", overview);
  const skip = document.querySelector(".skip");
  skip.textContent = overview ? "跳至每日概览" : "跳至新闻列表";
  skip.href = overview ? "#overviewTitle" : "#feedTitle";
  if (overview) {
    $("overviewLink").setAttribute("aria-current", "page");
    $("query").value = "";
    setZen(false);
  } else {
    leaveOverview();
    $("overviewLink").removeAttribute("aria-current");
    document.title = "阅读 · My AI News";
  }
  updateOverviewLink();
}

function updateOverviewLink() {
  const day = history.state?.fromDay || overviewDay;
  const quick = $("quickOverview");
  const link = $("overviewLink");
  link.href = quick.href = overviewURL(day);
  const short = daily.hidden && day ? day.slice(5).replace("-", "/") : "";
  link.querySelector("small").textContent = short;
  quick.hidden = !daily.hidden || (sidebar && !narrow.matches);
  quick.querySelector("span").textContent = link.title = short ? "回到 " + short + " 概览" : "每日概览";
}

function showDaily(date) {
  // A direct overview link has no earlier reading entry. Keep the last drill-down in this tab.
  if (daily.hidden && data && !loading && !history.state?.fromReader) {
    const resume = { ...urlParams(model), id: opened, position: readingPosition() };
    history.replaceState({ ...history.state, resume }, "");
  }
  if (loading || appending || (opened && !detail)) data = null;
  pending?.abort();
  reading?.abort();
  loading = appending = false;
  $("feed").classList.remove("loading");
  switchPane(true);
  showOverview(date, page => tree.update({ source: null, nonempty: model.nonempty }, page));
}

function showReader(query, position) {
  const wasDaily = !daily.hidden;
  switchPane(false);
  const next = view(query);
  if (position?.ordinary) ordinary = position.ordinary;
  else if (wasDaily) ordinary = { tab: "screened" };
  $("query").value = next.q;
  const same = data && !loading && JSON.stringify(urlParams(model)) === JSON.stringify(urlParams(next));
  if (wasDaily && same && opened === (query.id || "") && position) {
    // Reuse the two panes, including expanded passages and already loaded pages.
    pending = new AbortController();
    $("refresh").disabled = false;
    $("refresh").classList.remove("busy");
    showSources(position.left);
    showTools(model, data, dense(), apply);
    alignTabs();
    setZen(position.zen && !phone.matches);
    setWide(position.wide && !phone.matches);
    list.scrollTop = position.top;
    article.scrollTop = position.height;
    sync(position);
    return;
  }
  // On narrow screens the browser's back gesture can return from an article to its list.
  if (!wasDaily && same) {
    if (query.id) {
      if (opened !== query.id) open(query.id, { path: position?.trail, scroll: position?.height });
    } else {
      const card = cards.get(trail[0]?.id || opened);
      closeRead(false);
      if (position) list.scrollTop = position.top;
      (card || list).focus({ preventScroll: true });
    }
    return;
  }
  if (wasDaily) {
    // A different feed may take several requests to restore. Never show the previous story under it.
    clearReader();
    $("end").textContent = "正在读取本机数据…";
  }
  load(next, { id: query.id, position });
}

function visit() {
  home = history.state?.home ?? !location.search;
  const query = Object.fromEntries(new URLSearchParams(location.search));
  if (location.pathname !== "/") showDaily(query.date);
  else if (location.search) showReader(query, history.state?.position);
  else {
    const last = lastReading();
    showReader(last, last.position);
  }
}
window.addEventListener("popstate", () => {
  if (!location.hash) visit();
});
document.querySelector(".skip").onclick = ev => {
  ev.preventDefault();
  if (!daily.hidden) $("overviewTitle").focus();
  else if (phone.matches && opened) closeRead();
  else $("feedTitle").focus();
};
function plainClick(ev) {
  return !ev.defaultPrevented && ev.button === 0 && !ev.ctrlKey && !ev.metaKey && !ev.shiftKey && !ev.altKey;
}
$("overviewLink").onclick = $("quickOverview").onclick = ev => {
  if (!plainClick(ev)) return;
  ev.preventDefault();
  if (nav.open) nav.close();
  if (!daily.hidden) {
    daily.scrollTop = 0;
    return;
  }
  snapshot();
  const steps = history.state?.overviewSteps;
  if (steps && history.length > steps) {
    history.go(-steps);
    return;
  }
  history.pushState({ home, fromReader: true }, "", $("overviewLink").href);
  visit();
};
$("backReading").onclick = () => {
  snapshot();
  if (history.state?.fromReader && history.length > 1) {
    history.back();
    return;
  }
  const last = history.state?.resume || lastReading();
  if (!history.state?.resume) home = true;
  history.pushState({ home }, "", "/");
  showReader(last, last.position);
};
function readFromDay(params) {
  snapshot();
  history.pushState({ home, fromDay: $("overviewDate").value, overviewSteps: 1 }, "", readerURL(params));
  showReader(params);
}
// Keep real destinations for copying, opening a new tab and links in the collection dialog.
for (const container of [daily, $("modalBody")]) {
  container.addEventListener("click", ev => {
    const link = ev.target.closest("a[href]");
    if (daily.hidden || !plainClick(ev) || !link || link.origin !== location.origin || link.pathname !== "/") return;
    ev.preventDefault();
    readFromDay(Object.fromEntries(new URLSearchParams(link.search)));
  });
}

function setRail(focus = false) {
  const small = narrow.matches;
  if (small && rail.parentNode !== nav) nav.append(rail);
  if (!small && rail.parentNode === nav) {
    nav.close();
    document.querySelector(".mainGrid").prepend(rail);
  }
  $("app").classList.toggle("sideOff", small || !sidebar);
  updateOverviewLink();
  $("railSwitch").setAttribute("aria-expanded", small ? nav.open : sidebar);
  if (focus) {
    if (small && !nav.open) nav.showModal();
    $("railSwitch").setAttribute("aria-expanded", "true");
    $("sourceQuery").focus();
    $("sourceQuery").select();
    tree.reveal();
  }
}
nav.onclose = () => setRail();
function openRail() {
  if (!narrow.matches) {
    sidebar = true;
    setPref("sidebar", true);
    setZen(false);
  }
  setRail(true);
}
$("railSwitch").onclick = () => {
  if (narrow.matches) {
    openRail();
    return;
  }
  sidebar = !sidebar;
  setPref("sidebar", sidebar);
  setRail();
  if (sidebar) tree.reveal();
};
$("scope").onclick = openRail;
function chooseSource(source) {
  if (nav.open) nav.close();
  if (!daily.hidden) {
    readFromDay(dayParams({ source, nonempty: model.nonempty }));
    return;
  }
  if (source === model.source) {
    if (phone.matches) closeRead();
    return;
  }
  if (!scope(model.source)) {
    const { tab, label, order, days, start, end } = model;
    ordinary = { tab, label, order, days, start, end };
  }
  const next = selectScope(model, source, ordinary);
  load(next);
}
function setZen(on) {
  $("app").classList.toggle("zen", on);
  $("concentrate").setAttribute("aria-pressed", on);
  $("concentrate").querySelector("span").textContent = on ? "退出专注" : "专注阅读";
  if (on) setWide(false);
  if (!on && opened) cards.get(trail[0]?.id || opened)?.scrollIntoView({ block: "nearest" });
}
function setWide(on) {
  desk.classList.toggle("wide", on);
  $("full").replaceChildren(icon(on ? "minimize-2" : "maximize-2"));
  nameControl($("full"), on ? "还原分栏" : "展开阅读");
  if (!on && opened) cards.get(trail[0]?.id || opened)?.scrollIntoView({ block: "nearest" });
}
$("concentrate").onclick = () => setZen(!$("app").classList.contains("zen"));
$("full").onclick = () => setWide(!desk.classList.contains("wide"));
function setSplit(value) {
  split = Math.min(65, Math.max(35, Math.round(Number(value) || 48)));
  desk.style.setProperty("--split", split + "%");
  $("splitter").setAttribute("aria-valuenow", split);
}
const handle = $("splitter");
handle.onpointerdown = ev => {
  if (ev.button !== 0) return;
  handle.setPointerCapture(ev.pointerId);
  desk.classList.add("dragging");
};
handle.onpointermove = ev => {
  if (!handle.hasPointerCapture(ev.pointerId)) return;
  const { x, width } = desk.getBoundingClientRect();
  setSplit((100 * (ev.clientX - x)) / width);
};
handle.onlostpointercapture = () => {
  desk.classList.remove("dragging");
  setPref("split", split);
};
handle.ondblclick = () => {
  setSplit(48);
  setPref("split", split);
};
handle.onkeydown = ev => {
  if (!["ArrowLeft", "ArrowRight", "Home", "End", "Enter"].includes(ev.key)) return;
  ev.preventDefault();
  setSplit({ ArrowLeft: split - 2, ArrowRight: split + 2, Home: 35, End: 65, Enter: 48 }[ev.key]);
  setPref("split", split);
};
setSplit(split);
setRail();
narrow.onchange = () => setRail();
const compactHeader = matchMedia("(max-width: 759px)");
compactHeader.onchange = () => {
  if (daily.hidden && data) showTools(model, data, dense(), apply);
};
phone.onchange = () => {
  if (!daily.hidden) return;
  setZen(false);
  setWide(false);
  if (!phone.matches && !opened && !listOnly && rows.length) open(rows[0].id);
};

// Saved items are explicit local bookmarks. Only the id and a short caption are kept.
function getSaved() {
  const raw = getPref("shelf", []);
  return new Map(Array.isArray(raw) ? raw.filter(x => typeof x?.id === "string").map(x => [x.id, x]) : []);
}
function savedCaption(item) {
  return { id: item.id, title: titleText(item, language).slice(0, 180), origin: item.origin, channel: item.channel };
}
function followEvent(oldId, item) {
  // Pending stories get a permanent id. Merged stories keep the surviving event's id.
  opened = item.id;
  sync();
  const shelf = getSaved();
  if (shelf.has(oldId)) {
    // Refresh the caption in place, preserving the order of the other bookmarks.
    if (shelf.has(item.id)) shelf.delete(oldId);
    const entries = [...shelf.values()].map(entry =>
      entry.id === oldId || entry.id === item.id ? savedCaption(item) : entry
    );
    if (setPref("shelf", entries)) saved = getSaved();
  }
}
function markSaved() {
  $("shelf").querySelector("small").textContent = count(saved.size);
  const checked = saved.has(opened);
  $("save").setAttribute("aria-pressed", checked);
  nameControl($("save"), checked ? "移出稍后阅读 (S)" : "保存到稍后阅读 (S)");
  $("save").replaceChildren(icon(checked ? "bookmark-check" : "bookmark"));
  for (const [id, card] of cards) card.classList.toggle("saved", saved.has(id));
}
function bookmark(item, remove = saved.has(item?.id)) {
  if (!item) return;
  saved = getSaved();
  if (remove) saved.delete(item.id);
  else saved.set(item.id, savedCaption(item));
  if (!setPref("shelf", [...saved.values()])) {
    saved = getSaved();
    toast("浏览器无法保存稍后阅读");
    return;
  }
  markSaved();
  toast(remove ? "已移出稍后阅读" : "已存到此浏览器的稍后阅读");
}
function shelf() {
  const contents = el("div", "shelfList");
  if (!saved.size) contents.append(empty("还没有收藏", "阅读时点书签或按 S，就能在这里找到它。"));
  else {
    contents.append(el("p", "muted", "仅保存在当前浏览器中。"));
    for (const item of [...saved.values()].reverse()) {
      const read = button(
        "savedLink",
        [logo(item), el("span", "", sourceName(item), el("strong", "", item.title))],
        () => {
          dismiss();
          if (!daily.hidden) readFromDay(dayParams({ tab: "screened", id: item.id }));
          else open(item.id, { user: true });
        }
      );
      const remove = button(
        "glyph",
        icon("x"),
        () => {
          bookmark(item, true);
          shelf();
        },
        "移出稍后阅读"
      );
      contents.append(el("div", "savedRow", read, remove));
    }
  }
  showDialog("稍后阅读 · " + count(saved.size), contents, contents.querySelector(".savedLink"));
}
$("shelf").onclick = () => {
  nav.close();
  shelf();
};
$("save").onclick = () => bookmark(detail);
window.addEventListener("storage", ev => {
  if (ev.key === "my-ai-news:v2:shelf" || ev.key === null) {
    saved = getSaved();
    markSaved();
    if ($("modal").open && $("modalBody").querySelector(".shelfList")) shelf();
  }
});
$("copy").onclick = async () => {
  if (!detail) return;
  const value = [titleText(detail, language), externalURL(detail.url) || location.href].join("\n");
  try {
    await navigator.clipboard.writeText(value);
    toast("已复制标题和链接");
  } catch {
    const field = el("textarea", "copyText", value);
    field.readOnly = true;
    showDialog("复制标题和链接", field, field);
    field.select();
  }
};
function fontMenu() {
  choices("阅读字号", fontNames, font, value => {
    setFont(value);
    setPref("font", font);
  });
}
$("font").onclick = fontMenu;
$("help").onclick = shortcuts;
$("options").onclick = () => {
  const settings = el("div", "choiceList");
  for (const [label, id] of [
    ["切换阅读语言", "language"],
    ["阅读字号", "font"],
    ["切换列表密度", "density"],
    ["稍后阅读", "shelf"],
    ["刷新本地数据", "refresh"],
    [$("theme").title, "theme"],
    ["键盘快捷键", "help"],
  ]) {
    settings.append(
      button("choice", [label, el("span", "space"), icon("chevron-right")], () => {
        dismiss();
        if (id === "language")
          choices("阅读语言", { zh: "中文", original: "原文", both: "中英对照" }, language, changeLanguage);
        else $(id).click();
      })
    );
  }
  showDialog("阅读设置", settings);
};
function changeLanguage(value) {
  language = value;
  setPref("language", value);
  $("language").value = value;
  $("languageName").textContent = $("language").selectedOptions[0].textContent;
  if (!daily.hidden) {
    translateOverview();
    data = null; // Rebuild the reader in the newly selected language when it is shown again.
    return;
  }
  redraw();
  if (detail) paintDetail(detail, article.scrollTop);
}
$("language").onchange = () => changeLanguage($("language").value);

function hidePeek() {
  clearTimeout(peekTimer);
  $("peek").hidden = true;
}
function peek(card, title, lead) {
  hidePeek();
  if (!dense() || phone.matches || !matchMedia("(hover: hover)").matches) return;
  peekTimer = setTimeout(() => {
    const { left, right, top, bottom } = card.getBoundingClientRect();
    const pop = $("peek");
    pop.replaceChildren(el("strong", "", title), lead && lead !== title ? el("p", "", lead) : "");
    pop.hidden = false;
    const x =
      right + 12 + pop.offsetWidth < innerWidth
        ? right + 10
        : Math.max(10, Math.min(left, innerWidth - 12 - pop.offsetWidth));
    const y =
      x > right ? top : bottom + 8 + pop.offsetHeight < innerHeight ? bottom + 8 : top - pop.offsetHeight - 8;
    pop.style.left = x + "px";
    pop.style.top = Math.max(10, Math.min(y, innerHeight - pop.offsetHeight - 12)) + "px";
  }, 450);
}
function entry(item, index) {
  const event = item.event === true;
  const title = titleText(item, language);
  const snippet = description(item, model.tab, language);
  const label = decision(item, data.names);
  const phase = event
    ? item.pending
      ? "待合并"
      : item.count > 1
        ? count(item.count) + " 个出处"
        : item.nested
          ? item.parent === item.root ? item.relation : "间接关联"
          : "单一出处"
    : item.paper
      ? item.paper.types.map(k => ({ A: "学术", B: "实用", C: "资讯" })[k]).join(" · ")
      : item.initial_label && item.label && item.initial_label !== item.label
        ? data.names[item.initial_label] + " → " + data.names[item.label]
        : "";
  const channels = event && item.places.length > 1 ? item.places.join(" · ") : "";
  const repo = repositoryName(item, title);
  const header = sourceName(item);
  if (repo && header.textContent.startsWith("GitHub ")) {
    header.replaceChildren(el("span", "sr", "GitHub "), header.textContent.slice("GitHub ".length));
  }
  const phaseLabel = phase &&
    el("span", "middle", item.added_count ? "新增 " + count(item.added_count) + " 个出处" : phase);
  const labels = [
    logo(item),
    repo,
    repo ? el("span", "projectSource", header, phaseLabel) : header,
    !repo && phaseLabel,
    channels && el("span", "channels ellipsis", channels),
    item.shown > 0 && el("span", "tag", "关联 " + count(item.shown)),
    !phase.includes("→") && (label !== "有价值" || model.label === "all" || model.tab === "raw") && badge(label),
    el("span", "savedMark", icon("bookmark")),
  ];
  const meta = el("span", "meta", repo ? el("span", "projectMeta", labels) : labels, seenTime(item));
  const card = button(
    "entry",
    [
      meta,
      el("span", "entryTitle", title),
      snippet && snippet !== title && el("span", "snippet ellipsis", snippet),
    ],
    () => open(item.id, { user: true })
  );
  if (item.nested) card.classList.add("nested");
  if (model.tab === "raw" && !item.brief) card.classList.add("unabridged");
  if (channels) meta.title = "涉及渠道 · " + channels;
  if (saved.has(item.id)) card.classList.add("saved");
  if (item.id === (trail[0]?.id || opened)) card.setAttribute("aria-current", "true");
  card.dataset.index = index;
  card.dataset.id = item.id;
  card.onpointerenter = () => peek(card, title, snippet);
  card.onfocus = () => {
    if (card.matches(":focus-visible")) peek(card, title, snippet);
  };
  card.onblur = card.onpointerleave = hidePeek;
  cards.set(item.id, card);
  const li = el("li", "", card);
  // Posts without a headline can have a complete Jike post in the title field.
  if (title.length > 145) {
    card.classList.add("longTitle");
    const noun = item.channel === "jike" ? "帖子" : "标题";
    const toggle = button("expandTitle", "展开" + noun, () => {
      const expanded = card.classList.toggle("expanded");
      toggle.textContent = (expanded ? "收起" : "展开") + noun;
      toggle.setAttribute("aria-expanded", expanded);
      if (!expanded) card.scrollIntoView({ block: "nearest" });
    });
    toggle.setAttribute("aria-expanded", "false");
    li.append(toggle);
  }
  li.setAttribute("aria-posinset", index + 1);
  li.setAttribute("aria-setsize", data.matched);
  return li;
}
// Paint matches without rewriting links, stored text or the user's selection.
function highlight(root, key, append = false, query = model.q) {
  if (!globalThis.Highlight || !CSS.highlights) return;
  if (!append) CSS.highlights.delete(key);
  if (!model.q) return;
  const terms = query.split(/\s+/).filter(Boolean).slice(0, 20);
  if (!terms.length) return;
  const pattern = terms.map(term => term.replace(/[.*+?^\x24{}()|[\]\\]/g, "\\$&")).join("|");
  const re = new RegExp(pattern, "giu");
  const marks = CSS.highlights.get(key) || new Highlight();
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node && marks.size < 2500; node = walker.nextNode()) {
    for (const match of node.data.matchAll(re)) {
      const range = new Range();
      range.setStart(node, match.index);
      range.setEnd(node, match.index + match[0].length);
      marks.add(range);
      if (marks.size >= 2500) break;
    }
  }
  CSS.highlights.set(key, marks);
  return marks;
}
article.addEventListener("click", ev => {
  if (ev.target.closest(".paperTabs")) highlight(article, "article-matches", false, detail?.project_mention);
});
function appendRows(next) {
  const index = rows.length;
  rows.push(...next);
  const batch = document.createDocumentFragment();
  batch.append(...next.map((item, i) => entry(item, index + i)));
  $("rows").append(batch);
  if (!index) highlight($("rows"), "list-matches");
  else if (model.q) for (const row of next) highlight(cards.get(row.id), "list-matches", true);
}
function redraw() {
  if (!data) return;
  const y = list.scrollTop;
  hidePeek();
  $("rows").replaceChildren();
  cards.clear();
  const previous = rows;
  rows = [];
  appendRows(previous);
  list.scrollTop = y;
}
function markCurrent() {
  const root = trail[0]?.id || opened;
  const card = cards.get(root);
  const previous = $("rows").querySelector("[aria-current]");
  if (previous !== card) {
    previous?.removeAttribute("aria-current");
    card?.setAttribute("aria-current", "true");
  }
  const index = card ? Number(card.dataset.index) : -1;
  $("up").disabled = index < 1;
  $("down").disabled = index < 0 || index + 1 >= data?.matched;
  $("pos").textContent = index < 0 ? "" : count(index + 1) + " / " + count(data.matched);
  $("save").disabled = $("copy").disabled = !detail;
  markSaved();
  return card;
}
function paintDetail(item, y = 0) {
  const parent = trail.at(-1);
  const body = renderDetail(item, {
    names: data.names,
    language,
    tab: model.tab,
    go: id => {
      const index = trail.findIndex(p => p.id === id);
      const earlier = trail[index];
      const path =
        index >= 0
          ? trail.slice(0, index)
          : [...trail, { id: item.id, event: item.event === true, height: article.scrollTop }];
      open(id, { path, scroll: earlier?.height, user: true });
    },
    back: parent ? upLevel : null,
    backLabel: parent?.event ? "返回事件" : "返回原消息",
  });
  article.replaceChildren(body);
  markSearchContext(body, item, model.q);
  const marks = highlight(article, "article-matches", false, item.project_mention);
  offerMatchJump(body, item, model.q, marks);
  article.scrollTop = y;
  $("readerName").textContent =
    item.event === true ? "事件详情" : item.paper ? "论文详情" : model.tab === "raw" ? "原始材料" : "消息详情";
  $("announce").textContent = titleText(item, language);
}
async function open(id, { path = [], scroll = 0, user = false, reveal = false } = {}) {
  if (!id || !data) return;
  if (user && phone.matches && !opened) {
    snapshot();
    const entry = { home, fromDay: history.state?.fromDay, articleEntry: true };
    if (entry.fromDay) entry.overviewSteps = history.state.overviewSteps + 1;
    history.pushState(entry, "", readerURL({ ...urlParams(model), id }));
  }
  hidePeek();
  reading?.abort();
  const controller = (reading = new AbortController());
  detail = null;
  opened = id;
  trail = path;
  if (user && !phone.matches && listOnly) {
    listOnly = false;
    setPref("listOnly", false);
  }
  $("read").hidden = false;
  desk.classList.add("reading");
  article.setAttribute("aria-busy", "true");
  $("readerName").textContent = id.startsWith("event:") ? "事件详情" : "消息详情";
  const card = markCurrent();
  if (reveal || (user && !phone.matches && !path.length)) card?.scrollIntoView({ block: "nearest" });
  if (user && (phone.matches || path.length || article.contains(document.activeElement)))
    article.focus({ preventScroll: true });
  sync();
  const delayed = setTimeout(() => {
    if (!controller.signal.aborted) article.replaceChildren(el("div", "skeleton"));
  }, 130);
  try {
    const params = { id };
    if (model.q && (id.startsWith("event:") || /^https?:\/\/\S+$/i.test(model.q))) params.q = model.q;
    if (id.startsWith("event:") && ["updates", "firsthand"].includes(model.event_kind)) {
      const { start, end, source, event_kind } = apiParams(model, dayAgo);
      Object.assign(params, { start, end, source, event_kind });
    }
    const item = await request("/api/item", params, controller.signal);
    if (controller.signal.aborted) return;
    if (item.event === true && item.id !== id) followEvent(id, item);
    detail = item;
    paintDetail(item, scroll);
  } catch (err) {
    if (controller.signal.aborted) return;
    detail = null;
    article.replaceChildren(
      empty(
        "无法打开这条消息",
        failure(err),
        button("button", "重试", () => open(id, { path, scroll })),
        button("button", path.length ? "返回上一级" : "返回列表", upLevel)
      )
    );
  } finally {
    clearTimeout(delayed);
    if (!controller.signal.aborted) {
      article.setAttribute("aria-busy", "false");
      markCurrent();
    }
  }
}
function closeRead(user = true) {
  if (!opened) return;
  if (user && phone.matches && history.state?.articleEntry && history.length > 1) {
    snapshot();
    history.back();
    return;
  }
  const card = cards.get(trail[0]?.id || opened);
  reading?.abort();
  opened = "";
  trail = [];
  detail = null;
  if (user && !phone.matches) {
    listOnly = true;
    setPref("listOnly", true);
  }
  $("read").hidden = true;
  desk.classList.remove("reading");
  setWide(false);
  setZen(false);
  article.replaceChildren();
  CSS.highlights?.delete("article-matches");
  markCurrent();
  if (user) {
    sync();
    (card || list).focus({ preventScroll: true });
    card?.scrollIntoView({ block: "nearest" });
  }
}
function upLevel() {
  const parent = trail.at(-1);
  if (!parent) {
    closeRead();
    return;
  }
  open(parent.id, { path: trail.slice(0, -1), scroll: parent.height, user: true });
}
async function move(delta) {
  if (!data || !rows.length || loading) return;
  const root = trail[0]?.id || opened;
  const index = Number(cards.get(root)?.dataset.index ?? -1);
  const next = index < 0 ? 0 : index + delta;
  if (next < 0 || next >= data.matched) return;
  if (next >= rows.length) {
    const was = pending;
    await more();
    if (!daily.hidden || pending !== was || (trail[0]?.id || opened) !== root) return;
  }
  const item = rows[next];
  if (item) open(item.id, { user: true, reveal: true });
}
$("up").onclick = () => move(-1);
$("down").onclick = () => move(1);
$("closeRead").onclick = () => closeRead();

function reportEnd() {
  const end = $("end");
  if (rows.length === 0) {
    const raw = model.tab !== "raw" && data.total > 0;
    const kind = model.event_kind;
    const title = !data.has_db
      ? "本机还没有采集记录"
      : model.q
        ? "没有匹配的新闻"
        : kind === "ready"
          ? "尚无已整理事件"
          : kind
            ? "没有符合条件的事件"
            : raw
              ? "当前没有符合条件的结果"
              : "这段时间没有记录";
    const message = !data.has_db
      ? "采集完成后会自动显示。"
      : raw
        ? "当前范围有 " + count(data.total) + " 条原始材料，已判断 " + count(data.judged) + " 条。"
        : "可以放宽日期或更换信源。";
    end.replaceChildren(
      empty(
        title,
        message,
        model.q && button("button", "清除搜索", () => apply({ q: "" })),
        kind && button("button", "查看全部事件和待合并消息", () => apply({ event_kind: "", related: "" })),
        raw && !kind && button("button", "查看原始数据", () => changeTab("raw")),
        data.has_db &&
          button("button", "重置条件", () => load(view({ source: model.source, days: "all", paper_day: "all" })))
      )
    );
  } else if (rows.length < data.matched) {
    end.replaceChildren(
      button("button", "加载更多 · " + count(rows.length) + " / " + count(data.matched), () => more())
    );
  } else end.textContent = "已显示全部 " + count(rows.length) + " 条";
}
function sameFeed(page, first) {
  return page.revision === first.revision && page.matched === first.matched && page.latest === first.latest;
}
async function more() {
  if (loading || pagingPaused || !data || !rows.length || rows.length >= data.matched) return;
  if (appending) return appending;
  const signal = pending.signal;
  $("end").textContent = "正在加载…";
  list.setAttribute("aria-busy", "true");
  appending = (async () => {
    try {
      const page = await request("/api/feed", { ...apiParams(model, dayAgo), offset: rows.length }, signal);
      if (signal.aborted) return;
      if (
        !sameFeed(page, data) ||
        !page.items.length ||
        page.items.some(i => cards.has(i.id))
      ) {
        // Replacing the footer can itself trigger a scroll event. Wait for an
        // explicit refresh before asking for another page of a changed feed.
        pagingPaused = true;
        $("end").replaceChildren(button("button", "数据有更新，刷新列表", refresh));
        return;
      }
      appendRows(page.items);
      reportEnd();
    } catch (err) {
      if (signal.aborted) return;
      pagingPaused = true;
      $("end").replaceChildren(
        el("p", "", failure(err)),
        button("button", "重新加载", () => {
          pagingPaused = false;
          more();
        })
      );
    } finally {
      if (!signal.aborted) {
        appending = false;
        list.setAttribute("aria-busy", "false");
      }
    }
  })();
  return appending;
}
list.onscroll = () => {
  hidePeek();
  if (list.scrollTop + list.clientHeight >= list.scrollHeight - 180 && list.scrollTop > 0) more();
};
window.addEventListener("resize", hidePeek);

function showSources(left) {
  tree.update(model, data);
  if (left != null) $("sources").scrollTop = left;
  $("latest").textContent = data.latest ? "最近入库 " + displayTime(data.latest).slice(5) : "暂无采集记录";
  $("latest").title = data.latest ? "最近入库 " + displayTime(data.latest) : "暂无采集记录";
}
let listDay;
function clearReader() {
  closeRead(false);
  data = null;
  rows = [];
  cards.clear();
  $("rows").replaceChildren();
  $("inlineTools").replaceChildren();
  $("inlineTools").hidden = true;
  $("updates").hidden = true;
}
function drawList(page, items, left) {
  data = page;
  listDay = dayAgo();
  $("updates").hidden = true;
  showSources(left);
  showTools(model, data, dense(), apply);
  alignTabs();
  $("feed").classList.toggle("dense", dense());
  $("rows").replaceChildren();
  cards.clear();
  rows = [];
  appendRows(items);
  reportEnd();
}

async function load(next, { id = "", position, force = false } = {}) {
  clearTimeout(searchTimer);
  pending?.abort();
  reading?.abort();
  const controller = (pending = new AbortController()),
    signal = controller.signal;
  loading = true;
  appending = false;
  pagingPaused = false;
  model = next;
  if ($("query").value.trim() !== model.q) $("query").value = model.q;
  hidePeek();
  list.setAttribute("aria-busy", "true");
  $("refresh").classList.add("busy");
  $("feed").classList.add("loading");
  $("refresh").disabled = true;
  try {
    const params = apiParams(model, dayAgo);
    const page = await request("/api/feed", { ...params, refresh: force ? "1" : "" }, signal);
    if (signal.aborted) return;
    // Until today's first judgment arrives, keep the chosen tab. Falling back to
    // raw data here would persist that choice and miss the next live selection.
    const tab = page.papers?.tab || page.tab || model.tab;
    model = view({ ...model, tab, label: page.label });
    // A historic position beyond page one is reconstituted from the read-only feed.
    const items = page.items.slice();
    while (items.length < Math.min(position?.pages || 0, page.matched)) {
      const part = await request("/api/feed", { ...apiParams(model, dayAgo), offset: items.length }, signal);
      if (signal.aborted) return;
      if (!part.items.length || !sameFeed(part, page)) break;
      items.push(...part.items);
    }
    drawList(page, items, position?.left);
    loading = false;
    if (position) {
      setZen(position.zen && !phone.matches);
      setWide(position.wide && !phone.matches);
    }
    const target = id || (!listOnly && !phone.matches && rows.length ? rows[0].id : "");
    if (target) {
      open(target, { path: position?.trail, scroll: position?.height, reveal: !position && !!id });
    } else {
      closeRead(false);
      sync();
    }
    if (position || !id) list.scrollTop = position?.top || 0;
    $("announce").textContent = "找到 " + count(data.matched) + " 条";
    if (force) toast("已刷新本地数据");
  } catch (err) {
    if (signal.aborted) return;
    clearReader();
    $("end").replaceChildren(
      empty(
        "读取失败",
        failure(err),
        button("button", "重新加载", () => load(next, { id, position, force })),
        button("button", "重置阅读条件", () => load(view()))
      )
    );
    $("latest").textContent = "读取失败";
  } finally {
    if (!signal.aborted) {
      loading = false;
      $("feed").classList.remove("loading");
      $("refresh").classList.remove("busy");
      $("refresh").disabled = false;
      list.setAttribute("aria-busy", "false");
    }
  }
}
function apply(patch) {
  load(view({ ...model, ...patch }));
}
function changeTab(tab) {
  if (model.tab !== tab) load(switchTab(model, tab));
}
function refresh() {
  if (!daily.hidden) return refreshOverview();
  if (loading) return;
  snapshot();
  load(model, { id: opened, position: history.state.position, force: true });
}
$("refresh").onclick = refresh;
// A passive refresh may replace the first page but never the article being read,
// a keyboard selection, or a page someone has already scrolled through.
function canReplace() {
  return list.scrollTop <= 1 && rows.length <= data.items.length && !list.contains(document.activeElement)
    && !document.querySelector("dialog[open]") && !window.getSelection()?.toString();
}
async function latest(marker, today, requested = false) {
  if (loading || appending || !data || (!requested && marker === data.marker && today === listDay)) return;
  if (!requested && !canReplace()) {
    $("updates").hidden = false;
    return;
  }
  const signal = pending.signal;
  const page = await request("/api/feed", apiParams(model, dayAgo), signal);
  if (signal.aborted || appending || document.hidden) return;
  if (!requested && !canReplace()) return;
  if (!requested && sameFeed(page, data) && today === listDay) {
    data.marker = page.marker;
    $("updates").hidden = true;
    return;
  }
  const wasEmpty = !rows.length;
  hidePeek();
  pagingPaused = false;
  drawList(page, page.items, $("sources").scrollTop);
  list.scrollTop = 0;
  if (wasEmpty && !opened && !listOnly && !phone.matches && rows.length) open(rows[0].id);
  else markCurrent();
  $("announce").textContent = "列表已更新，共 " + count(page.matched) + " 条";
}
$("updates").onclick = () => latest("", "", true).catch(err => {
  if (err.name !== "AbortError") toast(failure(err));
});
watchLibrary((marker, today) => daily.hidden ? latest(marker, today) : refreshOverview(marker, today));
$("period").onclick = () => {
  if (data) periodDialog(model, data, apply, dayAgo);
};
$("sort").onclick = () => choices("排序方式", orders, model.order, order => apply({ order }));
$("filter").onclick = () => {
  if (data) filterDialog(model, data, apply);
};
// Re-measure the selected tab when counts, fonts or the pane width change.
function alignTabs() {
  const selected = $("tabs").querySelector("[aria-pressed=true]");
  if (!selected?.offsetWidth) return;
  $("tabs").style.setProperty("--tab-x", selected.offsetLeft + "px");
  $("tabs").style.setProperty("--tab-width", selected.offsetWidth + "px");
  $("tabs").classList.add("positioned");
}
const tabSize = new ResizeObserver(alignTabs);
for (const btn of $("tabs").children) {
  btn.onclick = () => changeTab(btn.dataset.tab);
  tabSize.observe(btn);
}
$("density").onclick = () => {
  if (!data) return;
  const old = rows.find(
    item => cards.get(item.id).getBoundingClientRect().bottom > list.getBoundingClientRect().top
  );
  density = { ...density, [model.tab]: !dense() };
  setPref("density", density);
  $("feed").classList.toggle("dense", dense());
  if (old) cards.get(old.id).scrollIntoView({ block: "start" });
  showTools(model, data, dense(), apply);
};
function find() {
  if ($("globalSearch").offsetWidth) {
    $("query").focus();
    $("query").select();
    return;
  }
  const input = el("input");
  input.type = "search";
  input.placeholder = "标题、正文、理由或原文链接";
  input.value = daily.hidden ? model.q : "";
  input.setAttribute("aria-label", "搜索新闻");
  const form = el(
    "form",
    "fields",
    el("label", "search", icon("search"), input),
    el(
      "div",
      "modalFoot",
      button("button", "清除", () => {
        dismiss();
        if (daily.hidden) apply({ q: "" });
      }),
      el("button", "button prime", "搜索")
    )
  );
  form.onsubmit = ev => {
    ev.preventDefault();
    dismiss();
    searchFor(input.value.trim());
  };
  showDialog("搜索新闻", form, input);
  input.select();
}
$("searchSmall").onclick = find;
function search() {
  clearTimeout(searchTimer);
  searchFor($("query").value.trim());
}
function searchFor(q) {
  if (!daily.hidden) {
    if (q) readFromDay(dayParams({ tab: "screened", q }));
    return;
  }
  if (q !== model.q) {
    if (phone.matches) closeRead(false);
    apply({ q });
  }
}
$("query").oninput = ev => {
  clearTimeout(searchTimer);
  if (!ev.isComposing) searchTimer = setTimeout(search, 240);
};
$("query").oncompositionend = () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(search, 240);
};
$("query").onkeydown = ev => {
  if (ev.isComposing) return;
  if (ev.key === "Enter") search();
  if (ev.key === "Escape") {
    ev.preventDefault();
    ev.stopPropagation();
    if ($("query").value) {
      $("query").value = "";
      search();
    } else $("query").blur();
  }
};
document.addEventListener("keydown", ev => {
  if (ev.defaultPrevented || ev.isComposing || $("modal").open || nav.open || ev.altKey) return;
  const key = ev.key.toLowerCase();
  if (ev.metaKey || ev.ctrlKey) {
    if (key === "k") {
      ev.preventDefault();
      find();
    }
    return;
  }
  if (ev.target.matches("input:not([type=checkbox]),select,textarea,[contenteditable]")) {
    if (ev.target === $("sourceQuery") && ev.key === "Escape") {
      ev.preventDefault();
      $("railSwitch").click();
      $("railSwitch").focus();
    }
    return;
  }
  if (ev.repeat && !["j", "k"].includes(key)) return;
  if (!daily.hidden && key !== "/" && key !== "?") return;
  switch (key) {
    case "/":
      openRail();
      break;
    case "?":
      shortcuts();
      break;
    case "j":
      move(1);
      break;
    case "k":
      move(-1);
      break;
    case "s":
      bookmark(detail);
      break;
    case "f":
      if (!phone.matches) $("concentrate").click();
      break;
    case "escape":
      if (trail.length) upLevel();
      else if (desk.classList.contains("wide")) setWide(false);
      else if ($("app").classList.contains("zen")) setZen(false);
      else if (opened) closeRead();
      else return;
      break;
    default:
      return;
  }
  ev.preventDefault();
});
markSaved();
// Only an unqualified visit to the home page can trigger the daily landing.
if (location.pathname === "/" && !location.search && !history.state && getPref("overviewDay", "") !== dayAgo()) {
  history.replaceState({ home: true }, "", "/overview");
}
visit();
