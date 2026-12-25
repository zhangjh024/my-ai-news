"use strict";
const $ = id => document.getElementById(id);
const count = n => (n ?? 0).toLocaleString("en-US");
const mobile = matchMedia("(max-width: 760px)");
const paths = {
  compact:"M3 5h18M3 10h18M3 15h18M3 20h18",
  standard:"M3 4h18M3 8h11M3 15h18M3 19h11",
  search:"M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5",
  refresh:"M20 10a8 8 0 0 0-14-4L3 9m0-5v5h5m-4 5a8 8 0 0 0 14 4l3-3m0 5v-5h-5",
  moon:"M21 14a9.2 9.2 0 1 1-11-11A8.9 8.9 0 0 0 21 14Z",
  sun:"M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5",
  clock:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
  x:"m6 6 12 12M6 18 18 6", plus:"M5 12h14M12 5v14", minus:"M5 12h14",
  right:"m9 6 6 6-6 6", down:"m6 9 6 6 6-6", up:"m6 15 6-6 6 6", left:"m15 6-6 6 6 6",
  calendar:"M4 5h16a1 1 0 0 1 1 1v14H3V6a1 1 0 0 1 1-1ZM8 3v4m8-4v4M3 10h18",
  sort:"M4 6h11M4 11h8M4 16h5m8-5v9m-3-3 3 3 3-3",
  sliders:"M3 7h4m4 0h10m-18 10h10m4 0h4M11 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0m6 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0",
  copy:"M9 8h10a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2v-9a2 2 0 0 1 2-2ZM4 16H3V3h13v1",
  external:"M14 4h6v6m0-6-10 10M10 5H4a1 1 0 0 0-1 1v14h15a1 1 0 0 0 1-1v-5",
  layers:"m12 3 10 5-10 5L2 8Zm-10 9 10 5 10-5M2 16l10 5 10-5",
  official:"M21 12A9 9 0 1 1 3 12a9 9 0 1 1 18 0M3 12h18m-9-9q-8 9 0 18 8-9 0-18",
  wechat:"M9 16a8 8 0 0 1-2-.4L4 17l.6-3C3 13 2 11 2 9.5 2 6 5.4 3 10 3c4 0 7.5 2.5 7.8 6M14.8 20C11.6 20 9 17.6 9 14.5S12 9 15.5 9s6.5 2.4 6.5 5.5c0 1.5-.5 2.5-1.7 3.6l.5 2.7-3-1.1q-1 .3-3 .3M7 8h.3M12 8h.3M13 14h.3M18 14h.3",
  news:"M4 20a2 2 0 0 1-2-2V7h4m0 10V4h16v14a2 2 0 0 1-2 2H4q2 0 2-3ZM10 8h8m-8 4h8m-8 4h5",
  twitter:"M4 4h4L20 20h-4zM20 4l-6.4 7.2M4 20l6.4-7.2",
  code:"m7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16",
  community:"M12 3C6.4 3 2 6.5 2 11s4.4 8 10 8a12 12 0 0 0 4-.6l5 2.1-1.4-4.1C21 15 22 13 22 11c0-4.5-4.4-8-10-8ZM8 11h.1m3.8 0h.1m3.9 0h.1",
  papers:"M6 3h8l5 5v13H5V3ZM14 3v6h5M9 13h6m-6 4h5",
  spark:"M10 4q.8 8 8 9-7.2 1-8 9-1-8-8-9 7-1 8-9Zm9-2v6m-3-3h6",
  star:"m12 2 3 6.5 7 .9-5 5 1.3 7.1L12 18l-6.3 3.5L7 14.4l-5-5 7-.9Z",
  chat:"M4 4h16a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H9l-5 4v-4H3V5a1 1 0 0 1 1-1Z",
  heart:"M12 21 4 13C-2 7 6 0 12 6c6-6 14 1 8 7z",
  link:"M10 13a4.8 4.8 0 0 0 7 .1l3-3a4.5 4.5 0 0 0-6.4-6.4l-2 2m2.4 5.3a4.8 4.8 0 0 0-7-.1l-3 3a4.5 4.5 0 0 0 6.4 6.4l2-2",
  inbox:"m3 12 4-8h10l4 8v7H3Zm0 0h5l2 3h4l2-3h5",
};

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
  const path = document.createElementNS(svg.namespaceURI, "path");
  svg.setAttribute("viewBox","0 0 24 24");
  svg.setAttribute("aria-hidden","true");
  path.setAttribute("d", paths[name] || paths.layers);
  svg.append(path);
  return svg;
}
document.querySelectorAll("[data-icon]").forEach(i => i.replaceWith(icon(i.dataset.icon)));

function action(cls, text, fn) {
  const btn = el("button",cls,text);
  btn.onclick = fn;
  return btn;
}
function validLink(url) {
  try { return /^https?:$/.test(new URL(url).protocol); }
  catch { return false; }
}
function link(title, url) {
  const a = el("a", "out", title);
  if (validLink(url)) {
    a.href = url;
    a.rel = "noopener noreferrer";
    a.target = "_blank";
  }
  return a;
}
function toast(message) {
  clearTimeout(toast.timer);
  $("toast").textContent = message;
  $("toast").hidden = false;
  toast.timer = setTimeout(() => $("toast").hidden = true, 2600);
}
function displayTime(s) {
  if (!s || s.length <= 10 || isNaN(Date.parse(s))) return s;
  return new Date(s).toLocaleString("zh-CN", {year:"numeric", month:"long", day:"numeric",
    hour:"2-digit", minute:"2-digit", hourCycle:"h23"});
}
function shortDay(s) {
  if (s.length <= 10) return s.slice(5);
  return new Date(s).toLocaleDateString("zh-CN",{month:"2-digit",day:"2-digit"}).replace("/","-");
}
function sourceTime(item) {
  const parts = [];
  if (item.published) {
    const basis = item.brief?.kind==="提示词索引" ? "索引日期" : item.basis==="发帖" ? "发帖" : "发布";
    parts.push(basis+" "+displayTime(item.published));
  }
  if (item.day && ["上榜","观察"].includes(item.basis)) parts.push(item.basis+" "+item.day);
  return parts.join(" · ") || "发布日期未知";
}
function empty(title, note, retry) {
  const wrap = el("div","empty");
  wrap.append(icon("inbox"),el("strong","",title),el("p","",note));
  if (retry) wrap.append(action("reset",retry[0],retry[1]));
  return wrap;
}
const state = {source:"", tab:"raw", q:"", start:"", end:"", level:"", state:"", more:"", briefs:"", readme:"", review:"", order:"smart"};
const githubSource = key => ["@github","trending","github-search"].includes(key);
// An older running reader may serve updated static files before registering the paper assets.
const paperSource = key => typeof paperOptions!=="undefined" && (key==="@papers" || key==="papers");
const officialSource = key => key==="@official" || /^(company|official)\//.test(key);
const newsSource = key => key==="@news" || key.startsWith("news/");
const communitySource = key => ["@community","@reddit","@jike","v2ex","hn","producthunt","linuxdo"].includes(key)
  || /^(reddit|jike|forum)\//.test(key);
const density = {raw:"compact", screened:"standard", events:"standard"};
// An older running reader may serve these static files before it knows about events.
const eventsReady = () => typeof eventRow!=="undefined" && !!data && (data.events_count!==undefined || !!data.events);
const language = $("language");
if (["original","both"].includes(localStorage.newsLanguage)) language.value = localStorage.newsLanguage;
$("language-label").textContent = language.selectedOptions[0].textContent;
let openDetail;
let expandedSources = [];
let label = "", index = -1, data, rows = [], nodes, highlighted;
let loading = false, feedRequest, itemRequest, size = Number(localStorage.newsSize || 16);
const colors = {wechat:"green",github:"ink",official:"blue",news:"purple",reddit:"orange",jike:"yellow",
  papers:"coral",producthunt:"orange",x:"ink",linuxdo:"blue",forum:"ink",models:"yellow",
  "hf-blog":"yellow",v2ex:"gray",hn:"orange"};
const symbols = {hn:"Y",reddit:"r",jike:"即",v2ex:"V",linuxdo:"L",forum:"G",producthunt:"P",github:"GH",
  x:"𝕏",models:"HF","hf-blog":"HF"};
