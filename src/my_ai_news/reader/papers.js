"use strict";
// The paper view shares the reader's navigation, search, keyboard shortcuts and pagination.
const paperKinds = {A:"学术", B:"实用", C:"资讯"};
const paperOptions = {day:"", kind:""};

function paperSelect(name, values, active, select) {
  const menu = el("select","paper-select");
  menu.setAttribute("aria-label",name);
  for (const [key, title] of values) menu.add(new Option(title,key));
  menu.value = active;
  menu.onchange = () => {select(menu.value); load();};
  return menu;
}

function paperTools() {
  const {days, day, types} = data.papers;
  const raw = state.tab==="raw";
  label = raw ? "" : data.label;
  const head = el("div","paper-head");
  head.append(el("strong","","每日论文"));
  const dates = days.map(d=>[d,d+" 上榜"]);
  if (days.length) dates.push(["all","全部上榜日"]);
  if (day && day!=="all" && !days.includes(day)) dates.unshift([day,day+" 未采集"]);
  if (dates.length) head.append(paperSelect("HF 上榜日",dates,day,d=>{
    paperOptions.day = d;
    if (!raw && label==="selected") state.tab = "auto";
  }));
  head.append(el("span","paper-note","Hugging Face Daily Papers"));
  const filters = el("div","paper-filters");
  filters.setAttribute("aria-label","论文分档");
  const choices = [["selected","推荐"],["重点关注"],["普通收录"],["待核对"],["略过"],["","全部论文"]];
  for (const [key,title=key] of choices) {
    const button = action("",title,()=>{
      state.tab = key ? "screened" : "raw";
      label = key;
      paperOptions.kind = "";
      load();
    });
    button.setAttribute("aria-pressed",key===label);
    button.append(el("span","",count(key ? data.labels[key] : data.total)));
    filters.append(button);
  }
  if (!raw) {
    const values = [["","全部价值类型"],...Object.entries(paperKinds).map(([key,title])=>
      [key,key+" · "+title+" "+count(types[key])])];
    filters.append(paperSelect("论文价值类型",values,paperOptions.kind,k=>{paperOptions.kind=k;}));
  }
  $("paper-tools").replaceChildren(head, filters);
}

function emptyPapers() {
  if (!data.has_db || !data.papers.days.length)
    return empty("还没有论文","使用 ./news gather --channel papers 采集 HF 每日论文后刷新。");
  if (!data.total && !state.q)
    return empty("该上榜日没有论文","可以从上方选择已采集的其他日期。");
  if (state.q && !data.total)
    return empty("没有匹配的论文","可搜索原标题、中文标题、机构和摘要。",["清空搜索",()=>{
      state.q = $("query").value = "";
      load();
    }]);
  const hint = data.judged ? "可以换一个分档或查看全部论文。" : "原始数据已保存，本期还没有有效的摘要初筛结果。";
  return empty("这个范围暂无结果",hint,["查看全部论文",()=>{
    state.tab = "raw";
    paperOptions.kind = label = "";
    load();
  }]);
}

function paperFlags(p) {
  const flags = el("span","paper-flags");
  const top = p.decision==="重点关注";
  const text = p.decision || (p.has_abstract ? "待初筛" : "缺摘要");
  flags.append(el("span",top ? "paper-priority" : "",top ? "★ "+text : text));
  for (const key of p.types) flags.append(el("span","paper-kind",paperKinds[key]));
  return flags;
}

function paperMeta(item, links=false) {
  const p = item.paper, meta = el("div","paper-meta");
  const org = el("span","paper-org","机构 ");
  org.title = "HF 标记的机构，不一定涵盖全部作者单位";
  org.append(el("strong","",p.organization || "未提供"));
  const votes = "HF 赞 "+(p.votes==null ? "—" : count(p.votes));
  const stars = "GitHub ☆ "+(p.stars==null ? "—" : count(p.stars));
  meta.append(org,links ? link(votes,item.url) : el("span","",votes));
  if (!p.repo) meta.append(el("span","","未提供仓库"));
  else meta.append(links ? link(stars,"https://github.com/"+p.repo) : el("span","",stars));
  if (links) meta.append(link("arXiv","https://arxiv.org/abs/"+p.id));
  return meta;
}

function paperRow(item,i) {
  const p = item.paper;
  const row = action("paper-row","",()=>selectItem(i));
  row.dataset.id = item.id;
  const top = el("div","paper-start");
  top.append(paperFlags(p));
  const status = p.analyzed ? "AI 解读" : p.decision==="重点关注" ? "待解读" : "";
  const date = data.papers.day==="all" ? p.listed+" 上榜" : "";
  top.append(el("span",p.analyzed ? "paper-ready" : "",[date,status].filter(Boolean).join(" · ")));
  const {title,summary,parallel} = displayText(item);
  row.append(top,el("strong","paper-title",title));
  if (parallel) row.append(el("span","paper-english",parallel));
  if (summary) row.append(el("span","paper-summary",summary));
  row.append(paperMeta(item));
  return row;
}

