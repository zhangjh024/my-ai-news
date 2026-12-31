import {
  $,
  button,
  count,
  dayAgo,
  displayTime,
  el,
  empty,
  external,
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
function showIssues({ issues, warnings, board_notice }) {
  const body = el(
    "div",
    "issueList",
    el("p", "muted", "按本机时间列出当天最后一次检查仍未完成的采集。同一信源按查询日期分别核对。"),
    chosen && el("p", "muted", "媒体栏目补采只保留最新进度，已被覆盖的暂停记录无法回看。")
  );
  const statuses = { error: "采集失败", partial: "部分采集", paused: "补采暂停" };
  if (board_notice) body.append(el("div", "issue", el("strong", "", "Linux.do 热榜待采，" + board_notice),
    el("p", "", "榜单滚动更新，旧帖下榜后无法补采。请让能操作本机 Chrome 的助手优先处理 Linux.do，步骤见 ./news daily todo。")));
  for (const warning of warnings) body.append(el("div", "issue", warning));
  if (!issues.length && !board_notice) body.append(el("p", "", "未发现当天的未完成记录。未运行的信源没有采集状态。"));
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
  if (data.board_notice) parts.push("Linux.do 热榜待采", data.board_notice);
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
function switchPicks(changes) {
  const day = current.history.at(-1).day;
  const prior = history.state?.picks;
  const picks = { day, ...(prior?.day === day ? prior : {}), ...changes };
  history.replaceState({ ...history.state, picks }, "");
  renderPicks(current);
}
for (const control of $("pickModes").children) {
  control.onclick = () => switchPicks({ mode: control.dataset.pick, offset: 0 });
}

function firstVisit() {
  const command = "./news try";
  const copy = button("button", [el("code", "", command), icon("copy")], async () => {
    try {
      await navigator.clipboard.writeText(command);
      toast("已复制，在项目目录的终端运行");
    } catch {
      const field = el("textarea", "copyText", command);
      field.readOnly = true;
      showDialog("复制试读命令", field, field);
      field.select();
    }
  }, "复制试读命令");
  const sample = internal("下载精选样例", "/sample.html", "button");
  sample.download = "";
  return empty("还没有采集记录", "先看一期离线样例，含十件消息、摘要和出处。", sample,
    el("p", "", "想试读最新原文，在项目目录打开终端，运行下面的命令，按提示打开地址。"), copy,
    el("p", "", "只联网读取 Pydantic 博客，不调用模型。按 Ctrl+C 停止，临时文章随即清理。"));
}

function selectionTime(date, day) {
  return date.slice(date.startsWith(day) ? 11 : 5);
}

function renderRecent(items, group, day, link) {
  const shown = new Set(group.map(item => item.id));
  for (const item of group) {
    if (item.root) shown.add(item.root);
    for (const other of item.also || []) shown.add(other.id);
  }
  const recent = items.filter(item => !shown.has(item.id)).slice(0, 3);
  $("recentPreview").hidden = !recent.length;
  $("distribution").classList.toggle("withRecent", !!recent.length);
  $("recentLinks").replaceChildren(...recent.map(item => {
    const stamp = displayTime(item.selected_at);
    const time = el("time", "", selectionTime(stamp, day));
    time.dateTime = item.selected_at;
    const a = internal([time, el("span", "", item.title)], link({ id: item.id }), "recentLink");
    a.title = "入选 " + stamp + " · " + item.title;
    return a;
  }));
}

function renderPicks(data) {
  const day = data.history.at(-1);
  const saved = history.state?.picks;
  const prefs = saved?.day === day.day ? saved : {};
  const preview = !chosen && !day.selected && data.yesterday?.length ? data.history.at(-2).day : "";
  const notice = $("waitingToday");
  notice.hidden = !preview;
  if (preview) {
    notice.replaceChildren("今天尚无入选消息");
    if (day.raw) notice.append(internal("浏览 " + count(day.raw) + " 条原始数据", dayLink({ tab: "raw" }), "more"));
  }
  const digest = !!data.digest?.length;
  const again = ["recent", "tools", "items"].includes(prefs.mode) && data[prefs.mode]?.length;
  const mode = digest ? (again ? prefs.mode : "digest") : (preview ? "yesterday" : "items");
  const events = mode !== "items";
  const values = data[mode];
  const more = (mode === "digest" || mode === "recent") && values.length > 5;
  const offset = more && prefs.offset ? 5 : 0;
  const group = values.slice(offset, offset + 5);
  const tab = events ? "events" : "screened";
  const link = params => preview ? readerURL({ tab, date: preview, ...params }) : dayLink({ tab, ...params });
  const language = getPref("language", "zh");
  renderRecent(mode === "digest" ? data.recent || [] : [], group, day.day, link);
  $("pickModes").hidden = !digest;
  for (const control of $("pickModes").children) {
    control.hidden = !data[control.dataset.pick]?.length;
    control.setAttribute("aria-pressed", control.dataset.pick === mode);
  }
  $("priorityHeading").classList.toggle("sr", digest);
  const label = { digest: "精选", recent: "入库，按入选时间", tools: "工具", items: "入选" };
  $("priorityLabel").textContent = preview ? "昨日精选 · " + preview.slice(5) : (chosen ? "当日" : "今日") + label[mode];
  $("priorityCount").textContent = count(events ? values.length : day.selected);
  $("allLabel").textContent = preview ? "昨日全部事件" : events ? "全部事件" : "全部入选";
  $("allSelected").href = link({});
  const earlier = $("earlierStories");
  earlier.hidden = !data.additions;
  if (data.additions) {
    earlier.href = dayLink({ tab: "events", event_kind: "updates", related: "flat" });
    earlier.replaceChildren(count(data.additions) + " 件往日事件有新增出处", icon("arrow-right"));
  }
  const late = $("lateSelections");
  late.hidden = !data.late;
  if (data.late) {
    late.href = dayLink({ tab: "events", event_kind: "late", related: "flat" });
    late.replaceChildren(count(data.late) + " 件往日消息" + (chosen ? "当日" : "今日") + "入选", icon("arrow-right"));
    late.title = "按现有出处最早可查的入选记录计算";
  }
  const save = $("savePicks");
  save.hidden = mode !== "digest" || !data.download;
  save.href = "/api/overview?download=1&date=" + day.day;
  save.title = "将当日精选的 " + count(values.length) + " 条标题、摘要与出处保存到本机，断网也能看";
  const week = $("saveWeek");
  week.hidden = save.hidden || !data.week_start;
  save.textContent = week.hidden ? "保存精选" : "保存当日";
  if (!week.hidden) {
    week.href = "/api/overview?download=week&date=" + day.day;
    week.title = "保存 " + data.week_start + " 至 " + day.day + " 的每日精选";
  }
  const toggle = $("summaries");
  toggle.hidden = !events || !group.some(item => item.summary || item.earlier || item.also?.some(a => a.summary));
  toggle.setAttribute("aria-expanded", !!prefs.summary);
  toggle.replaceChildren(icon("align-justify"), prefs.summary ? "收起摘要" : "展开摘要");
  toggle.onclick = () => switchPicks({ summary: !prefs.summary });
  const next = $("nextPicks");
  next.hidden = !more;
  next.replaceChildren(...(offset ? [icon("arrow-left"), "前 5 条"] :
    ["再看 " + count(values.length - 5) + " 条", icon("arrow-right")]));
  next.onclick = () => {
    switchPicks({ offset: offset ? 0 : 5 });
    $("priority").querySelector(".priorityLink")?.focus();
  };
  $("pickActions").hidden = !day.selected && !preview;
  $("priority").classList.toggle("withSummaries", events && !!prefs.summary);
  $("priority").replaceChildren(
    ...group.map((item, i) => {
      const title = titleText(item, language);
      const time = seenTime(item);
      if (item.selected_at) {
        const date = displayTime(item.selected_at);
        time.textContent = "入选 " + selectionTime(date, day.day);
        time.dateTime = item.selected_at;
        time.title = "最早可查入选 " + date + "\n" + time.title;
      } else if (chosen) time.textContent = displayTime(item.seen).slice(-5);
      const name = sourceName(item);
      if (item.repository) name.textContent = name.title = item.repository;
      const note = item.pending ? "待合并" : item.count > 1 ? count(item.count) + " 个出处" : "";
      const source = events && prefs.summary && data.primary?.[item.id];
      const brand = [logo(item), name];
      const origin = source && external(brand, source.url, "sourceLink pickSource");
      if (origin) {
        origin.title = name.title = "主出处 · " + name.title + " · " + new URL(origin.href).hostname;
        origin.setAttribute("aria-label", origin.title + " · " + title);
      }
      if (source && !item.selected_at) time.textContent = "入库 " + time.textContent;
      const row = el("span", "meta", origin || brand, note && el("span", "middle", note),
        source?.date && el("span", "pickDate", source.date), time);
      const summary = events && prefs.summary && item.summary && el("span", "pickSummary", item.summary);
      // Keep the source and event links separate. The whole title still opens the local event.
      const a = internal(
        [!source && row, el("span", "priorityTitle", title), summary],
        link({ id: item.id }),
        "priorityLink"
      );
      a.title = title;
      const rank = events && el("span", "pickRank", String(i + offset + 1).padStart(2, "0"));
      const also = (item.also || []).map(other => {
        const label = other.related ? "相关进展" : "另见";
        const detail = prefs.summary && other.summary && el("span", "pickSummary", other.summary);
        const next = internal([el("span", "", label), el("div", "", other.title, detail)],
          link({ id: other.id }), "pickAlso");
        next.title = other.title;
        return next;
      });
      if (prefs.summary && item.later_review) {
        const review = item.later_review;
        also.unshift(internal([el("span", "", "概括后复核 · " + review.origin), el("div", "", review.summary)],
          readerURL({ tab: "screened", date: review.collected_day, id: review.id }), "pickReview"));
      }
      if (prefs.summary && item.earlier) {
        const prior = item.earlier;
        const date = prior.collected_day;
        const label = "前情 " + (date.slice(0, 4) === day.day.slice(0, 4) ? date.slice(5) : date);
        also.push(internal([el("span", "", label), prior.title],
          readerURL({ tab: "events", date, related: "flat", id: prior.id }), "pickAlso"));
      }
      return el("li", "", rank, source || also.length ? el("div", "pickBody", source && row, a, ...also) : a);
    })
  );
  if (!day.selected && !preview) {
    const prior = data.history.findLast(row => row.selected);
    const earlier = prior && button("button", "看 " + prior.day.slice(5) + " 的入选消息", () => chooseDay(prior.day));
    $("priority").append(
      el(
        "li",
        "",
        empty(
          day.raw ? (chosen ? "当日没有入选消息" : "今天尚无入选消息") : "当日暂无新增",
          day.raw ? "有 " + count(day.raw) + " 条原始数据，可以先读原文。" : "这一天没有首次入库的材料。",
          day.raw > 0 && internal("浏览原始数据", dayLink({ tab: "raw" }), "button"),
          earlier || (!day.raw && internal("浏览所有日期", readerURL({ tab: "raw", days: "all" }), "button"))
        )
      )
    );
  }
}
function selected(data) {
  const day = data.history.at(-1);
  renderPicks(data);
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
      state.replaceChildren(firstVisit());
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
