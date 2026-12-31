import { $, button, count, dismiss, el, groupIcon, groupTitle, icon, nameControl, showDialog } from "./common.js";
import {
  community,
  eventKinds,
  github,
  levels,
  orders,
  paperTypes,
  periods,
  readmes,
  reviews,
  states,
  tiers,
} from "./query.js";

// The source search is local. A disclosure never changes a feed or starts a request.
export function sourceTree(choose, toggleEmpty) {
  let nodes = new Map(),
    children = new Map(),
    counts = {},
    selected = null,
    expanded = new Set();
  const sources = $("sources"),
    input = $("sourceQuery");
  function path(key) {
    const parents = [];
    while (nodes.get(key)?.parent) {
      key = nodes.get(key).parent;
      if (parents.includes(key)) break;
      parents.unshift(key);
    }
    return parents;
  }
  function include(node) {
    return (
      !$("nonempty").checked || counts[node.key] > 0 || selected === node.key || path(selected).includes(node.key)
    );
  }
  function render(focusKey = "", focusType = "", revealSelection = false) {
    const terms = input.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    const searching = terms.length > 0;
    const match = new Set(),
      ancestors = new Set();
    if (searching) {
      for (const node of nodes.values()) {
        if (!include(node)) continue;
        const parents = path(node.key);
        const text = [...parents, node.key]
          .map(k => nodes.get(k)?.title)
          .join(" ")
          .toLowerCase();
        if (!terms.every(word => text.includes(word))) continue;
        match.add(node.key);
        for (const parent of parents) ancestors.add(parent);
      }
    }
    const oldY = sources.scrollTop;
    let current, focus;
    function descendants(key, depth) {
      const group = el("div", depth ? "branches" : "treeRoots");
      for (const node of children.get(key) || []) {
        if (!include(node) || (searching && !match.has(node.key) && !ancestors.has(node.key))) continue;
        const k = node.key;
        const parents = path(k);
        const hasChildren = children.get(k)?.some(include);
        const open = searching ? ancestors.has(k) : expanded.has(k);
        const name = button(
          "sourceChoice",
          [
            depth === 0 && groupIcon(k),
            el("span", "ellipsis", groupTitle(k, node.title)),
            el("small", "", counts[k] || selected === k ? count(counts[k]) : ""),
          ],
          () => choose(k)
        );
        name.title = [...parents.map(p => nodes.get(p)?.title), node.title, node.tier].filter(Boolean).join(" · ");
        name.dataset.source = k;
        if (searching && match.has(k)) name.dataset.match = "";
        if (selected === k) {
          name.setAttribute("aria-current", "true");
          current = name;
        }
        let arrow;
        if (hasChildren && !searching) {
          arrow = button(
            "branchToggle",
            icon("chevron-right"),
            () => {
              expanded = new Set(open ? parents : [...parents, k]);
              render(k, "arrow");
            },
            (open ? "收起" : "展开") + node.title
          );
          arrow.setAttribute("aria-expanded", open);
        }
        if (k === focusKey) focus = focusType === "arrow" ? arrow : name;
        const line = el("div", "sourceLine", name, arrow);
        if (selected === k) line.classList.add("on");
        const item = el("div", "treeBranch", line);
        if (open && hasChildren) {
          line.classList.add("branchOpen");
          item.append(descendants(k, depth + 1));
        }
        group.append(item);
      }
      return group;
    }
    const rows = descendants("", 0);
    sources.replaceChildren(
      rows.childElementCount ? rows : el("div", "noSources", searching ? "没有匹配的信源" : "当前条件下暂无信源")
    );
    sources.scrollTop = oldY;
    focus?.focus({ preventScroll: true });
    if (revealSelection && current) current.scrollIntoView({ block: "nearest" });
  }
  function reveal() {
    expanded = new Set(path(selected));
    input.value = "";
    render("", "", true);
  }
  function update(model, data) {
    if (data.tree.length) {
      nodes = new Map(data.tree.map(n => [n.key, n]));
      children = new Map();
      for (const n of nodes.values()) {
        if (!children.has(n.parent)) children.set(n.parent, []);
        children.get(n.parent).push(n);
      }
    }
    const changed = model.source !== selected;
    selected = model.source;
    counts = data.counts;
    const label = selected ? nodes.get(selected)?.title || selected : "全部信源";
    $("scope").querySelector("span").textContent = label;
    $("scope").title = "选择信源 · " + label;
    // A null selection leaves the entire source tree unselected in the daily overview.
    $("all").setAttribute("aria-pressed", selected === "");
    $("all").querySelector("small").textContent = count(selected === "" ? data.matched : counts[""]);
    $("nonempty").checked = !!model.nonempty;
    if (changed) {
      input.value = "";
      expanded = new Set(path(selected));
    }
    render("", "", changed);
  }
  $("all").onclick = () => choose("");
  input.oninput = () => {
    sources.scrollTop = 0;
    render();
  };
  $("nonempty").onchange = () => {
    toggleEmpty($("nonempty").checked);
    render();
  };
  $("rail").addEventListener("keydown", ev => {
    if (ev.isComposing) return;
    const target = ev.target;
    const buttons = Array.from(sources.querySelectorAll(".sourceChoice"));
    if (ev.key === "Escape" && input.value) {
      ev.preventDefault();
      ev.stopPropagation();
      input.value = "";
      render();
      input.focus();
      return;
    }
    const first = buttons.find(node => node.hasAttribute("data-match")) || buttons[0];
    if (target === input && ev.key === "Enter") {
      ev.preventDefault();
      first?.click();
      return;
    }
    if (target !== input && !target.classList.contains("sourceChoice")) return;
    if (ev.key !== "ArrowDown" && ev.key !== "ArrowUp") return;
    ev.preventDefault();
    if (target === input && ev.key === "ArrowDown") {
      first?.focus();
      return;
    }
    const i = buttons.indexOf(target) + (ev.key === "ArrowDown" ? 1 : -1);
    if (i < 0) input.focus();
    else buttons[i]?.focus();
  });
  return { update, reveal };
}