function mark(title, channel) {
  const item = el("span","mark");
  let letter = symbols[channel] || title.slice(0,1).toUpperCase();
  let color = colors[channel] || "ink";
  if (channel === "official") {
    const brand = title.split(" · ")[0];
    color = {OpenAI:"ink",Anthropic:"clay",Google:"blue",DeepSeek:"blue",Meta:"blue",xAI:"ink"}[brand] || color;
    if (brand === "Meta") letter = "∞";
    if (brand === "xAI") letter = "x";
  }
  item.classList.add(color);
  if (channel === "wechat" || channel === "papers") item.append(icon(channel));
  else {
    if (letter.length > 1) item.classList.add("pair");
    item.textContent = letter;
  }
  return item;
}

function sourceParents(key) {
  const path = [];
  for (let p=nodes?.get(key)?.parent; p; p=nodes.get(p)?.parent) path.push(p);
  return path;
}
function closeMenu() {
  document.body.classList.remove("nav-open");
  syncMobile();
  $("menu").setAttribute("aria-expanded",false);
  if ($("navigation").contains(document.activeElement)) $("menu").focus({preventScroll:true});
}
$("menu").onclick = () => {
  if (document.body.classList.contains("nav-open")) return closeMenu();
  closePopups();
  hideCard();
  document.body.classList.add("nav-open");
  syncMobile();
  $("menu").setAttribute("aria-expanded",true);
  $("source-q").value = "";
  expandedSources = sourceParents(state.source);
  renderSources();
  $("all").focus({preventScroll:true});
};
$("shade").onclick = closeMenu;
// Each tiered channel has its own view. Other sources return to the view they were left in.
const tierScope = key => paperSource(key) ? "papers" : officialSource(key) ? "official" : newsSource(key) ? "news" : "";
let ordinaryView = {tab:"raw", label:""};
function switchScope(key) {
  const from = tierScope(state.source), to = tierScope(key);
  if (from===to) return;
  if (!from) ordinaryView = {tab:state.tab, label};
  ({tab:state.tab, label} = to ? {tab:"auto", label:""} : ordinaryView);
}
function selectSource(key) {
  closeMenu();
  if (state.source===key) return;
  if (paperSource(state.source) !== paperSource(key)) closeDetail();
  switchScope(key);
  state.source = key;
  if ((state.readme && !githubSource(key)) || (state.review && !communitySource(key))) clearScreenedFilters();
  load();
}
$("all").onclick = $("clear-scope").onclick = () => selectSource("");
$("cancel-find").onclick = () => {
  $("source-q").value = "";
  $("source-q").focus();
  renderSources();
};
$("source-q").oninput = () => renderSources();
$("nonempty").onchange = () => {
  renderSources();
  saveView();
};
function renderSources(toggled) {
  $("cancel-find").hidden = !$("source-q").value;
  if (!data) return;
  const nav = $("sources");
  const selected = state.source;
  const query = $("source-q").value.trim().toLowerCase();
  const terms = query ? query.split(/\s+/) : [];
  const onlyContent = $("nonempty").checked;
  $("all").classList.toggle("active", !selected);
  $("all").setAttribute("aria-current", !selected);
  $("all").querySelector(".count").textContent = count(data.counts[""]);
  const source = nodes.get(selected);
  const parent = nodes.get(source?.parent);
  const name = parent?.parent==="@official" ? parent.title+" · "+source.title : source?.title || "全部信源";
  $("scope-name").textContent = name;
  $("menu").title = name+" · 选择信源";
  $("clear-scope").hidden = !selected;
  const children = new Map();
  for (const node of data.tree) {
    if (onlyContent && !data.counts[node.key]) continue;
    if (!children.has(node.parent)) children.set(node.parent, []);
    children.get(node.parent).push(node);
  }
  let focusArrow;
  function renderNode(node, depth, path) {
    const {key, title, tier} = node;
    const total = data.counts[key] || 0;
    const sub = children.get(key);
    const expanded = !!sub && (!!query || expandedSources.includes(key));
    const fullName = path + title.toLowerCase();
    const matches = terms.every(term => fullName.includes(term));
    const group = el("div","children");
    if (expanded) {
      for (const child of sub) {
        const branch = renderNode(child, depth+1, fullName+" ");
        if (branch) group.append(branch);
      }
    }
    if (!group.childElementCount && !matches) return null;
    const list = el("div","branch depth"+depth);
    const row = el("div","source");
    const btn = action("choose","",() => selectSource(key));
    if (selected===key) {
      row.classList.add("active");
      btn.setAttribute("aria-current","true");
    }
    btn.title = title+" · "+count(total)+" 条";
    btn.setAttribute("aria-label",title+(tier ? " · "+tier : "")+" · "+count(total)+" 条");
    if (query && matches) btn.classList.add("match");
    if (key==="@code") btn.classList.add("long-name");
    if (!depth) btn.append(icon(key === "@x" ? "twitter" : key.slice(1)));
    if (node.parent==="@official") btn.append(mark(title,"official"));
    if (node.parent==="@code") btn.append(mark(title,key==="@github" ? "github" : key));
    btn.append(el("span","source-title",title));
    if (tier) btn.append(el("small","tier",tier));
    if (!total && selected!==key) row.classList.add("zero");
    btn.append(el("span","count",total || selected===key ? count(total) : ""));
    row.append(btn);
    if (sub && !query) {
      const arrow = action("twist","",() => {
        expandedSources = sourceParents(key);
        if (!expanded) expandedSources.push(key);
        renderSources(key);
      });
      arrow.setAttribute("aria-label",(expanded?"收起":"展开")+title);
      arrow.setAttribute("aria-expanded",expanded);
      arrow.append(icon(expanded ? "down":"right"));
      if (key===toggled) focusArrow = arrow;
      row.append(arrow);
    }
    list.append(row);
    if (group.childElementCount) list.append(group);
    return list;
  }
  const roots = (children.get("") || []).map(node => renderNode(node,0,"")).filter(Boolean);
  const top = nav.scrollTop;
  nav.replaceChildren(...roots);
  if (!roots.length) {
    const note = el("div","none");
    note.append(icon("search"),el("p","",query ? "没有匹配的信源" : "当前筛选下没有消息"));
    if (onlyContent) note.append(action("reset","关闭「仅看有内容」",() => {
      $("nonempty").click();
      $("nonempty").focus();
    }));
    nav.append(note);
  }
  nav.scrollTop = toggled ? top : 0;
  if (focusArrow) {
    focusArrow.focus({preventScroll:true});
    // A sticky header can still be visible halfway through a newly opened long group.
    const branch = focusArrow.closest(".branch");
    const above = branch.getBoundingClientRect().top < nav.getBoundingClientRect().top;
    branch.scrollIntoView({block:above ? "start" : "nearest"});
  } else if (!query) {
    nav.querySelector(".active")?.scrollIntoView({block:"nearest"});
  }
}

