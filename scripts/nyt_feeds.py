"""Read the four documented NYT feeds for news-chrome preview. Never open articles or write the library."""

from datetime import datetime, timezone
import json
import sys

from lxml import etree

from my_ai_news import agent_files, article, news_chrome
from my_ai_news.http import Client, CollectionError, Restricted


def main():
    client = Client(pause=10, waits=())
    site = news_chrome.sites()["nyt"]
    pages = []
    incomplete = False
    for name in ("Technology", "Business", "Politics", "NYRegion"):
        source = f"https://rss.nytimes.com/services/xml/rss/nyt/{name}.xml"
        try:
            rows = article.read_feed(client.get(source, follow=False))
        except (CollectionError, ValueError, etree.LxmlError) as exc:
            print(f"{name} 订阅读取失败，{exc}", file=sys.stderr)
            incomplete = True
            if isinstance(exc, Restricted):
                break
            continue
        seen = datetime.now(timezone.utc).replace(microsecond=0)
        items = []
        for i, row in enumerate(rows, 1):
            try:
                url = news_chrome._url(site, row.url)
                title = agent_files.text(row.title, 600)
                lead = news_chrome.string(row.summary, 800)
            except ValueError as exc:
                print(f"{name} 第 {i} 条跳过，{exc}", file=sys.stderr)
                continue
            item = dict(url=url, title=title, lead=lead)
            if row.published:
                try:
                    published = news_chrome._published(row.published, "feed", "", seen, site.id)
                except (ValueError, OverflowError):
                    print(f"{name} 第 {i} 条日期待核", file=sys.stderr)
                    incomplete = True
                else:
                    item.update(published=published, basis="feed")
            items.append(item)
        print(f"{name} 订阅 {len(rows)} 条，进入预览 {len(items)} 条", file=sys.stderr)
        if not items or len(items) != len(rows):
            incomplete = True
        if items:
            pages.append(dict(site=site.id, section=name.lower(), source=source, seen=seen.isoformat(), items=items))
    print(json.dumps(pages, ensure_ascii=False, indent=2))
    return int(incomplete)


if __name__ == "__main__":
    sys.exit(main())