export function choices(title, options, active, choose) {
  const list = el("div", "choiceList");
  for (const [k, text] of Object.entries(options)) {
    const row = button("choice", [text, el("span", "space"), active === k && icon("check")], () => {
      dismiss();
      choose(k);
    });
    row.setAttribute("aria-pressed", active === k);
    list.append(row);
  }
  showDialog(title, list, list.querySelector("[aria-pressed=true]"));
}
function menu(label, values, current, change) {
  const select = el("select");
  select.setAttribute("aria-label", label);
  for (const [k, v] of Object.entries(values)) select.add(new Option(v, k));
  select.value = current ?? "";
  if (select.selectedIndex < 0) select.selectedIndex = 0;
  select.onchange = () => change(select.value);
  return el("label", "selectField", el("span", "", label), select);
}
function toggle(label, on, change) {
  const input = el("input");
  input.type = "checkbox";
  input.checked = on;
  input.onchange = () => change(input.checked);
  return el("label", "switchField", label, input);
}
export function periodDialog(model, data, apply, ago) {
  if (data.papers) {
    const days = Object.fromEntries(data.papers.days.map(d => [d, d + " 上榜"]));
    const { day, collected } = data.papers;
    const options = { all: "全部上榜日", ...days };
    if (collected) options[""] = collected + " 入库";
    choices(collected ? "论文日期" : "HF 上榜日", options, day, paper_day => apply({ paper_day }));
    return;
  }
  const presets = el("div", "presets");
  for (const [days, title] of Object.entries(periods)) {
    const row = button("pill", title, () => {
      dismiss();
      apply({ days, start: "", end: "" });
    });
    row.setAttribute("aria-pressed", model.days === days);
    presets.append(row);
  }
  const first = el("input"),
    last = el("input");
  first.type = last.type = "date";
  first.required = last.required = true;
  first.value = model.start || ago(6);
  last.value = model.end || ago();
  const submit = el("button", "button prime", "应用日期");
  submit.type = "submit";
  const form = el(
    "form",
    "dateRange",
    el("label", "", "起始日期", first),
    el("label", "", "截止日期", last),
    submit
  );
  first.oninput = last.oninput = () => last.setCustomValidity("");
  form.onsubmit = e => {
    e.preventDefault();
    if (first.value > last.value) {
      last.setCustomValidity("截止日期不能早于起始日期");
      last.reportValidity();
      return;
    }
    dismiss();
    apply({ start: first.value, end: last.value, days: "custom" });
  };
  const help = {
    updates: "只看事件首次入库日之后，在所选日期又入库的出处。按本机时间计算。",
    late: "只看更早入库、在所选日期才有入选记录的事件。取当前各出处最早可查的入选时间，按本机时间计算。",
  }[model.event_kind] || "按本机时间筛选。事件以最早入库的出处为准。";
  showDialog(dateBasis(model), el("div", "", note(help), presets, form));
}
function dateBasis(model) {
  if (model.event_kind === "late") return "入选日期";
  return model.event_kind === "updates" ? "新增出处入库日期" : "首次入库日期";
}
function note(value) {
  return el("p", "muted", value);
}
function numbered(values, totals) {
  return Object.fromEntries(Object.entries(values).map(([key, name]) => [key, name + " · " + count(totals[key])]));
}
function optionMap(label, labels) {
  return { "": label, ...Object.fromEntries(labels.map(s => [s, s])) };
}
const noFilters = {
  level: "",
  more: "",
  briefs: "",
  readme: "",
  review: "",
  state: "",
  label: "",
  paper_type: "",
  event_kind: "",
};
export function filterDialog(model, data, apply) {
  const form = el("div", "fields");
  const draft = { ...model };
  function field(key, label, options) {
    const input = menu(label, options, model[key], v => {
      draft[key] = v;
    });
    form.append(input);
    return input.querySelector("select");
  }
  function check(key, title) {
    form.append(
      toggle(title, model[key] === "1", on => {
        draft[key] = on ? "1" : "";
      })
    );
  }
  if (data.events) {
    const kind = field("event_kind", "事件范围", eventKinds);
    const help = note("");
    function showHelp() {
      help.textContent = {
        firsthand: "所选信源中至少一条出处标为一手。独家和调查报道也算，转发原文链接本身不算。详情保留全部出处。",
        late: "事件在更早的日期入库，按当前各出处最早可查的入选日筛选。补一篇新报道不算重新入选。",
      }[kind.value] || "";
      help.hidden = !help.textContent;
    }
    kind.addEventListener("change", showHelp);
    showHelp();
    form.append(help);
    if (canFold(model, data))
      form.append(
        toggle("展开关联事件", model.related === "flat", on => {
          draft.related = on ? "flat" : "";
        }),
        note("默认把评测、评论和后续等关联事件收在主事件下。每个事件仍保留自己的出处。")
      );
  } else {
    if (model.tab === "screened") {
      const labels = data.papers
        ? { ...tiers, all: "全部分档" }
        : data.tiers || { V: data.names.V, all: "全部标签", ...data.names };
      const select = field(
        "label",
        data.papers || data.tiers ? "初筛分档" : "判断标签",
        numbered(labels, { ...data.labels, all: data.judged })
      );
      if (github(model.source) || (community(model.source) && data.has_body_reviews)) {
        const repo = github(model.source),
          key = repo ? "readme" : "review";
        const comparison = field(key, repo ? "README 复核" : "正文复核", {
          "": repo ? "全部项目" : "全部帖子",
          ...(repo ? readmes : reviews),
        });
        comparison.onchange = () => {
          draft[key] = comparison.value;
          draft.label = select.value = ["added", "category", ""].includes(draft[key]) ? "V" : "all";
        };
      }
      if (data.papers)
        field("paper_type", "论文价值类型", { ...numbered(paperTypes, data.papers.types), "": paperTypes[""] });
    } else if (!data.papers) {
      field("state", "判断状态", optionMap("全部状态", states));
    }
    if (!data.papers) {
      field("level", "素材类型", optionMap("全部素材", levels));
      check("more", "仅看需要补充材料的消息");
      check("briefs", "仅看有中文提炼的消息");
    }
  }
  form.append(
    el(
      "div",
      "modalFoot",
      button("button", "重置筛选", () => {
        dismiss();
        apply({ ...noFilters, related: "" });
      }),
      button("button prime", "应用筛选", () => {
        dismiss();
        apply(draft);
      })
    )
  );
  showDialog("筛选条件", form);
}