const popupButtons = document.querySelectorAll('.bar [aria-controls], .read-bar [aria-controls]');
function closePopups() {
  for (const btn of popupButtons) {
    $(btn.getAttribute("aria-controls")).hidden = true;
    btn.setAttribute("aria-expanded","false");
  }
}
for (const btn of popupButtons) {
  btn.onclick = () => {
    const section = $(btn.getAttribute("aria-controls"));
    const show = section.hidden;
    closePopups();
    section.hidden = !show;
    btn.setAttribute("aria-expanded",show);
  };
}
document.addEventListener("click", e => {
  if (!e.target.closest(".popup,[aria-controls]")) closePopups();
  if (document.body.classList.contains("nav-open") && !e.composedPath().includes($("navigation")) &&
      !e.composedPath().includes($("menu"))) closeMenu();
});
function firstVisible() {
  const list = $("list");
  const top = list.getBoundingClientRect().top;
  return rows.findIndex((_,i) => list.children[i]?.getBoundingClientRect().top >= top - 1);
}
function preservePosition(change) {
  hideCard();
  const list = $("list");
  const top = list.getBoundingClientRect().top;
  const selected = highlighted?.getBoundingClientRect();
  const i = selected && selected.top>=top && selected.bottom<=innerHeight ? index : firstVisible();
  const before = list.children[i]?.getBoundingClientRect().top;
  change();
  if (before != null && list.children[i]) list.scrollTop += list.children[i].getBoundingClientRect().top-before;
}
function setDensity(mode) {
  const changed = density[state.tab] !== mode;
  density[state.tab] = mode;
  if (changed) saveView();
  $("list").dataset.density = mode;
  for (const key of ["compact","standard"]) $(key).setAttribute("aria-pressed",mode===key);
}
$("compact").onclick = () => preservePosition(()=>setDensity("compact"));
$("standard").onclick = () => preservePosition(()=>setDensity("standard"));
language.onchange = () => {
  localStorage.newsLanguage = language.value;
  $("language-label").textContent = language.selectedOptions[0].textContent;
  if (!data || !rows.length) return;
  preservePosition(() => {renderList(0); highlight(index);});
  if (isReading() && openDetail) {
    const pos = $("reading").scrollTop;
    const expanded = $("reading").querySelector("details")?.open;
    renderReading(openDetail);
    if (expanded !== undefined && $("reading").querySelector("details")) $("reading").querySelector("details").open = expanded;
    $("reading").scrollTop = pos;
  }
};
function renderTiers() {
  $("tiers").hidden = !data.tiers;
  $("raw").parentNode.hidden = !!data.tiers;
  if (!data.tiers) return;
  const told = state.tab==="events";
  const choices = [...Object.entries(data.tiers),["","原始数据"]];
  if (eventsReady()) choices.push(["events","事件"]);
  $("tiers").replaceChildren(...choices.map(([key,title]) => {
    const button = action("",title,() => {
      state.tab = key==="events" ? "events" : key ? "screened" : "raw";
      label = key==="events" ? "" : key;
      load();
    });
    button.setAttribute("aria-pressed",told ? key==="events" : key===label);
    button.append(el("span","",count(key==="events" ? (told ? data.matched : data.events_count) :
      key ? data.labels[key] : data.total)));
    return button;
  }));
}
function renderTools() {
  $("paper-tools").hidden = !data.papers;
  if (data.papers) {
    $("latest").textContent = data.latest ? "最近入库  " + displayTime(data.latest) : "尚无采集记录";
    return paperTools();
  }
  const screened = state.tab === "screened", told = state.tab === "events";
  $("raw").setAttribute("aria-pressed",!screened && !told);
  $("screened").setAttribute("aria-pressed",screened);
  $("events").hidden = !eventsReady();
  $("events").setAttribute("aria-pressed",told);
  $("raw").querySelector("span").textContent = count(screened || told ? data.total : data.matched);
  $("screened").querySelector("span").textContent = count(data.screened_count);
  $("events").querySelector("span").textContent = count(told ? data.matched : data.events_count);
  $("event-tools").hidden = !told;
  if (told) eventTools();
  $("filter").hidden = told;
  setDensity(density[state.tab]);
  $("state").parentNode.hidden = screened || told;
  const tags = [["all","全部标签"],...Object.entries(data.names)];
  $("tag").replaceChildren(...tags.map(([key,title]) =>
    new Option(title + " · " + count(key==="all" ? data.judged : data.labels[key]),key)));
  $("tag-box").hidden = !screened || !!data.tiers;
  label = screened ? data.label : "";
  renderTiers();
  $("tag").value = data.label;
  $("tag-box").querySelector("span").textContent = data.label==="all" ? "全部标签" :
    data.names[data.label]+" "+count(data.screened_count);
  $("readme").parentNode.hidden = !screened || !githubSource(state.source);
  $("review").parentNode.hidden = !screened || !communitySource(state.source) || !data.has_body_reviews;
  const comparison = state.readme ? $("readme") : state.review ? $("review") : null;
  $("filter").classList.toggle("on",!!(state.level || (!screened && state.state) || state.more || state.briefs || comparison));
  const activeFilter = $("filter").querySelector("span");
  activeFilter.hidden = !state.briefs && !comparison;
  activeFilter.textContent = comparison ? comparison.selectedOptions[0].textContent : "AI 提炼";
  $("period").classList.toggle("on",!!state.start);
  $("latest").textContent = data.latest ? "最近入库  " + displayTime(data.latest).replace(/^\d+年/, "") : "尚无采集记录";
}
function clearScreenedFilters() {
  label = "";
  state.readme = $("readme").value = "";
  state.review = $("review").value = "";
}
function tab(name) {
  if (state.tab === name) return;
  state.tab = name;
  if (name==="raw") clearScreenedFilters();
  load();
}
$("raw").onclick = () => tab("raw");
$("screened").onclick = () => tab("screened");
$("events").onclick = () => tab("events");
$("tag").onchange = e => { label=e.target.value; load(); };
$("sort").onchange = e => {
  state.order = e.target.value;
  $("sort-label").textContent = e.target.selectedOptions[0].textContent;
  load();
};
for (const id of ["level","state","needs","briefs","readme","review"]) {
  $(id).onchange = e => {
    if (e.target.type==="checkbox") state[id==="needs" ? "more" : id]=e.target.checked ? "1" : "";
    else state[id] = e.target.value;
    if (id==="readme" || id==="review") label = "";
    load();
  };
}
function resetFilters() {
  state.level = $("level").value = state.state = $("state").value = state.more = "";
  state.briefs = "";
  clearScreenedFilters();
  $("needs").checked = $("briefs").checked = false;
  closePopups();
}
$("reset-filters").onclick = () => {resetFilters(); load();};
const presets = new Map([...document.querySelectorAll("[data-days]")].map(btn => [btn.dataset.days,btn]));
let period = "1";
function setRange(start, end, title) {
  state.start = $("start").value = start;
  state.end = $("end").value = end;
  $("period").querySelector("span").textContent = title;
  $("period").title = "首次入库 · 本机时间 · "+(start ? start + " 至 " + end : "全部时间");
}
function updatePeriod() {
  if (period==="custom") return;
  const days = Number(period);
  const now = new Date();
  const ago = n => {
    const date = new Date(now.getFullYear(),now.getMonth(),now.getDate()-n);
    return [date.getFullYear(),String(date.getMonth()+1).padStart(2,"0"),String(date.getDate()).padStart(2,"0")].join("-");
  };
  setRange(days ? ago(days-1) : "",days ? ago(days===2 ? 1 : 0) : "",presets.get(period).textContent);
}
for (const btn of presets.values()) {
  btn.onclick = () => {
    period = btn.dataset.days;
    closePopups();
    load();
  };
}
$("dates").onsubmit = e => {
  e.preventDefault();
  if ($("start").value > $("end").value) return toast("起始日期不能晚于截止日期");
  period = "custom";
  setRange($("start").value,$("end").value,"自定义日期");
  closePopups();
  load();
};
function clearConditions() {
  state.q = $("query").value = "";
  period = "";
  resetFilters();
  load();
}
let delay;
$("query").oninput = e => {
  state.q = e.target.value.trim();
  clearTimeout(delay);
  if (!e.isComposing) delay = setTimeout(load,200);
};
$("query").addEventListener("compositionend", () => {
  clearTimeout(delay);
  delay = setTimeout(load,200);
});

const metricLabels = {points:"分",likes:"赞",votes:"票",comments:"评论",replies:"回复",reposts:"转发",
  quotes:"引用",views:"浏览",bookmarks:"收藏",stars:"Star",today:"今日新增",growth:"增长",rank:"排名",node:"板块",category:"分类",
  repo:"仓库",byline:"署名",tags:"标签",authors:"作者",relation:"原模型关系"};
