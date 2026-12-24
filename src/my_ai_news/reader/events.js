"use strict";
// Events of the second pass. The list, search, period, paging and keys are the reader's own.
const eventOptions = {related: localStorage.newsRelated==="flat" ? "flat" : "fold"};
// The event a source was opened from, so the reader can go back to it.
let eventReturn = null;

function eventPill(text, kind) {
  const pill = el("span","badge event-pill",text);
  pill.dataset.kind = kind;
  return pill;
}

// A company's site has several sections, and an event often has more than one of them.
function eventOrigin(m) {
  return m.channel==="official" ? m.origin.replace(/（主发布渠道）$/,"") : shortName(m);
}

function eventTools() {
  const info = data.events, flat = eventOptions.related==="flat";
  const note = el("span","event-note",count(info.items)+" 条入选消息归成 "+count(data.matched)+" 行，其中 "+
    count(info.several)+" 个事件有多个出处");
  const fold = action("event-fold",flat ? "收起关联事件" : "展开关联事件",() => {
    eventOptions.related = localStorage.newsRelated = flat ? "fold" : "flat";
    load();
  });
  fold.title = "关联事件是对另一件事的评测、评论、后续、衍生或预告。它们不并入那件事，默认收在它下面。";
  fold.setAttribute("aria-pressed",flat);
  const parts = [note,fold];
  if (info.waiting) {
    const waiting = el("span","event-note warning",count(info.waiting)+" 条还没合并，运行 ./news events run --client claude 或 codex");
    parts.splice(1,0,waiting);
  }
  $("event-tools").replaceChildren(...parts);
}

function emptyEvents() {
  if (!data.has_db) return empty("还没有采集库","运行 ./news gather 后刷新本地数据。");
  if (state.q || state.start)
    return empty("没有匹配的事件","试试其他关键词，或放宽日期范围。",["清除筛选条件",clearConditions]);
  return empty("这个范围还没有入选的消息","事件由各渠道初筛入选的消息合成。可以先查看原始数据。",["查看原始数据",()=>tab("raw")]);
}

function eventRow(item, i) {
  const row = action("story event"+(item.nested ? " nested" : ""),"",() => selectItem(i));
  row.dataset.id = item.id;
  const line = el("span","byline");
  const name = shortName(item);
  const source = el("span","source-info");
  source.append(mark(name,item.channel),el("span","name",name));
  const headline = el("strong","headline",item.title);
  const tags = el("span","event-tags");
  if (item.parent && item.relation) tags.append(eventPill(item.relation,"relation"));
  if (item.top) tags.append(eventPill("★ 重点","top"));
  if (item.count>1) tags.append(eventPill(item.count+" 个出处","several"));
  const time = el("time","",item.collected_day ? item.collected_day.slice(5).replace("-","/") : "入库日期未知");
  if (item.collected_day) time.dateTime = item.seen;
  time.title = "最早一个出处的首次入库时间 "+(displayTime(item.seen) || "未知");
  line.append(source,headline,tags,time);
  const preview = el("span","preview");
  if (item.count>1) preview.append(el("small","",item.places.join(" · ")));
  if (item.shown && !item.nested && eventOptions.related!=="flat") preview.append(el("small","near","相关 "+item.shown));
  if (item.pending) preview.append(el("small","warning","未合并"));
  preview.append(el("span","excerpt",item.summary || item.title));
  row.setAttribute("aria-label",[name,item.title,item.count>1 ? item.count+" 个出处" : "",item.summary].filter(Boolean).join("，"));
  row.append(line,preview);
  return row;
}

function openEvent(id) {
  itemRequest?.abort();
  itemRequest = new AbortController();
  const {signal} = itemRequest;
  document.body.classList.add("reading-open");
  syncMobile();
  eventReturn = null;
  get("/api/item",{id},signal).then(detail => {
    if (!signal.aborted) renderReading(detail);
  }).catch(err => { if (!signal.aborted) toast(err.message); });
}

