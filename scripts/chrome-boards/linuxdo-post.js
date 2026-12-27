// Read only the visible opening post. Do not expand hidden material or include replies, usernames or file names.
() => {
  const link = document.querySelector('#topic-title h1 a');
  const post = document.querySelector('#post_1 .cooked');
  if (!post || !link || link.href !== location.href) return { incomplete: true };
  // A collapsed quotation, code block or poll may need a person to check what belongs to the author.
  if (post.querySelector('aside.quote, details:not([open]), .poll, .spoiler, .expand-post, .read-more'))
    return { incomplete: true };
  const text = [];
  const visit = node => {
    if (node.nodeType === Node.TEXT_NODE) {
      text.push(node.textContent);
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    if (node.matches('script, style, button, svg, .meta, .filename, .cooked-selection-barrier, .emoji')) return;
    const style = getComputedStyle(node);
    if (style.display === 'none' || style.visibility === 'hidden') return;
    if (node.matches('video, .lazy-video-wrapper, .lazy-video-container, iframe[src*="youtube"]')) {
      text.push('[视频]');
      return;
    }
    if (node.matches('img, .lightbox-wrapper, picture')) {
      text.push('[图片]');
      return;
    }
    if (node.matches('aside.onebox')) {
      const url = node.querySelector('a[href]')?.href;
      if (url && /^https?:\/\//.test(url)) text.push('\n', url, '\n');
      return;
    }
    const block = node.matches('p, div, section, pre, li, h1, h2, h3, h4, h5, h6, blockquote, tr');
    if (block) text.push('\n');
    for (const child of node.childNodes) visit(child);
    if (block || node.matches('br, hr')) text.push('\n');
    if (node.matches('td, th')) text.push('\t');
  };
  visit(post);
  return { title: link.innerText.trim(), body: text.join('').replace(/\n{3,}/g, '\n\n').trim(),
    observed: new Date().toISOString() };
}