function metrics(obj, brief=false) {
  const group = el("div",brief ? "heat" : "metrics");
  for (const [key, title] of Object.entries(metricLabels)) {
    const value = obj[key];
    if (value == null || value === "" || Array.isArray(value) && !value.length) continue;
    const text = typeof value==="number" ? count(value) : [].concat(value).join("、");
    if (brief) {
      const symbol = {comments:"chat",stars:"star",likes:"heart",points:"up",votes:"up"}[key];
      const part = el("span");
      if (symbol) part.append(icon(symbol));
      part.append(symbol ? text : title+" "+text);
      part.title = title+" "+text;
      group.append(part);
      if (group.children.length >= 2) break;
    } else {
      const field = el("div");
      field.append(el("small","",title),el("span","",text));
      group.append(field);
    }
  }
  return group;
}
function shortName(item) {
  if (item.channel==="official") return item.origin.split(" · ")[0];
  return item.origin.replace(/^(公众号|新闻|即刻(?:摘录)?) · /,"");
}
function badge(tag, unverified) {
  // Read as far as it can be and still not told apart. Shown apart from a post that only awaits its body.
  const pill = el("span","badge",unverified ? "待核实" : data.names[tag]);
  pill.dataset.label = tag;
  return pill;
}
function tierBadge(decision) {
  const pill = el("span","badge",(decision==="重点关注" ? "★ " : "")+decision);
  pill.dataset.tier = decision;
  return pill;
}
function readingBrief(item) {
  return language.value!=="original" ? item.brief : null;
}
function headlineText(item) {
  if (state.tab==="screened" && item.community_title && language.value!=="original") return item.community_title;
  const brief = readingBrief(item);
  if (brief && item.category!==undefined) return brief.title_zh+" · "+item.title;
  return language.value==="original" ? item.title : brief?.title_zh || item.zh_title || item.title;
}
function displayText(item) {
  // One Chinese title everywhere. In results the summary is the judgment, except where a screening wrote its own.
  const raw = item.raw_preview ?? item.preview;
  const title = headlineText(item);
  const brief = readingBrief(item);
  if (brief) return {title,
    summary:state.tab==="screened" && !item.official && !item.paper ? item.preview : brief.summary_zh || item.official?.note,
    parallel:language.value==="both" ? (item.category!==undefined ? raw : item.title) : ""};
  let summary = raw;
  if (language.value!=="original") {
    if (state.tab==="screened") summary = item.preview;
    else if (item.zh_preview) summary = item.zh_preview;
    else if (item.zh_title && !/[\u3400-\u9fff]/.test(raw)) summary = "";
  }
  const original = summary && raw ? raw : item.title;
  const parallel = language.value==="both" && original!==(summary || title) ? original : "";
  return {title, summary, parallel};
}
const card = $("story-card");
let cardTimer;
function hideCard() {
  clearTimeout(cardTimer);
  card.hidden = true;
}
function previewCard(row, item, x) {
  hideCard();
  if ($("list").dataset.density !== "compact") return;
  cardTimer = setTimeout(() => {
    if (!row.isConnected || (mobile.matches && isReading())) return;
    // Reuse the standard row's metadata without requesting a detail page.
    const line = row.querySelector(".byline");
    const time = line.querySelector("time").cloneNode(false);
    time.append(icon("clock"),time.title);
    const post = ["jike","x"].includes(item.channel);
    if (post && item.level==="开头") time.append(el("span","warning",item.channel==="x" ? "只存到文章开头" : "仅存摘录"));
    card.classList.toggle("post",post);
    card.classList.remove("scrollable");
    card.style.maxHeight = "";
    const brief = readingBrief(item);
    const title = el("strong","",headlineText(item));
    if ((item.community_title || post) && title.textContent!==item.title) {
      title.append(el("span","card-summary",item.title));
    } else if (brief) {
      title.append(el("span","card-summary",brief.summary_zh || item.official?.note));
      time.append(" · "+brief.model+" 提炼");
    } else if (language.value!=="original" && item.zh_title) time.append(" · 本机翻译");
    if (!item.community_title && language.value==="both" && (brief || item.zh_title)) {
      const original = item.category!==undefined ? item.raw_preview ?? item.preview : item.title;
      if (original) title.append(el("span","parallel-title",original));
    }
    card.replaceChildren(line.querySelector(".source-info").cloneNode(true),
      line.querySelector(".badge").cloneNode(true),title,time);
    const bounds = row.getBoundingClientRect();
    const anchor = x ?? bounds.left + 48;
    const width = Math.min(post && item.title.length>100 ? 560 : 420, bounds.width - 24);
    const left = Math.max(bounds.left+12, Math.min(anchor-width/2, bounds.right-width-12));
    card.style.width = width+"px";
    card.style.left = left+"px";
    card.style.setProperty("--tip",Math.max(20,Math.min(width-20,anchor-left))+"px");
    card.hidden = false;
    const height = card.offsetHeight;
    const above = innerHeight-bounds.bottom < height+22 && bounds.top > innerHeight-bounds.bottom;
    card.classList.toggle("above",above);
    const room = Math.floor((above ? bounds.top : innerHeight-bounds.bottom) - 22);
    if (height > room) {
      card.classList.add("scrollable");
      card.style.maxHeight = room+"px";
    }
    card.style.top = (above ? bounds.top-card.offsetHeight-10 : bounds.bottom+10)+"px";
  }, 180);
}
card.onpointerleave = hideCard;
window.addEventListener("resize",hideCard);
window.addEventListener("blur",hideCard);
function reviewWarning(item) {
  if (item.readme_reviewed===false) return "待复核 README";
  if (item.body_reviewed===false) {
    if (item.has_body ?? item.body_at) return "待复核正文";
    if (item.reading==="正文未取得") return "正文未取得 · "+item.body_problem;
    return item.body_problem ? "待补正文 · "+item.body_problem : "待补正文";
  }
  return "";
}
function renderRow(item, i) {
  const {title,summary,parallel} = displayText(item);
  const longPost = item.channel==="jike" && title.length>110;
  const open = action(longPost ? "open-post" : "story","",() => selectItem(i));
  const row = longPost ? el("div","story long-post") : open;
  if (longPost) row.append(open);
  row.dataset.id = item.id;
  // A tier shows whole introductions. Mixed feeds and raw listings keep the ordinary rows.
  const tiered = !!data.tiers && state.tab==="screened";
  if (tiered) row.dataset.tier = item.official?.decision || item.news_decision || "";
  const line = el("span","byline");
  const name = shortName(item);
  const source = el("span","source-info");
  source.append(mark(name,item.channel),el("span","name",name));
  if (tiered && item.official) source.append(el("span","sections",item.official.sections.join("、")));
  const headline = el("strong","headline",title);
  if (longPost) {
    // Untitled posts can be several screens long. Keep the complete text accessible in place.
    const start = Array.from(title).slice(0,100).join("");
    const lead = (start.match(/^.{45,}[。！？；，、\n]/s)?.[0] || start).trimEnd();
    const text = el("span","",lead+"…");
    const toggle = action("toggle-post","展开全文",() => {
      hideCard();
      const expanded = toggle.getAttribute("aria-expanded")!=="true";
      text.textContent = expanded ? title : lead+"…";
      toggle.setAttribute("aria-expanded",String(expanded));
      toggle.textContent = expanded ? "收起" : "展开全文";
      if (!expanded) row.scrollIntoView({block:"nearest"});
    });
    toggle.setAttribute("aria-expanded","false");
    toggle.onpointerenter = hideCard;
    headline.replaceChildren(text,toggle);
  }
  headline.title = item.title;
  // Outside the tiers, a person's own verdict on an article outranks its screening.
  const tag = item.news_decision ? tierBadge(item.news_decision) :
    item.official && (tiered || ["","V"].includes(item.label)) ? tierBadge(item.official.decision) :
    item.label ? badge(item.label,item.unverified) : el("span","badge",item.state);
  const time = el("time","",item.collected_day ? item.collected_day.slice(5).replace("-","/") : "入库日期未知");
  if (item.collected_day) {
    time.dateTime = item.seen;
    time.append(el("span","clock"," "+displayTime(item.seen).slice(-5)));
  }
  if (tiered) {
    const dated = item.basis==="发表";
    time.dateTime = dated ? item.published : item.seen;
    time.textContent = shortDay(time.dateTime)+(dated ? " 发布" : " 采到");
  }
  time.title = "首次入库 "+(displayTime(item.seen) || "未知")+" · "+sourceTime(item);
  line.append(source,headline,tag,time);
  const preview = el("span","preview");
  if (item.post) preview.append(el("small","",item.post));
  if ((item.readme_reviewed || item.body_reviewed) && item.initial_label!==item.label)
    preview.append(el("small","","初筛"+data.names[item.initial_label]+" → "+data.names[item.label]));
  else if (item.initial_category && item.category && item.initial_category!==item.category)
    preview.append(el("small","",item.initial_category+" → "+item.category));
  if (reviewWarning(item)) preview.append(el("small","warning",reviewWarning(item)));
  else if (item.more && !item.official && !item.unverified)
    preview.append(el("small","warning",item.news_decision ? "需补读" : "需补材料"));
  if (summary && item.brief) {
    preview.append(el("span","excerpt compact-title",title),el("span","excerpt brief-line",summary));
  } else if (summary) preview.append(el("span","excerpt",summary));
  else {
    preview.append(el("span","excerpt fallback",title));
    preview.append(Object.keys(item.heat).length ? metrics(item.heat,true) :
      el("span","format",item.level==="标题" ? "仅标题" : item.level));
  }
  open.setAttribute("aria-label",[name,title,tag.textContent,time.title,summary,parallel].filter(Boolean).join("，"));
  row.onpointerenter = row.onpointermove = e => {
    if (longPost && (e.target.closest(".toggle-post") || row.querySelector(".toggle-post[aria-expanded=true]"))) return;
    if (e.pointerType==="mouse" && (e.type==="pointerenter" || card.hidden)) previewCard(row,item,e.clientX);
  };
  row.onpointerleave = e => { if (!card.contains(e.relatedTarget)) hideCard(); };
  open.onblur = hideCard;
  open.onfocus = () => {
    if (open.matches(":focus-visible") && !isReading()) previewCard(row,item);
  };
  row.append(line,preview);
  if (parallel) {
    row.classList.add("parallel");
    row.append(el("span","original-line",parallel));
  }
  return row;
}
function emptyFeed() {
  const clear = ["清除筛选条件",clearConditions];
  if (!data.has_db) return empty("还没有采集库","运行 ./news gather 后刷新本地数据。");
  if (state.q || state.start || state.level || state.more || state.briefs || state.readme || state.review || (state.tab==="raw" && state.state))
    return empty("没有匹配的消息","试试其他关键词或放宽筛选条件。",clear);
  if (!data.total) return empty("暂时没有原始数据","还没有采集到这个信源的内容。");
  if (data.tiers) return empty("这一档没有文章","可以换一档，或查看这个范围内的原始数据。",["查看原始数据",()=>tab("raw")]);
  if (!data.judged) return empty("暂无筛选结果","该范围有 "+count(data.total)+" 条原始记录，目前没有生效的判断。",
    ["查看原始数据",()=>tab("raw")]);
  return empty("没有这个标签的结果","可以查看此范围内的其他判断。",["查看全部标签",()=>{label="all"; load();}]);
}