function openMember(id, event) {
  itemRequest?.abort();
  itemRequest = new AbortController();
  const {signal} = itemRequest;
  get("/api/item",{id},signal).then(detail => {
    if (signal.aborted) return;
    eventReturn = event;
    renderReading(detail);
  }).catch(err => { if (!signal.aborted) toast(err.message); });
}

// Called for every detail the reader mounts. A source opened from an event gets a way back,
// and an item read on its own shows the event it belongs to.
function eventBar(article, item) {
  if (item.members) return;
  if (eventReturn) {
    const event = eventReturn;
    const back = action("event-back","",() => { eventReturn = null; renderReading(event); });
    back.append(icon("left"),el("span","","返回事件："+event.title));
    article.prepend(back);
    return;
  }
  const event = item.event;
  if (!event || typeof event!=="object") return;
  const text = event.count>1 ? "同一事件有 "+event.count+" 个出处" : event.relation ? "这是另一件事的"+event.relation : "有相关事件";
  const bar = action("event-link","",() => openEvent(event.id));
  bar.append(icon("layers"),el("span","",text+" · "+event.title),icon("right"));
  article.querySelector(".origin")?.after(bar);
}

function eventArticle(v) {
  const article = el("article","event-article");
  const head = el("div","origin");
  const bio = el("div","bio");
  bio.append(el("span","origin-name",v.count>1 ? v.count+" 个出处" : "单一出处"));
  if (v.count>1) bio.append(el("span","muted"," · "+v.places.join("、")));
  const meta = el("div","meta","最早入库 "+(displayTime(v.seen) || "未知"));
  bio.append(meta);
  head.append(mark("事","events"),bio);
  if (v.top) head.append(eventPill("★ 重点","top"));
  article.append(head,el("h1","",v.title));
  if (v.above) {
    const up = action("event-link","",() => openEvent(v.above.id));
    up.append(icon("layers"),el("span","","这是对另一件事的"+v.relation+" · "+v.above.title),icon("right"));
    article.append(up);
  }
  if (v.summary) article.append(el("p","event-summary",v.summary));
  const note = v.pending ? "这条消息还没有和其他消息比对过。运行 ./news events run 后会归入事件。" :
    v.made==="model" ? "标题和概括由模型综合下列出处写成，细节以各出处为准。" :
    v.count>1 ? "这些出处指向同一个原文，标题和概括取自主出处。" : "";
  if (note) article.append(el("p","event-made muted",note));
  const list = el("section","event-sources");
  list.append(el("h2","",v.count>1 ? "全部出处" : "出处"));
  v.members.forEach((m,n) => {
    const box = el("div","event-source");
    const top = el("div","event-source-head");
    const name = eventOrigin(m);
    top.append(mark(name,m.channel),el("span","name",name));
    if (n===0 && v.count>1) top.append(eventPill("主出处","lead"));
    if (m.role) top.append(eventPill(m.role,"role"));
    if (m.top) top.append(eventPill("★ 重点关注","top"));
    top.append(el("time","",sourceTime(m)));
    const title = action("event-source-title",m.title,() => openMember(m.id,v));
    title.title = "查看这个出处的详情";
    box.append(top,title);
    if (m.adds) box.append(el("p","event-adds","补充："+m.adds));
    const links = el("div","event-links");
    links.append(link("原文",m.url));
    if (m.discussion) links.append(link("讨论",m.discussion));
    if (Object.keys(m.heat).length) links.append(metrics(m.heat,true));
    box.append(links);
    list.append(box);
  });
  article.append(list);
  if (v.near.length) {
    const near = el("section","event-near");
    near.append(el("h2","","相关事件"));
    for (const other of v.near) {
      const row = action("event-near-row","",() => openEvent(other.id));
      row.append(eventPill(other.relation,"relation"),el("span","event-near-title",other.title));
      if (other.count>1) row.append(el("small","muted",other.count+" 个出处"));
      near.append(row);
    }
    article.append(near);
  }
  return article;
}
