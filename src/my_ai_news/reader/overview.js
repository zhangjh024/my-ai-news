import {
  $,
  button,
  count,
  dayAgo,
  displayTime,
  el,
  empty,
  failure,
  getPref,
  groupIcon,
  groupTitle,
  icon,
  internal,
  logo,
  readerURL,
  request,
  seenTime,
  setPref,
  showDialog,
  sourceName,
  svgElement,
  titleText,
  toast,
} from "./common.js";
import { papers, validDate } from "./query.js";

const picker = $("overviewDate");
let chosen = ""; // An empty date follows the local calendar across midnight.
export { chosen as overviewDay };
let updateTree, current, lastToday, pending;

export function showOverview(date, onSources) {
  updateTree = onSources;
  chooseDay(date, history.state?.top || 0);
}

export function leaveOverview() {
  pending?.abort();
  current = null;
}

export function refreshOverview(marker, today) {
  if (marker === undefined) return update(true);
  if (!$("refresh").disabled && (current?.marker !== marker || lastToday !== today)) return update(false, true);
}

export function translateOverview() {
  if (current?.has_db) selected(current);
}

export function overviewURL(day = chosen) {
  return day && day !== dayAgo() ? "/overview?date=" + day : "/overview";
}

function chooseDay(value, top = 0) {
  const today = dayAgo();
  if (value && (!validDate(value) || value < picker.min || value > today)) {
    toast("请选择今天或更早的有效日期");
    value = chosen;
  }
  chosen = value && value !== today ? value : "";
  // Keep the reader's original history entry one step back, even after many date changes.
  $("overviewLink").href = overviewURL();
  history.replaceState({ ...history.state, top }, "", $("overviewLink").href);
  update(false, false, top);
}
picker.onchange = () => chooseDay(picker.value || chosen);
picker.onkeydown = event => {
  if (event.key === "Enter" && picker.showPicker) {
    event.preventDefault();
    picker.showPicker();
  }
};
$("prevDay").onclick = () => {
  picker.stepDown();
  chooseDay(picker.value);
};
$("nextDay").onclick = () => {
  picker.stepUp();
  chooseDay(picker.value);
};
$("goToday").onclick = () => chooseDay("");

function showDay(today) {
  const day = chosen || today;
  picker.max = today;
  picker.value = day;
  $("prevDay").disabled = day <= picker.min;
  $("nextDay").disabled = day >= today;
  $("goToday").hidden = !chosen;
  const date = new Date(day + "T12:00:00");
  $("dateline").textContent = date.toLocaleDateString("zh-CN", { dateStyle: "long" }) + " " +
    date.toLocaleDateString("zh-CN", { weekday: "short" });
  document.title = (chosen ? day + " 概览" : "每日概览") + " · My AI News";
  $("metrics").setAttribute("aria-label", chosen ? day + " 数据" : "今日数据");
  $("priorityLabel").textContent = chosen ? "当日入选" : "今日入选";
}

