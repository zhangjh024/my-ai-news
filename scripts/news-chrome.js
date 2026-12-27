// Pass this function to the current agent's Chrome tool on a listing page.
// Only rendered links, their cards and visible time labels. No navigation or network.
(section = location.pathname) => {
  const sites = {
    "www.bloomberg.com": ["bloomberg", /^\/(?:news|opinion|features|graphics)\/.*20\d\d[-/]/],
    "www.reuters.com": ["reuters", /-20\d\d-\d\d-\d\d\/?$/],
    "www.wsj.com": ["wsj", /(?:-[a-z0-9]{8}|\/[0-9a-f-]{36})\/?$/i],
    "www.ft.com": ["ft", /^\/content\/[0-9a-f-]{25,}\/?$/i],
    "www.nytimes.com": ["nyt", /^\/(?:(?:athletic\/\d+\/)?20\d\d\/\d\d\/\d\d\/.+|video\/.+\.html|interactive\/20\d\d\/\d\d\/\d\d\/(?:[a-z0-9_-]+\/)+[a-z0-9_-]+\.html)$/],
    "www.washingtonpost.com": ["wapo", /\/20\d\d\/\d\d\/\d\d\/.+/]
  };
  const rule = sites[location.hostname];
  if (!rule) throw Error("请打开媒体本站的栏目或日期档案");
  const [site, pattern] = rule;
  const visible = e => !!e?.getClientRects().length && getComputedStyle(e).visibility === "visible"
    && !e.closest("nav, header, footer, [hidden]") && getComputedStyle(e).opacity !== "0"
    && (!e.closest("[aria-hidden=true]") ||
      // WSJ hides the second link to the same story from screen readers. Only accept
      // a visibly rendered standfirst, never a hidden link as a new headline.
      (site === "wsj" && e.matches('p[data-testid="flexcard-text"]')
        && e.closest("[aria-hidden=true]").parentElement.innerText.includes(e.innerText)
        && getComputedStyle(e.closest("[aria-hidden=true]")).opacity !== "0"));
  const text = e => visible(e) ? e.innerText?.replace(/\s+/g, " ").trim() || "" : "";
  const isArticle = a => a.origin === location.origin && pattern.test(a.pathname);
  const entries = new Map();
  const dated = location.pathname.match(/^\/(?:news\/archive|sitemap)\/(20\d\d\/\d\d\/\d\d)\/?$/);
  const asof = new Date();
  function stamp(card) {
    const time = [...card.querySelectorAll("time")].find(visible);
    const value = time?.dateTime?.replace(/([+-]\d\d)(\d\d)$/, "$1:$2");
    if (value && /^\d{4}-\d\d-\d\d(?:T[\d:.]+(?:Z|[+-]\d\d:\d\d))?$/.test(value))
      return {published:value, basis:"listing"};
    let caption = text(time);
    if (!caption && site === "ft") {
      // The FT news feed groups multiple cards under a single dated heading.
      let li = card.closest("li.o-teaser-collection__item");
      if (li?.closest(".js-stream-list")) {
        for (; li && !caption; li = li.previousElementSibling)
          caption = text(li.querySelector(".stream-card__date time"));
      }
    }
    const absolute = (caption || (site === "wapo" ? text(card) : "")).match(
      /\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2},? 20\d\d\b/i);
    if (absolute) {
      const day = Date.parse(absolute[0]+" UTC");
      if (Number.isFinite(day)) return {published:new Date(day).toISOString().slice(0,10), basis:"listing"};
    }
    if (dated) return {published:dated[1].replaceAll("/", "-"), basis:"archive"};
    const rel = caption.match(/^(\d+)\s*(hr|hour|min|minute)s? ago$/i);
    if (rel) {
      const unit = /^h/i.test(rel[2]) ? 3600000 : 60000;
      const timeZone = {ft:"Europe/London", reuters:"UTC"}[site] || "America/New_York";
      const date = new Intl.DateTimeFormat("sv-SE",{timeZone,day:"2-digit",month:"2-digit",year:"numeric"});
      const day = offset => date.format(asof - (Number(rel[1])+offset)*unit);
      if (day(1) === day(-1)) return {published:day(0), basis:"relative", marker:caption};
    }
    return {};
  }
  for (const link of document.links) {
    if (!isArticle(link) || text(link).length < 7) continue;
    let card = link;
    for (let i=0; i<6; i++) {
      const p = card.parentElement;
      if (!p || !p.innerText || p.innerText.length > 1250 || [...p.querySelectorAll("a[href]")].some(a =>
        isArticle(a) && a.pathname !== link.pathname && text(a))) break;
      card = p;
      if (card.matches("article, li, .o-teaser")) break;
    }
    const lines = link.innerText.split("\n").map(x=>x.trim()).filter(Boolean);
    if (/^(The Big Take|Markets Wrap|Markets Today)$/i.test(lines[0]) && lines.length > 1) lines.shift();
    const heading = link.closest("h1,h2,h3,h4") || link.querySelector("h1,h2,h3,h4");
    const title = text(heading) || lines[0];
    if (!title || /^(?:by\s|photo:|credit:|advertisement$)|\/(?:Getty|Bloomberg|REUTERS)\b/i.test(title)) continue;
    const url = link.origin + link.pathname;
    const score = (heading ? 5 : 0) + (link.closest("p") ? -3 : 0) + Math.min(1,title.length/80);
    const prior = entries.get(url);
    const row = prior?.row || {url,title};
    if (!prior || score > prior.score) row.title = title;
    const leads = [...card.querySelectorAll("p, .o-teaser__standfirst")].map(text).concat(lines.slice(1));
    if (link.closest("p") && title !== row.title) leads.push(title);
    for (const lead of leads) {
      if (lead.length > Math.max(25,row.lead?.length || 0) && lead.length <= 800 &&
          !/^(?:by\s|photo:|credit:|advertisement$)/i.test(lead) &&
          !lead.includes(row.title) && !row.title.includes(lead)) row.lead = lead;
    }
    if (!row.published) Object.assign(row,stamp(card));
    entries.set(url,{row,score:Math.max(score,prior?.score ?? -Infinity)});
  }
  if (!entries.size) throw Error("未找到可见文章，请核对页面或验证状态，不能据此标记完成");
  const source = new URL(location.origin + location.pathname);
  for (const k of ["page","p","offset"]) {
    const v = new URLSearchParams(location.search).get(k);
    if (v && /^\d+$/.test(v)) source.searchParams.set(k,v);
  }
  return {site,section,source:source.href,seen:asof.toISOString(),items:[...entries.values()].map(x=>x.row)};
}