function paperSection(target, heading, lines) {
  const values = Array.isArray(lines) ? lines : [lines];
  if (!values.length || !values[0]) return;
  if (heading) target.append(el("h2","",heading));
  for (const value of values) target.append(el("p","",value));
}

function paperReading(body,v) {
  body.append(el("p","paper-intro",v.takeaway));
  paperSection(body,"",v.background);
  paperSection(body,"研究方法与创新",v.innovation);
  body.append(el("h2","","研究发现"));
  for (const [i,fact] of v.findings.entries()) {
    const para = el("p","",fact.finding);
    const quote = el("blockquote","",fact.quote);
    quote.id = "paper-quote-"+i;
    quote.hidden = true;
    const toggle = action("paper-evidence","查看原句",()=>{
      quote.hidden = !quote.hidden;
      toggle.textContent = quote.hidden ? "查看原句" : "收起原句";
      toggle.setAttribute("aria-expanded",!quote.hidden);
    });
    toggle.setAttribute("aria-expanded","false");
    toggle.setAttribute("aria-controls",quote.id);
    para.append(toggle);
    body.append(para,quote);
  }
  paperSection(body,"这些发现意味着什么",v.implications);
  if (v.applications.length) body.append(el("h2","","实际应用"));
  for (const app of v.applications) {
    const line = el("p");
    const tested = app.basis==="论文实验支持";
    line.append(el("span",tested ? "paper-basis tested" : "paper-basis",app.basis),
                el("strong","",app.audience)," · ",app.scenario);
    body.append(line,el("p","",app.insight));
  }
  paperSection(body,"研究局限",v.limitations);
  paperSection(body,"还有哪些问题需要验证",v.open_questions);
}

function paperScreening(body,s) {
  body.append(el("p","paper-intro",s.summary));
  paperSection(body,"初筛理由",s.reason);
  paperSection(body,"研究意义",s.significance);
  body.append(el("h2","","判断依据"),el("blockquote","",s.quote));
  paperSection(body,"需要核对的问题",s.check_points);
}

function paperArticle(item) {
  const {paper:p,screening:s,analysis:v} = item;
  const article = el("article","paper-article");
  const head = el("div","paper-start");
  head.append(paperFlags(p),el("span","",item.published+" 发表　·　"+p.listed+" 上榜"));
  const title = language.value==="original" ? item.title : s?.title_zh || item.zh_title || item.title;
  article.append(head,el("h1","",title));
  if (title!==item.title) article.append(el("p","paper-english",item.title));
  article.append(paperMeta(item,true));
  const nav = el("div","paper-nav");
  const body = el("section","paper-text");
  article.append(nav,body);
  const tabs = new Map();
  if (v) tabs.set("reading","AI 解读");
  if (s) tabs.set("screen",v ? "初筛依据" : "初筛结果");
  tabs.set("abstract","原始摘要");
  const note = el("span","paper-note");

  function show(panel) {
    body.replaceChildren();
    for (const btn of nav.querySelectorAll("button")) btn.setAttribute("aria-pressed",btn.dataset.panel===panel);
    let result;
    if (panel==="reading") {
      result = v;
      note.textContent = "仅依据原始摘要";
      paperReading(body,v);
    } else if (panel==="screen") {
      result = s;
      note.textContent = !v && s.decision==="重点关注" ? "待解读" : "仅依据原始摘要";
      paperScreening(body,s);
    } else {
      note.textContent = "HF 上榜日快照";
      if (item.fields.authors?.length) body.append(el("p","paper-authors",item.fields.authors.join(", ")));
      body.append(el("p","paper-abstract",item.body || "本次采集没有保存原始摘要，可通过上方链接阅读原文。"));
    }
    const footer = el("footer");
    if (result) {
      const source = result.source==="human" ? "人工修正" : result.model;
      const credits = [source,result.prompt_version,result.created_at.slice(0,10)];
      if (result.summary_version) credits.push("介绍 " + result.summary_version);
      footer.append(el("span","",credits.join(" · ")),
                    action("paper-evidence","查看原始摘要",()=>show("abstract")));
    } else footer.append("Hugging Face Daily Papers · "+p.id);
    body.append(footer);
    $("reading").scrollTop = 0;
  }
  for (const [key,text] of tabs) {
    const btn = action("",text,()=>show(key));
    btn.dataset.panel = key;
    nav.append(btn);
  }
  nav.append(note);
  show(language.value==="original" ? "abstract" : tabs.keys().next().value);
  return article;
}