export function dayParams(params) {
  if (!params.tab) params = { ...params, tab: current?.counts[params.source] ? "screened" : "raw" };
  if (papers(params.source)) return { ...params, paper_collected: picker.value };
  return { ...params, ...(chosen ? { date: chosen } : { days: "1" }) };
}
const dayLink = params => readerURL(dayParams(params));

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
  const card = internal([title, plot], dayLink(params), "metric");
  card.title = hint;
  plot.setAttribute("aria-hidden", "true");
  return card;
}
function metrics(history) {
  const t = history.at(-1),
    y = history.at(-2);
  const change = t.raw - y.raw;
  const previous = chosen ? "前一天" : "昨日";
  const range = history[0].day + " 至 " + t.day;
  const rate = t.judged ? t.selected / t.judged : 0;
  const progress = t.raw ? t.judged / t.raw : 0;
  $("metrics").replaceChildren(
    metric(
      chosen ? "当日新增" : "今日新增",
      "inbox",
      t.raw,
      change ? "较" + previous + " " + (change > 0 ? "+" : "") + count(change) : "与" + previous + "持平",
      spark(history),
      { tab: "raw" },
      range + " 的首次入库数，点击查看 " + t.day + " 的原始数据"
    ),
    metric(
      "入选消息",
      "star",
      t.selected,
      t.judged ? "入选率 " + percent(rate) : "尚无判断",
      bars(history),
      { tab: "screened" },
      range + " 的入选数，入选率按有效判断计算"
    ),
    metric(
      "有效判断",
      "circle-check",
      t.judged,
      t.raw ? "占新增 " + percent(progress) : "尚无新增",
      dots(progress),
      { tab: "screened", label: "all" },
      "按综合列表去重后统计，点击查看全部标签和重复出处"
    ),
    metric(
      "已整理事件",
      "layers",
      t.ready,
      t.pending ? count(t.pending) + " 条待合并" : count(t.multiple) + " 个多出处",
      bars(history, true),
      { tab: "events", event_kind: "ready", related: "flat" },
      range + " 的已整理事件（深色）和待合并消息（浅色），按最早入库日统计"
    )
  );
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
    el("p", "muted", "按本机时间列出当天最后一次检查仍未完成的采集。同一信源按查询日期分别核对。"),
    chosen && el("p", "muted", "媒体栏目补采只保留最新进度，已被覆盖的暂停记录无法回看。")
  );
  const statuses = { error: "采集失败", partial: "部分采集", paused: "补采暂停" };
  for (const warning of warnings) body.append(el("div", "issue", warning));
  if (!issues.length) body.append(el("p", "", "未发现当天的未完成记录。未运行的信源没有采集状态。"));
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
          "最后检查 " + displayTime(row.observed).slice(-5),
          internal(
            ["查看已入库", icon("arrow-right")],
            dayLink({ source: feed, tab: "raw" }),
            "more"
          )
        )
      );
      body.append(section);
    }
  }
  showDialog(chosen ? chosen + " 采集记录" : "今日采集记录", body);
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
  const day = data.history.at(-1);
  const language = getPref("language", "zh");
  $("priorityCount").textContent = count(day.selected);
  $("allSelected").hidden = !day.selected;
  $("allSelected").href = dayLink({ tab: "screened" });
  $("priority").replaceChildren(
    ...data.items.map(item => {
      const title = titleText(item, language);
      const time = seenTime(item);
      if (chosen) time.textContent = displayTime(item.seen).slice(-5);
      const row = el("span", "meta", logo(item), sourceName(item), time);
      const a = internal(
        [row, el("span", "priorityTitle", title)],
        dayLink({ tab: "screened", id: item.id }),
        "priorityLink"
      );
      a.title = title;
      return el("li", "", a);
    })
  );
  if (!day.selected)
    $("priority").append(
      el(
        "li",
        "",
        empty(
          day.raw ? (chosen ? "当日没有入选消息" : "今天尚无入选消息") : "当日暂无新增",
          day.raw ? "可查看这一天首次入库的原始数据。" : "这一天没有首次入库的材料，可以换个日期查看。",
          day.raw > 0 && internal("浏览原始数据", dayLink({ tab: "raw" }), "button")
        )
      )
    );
  const sources = [...data.sources].sort((a, b) => b.count - a.count || b.raw - a.raw);
  const high = Math.max(1, ...sources.map(s => s.raw));
  const dist = $("distribution");
  dist.replaceChildren(
    ...sources.map(({ key, name, count: n, raw, mixed_count }) => {
      const value = el("i"),
        track = el("span", "track", value);
      value.style.width = percent(raw ? n / raw : 0);
      const bar = el("span", "totalTrack", track);
      track.style.width = percent(raw / high);
      const label = el("span", "distName", groupIcon(key), el("span", "ellipsis", groupTitle(key, name)));
      const totals = el("span", "distCount", el("strong", "", count(n)), " / " + count(raw));
      const kids = [label, bar, totals, icon("chevron-right")];
      const row = raw
        ? internal(kids, dayLink({ source: key, tab: n ? "screened" : "raw" }), "distRow")
        : el("div", "distRow quiet", kids);
      row.title = name + " · 入选 " + count(n) + " 条，新增 " + count(raw) + " 条";
      if (mixed_count !== undefined)
        row.title += "。此处按官网专项判断统计，综合列表中有 " + count(mixed_count) + " 条官网消息入选。";
      return row;
    })
  );
  const more = el("div", "eventLinks");
  for (const [kind, n, title] of [
    ["pending", day.pending, "条待合并"],
    ["multiple", day.multiple, "个多出处事件"],
  ]) {
    if (n)
      more.append(
        internal(
          [count(n) + " " + title, icon("arrow-right")],
          dayLink({ tab: "events", event_kind: kind, related: "flat" }),
          "more"
        )
      );
  }
  if (more.childElementCount) dist.append(more);
}
async function update(refresh = false, automatic = false, top = $("daily").scrollTop) {
  pending?.abort();
  pending = new AbortController();
  const { signal } = pending;
  const today = dayAgo();
  $("refresh").classList.add("busy");
  $("refresh").disabled = true;
  const state = $("dailyState"),
    details = document.querySelector(".overviewDetails");
  if (!refresh && !automatic) {
    state.hidden = false;
    state.textContent = "正在读取本机数据…";
    details.hidden = $("status").hidden = $("metrics").hidden = true;
    $("metrics").setAttribute("aria-busy", "true");
    $("warning").replaceChildren();
    current = null;
    $("latest").textContent = $("latest").title = "";
    updateTree({ tree: [], counts: {} });
    showDay(today);
  }
  try {
    const data = await request("/api/overview", { date: chosen, refresh: refresh ? 1 : "" }, signal);
    if (signal.aborted) return;
    if (chosen && data.history.at(-1).day !== chosen) throw new Error("请重启本地阅读服务后再查看历史概览。");
    current = data;
    lastToday = today;
    if (!chosen) setPref("overviewDay", today);
    showDay(today);
    updateTree(data);
    const label = chosen ? "当日最后入库 " : "最新入库 ";
    $("latest").title = data.latest ? label + displayTime(data.latest) : "当日暂无新增";
    $("latest").textContent = data.latest ? label + displayTime(data.latest).slice(5) : "当日暂无新增";
    state.hidden = data.has_db;
    details.hidden = $("metrics").hidden = !data.has_db;
    $("warning").replaceChildren();
    $("status").hidden = !data.has_db;
    if (!data.has_db) {
      state.replaceChildren(empty("暂无采集记录", "本机数据入库后会自动显示。"));
      return;
    }
    metrics(data.history);
    selected(data);
    alerts(data);
    $("daily").scrollTop = top;
    if (refresh) toast("已刷新本地数据");
  } catch (err) {
    if (signal.aborted || (automatic && current)) return;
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
    if (!signal.aborted) {
      $("metrics").setAttribute("aria-busy", "false");
      $("refresh").classList.remove("busy");
      $("refresh").disabled = false;
    }
  }
}
