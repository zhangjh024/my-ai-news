// Local HTML only. The URL is metadata for link resolution, never a fetch target.
import { extract } from "webxtract";

process.stdin.setEncoding("utf8");
let input = "";
for await (const chunk of process.stdin) input += chunk;
const results = [];
for (const { url, html } of JSON.parse(input)) {
  try {
    const { title, bodyText, isArticle } = await extract(html, { url });
    results.push({ url, title: title ?? "", body: bodyText ?? "", isArticle });
  } catch {
    results.push({ url, error: true });
  }
}
process.stdout.write(JSON.stringify(results));