function canFold(model, data) {
  // The sidebar counts all matching events. The list folds children under their parent.
  return (
    data.counts[model.source] > data.matched ||
    (model.related === "flat" && data.events.items > data.events.waiting)
  );
}

export function showTools(model, data, dense, apply) {
  for (const btn of $("tabs").children) {
    const tab = btn.dataset.tab;
    btn.hidden = !!data.papers && tab === "events";
    const selected = model.tab === tab;
    btn.setAttribute("aria-pressed", selected);
    const n = selected
      ? data.matched
      : tab === "raw"
        ? data.total
        : tab === "screened"
          ? data.screened_count
          : data.events_count;
    btn.querySelector("small").textContent = count(n);
    btn.title =
      tab === "events"
        ? "按" + dateBasis(model) + "浏览合并和待合并的消息"
        : tab === "raw"
          ? "逐条查看原始材料"
          : "按生效的判断浏览筛选结果";
    if (data.paper_edition && tab !== "events") btn.title += "（HF 上榜日 " + data.paper_edition + "）";
  }
  const day = data.papers?.day;
  const collected = data.papers?.collected;
  const period = collected
    ? "入库 " + collected.slice(5).replace("-", "/")
    : data.papers
      ? day === "all" ? "全部上榜日" : day || "上榜日"
      : periods[model.days] || (model.start === model.end ? model.start : model.start + " 至 " + model.end);
  $("period").querySelector("span").textContent = period;
  const abbreviated = period.startsWith("全部")
    ? "全部"
    : period.includes(" 至 ")
      ? "自选"
      : /^\d{4}-\d\d-\d\d$/.test(period)
        ? period.slice(5).replace("-", "/")
        : period.replaceAll(" ", "");
  $("period").dataset.short = abbreviated;
  const basis = data.papers ? "HF 上榜日" : dateBasis(model);
  nameControl($("period"), collected ? "首次入库日期 · " + collected : basis + " · " + period);
  $("sort").hidden = !!data.papers;
  nameControl($("sort"), "排序 · " + orders[model.order]);
  $("sort").replaceChildren(icon(model.order === "oldest" ? "arrow-up-wide-narrow" : "arrow-down-wide-narrow"));
  $("density").replaceChildren(icon(dense ? "rows-3" : "align-justify"));
  $("density").setAttribute("aria-pressed", dense);
  nameControl($("density"), dense ? "切换标准模式" : "切换紧凑模式");
  $("filter").hidden = !!data.papers && model.tab === "raw";
  const row = $("inlineTools");
  row.replaceChildren();
  const filters = {
    level: model.level,
    state: model.state,
    readme: readmes[model.readme],
    review: reviews[model.review],
    more: model.more && "需补材料",
    briefs: model.briefs && "有提炼",
    paper_type: model.paper_type && paperTypes[model.paper_type],
    event_kind: model.event_kind && eventKinds[model.event_kind],
  };
  if (data.events) {
    const { waiting, several, items, additions, firsthand } = data.events;
    const sources = firsthand == null ? count(items) + " 条入选消息" : count(firsthand) + " 个一手出处";
    const description = additions
      ? count(additions) + " 个新增出处 · 涉及 " + count(several) + " 件事"
      : sources + " · " + count(several) + " 个多出处事件";
    const info = el("span", "eventInfo ellipsis", waiting ? "待合并 " + count(waiting) + " 项" : description);
    info.title = description + (waiting ? "，待合并 " + count(waiting) + " 项，按列表项计数" : "");
    if (items > 0) row.append(info);
    if (canFold(model, data)) {
      const flat = model.related === "flat";
      const change = button("minor", flat ? "收起关联" : "展开关联", () => apply({ related: flat ? "" : "flat" }));
      change.setAttribute("aria-pressed", flat);
      change.title = "展开或收起关联事件";
      row.append(change);
    }
  } else if (model.tab === "screened") {
    if (data.tiers || data.papers) {
      const tabs = el("div", "tierTabs");
      for (const [k, v] of Object.entries(data.tiers || tiers)) {
        const btn = button("tierTab", [v, el("small", "", count(data.labels[k]))], () =>
          apply({ label: k, paper_type: "" })
        );
        btn.setAttribute("aria-pressed", model.label === k);
        tabs.append(btn);
      }
      row.append(tabs);
    } else if (model.label !== "V") filters.label = model.label === "all" ? "全部标签" : data.names[model.label];
  }
  if (model.q && phoneSearchHidden()) filters.q = "“" + model.q + "”";
  if (model.source && $("scope").offsetWidth === 0) {
    const label = $("scope").querySelector("span").textContent;
    row.append(
      button("filterChip", [el("span", "ellipsis", label), icon("x")], () => $("all").click(), "清除信源 " + label)
    );
  }
  for (const [key, label] of Object.entries(filters)) {
    if (!label) continue;
    const clear = { [key]: "" };
    if (["readme", "review"].includes(key)) clear.label = "";
    row.append(
      button("filterChip", [el("span", "ellipsis", label), icon("x")], () => apply(clear), "移除筛选 " + label)
    );
  }
  row.hidden = !row.childElementCount;
  $("filter").classList.toggle(
    "active",
    Object.values(filters).some(Boolean) || (!!data.tiers && model.label && model.label !== "selected")
  );
}
function phoneSearchHidden() {
  return $("globalSearch").offsetWidth === 0;
}

export function shortcuts() {
  const actions = [
    ["搜索新闻", "⌘ K", "Ctrl K"],
    ["搜索信源", "/"],
    ["上一条 / 下一条", "K", "J"],
    ["稍后阅读", "S"],
    ["专注阅读", "F"],
    ["关闭或返回", "Esc"],
    ["快捷键", "?"],
  ];
  const list = el(
    "div",
    "",
    actions.map(([label, ...keys]) =>
      el(
        "div",
        "key",
        label,
        el("span", "space"),
        keys.map(k => el("kbd", "", k))
      )
    )
  );
  showDialog("键盘快捷键", list);
}