function renderList(start) {
  const list = $("list");
  if (!start) {
    list.replaceChildren();
    list.scrollTop = 0;
  }
  $("load-more")?.remove();
  if (!rows.length) {
    list.append(data.papers ? emptyPapers() : data.events ? emptyEvents() : emptyFeed());
    return;
  }
  const draw = data.papers ? paperRow : data.events ? eventRow : renderRow;
  list.append(...rows.slice(start).map((row,i)=>draw(row,i+start)));
  if (rows.length < data.matched) {
    const more = action("more","加载更多 · "+count(rows.length)+" / "+count(data.matched),()=>loadMore());
    more.id = "load-more";
    list.append(more);
  } else {
    list.append(el("div","end","共 "+count(data.matched)+" 条"));
  }
}

let currentUrl = "";
// What the screening concluded from the title and lead, or from the page, with the exact text it relied on.
function screeningBox(s) {
  const box = el("section","analysis screening");
  const head = el("div","box-title");
  head.append(icon("spark"),"初筛判断",el("small","muted",s.basis==="原文" ? "读过原文" : s.lead ? "只依据标题和导语" : "只依据标题"));
  box.append(head,el("p","summary",s.reason),el("blockquote","",s.quote));
  if (s.check_points.length) {
    const list = el("ul");
    list.append(...s.check_points.map(question=>el("li","",question)));
    box.append(el("strong","","读原文时要核对"),list);
  }
  box.append(el("div","muted provenance",[s.model,s.prompt_version,displayTime(s.created_at)].join(" · ")));
  return box;
}
// An X entry post by post. What other people wrote stays visibly apart from the author's own words.
function postText(text) {
  const node = el("div","post-copy");
  for (const part of text.split(/(https?:\/\/[^\s<>"，。；）】]+)/g)) node.append(validLink(part) ? link(part,part) : part);
  return node;
}
function otherPost(title, post) {
  const box = el("blockquote","other-post"), a = link(title+" @"+post.author,post.url);
  a.append(icon("external"));
  box.append(a,postText(post.text));
  return box;
}
function postThread(item) {
  const {posts, parent} = item.post, {fields} = item;
  const thread = el("div","thread");
  if (parent) thread.append(otherPost(fields.continues ? "接着自己更早的帖子" : "回复",parent));
  else if (fields.reply_url && validLink(fields.reply_url)) thread.append(link("回复 @"+fields.reply_to+"，原帖没有存下",fields.reply_url));
  posts.forEach((post,i) => {
    const one = el("section");
    if (posts.length>1) one.append(link((i+1)+" / "+posts.length+" · "+displayTime(post.published),post.url));
    // Some posts are nothing but the address of what they quote.
    const bare = post.quoted.some(quoted => /^https:\S+$/.test(post.text) && post.text.split("/").pop()===quoted.url.split("/").pop());
    if (!bare) one.append(postText(post.text));
    one.append(...post.quoted.map(quoted => otherPost("引用",quoted)));
    thread.append(one);
  });
  if (fields.quoted_url && !fields.quoted_author && validLink(fields.quoted_url))
    thread.append(link("引用的帖子已不可用",fields.quoted_url));
  if (fields.media) thread.append(el("p","muted","带 "+fields.media+" 张图片或视频，请到原帖查看。"));
  // Addresses in the text can be clicked there. List only those behind an article or a link card.
  const shown = posts.map(post=>post.text).join("\n");
  const repos = (fields.references || []).filter(r=>validLink(r.url));
  const hidden = (fields.links || []).filter(url=>validLink(url) && !shown.includes(url) && !repos.some(r=>r.url===url));
  for (const [title,rows] of [["GitHub",repos.map(r=>link(r.repo+" · "+r.kind,r.url))],["其他链接",hidden.map(url=>link(url,url))]]) {
    if (!rows.length) continue;
    const list = el("ul","links");
    list.append(...rows.map(a=>{const li = el("li"); li.append(a); return li;}));
    thread.append(el("h2","",title),list);
  }
  return thread;
}
function renderCollection() {
  const box = $("collection"), info = data.collection;
  box.hidden = !info;
  if (!info) return;
  box.replaceChildren(el("span","",["上次采集 "+displayTime(info.at),info.text].filter(Boolean).join(" · ")));
  if (!info.problems.length) return;
  const more = el("details"), toggle = el("summary","warning",info.problems.length+" 个账号没读全");
  toggle.append(icon("down"));
  more.append(toggle,...info.problems.map(row=>el("p","",row.name+"："+row.note)));
  box.append(more);
}
function renderReading(item) {
  openDetail = item;
  if (item.paper) return mountReading(paperArticle(item), item);
  if (item.members) return mountReading(eventArticle(item), item);
  const title = headlineText(item);
  const {review, screening} = item;
  const article = el("article");
  const name = shortName(item);
  const origin = el("div","origin");
  const bio = el("div","bio");
  const active = nodes.get(item.feed);
  const source = action("origin-name",name,() => {
    closeDetail();
    selectSource(item.feed);
  });
  source.title = "查看此信源的消息";
  const category = nodes.get(active.parent)?.title;
  const detail = screening ? screening.sections.join("、") : item.channel === "official" ? active.title : category;
  bio.append(source);
  if (detail && detail!==name) bio.append(el("span","muted"," · "+detail));
  const sourceKind = item.body_kind || (item.readme_at ? "README" : item.brief?.kind);
  const meta = el("div","meta",sourceTime(item));
  meta.title = "首次入库 "+(displayTime(item.seen) || "未知");
  bio.append(meta);
  origin.append(mark(name,item.channel),bio);
  const post = item.channel==="jike", posts = item.channel==="x" && item.post?.posts.length;
  const kind = sourceKind || (post && item.level==="开头" ? "仅存摘录" : item.level==="标题" ? "仅标题" : item.level);
  origin.append(screening ? tierBadge(screening.decision) : el("span","kind",kind));
  const brief = readingBrief(item);
  const titled = item.community_title && title!==item.title;
  // A post has no headline of its own. Once it gets a Chinese one, its text moves below.
  const headed = titled || brief || posts && title!==item.title;
  article.append(origin,posts && !headed ? postThread(item) : post && !headed ? el("div","post-text",title) : el("h1","",title));
  if (item.fields.gone) article.append(el("p","warning","原帖后来读不到了，可能已被删除。这里是当时存下的文字。"));
  if (item.fields.problem) article.append(el("p","warning","没有读全："+item.fields.problem+"。"));
  if (titled && !post) article.append(el("div","parallel-title",item.title));
  if (item.body_at) {
    meta.append(" · 正文读取于 "+displayTime(item.body_at));
    if (item.body_source!==item.url && item.body_source!==item.discussion && validLink(item.body_source))
      article.append(link("查看补采来源",item.body_source));
  }
  if (screening) {
    article.classList.add("screened");
    if (title!==item.title) {
      const original = el("p","original-title"), a = link(item.title,item.url);
      a.append(icon("external"));
      original.append(a);
      article.append(original);
    }
    if (brief) {
      article.append(screening.summary ? el("p","brief-copy",screening.summary) :
        el("p","muted",screening.decision==="待核对" ? (screening.basis==="原文" ? "读过原文" : "现有信息不足")+"，还不能判断值不值得关注，所以没有写介绍。" :
          "这条没有入选，所以没有写介绍。"));
      if (screening.significance) article.append(el("h2","","对谁有用"),el("p","brief-copy",screening.significance));
    }
    article.append(screeningBox(screening));
  } else if (brief) {
    meta.append(" · "+brief.model+" 提炼");
    if (item.category===undefined) {
      // A title written with the judgment has its summary in the box below.
      if (![review?.what,review?.reason].includes(brief.summary_zh)) article.append(el("p","brief-copy",brief.summary_zh));
      if (!titled && !((post || posts) && item.body)) article.append(el("div","brief-original",item.title));
    }
  } else {
    if (!titled && !posts && language.value==="both" && item.zh_title) article.append(el("div","parallel-title",item.title));
    if (!titled && language.value!=="original" && item.zh_title) meta.append(" · 标题已译");
  }
  if (item.discussion && validLink(item.discussion)) {
    const a = link("查看讨论",item.discussion);
    a.append(icon("external"));
    article.append(a);
  }
  const stat = metrics(item.fields);
  if (stat.childElementCount) article.append(stat);
  if (item.chrome || item.news_review) {
    const read = item.news_review;
    const box = el("section","analysis");
    const head = el("div","box-title",read ? "新闻复核" : "Chrome 补采");
    if (read) head.append(tierBadge(read.decision));
    box.append(head);
    if (read?.summary) box.append(el("p","brief-copy",read.summary));
    if (read?.analysis) box.append(el("div","body-copy",read.analysis));
    const check = read || item.chrome;
    if (check.access) box.append(el("p","muted",[read ? "" : "抽读",check.access,check.evidence].filter(Boolean).join(" · ")));
    if (item.chrome) {
      const sources = el("div","muted provenance","发现入口");
      for (const [name,url] of item.chrome.sources) {
        if (validLink(url)) sources.append(" · ",link(name,url));
      }
      box.append(sources);
    }
    article.append(box);
  }
  if (review) {
    const rule = review.source==="rule";
    const box = el("section","analysis");
    const head = el("div","box-title");
    head.append(icon("spark"),review.decision || item.news_review ? "新闻初筛" : item.body_reviewed ? "正文复核" : item.readme_reviewed ? "README 复核" : review.source==="human" ? "人工判断" : rule ? "规则预筛":"AI 判断",
                review.decision ? tierBadge(review.decision) : badge(review.label,item.unverified));
    if (review.role) head.append(el("small","muted",review.role));
    if (item.category) head.append(el("small","muted",item.category));
    if (review.whole) head.append(el("small","muted","读完全文"));
    if (item.reading==="读全文定案") head.append(el("small","muted","读完主帖全文"));
    if (reviewWarning(item)) head.append(el("small","warning",reviewWarning(item)));
    if (review.need_more && item.more && !reviewWarning(item) && !item.unverified)
      head.append(el("small","warning",review.decision ? "需补读" : "需补材料"));
    box.append(head);
    if (item.reading==="正文未取得")
      box.append(el("p","warning","正文没取到："+[item.body_problem,item.body_problem_detail].filter(Boolean).join("，")+"。先沿用初筛结果。"));
    if (item.unverified) box.append(el("p","warning","读完现有材料仍看不出，留给人核实。"));
    if (review.stale) box.append(el("p","warning","判断后素材已变化"+(item.state==="待重判" ? "，等待重新判断。" : "。")));
    if (review.what) box.append(el("p","summary",review.what));
    if (rule || !review.what) box.append(el("p","summary",review.reason));
    const more = el("details");
    more.open = state.tab === "screened";
    const toggle = el("summary");
    toggle.append("判断依据"+(review.facts.length ? " · "+review.facts.length+" 条事实" : ""),icon("down"));
    more.append(toggle);
    if (!rule && review.what) more.append(el("p","",review.reason));
    // The sentence a whole-article reading rests its verdict on.
    if (review.quote) more.append(el("blockquote","",review.quote));
    if (review.check_points?.length) {
      more.append(el("b","",item.more ? "补读问题" : "初筛时的补读问题"));
      for (const question of review.check_points) more.append(el("p","",question));
    }
    if (review.subjects.length) more.append(el("p","subjects",review.subjects.join(" · ")));
    for (const fact of review.facts) {
      if ((!item.body_reviewed && item.category===undefined) || fact.fact!==review.what)
        more.append(el("b","",fact.fact));
      more.append(el("blockquote","",fact.quote));
    }
    for (const url of review.points_to.filter(validLink)) {
      const a = link((item.body_reviewed ? "材料来源 · " : "一手出处 · ")+new URL(url).hostname,url);
      a.append(icon("external"));
      more.append(a);
    }
    if (item.initial_review) {
      const first = item.initial_review;
      const prior = item.initial_category ? " · "+item.initial_category : "";
      const current = item.category ? " · "+item.category : "";
      more.append(el("div","muted provenance","初筛"+data.names[first.label]+prior+" → 复核"+data.names[review.label]+current),
                  el("p","",first.reason));
    }
    more.append(el("div","muted provenance",[review.judge,"标准 v"+review.standard,displayTime(review.judged_at)].join(" · ")));
    box.append(more);
    article.append(box);
  } else if (!screening) {
    const note = el("div","pending");
    note.append(icon("clock"),item.state);
    if (item.note) note.append(" · "+item.note);
    article.append(note);
  }
  if (item.description) article.append(el("h2","","原始简介"),el("div","body-copy",item.description));
  const translated = !item.readme_at && !brief && language.value!=="original" && item.zh_preview;
  if (translated) {
    article.append(el("h2","",item.level==="导语" || item.has_lead ? "中文导语 · 本机翻译" : "开头节选 · 本机翻译"),
                   el("div","body-copy",translated));
  }
  const fullLead = item.level==="导语" && item.body.trim().replace(/\s+/g," ")===item.preview;
  if (language.value==="both" && item.has_lead && item.preview && !fullLead && !item.body.includes(item.preview)) {
    article.append(el("h2","","原始导语"),el("div","body-copy",item.preview));
  }
  if (posts) {
    if (headed) article.append(el("h2","","原帖"),postThread(item));
  } else if (screening?.lead) {
    article.append(el("h2","","原始导语"),el("div","body-copy",screening.lead));
  } else if (item.body && (item.body!==item.title || (post && headed)) && !(translated && fullLead && language.value==="zh")) {
    const titles = {"全文":"原始正文","导语":"原始导语","开头":"正文片段"};
    article.append(el("h2","",sourceKind || titles[item.level] || "原始内容"));
    if (item.readme_at) article.append(el("p","muted","补采于 "+displayTime(item.readme_at)));
    const body = el("div","body-copy");
    const lines = item.body.split(/\n+/).filter(s=>s.trim());
    for (const line of lines) {
      const p = el("p");
      // Only make explicitly saved http(s) links clickable. Never interpret article HTML.
      if (item.readme_at || item.body_at) p.textContent = line;
      else for (const part of line.split(/(https?:\/\/[^\s<>"，。；）】]+)/g)) {
        p.append(validLink(part) ? link(part,part) : part);
      }
      body.append(p);
    }
    article.append(body);
  } else if (item.level==="标题") {
    article.append(el("p","muted missing","本地仅收录了标题，可前往原文查看完整内容。"));
  }
  if (item.fields.grok) {
    const {title:pick,what,why,unseen_links:unseen} = item.fields.grok;
    article.append(el("h2","","Grok 搜索时的推荐"),el("p","muted","只作提示，没有核实："+pick+"。"+what+" "+why));
    if (unseen.length) article.append(el("p","warning","它另外给了 "+unseen.length+" 个链接，帖子里没有，出处没能核实："+unseen.join("、")));
  }
  const through = {fxtwitter:"经 FxTwitter 采集",grok:"经 Grok 采集，正文待核对"}[item.fields.entry];
  article.append(el("footer","",["首次入库 · "+displayTime(item.seen),through,
    item.fields.read_at && "互动数读取于 "+displayTime(item.fields.read_at)].filter(Boolean).join(" · ")));
  mountReading(article, item);
}
function mountReading(article, item) {
  if (typeof eventBar!=="undefined") eventBar(article,item);
  $("reading").replaceChildren(article);
  $("reading").scrollTop = 0;
  currentUrl = validLink(item.url) ? item.url : "";
  $("copy").disabled = !currentUrl;
  $("original").hidden = !currentUrl;
  if (currentUrl) $("original").href=currentUrl;
}

function isReading() {
  return document.body.classList.contains("reading-open");
}
function syncMobile() {
  const reading = mobile.matches && isReading();
  const navigating = document.body.classList.contains("nav-open");
  document.querySelector("main").inert = reading || navigating;
  $("detail").inert = navigating;
  document.querySelector(".top").inert = reading;
}
mobile.onchange = syncMobile;
function closeDetail() {
  const returnFocus = $("detail").contains(document.activeElement);
  itemRequest?.abort();
  $("reading").removeAttribute("aria-busy");
  document.body.classList.remove("reading-open");
  syncMobile();
  if (paperSource(state.source) && highlighted) {
    const rect = highlighted.getBoundingClientRect(), list = $("list").getBoundingClientRect();
    if (rect.bottom<=list.top || rect.top>=list.bottom) highlighted.scrollIntoView({block:"nearest"});
  }
  if (returnFocus) (highlighted?.querySelector(".open-post") || highlighted)?.focus({preventScroll:true});
}
function highlight(i) {
  index = i;
  highlighted?.removeAttribute("aria-current");
  highlighted = rows[i] && $("list").children[i];
  highlighted?.setAttribute("aria-current","true");
}
function selectItem(i, navigate=false) {
  hideCard();
  const item = rows[i];
  if (!item) return;
  itemRequest?.abort();
  if (typeof eventReturn!=="undefined") eventReturn = null;
  openDetail = null;
  highlight(i);
  document.body.classList.add("reading-open");
  syncMobile();
  if (paperSource(state.source)) $("paper-back").focus({preventScroll:true});
  else if (mobile.matches) $("back").focus({preventScroll:true});
  else if (navigate && document.activeElement.closest(".story"))
    (highlighted.querySelector(".open-post") || highlighted).focus({preventScroll:true});
  if (!mobile.matches && !paperSource(state.source)) highlighted.scrollIntoView({block:"nearest"});
  $("prev").disabled = i <= 0;
  $("next").disabled = i+1>=data.matched;
  $("position").textContent = count(i+1)+" / "+ count(data.matched);
  $("original").hidden = true;
  $("original").removeAttribute("href");
  currentUrl = "";
  $("copy").disabled = true;
  $("reading").replaceChildren(el("div","end","正在读取详情…"));
  $("reading").setAttribute("aria-busy","true");
  itemRequest = new AbortController();
  const {signal} = itemRequest;
  get("/api/item", {id:item.id}, signal).then(detail => {
    if (!signal.aborted) renderReading(detail);
  }).catch(err => {
    if (!signal.aborted) $("reading").replaceChildren(empty("详情加载失败",err.message,["重试",()=>selectItem(i)]));
  }).finally(()=>{ if (!signal.aborted) $("reading").removeAttribute("aria-busy"); });
}

async function get(url, params, signal) {
  const response = await fetch(url+"?"+new URLSearchParams(params),{signal});
  if (!response.ok) throw Error(await response.text());
  return response.json();
}
async function request(refresh=false, offset=0) {
  const params = paperSource(state.source)
    ? {source:state.source, tab:state.tab, q:state.q, paper_day:paperOptions.day, paper_type:paperOptions.kind}
    : {...state};
  Object.assign(params, {offset, label, refresh:refresh?"1":""});
  if (state.tab==="events" && typeof eventOptions!=="undefined") params.related = eventOptions.related;
  return get("/api/feed", params, feedRequest.signal);
}
async function loadMore(advance=false) {
  if (loading || rows.length >= data.matched) return;
  loading = true;
  const start = rows.length;
  const {signal} = feedRequest;
  try {
    const page = await request(false,start);
    if (signal.aborted) return;
    if (data.matched !== page.matched) return load();
    rows.push(...page.items);
    renderList(start);
    if (advance) selectItem(start,true);
  } catch (err) {
    if (!signal.aborted) toast(err.message);
  } finally {
    if (!signal.aborted) loading = false;
  }
}
async function load(refresh=false) {
  document.body.classList.toggle("paper-mode",paperSource(state.source));
  $("paper-back").hidden = !paperSource(state.source);
  updatePeriod();
  hideCard();
  clearTimeout(delay);
  feedRequest?.abort();
  itemRequest?.abort();
  feedRequest = new AbortController();
  const {signal} = feedRequest;
  const current = rows[index]?.id;
  loading = true;
  $("refresh").disabled = true;
  $("list").setAttribute("aria-busy","true");
  try {
    const result = await request(refresh);
    if (signal.aborted) return;
    data = result;
    // The server resolves "auto". A reader started before the tiers existed opens the raw tab.
    if (data.papers) state.tab = data.papers.tab;
    else state.tab = data.tab || (state.tab==="screened" ? "screened" : "raw");
    if (state.tab==="events" && !data.events) state.tab = "raw";
    document.body.classList.toggle("tier-mode",!!data.tiers);
    nodes = new Map(data.tree.map(n=>[n.key,n]));
    if (state.source && !nodes.has(state.source)) {
      return selectSource("");
    }
    expandedSources = sourceParents(state.source);
    rows = data.items;
    renderSources();
    renderTools();
    renderCollection();
    saveView();
    renderList(0);
    const keep = rows.findIndex(row=>row.id===current);
    if (keep >= 0 && isReading()) selectItem(keep,true);
    else {
      highlight(keep);
      closeDetail();
    }
    if (data.brief_error) toast("AI 提炼缓存读取失败，可查看已有译文或原文");
    else if (data.cache_error) toast("本机翻译缓存读取失败");
    else if (refresh) toast("已重新读取本地数据");
  } catch (err) {
    if (signal.aborted) return;
    rows = [];
    $("list").replaceChildren(empty("列表加载失败",err.message,["重新加载",()=>load(true)]));
    highlight(-1);
    closeDetail();
    $("latest").textContent = "读取失败";
  } finally {
    if (!signal.aborted) {
      loading = false;
      $("refresh").disabled = false;
      $("list").removeAttribute("aria-busy");
    }
  }
}

function move(step) {
  if (!rows.length || loading) return;
  const target = index<0 ? firstVisible() : index+step;
  if (target<0 || target>=data.matched) return;
  if (target===rows.length) loadMore(true);
  else selectItem(target,true);
}
$("prev").onclick = () => move(-1);
$("next").onclick = () => move(1);
$("back").onclick = closeDetail;
$("paper-back").onclick = closeDetail;
$("refresh").onclick = () => load(true);
$("copy").onclick = async () => {
  try { await navigator.clipboard.writeText(currentUrl); toast("已复制原文链接"); }
  catch { toast("未获得剪贴板权限，请右键复制原文链接"); }
};
function setFont(n) {
  size = Math.max(14, Math.min(22,n));
  $("size").textContent = size+" px";
  $("reading").dataset.size = size;
  $("smaller").disabled = size<=14;
  $("larger").disabled = size>=22;
  localStorage.newsSize = size;
}
// The divider between the list and the reading pane. The list's share of the width is
// kept as a percentage, so it survives a window resize; CSS holds both panes' minimums.
const splitter = $("splitter"), layout = document.querySelector(".layout");
const savedSplit = Number(localStorage.newsSplit);
if (savedSplit>0 && savedSplit<100) document.documentElement.style.setProperty("--split",savedSplit+"%");
function splitRange() {
  const width = layout.clientWidth, low = 36000/width;
  return [low, Math.max(low,100-38000/width), document.querySelector("main").offsetWidth/width*100];
}
function describeSplit() {
  const names = ["aria-valuemin","aria-valuemax","aria-valuenow"];
  splitRange().forEach((value,i) => splitter.setAttribute(names[i],Math.round(value)));
}
function setSplit(share) {
  const [low,high] = splitRange();
  share = Math.max(low,Math.min(high,share)).toFixed(2);
  document.documentElement.style.setProperty("--split",share+"%");
  localStorage.newsSplit = share;
  describeSplit();
}
let grip = 0;
splitter.onpointerdown = e => {
  if (e.button) return;
  hideCard();
  closePopups();
  grip = e.clientX-$("detail").getBoundingClientRect().left;
  splitter.setPointerCapture(e.pointerId);
  document.body.classList.add("resizing");
};
splitter.onpointermove = e => {
  if (!splitter.hasPointerCapture(e.pointerId)) return;
  const box = layout.getBoundingClientRect();
  setSplit((e.clientX-grip-box.left)/box.width*100);
};
splitter.onlostpointercapture = () => document.body.classList.remove("resizing");
splitter.ondblclick = () => {
  document.documentElement.style.removeProperty("--split");
  localStorage.removeItem("newsSplit");
  describeSplit();
};
splitter.onfocus = describeSplit;
splitter.onkeydown = e => {
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  const [low,high,now] = splitRange();
  const to = {ArrowLeft:now-2, ArrowRight:now+2, Home:low, End:high}[e.key];
  if (to===undefined) return;
  e.preventDefault();
  setSplit(to);
};
$("smaller").onclick = () => setFont(size-1);
$("larger").onclick = () => setFont(size+1);
function theme(dark) {
  document.documentElement.classList.toggle("dark",dark);
  $("theme").replaceChildren(icon(dark?"sun":"moon"));
  $("theme").title = dark ? "切换浅色模式":"切换深色模式";
  $("theme").setAttribute("aria-label",$("theme").title);
}
$("theme").onclick = () => {
  const dark = !document.documentElement.classList.contains("dark");
  theme(dark);
  localStorage.newsTheme = dark ? "dark" : "light";
};
if (!/Mac|iPhone|iPad/.test(navigator.platform)) $("shortcut").textContent="Ctrl K";
document.addEventListener("keydown", e => {
  if (e.isComposing) return;
  if (document.body.classList.contains("nav-open") && !e.metaKey && !e.ctrlKey && !e.altKey) {
    if (e.key==="Escape" && $("source-q").value) {
      e.preventDefault();
      return $("cancel-find").click();
    }
    if (e.key==="/" && !e.target.closest("input[type=search]")) {
      e.preventDefault();
      return $("source-q").focus();
    }
    if (e.target===$("source-q") && e.key==="ArrowDown") {
      e.preventDefault();
      const nav = $("sources");
      return (nav.querySelector(".match") || nav.querySelector(".choose"))?.focus();
    }
    if (e.target.matches(".choose") && ["ArrowDown","ArrowUp"].includes(e.key)) {
      e.preventDefault();
      const choices = [...$("sources").querySelectorAll(".choose")];
      const next = choices.indexOf(e.target)+(e.key==="ArrowDown" ? 1 : -1);
      return (next<0 ? $("source-q") : choices[next])?.focus();
    }
  }
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase()==="k") {
    e.preventDefault();
    closeMenu();
    $("query").select();
    return;
  }
  if (e.key==="Escape") {
    hideCard();
    if (document.querySelector(".popup:not([hidden])")) closePopups();
    else if (document.body.classList.contains("nav-open")) closeMenu();
    else if (e.target.closest("input,select")) e.target.blur();
    else closeDetail();
    return;
  }
  if (e.target.closest("input,select,textarea") || e.metaKey || e.ctrlKey || e.altKey ||
      document.body.classList.contains("nav-open")) return;
  if (["j","k","ArrowDown","ArrowUp"].includes(e.key) && data) {
    e.preventDefault();
    move(["k","ArrowUp"].includes(e.key) ? -1:1);
  }
});
$("list").onscroll = () => {
  hideCard();
  const l = $("list");
  if (!loading && l.scrollTop+l.clientHeight>l.scrollHeight-160) loadMore();
};
theme(localStorage.newsTheme==="dark");
setFont(size);
// A copied link defines the whole filter set and must not overwrite the home view.
// Reloading a home tab keeps its preferences even after we put its filters in the URL.
const initial = new URLSearchParams(location.search);
const homeView = !initial.size || history.state?.readerHome===true;
const viewKey = homeView ? "newsView" : "newsLinkedView";
function saveView() {
  const {source,tab,level,state:status,more,briefs,readme,review,order,start,end,q} = state;
  const nonempty = $("nonempty").checked;
  const params = new URLSearchParams();
  if (source) params.set("source",source);
  params.set("tab",tab);
  if (paperSource(source)) {
    if (paperOptions.day) params.set("paper_day",paperOptions.day);
    if (paperOptions.kind && tab==="screened") params.set("paper_type",paperOptions.kind);
  } else if (period==="custom") {
    if (start===end) params.set("date",start);
    else {
      params.set("start",start);
      params.set("end",end);
    }
  } else params.set("days",period || "all");
  if (tab==="screened" && label) params.set("label",label);
  if (!paperSource(source)) {
    if (tab==="screened" && readme) params.set("readme",readme);
    if (tab==="screened" && review) params.set("review",review);
    if (tab==="raw" && status) params.set("state",status);
    for (const [key,value] of Object.entries({level,more,briefs})) {
      if (value) params.set(key,value);
    }
    if (order!=="smart") params.set("order",order);
  }
  if (q) params.set("q",q);
  if (nonempty) params.set("nonempty","1");
  const search = "?"+params.toString().replaceAll("%40","@");
  if (location.search!==search)
    history.replaceState({readerHome:homeView},"",search+location.hash);
  // Search terms travel with a shared URL, never with the saved home preferences.
  try {
    const prefs = homeView ? {source,tab,level,status,more,briefs,order,readme,review,density,period,nonempty,
      ...(period==="custom" ? {start,end} : {})} : {density};
    localStorage.setItem(viewKey,JSON.stringify(prefs));
  } catch { /* Reading still works if storage is full. */ }
}
function restoreView() {
  let saved;
  try { saved = JSON.parse(localStorage.getItem(viewKey)); } catch { /* use defaults */ }
  if (!saved || typeof saved!=="object") saved = {};
  if (initial.size) {
    const params = Object.fromEntries(initial);
    const allDates = params.briefs==="1" || params.source==="@github";
    const days = params.days ?? (allDates ? "all" : "1");
    saved = {...params,density:saved.density,status:params.state,nonempty:params.nonempty==="1",
      period:days==="all" ? "" : days};
    if (params.date || (params.start && params.end)) {
      saved.period = "custom";
      saved.start = params.date || params.start;
      saved.end = params.date || params.end;
    }
    state.q = $("query").value = (params.q || "").trim();
    if (params.tab==="screened") label = params.label || "";
  }
  state.source = typeof saved.source==="string" ? saved.source : "";
  if (paperSource(state.source)) {
    paperOptions.day = saved.paper_day || "";
    paperOptions.kind = ["A","B","C"].includes(saved.paper_type) ? saved.paper_type : "";
    if (!saved.tab) state.tab = "auto";
  }
  if ((officialSource(state.source) || newsSource(state.source)) && !saved.tab && !saved.briefs) state.tab = "auto";
  $("nonempty").checked = saved.nonempty===true;
  if (saved.tab==="screened" || saved.tab==="events") state.tab = saved.tab;
  for (const tab of Object.keys(density)) {
    const mode = saved.density?.[tab];
    if (mode==="compact" || mode==="standard") density[tab] = mode;
  }
  for (const [id,value] of [["sort",saved.order],["level",saved.level],["state",saved.status]]) {
    if ([...$(id).options].some(option=>option.value===value)) $(id).value = value;
  }
  state.order = $("sort").value;
  $("sort-label").textContent = $("sort").selectedOptions[0].textContent;
  state.level = $("level").value;
  if (state.tab==="screened" && githubSource(state.source) &&
      [...$("readme").options].some(o=>o.value===saved.readme))
    state.readme = $("readme").value = saved.readme;
  if (state.tab==="screened" && communitySource(state.source) &&
      [...$("review").options].some(o=>o.value===saved.review))
    state.review = $("review").value = saved.review;
  state.state = $("state").value;
  $("needs").checked = saved.more==="1";
  $("briefs").checked = saved.briefs==="1";
  state.more = $("needs").checked ? "1" : "";
  state.briefs = $("briefs").checked ? "1" : "";
  period = presets.has(saved.period) ? saved.period : "1";
  if (saved.period==="custom") {
    $("start").value = saved.start;
    $("end").value = saved.end;
    if ($("start").value && $("end").value && $("start").value<=$("end").value) {
      period = "custom";
      setRange($("start").value,$("end").value,"自定义日期");
    }
  }
}
restoreView();
$("list").append(el("div","end","正在读取本地消息…"));
load();
