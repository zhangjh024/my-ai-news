// Shared by the reader and the overview. Feed text and upstream URLs are untrusted.
export const $ = id => document.getElementById(id);
export const count = n => (n ?? 0).toLocaleString("zh-CN");
export const phone = matchMedia("(max-width: 979px)");
export const svgNS = "http://www.w3.org/2000/svg";

export function el(tag, cls, ...children) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.append(...children.flat().filter(c => c !== undefined && c !== null && c !== false));
  return node;
}
export function svgElement(tag, attrs) {
  const node = document.createElementNS(svgNS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}
export function icon(name) {
  const img = svgElement("svg", {
    class: name.startsWith("b-") ? "brandIcon" : "ico",
    viewBox: "0 0 24 24",
    "aria-hidden": "true",
  });
  img.append(svgElement("use", { href: "/icons.svg#" + name }));
  return img;
}
export function nameControl(node, title) {
  node.setAttribute("aria-label", title);
  node.title = title;
}
export function button(cls, children, click, label = "") {
  const node = el("button", cls, children);
  node.type = "button";
  if (label) nameControl(node, label);
  node.addEventListener("click", click);
  return node;
}
export function readerURL(params = {}) {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") q.set(key, value);
  }
  return "/" + (q.size ? "?" + q.toString().replaceAll("%40", "@") : "");
}
export function externalURL(value) {
  if (typeof value !== "string") return "";
  try {
    const u = new URL(value);
    if ((u.protocol === "https:" || u.protocol === "http:") && u.hostname && !u.username && !u.password)
      return u.href;
  } catch {}
  return "";
}
export function external(title, value, cls = "sourceLink") {
  const href = externalURL(value);
  if (!href) return null;
  const a = el("a", cls, title, icon("arrow-up-right"));
  a.href = href;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}
export function internal(children, href, cls) {
  const a = el("a", cls, children);
  a.href = href;
  return a;
}

// Poll a local file marker only while visible. A newer write during a fetch is
// picked up on the next check because each page carries its own snapshot marker.
export function watchLibrary(check) {
  let busy = false;
  async function poll() {
    if (document.hidden || busy) return;
    busy = true;
    try {
      const { marker } = await request("/api/revision");
      if (!document.hidden) await check(marker, dayAgo());
    } catch {
      // Keep the current reading position through a restart or a transient lock.
    } finally {
      busy = false;
    }
  }
  window.setInterval(poll, 1000);
  document.addEventListener("visibilitychange", poll);
}

export async function request(route, params = {}, signal) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== "" && value !== undefined && value !== null) query.set(key, value);
  }
  const url = query.size ? route + "?" + query.toString() : route;
  let res;
  try {
    res = await fetch(url, { signal, cache: "no-store" });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new Error("无法连接本地阅读服务，请确认 ./news web 正在运行。");
  }
  if (!res.ok) throw new Error((await res.text()).slice(0, 220) || "本地数据读取失败");
  return res.json();
}
export function failure(err) {
  return err instanceof TypeError ? "这条记录的格式无法显示。" : err.message;
}
export function empty(title, note, ...actions) {
  return el("div", "empty", icon("inbox"), el("strong", "", title), note && el("p", "", note), ...actions);
}

