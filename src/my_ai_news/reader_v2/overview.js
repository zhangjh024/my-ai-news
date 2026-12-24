import {
  $,
  button,
  count,
  displayTime,
  el,
  empty,
  failure,
  getPref,
  groupIcon,
  groupTitle,
  icon,
  init,
  internal,
  logo,
  readerURL,
  request,
  seenTime,
  showDialog,
  sourceName,
  svgElement,
  titleText,
  toast,
} from "./common.js";

init();
if (location.hash === "#from-reader") {
  let from = false;
  try {
    from = sessionStorage.getItem("my-ai-news:v2:from") === "reader";
    sessionStorage.removeItem("my-ai-news:v2:from");
  } catch {}
  history.replaceState({ from }, "", "/v2/overview");
}
if (history.state?.from && history.length > 1) {
  $("backReading").onclick = ev => {
    if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
    ev.preventDefault();
    history.back();
  };
}

const percent = n => (n * 100).toFixed(1).replace(/\.0$/, "") + "%";
function spark(data) {
  const values = data.map(row => row.raw);
  const high = Math.max(1, ...values);
  const points = values.map((v, i) => [(i * 260) / (values.length - 1), 30 - (26 * v) / high]);
  const stroke = points.map(([x, y], i) => (i ? "L" : "M") + x + " " + y).join(" ");
  const svg = svgElement("svg", { viewBox: "0 0 260 34", preserveAspectRatio: "none", "aria-hidden": "true" });
  const gradient = svgElement("linearGradient", { id: "fade", x1: 0, x2: 0, y1: 0, y2: 1 });
  gradient.append(
    ...[0, 1].map(offset =>
      svgElement("stop", { offset, "stop-color": "currentColor", "stop-opacity": offset ? 0 : 0.24 })
    )
  );
  svg.append(
    gradient,
    svgElement("path", { fill: "url(#fade)", d: stroke + " L260 34 L0 34Z" }),
    svgElement("path", {
      d: stroke,
      fill: "none",
      stroke: "currentColor",
      "stroke-linejoin": "round",
      "stroke-width": 1.8,
      "vector-effect": "non-scaling-stroke",
    }),
    svgElement("circle", {
      cx: 260,
      cy: points.at(-1)[1],
      r: 3,
      stroke: "currentColor",
      fill: "var(--paper)",
      "stroke-width": 1.8,
    })
  );
  return el("div", "plot", svg);
}
function bars(data, events = false) {
  const high = Math.max(1, ...data.map(d => (events ? d.pending + d.ready : d.selected)));
  return el(
    "div",
    events ? "plot dashed" : "plot",
    data.map((d, i) => {
      const value = events ? d.ready : d.selected;
      const b = el("b");
      b.style.height = percent(value / high);
      const cell = el("i", "", b);
      cell.style.setProperty("--delay", i * 12 + "ms");
      if (events) cell.style.height = percent((d.ready + d.pending) / high);
      if (events && value) b.style.height = percent(value / (d.ready + d.pending));
      cell.title =
        d.day +
        " · " +
        (events ? "已整理 " + count(d.ready) + "，待合并 " + count(d.pending) : "入选 " + count(value));
      return cell;
    })
  );
}
function dots(value) {
  return el(
    "div",
    "plot dotted",
    Array.from({ length: 100 }, (_, n) => el("b", n < Math.round(100 * value) ? "" : "faint"))
  );
}
function metric(name, symbol, value, caption, plot, params, hint) {
  const text = el(
    "div",
    "metricText",
    el("div", "label", name),
    el("div", "number", el("strong", "", count(value)), el("small", caption.includes("+") ? "gain" : "", caption))
  );
  const title = el("div", "metricTitle", el("div", "pict", icon(symbol)), text);
  const card = internal([title, plot], readerURL({ days: "1", ...params }), "metric");
  card.title = hint;
  plot.setAttribute("aria-hidden", "true");
  return card;
}
function metrics(history) {
  const t = history.at(-1),
    y = history.at(-2);
  const change = t.raw - y.raw;
  const rate = t.judged ? t.selected / t.judged : 0;
  const progress = t.raw ? t.judged / t.raw : 0;
  $("metrics").replaceChildren(
    metric(
      "今日新增",
      "inbox",
      t.raw,
      change ? "较昨日 " + (change > 0 ? "+" : "") + count(change) : "与昨日持平",
      spark(history),
      { tab: "raw" },
      "近 14 天首次入库的原始材料数，点击查看今天的原始数据"
    ),
    metric(
      "入选消息",
      "star",
      t.selected,
      t.judged ? "入选率 " + percent(rate) : "尚无判断",
      bars(history),
      { tab: "screened" },
      "近 14 天入选数，入选率按有效判断计算"
    ),
    metric(
      "有效判断",
      "circle-check",
      t.judged,
      t.raw ? "占新增 " + percent(progress) : "尚无新增",
      dots(progress),
      { tab: "screened", label: "all" },
      "去重后仍然有效的判断，点击查看全部标签"
    ),
    metric(
      "已整理事件",
      "layers",
      t.ready,
      t.pending ? count(t.pending) + " 条待合并" : count(t.multiple) + " 个多出处",
      bars(history, true),
      { tab: "events", event_kind: "ready", related: "flat" },
      "近 14 天已整理事件（深色）和待合并消息（浅色），按最早入库日统计"
    )
  );
  $("metrics").setAttribute("aria-busy", "false");
}
function groupBy(values, key) {
  const groups = new Map();
  for (const value of values) {
    const k = key(value);
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(value);
  }
  return groups;
}
function showIssues({ issues, warnings }) {
  const body = el(
    "div",
    "issueList",
    el("p", "muted", "按本机时间列出今天仍未完成的采集。同一信源按查询日期分别核对，刷新只会重读本地记录。")
  );
  const statuses = { error: "采集失败", partial: "部分采集", paused: "补采暂停" };
  for (const warning of warnings) body.append(el("div", "issue", warning));
  if (!issues.length) body.append(el("p", "", "未发现今天的未完成记录。未运行的信源没有采集状态。"));
  for (const [paused, part] of groupBy(issues, r => r.status === "paused")) {
    body.append(el("h3", "", paused ? "媒体栏目补采" : "未完整采集的信源"));
    for (const [feed, records] of groupBy(part, r => r.feed)) {
      const row = records[0];
      const section = el("div", "issue");
      const state = records.find(r => r.status === "error") || row;
      section.append(
        el(
          "div",
          "rowline",
          el("strong", "ellipsis", row.title),
          el("span", "tag", statuses[state.status] || "未完成")
        )
      );
      if (paused) {
        const sections = records.map(r => r.section);
        section.append(el("p", "", count(sections.length) + " 个栏目尚未完成 · " + sections.join("、")));
      } else {
        for (const r of records)
          section.append(
            el(
              "p",
              "",
              [r.day && "查询日 " + r.day, r.note || statuses[r.status] || "未完成"].filter(Boolean).join(" · ")
            )
          );
      }
      section.append(
        el(
          "div",
          "issueFooter",
          "最近记录 " + displayTime(row.observed, true),
          internal(
            ["查看已入库", icon("arrow-right")],
            readerURL({ source: feed, tab: "raw", days: "all" }),
            "more"
          )
        )
      );
      body.append(section);
    }
  }
  showDialog("今日采集记录", body);
}
function alerts(data) {
  const { issues, warnings } = data;
  const siteCount = part => new Set(part.map(r => r.feed)).size;
  const paused = issues.filter(r => r.status === "paused");
  const partial = issues.filter(r => r.status !== "paused");
  const parts = [];
  if (partial.length) parts.push(count(siteCount(partial)) + " 个信源采集不完整");
  if (paused.length) parts.push(count(siteCount(paused)) + " 家媒体有 " + count(paused.length) + " 个栏目补采暂停");
  parts.push(...warnings);
  $("status").hidden = false;
  $("status").onclick = () => showIssues(data);
  $("warning").replaceChildren();
  if (parts.length)
    $("warning").append(
      button(
        "warningBox",
        [
          icon("triangle-alert"),
          el("strong", "", parts[0]),
          parts.length > 1 && el("span", "explain", parts.slice(1).join(" · ")),
          el("span", "actions", "查看详情", icon("chevron-right")),
        ],
        () => showIssues(data)
      )
    );
}
function selected(data) {
  const today = data.history.at(-1);
  const language = getPref("language", "zh");
  $("priorityCount").textContent = count(today.selected);
  $("allSelected").hidden = !today.selected;
  $("priority").replaceChildren(
    ...data.items.map(item => {
      const title = titleText(item, language);
      const row = el("span", "meta", logo(item), sourceName(item), seenTime(item));
      const a = internal(
        [row, el("span", "priorityTitle", title)],
        readerURL({ tab: "screened", days: 1, id: item.id }),
        "priorityLink"
      );
      a.title = title;
      return el("li", "", a);
    })
  );
  if (!today.selected)
    $("priority").append(
      el(
        "li",
        "",
        empty(
          "今天尚无入选消息",
          "有效判断完成后，入选内容会出现在这里。",
          internal("浏览原始数据", readerURL({ tab: "raw", days: 1 }), "button")
        )
      )
    );
  const sources = [...data.sources].sort((a, b) => b.count - a.count || b.raw - a.raw);
  const high = Math.max(1, ...sources.map(s => s.raw));
  const dist = $("distribution");
  dist.replaceChildren(
    ...sources.map(({ key, name, count: n, raw }) => {
      const value = el("i"),
        track = el("span", "track", value);
      value.style.width = percent(raw ? n / raw : 0);
      const bar = el("span", "totalTrack", track);
      track.style.width = percent(raw / high);
      const label = el("span", "distName", groupIcon(key), el("span", "ellipsis", groupTitle(key, name)));
      const totals = el("span", "distCount", el("strong", "", count(n)), " / " + count(raw));
      const kids = [label, bar, totals, icon("chevron-right")];
      const row = raw
        ? internal(kids, readerURL({ source: key, tab: n ? "screened" : "raw", days: 1 }), "distRow")
        : el("div", "distRow quiet", kids);
      row.title = name + " · 入选 " + count(n) + " 条，新增 " + count(raw) + " 条";
      return row;
    })
  );
  const more = el("div", "eventLinks");
  for (const [kind, n, title] of [
    ["pending", today.pending, "条待合并"],
    ["multiple", today.multiple, "个多出处事件"],
  ]) {
    if (n)
      more.append(
        internal(
          [count(n) + " " + title, icon("arrow-right")],
          readerURL({ days: 1, tab: "events", event_kind: kind, related: "flat" }),
          "more"
        )
      );
  }
  if (more.childElementCount) dist.append(more);
}
async function update(refresh = false) {
  $("refresh").classList.add("busy");
  $("refresh").disabled = true;
  const state = $("dailyState"),
    details = document.querySelector(".overviewDetails");
  try {
    const data = await request("/api/v2/overview", refresh ? { refresh: 1 } : {});
    const date = new Date(data.history.at(-1).day + "T12:00:00");
    $("dateline").textContent = date.toLocaleDateString("zh-CN", {
      month: "long",
      day: "numeric",
      weekday: "long",
    });
    $("lastSeen").textContent = data.latest ? "最新入库 " + displayTime(data.latest) : "";
    state.hidden = data.has_db;
    details.hidden = $("metrics").hidden = !data.has_db;
    $("warning").replaceChildren();
    $("status").hidden = !data.has_db;
    if (!data.has_db) {
      state.replaceChildren(empty("暂无采集记录", "本机数据入库后，刷新即可查看。"));
      return;
    }
    metrics(data.history);
    selected(data);
    alerts(data);
    if (refresh) toast("已刷新本地数据");
  } catch (err) {
    state.hidden = false;
    state.replaceChildren(
      empty(
        "概览读取失败",
        failure(err),
        button("button", "重试", () => update(true))
      )
    );
    details.hidden = $("status").hidden = $("metrics").hidden = true;
    $("warning").replaceChildren();
  } finally {
    $("refresh").classList.remove("busy");
    $("refresh").disabled = false;
  }
}
$("refresh").onclick = () => update(true);
update();
