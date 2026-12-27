// Only the public topic fields in how-to-collect-linuxdo.md. Use the board's own category labels.
async () => {
  const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
  const topics = [];
  const seen = new Set();
  const source = "https://linux.do/top?period=daily";
  if (location.href !== source || !document.querySelector("tr.topic-list-item")) return { moved: true };
  if (document.querySelector("button.login-button")) return { blocked: true };
  let pages = 0;
  for (let page = 0; page < 12; page++) {
    if (page) await wait(1600);
    if (location.href !== source || !document.querySelector("tr.topic-list-item")) return { moved: true };
    const response = await fetch("/top.json?period=daily&page=" + page, {
      credentials: "same-origin", redirect: "manual", signal: AbortSignal.timeout(15000),
    });
    if ([0, 401, 403, 429].includes(response.status)) return { blocked: true };
    if (!response.ok) return { incomplete: true };
    if (!response.headers.get("content-type")?.includes("json")) return { blocked: true };
    const rows = (await response.json()).topic_list?.topics;
    if (!Array.isArray(rows) || rows.length > 50) return { incomplete: true };
    pages++;
    const count = seen.size;
    for (const row of rows) {
      const { id, title, category_id, tags, created_at, posts_count, views, like_count } = row;
      if (!Number.isSafeInteger(id) || !Number.isSafeInteger(like_count)) return { incomplete: true };
      if (seen.has(id)) continue;
      seen.add(id);
      if (like_count >= 50) {
        topics.push({ id, title, category_id, tags: tags.map(t => typeof t === "string" ? t : t.name),
          created_at, posts_count, views, like_count });
      }
    }
    if (rows.length < 50 || seen.size === count) break;
  }
  const categories = new Map();
  for (const el of document.querySelectorAll("[data-category-id]")) {
    const title = el.innerText.split(",")[0].trim();
    if (title) categories.set(Number(el.dataset.categoryId), title);
  }
  // Some subcategories may not occur on the first visible page. The local category filter
  // renders their parents without opening any post or requesting more pages of the ranking.
  if (topics.some(t => !categories.has(t.category_id))) {
    const menu = document.querySelector(".navigation-container .breadcrumb-category-trigger[role=button]");
    if (location.href !== source || menu?.innerText.trim() !== "类别") return { incomplete: true };
    menu.click();
    await wait(450);
    const input = document.querySelector('input.d-select__filter[role="combobox"]');
    if (!input) return { incomplete: true };
    input.value = "Lv";
    input.dispatchEvent(new Event("input", { bubbles: true }));
    await wait(450);
    const list = document.querySelector('.d-virtual-list:has([role="listbox"])');
    if (!list?.clientHeight) return { incomplete: true };
    for (let i = 0; i < 12; i++) {
      list.scrollTop = i * list.clientHeight;
      await wait(300);
      for (const option of list.querySelectorAll("[role=option][data-value]")) {
        const name = option.innerText.split("\n")[0].trim();
        if (name) categories.set(Number(option.dataset.value), name);
      }
      if (list.scrollTop + list.clientHeight >= list.scrollHeight - 1) break;
    }
  }
  if (topics.some(t => !categories.has(t.category_id))) return { incomplete: true };
  return { source, observed: new Date().toISOString(), pages, seen: seen.size,
    topics: topics.map(({ category_id, ...rest }) => ({ ...rest, category: categories.get(category_id) })) };
}