// The v2 in the key dates from when this reader ran beside an older one. It stays, so saved preferences survive.
export function getPref(key, initial) {
  try {
    const raw = localStorage.getItem("my-ai-news:v2:" + key);
    return raw ? (JSON.parse(raw) ?? initial) : initial;
  } catch {
    return initial;
  }
}
export function setPref(key, value) {
  try {
    localStorage.setItem("my-ai-news:v2:" + key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}
export function dayAgo(n = 0) {
  const now = new Date();
  const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - n);
  return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join(
    "-"
  );
}
export function displayTime(value, short = false) {
  if (!value) return "";
  // A calendar date without a timezone is a source date, never local midnight.
  if (/^\d{4}-\d\d-\d\d$/.test(value)) return short ? value.slice(5).replace("-", "/") : value;
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return String(value);
  const pad = x => String(x).padStart(2, "0");
  const datePart = [date.getFullYear(), pad(date.getMonth() + 1), pad(date.getDate())].join("-");
  const time = pad(date.getHours()) + ":" + pad(date.getMinutes());
  if (short) return datePart === dayAgo() ? time : datePart.slice(5).replace("-", "/");
  return datePart + " " + time;
}
export function publication(item) {
  if (item.channel === "producthunt") {
    // The importer knows the Pacific leaderboard day. The product may have launched much earlier.
    const day = item.event === true ? item.published : item.day || item.published;
    if (!day) return "";
    const rank = item.heat?.rank;
    const label = item.event === true && item.count > 1 ? "主出处上榜" : "上榜";
    return label + " " + day + (Number.isInteger(rank) && rank > 0 ? " · 第 " + rank + " 名" : "");
  }
  const parts = [];
  if (item.published) parts.push((item.basis === "发帖" ? "发帖" : "发布") + " " + displayTime(item.published));
  if (item.day && ["上榜", "观察"].includes(item.basis)) parts.push(item.basis + " " + item.day);
  return parts.join(" · ");
}
export function seenTime(item) {
  const seen = item.late_at || item.added_seen || item.seen;
  const t = el("time", "", displayTime(seen, true) || "日期未知");
  if (seen) t.dateTime = seen;
  if (item.late_at) t.prepend("入选 ");
  t.title = [
    item.late_at && "最早可查入选 " + displayTime(item.late_at),
    item.added_seen && "新增出处入库 " + displayTime(item.added_seen),
    (item.event === true ? "最早入库 " : "首次入库 ") + (displayTime(item.seen) || "未知"),
    publication(item),
  ]
    .filter(Boolean)
    .join("\n");
  return t;
}

export function groupIcon(key) {
  const groups = {
    "@official": "globe",
    "@news": "newspaper",
    "@wechat": "b-wechat",
    "@community": "messages-square",
    "@code": "code-xml",
    "@github": "b-github",
    "@papers": "flask-conical",
    "@x": "b-x",
    "@reddit": "b-reddit",
    "@jike": "message-circle",
  };
  return icon(groups[key] || "folder-open");
}
export function groupTitle(key, title) {
  return key === "@code" ? "GitHub / HF" : title;
}
export function shortName(item) {
  const full = item.origin || item.feed || "未知信源";
  if (item.channel === "official") return full.split(" · ")[0];
  return full.replace(/^(公众号|新闻|即刻(?:摘录)?) · /, "").replace(/ · @\S+$/, "");
}
export function logo(item) {
  const name = shortName(item);
  const marks = {
    github: "github",
    wechat: "wechat",
    x: "x",
    reddit: "reddit",
    v2ex: "v2ex",
    producthunt: "producthunt",
    papers: "huggingface",
    "hf-blog": "huggingface",
    models: "huggingface",
  };
  let symbol = marks[item.channel];
  if (!symbol && item.channel === "official") {
    if (/Anthropic|Claude/i.test(name)) symbol = "claude";
    else if (/^OpenAI/.test(name)) symbol = "openai";
    else if (/^Mistral/.test(name)) symbol = "mistralai";
    else if (/^Google|DeepMind/.test(name)) symbol = "googlecolor";
    else if (/^Meta/.test(name)) symbol = "meta";
  }
  if (item.channel === "news" && name === "Reuters") symbol = "reuters";
  if (item.channel === "forum" && name.startsWith("Google")) symbol = "googlegemini";
  if (symbol) {
    const node = el("span", "brandlogo " + symbol, icon("b-" + symbol));
    node.setAttribute("aria-hidden", "true");
    return node;
  }
  const label = { hn: "Y", linuxdo: "L", jike: "即" }[item.channel] || Array.from(name)[0].toUpperCase();
  const node = el("span", "brandlogo initial", label);
  node.dataset.channel = item.channel;
  node.setAttribute("aria-hidden", "true");
  return node;
}
export function sourceName(item) {
  const name = el("span", "sourceName ellipsis", shortName(item));
  name.title = item.origin || name.textContent;
  return name;
}
export function repositoryName(item, title) {
  if (item.channel !== "github") return null;
  // The project review writes a purpose as the headline, leaving the name to the reader.
  const repo = item.event === true ? item.repository : item.original || item.title;
  if (!repo || !repo.includes("/") || title.toLowerCase().includes(repo.toLowerCase())) return null;
  return el("span", "repository", repo);
}
export function titleText(item, lang = "zh") {
  if (item.event === true || lang === "original") return item.title;
  return item.community_title || item.brief?.title_zh || item.zh_title || item.title;
}
export function description(item, tab, lang) {
  if (item.event === true) return item.summary;
  const raw = item.raw_preview ?? item.preview;
  if (lang === "original") return raw;
  if (tab === "screened" && !item.official && !item.paper) return item.preview;
  return item.brief?.summary_zh || item.official?.note || item.zh_preview || raw;
}

let timer;
export function toast(message) {
  $("notice").textContent = message;
  $("notice").classList.add("visible");
  clearTimeout(timer);
  timer = setTimeout(() => $("notice").classList.remove("visible"), 2200);
}
export function showDialog(title, content, focus) {
  const box = $("modal");
  $("modalHeading").textContent = title;
  $("modalBody").replaceChildren(content);
  if (!box.open) box.showModal();
  box.scrollTop = 0;
  (focus || box.querySelector("button")).focus({ preventScroll: true });
}
export function dismiss() {
  $("modal").close();
}

export function init() {
  document.querySelectorAll("[data-icon]").forEach(node => node.replaceWith(icon(node.dataset.icon)));
  function theme(dark) {
    document.documentElement.toggleAttribute("data-dark", dark);
    $("theme").replaceChildren(icon(dark ? "sun" : "moon"));
    nameControl($("theme"), dark ? "切换浅色模式" : "切换深色模式");
  }
  theme(getPref("dark", false));
  $("theme").onclick = () => {
    const dark = !document.documentElement.hasAttribute("data-dark");
    theme(dark);
    setPref("dark", dark);
  };
  window.addEventListener("pageshow", () => theme(getPref("dark", false)));
  // Handle outside clicks on engines where dialog.closedBy isn't available.
  for (const dialog of document.querySelectorAll("dialog")) {
    if ("closedBy" in dialog) continue;
    dialog.addEventListener("click", ev => {
      if (ev.target !== dialog) return;
      const r = dialog.getBoundingClientRect();
      if (ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom)
        dialog.close();
    });
  }
}
