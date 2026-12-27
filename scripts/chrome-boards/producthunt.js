// Unranked ads are not launches. Votes and comments are read as text, never clicked.
() => {
  const rows = [];
  for (const card of document.querySelectorAll("main section")) {
    const link = card.querySelector('a[href^="/products/"]');
    const title = link?.innerText.trim().match(/^(\d+)\.\s+(.+)$/);
    if (!title) continue;
    const description = link.parentElement.nextElementSibling;
    const comments = card.querySelector(":scope > button")?.innerText.trim();
    const votes = card.querySelector('[data-test="vote-button"]')?.innerText.trim();
    if (!description || !/^\d+$/.test(votes) || !/^\d+$/.test(comments)) return { incomplete: true };
    const row = { rank: Number(title[1]), votes: Number(votes) };
    if (row.votes >= 50) {
      const tags = description.nextElementSibling?.querySelectorAll("a") || [];
      Object.assign(row, { name: title[2], tagline: description.innerText.trim(), url: link.href,
        topics: [...tags].map(a => a.innerText.trim()).filter(Boolean), comments: Number(comments) });
    } else {
      row.url = link.href;
    }
    rows.push(row);
  }
  return { rows, observed: new Date().toISOString() };
}
