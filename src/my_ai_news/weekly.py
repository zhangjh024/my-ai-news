"""Direct project links from the tools section of 科技爱好者周刊."""

from dataclasses import dataclass
import re

from lxml import etree, html

from .discussions import _repository
from .http import CollectionError
from .readers import text
from .trending import public_readme

REPO = "ruanyf/weekly"
INDEX = "https://github.com/" + REPO
_MONTHS = "一月 二月 三月 四月 五月 六月 七月 八月 九月 十月 十一月 十二月".split()


@dataclass(frozen=True)
class Issue:
    number: int
    url: str
    month: str
    headline: str
    repo_id: int


def current(data):
    rid, root = public_readme(data, REPO)
    try:
        title, = root.xpath(".//h1")
        year = root.xpath(".//h2")[0].getparent()
        month = year.getnext()
        listing = month.getnext()
        row = listing[0]
        link, = row.xpath("./a[@href]")
        number = re.fullmatch(r"第 ([1-9][0-9]*) 期：", row.text or "")
        if (text(title) != "科技爱好者周刊" or not re.fullmatch("[1-9][0-9]{3}", text(year))
                or listing.tag != "ul" or row.tag != "li" or not number or not text(link)
                or link.get("href") != f"/{REPO}/blob/master/docs/issue-{number[1]}.md"):
            raise CollectionError("周刊目录、最新期号或地址不符")
        date = f"{text(year)}-{_MONTHS.index(text(month)) + 1:02d}"
        return Issue(int(number[1]), "https://github.com" + link.get("href"), date, text(link), rid)
    except (AttributeError, IndexError, TypeError, ValueError) as exc:
        raise CollectionError("没能核实周刊最新一期及所属月份") from exc


def tools(data, issue):
    try:
        doc = html.fromstring(data.decode("utf-8"))
        article, = doc.xpath("//article")
        title, = article.xpath(".//h1")
        heading, = article.xpath('.//h2[normalize-space(.)="工具"]')
        if (text(title) != f"科技爱好者周刊（第 {issue.number} 期）：{issue.headline}"
                or doc.xpath('//meta[@property="og:url"]/@content') != [issue.url]
                or doc.xpath('//meta[@name="octolytics-dimension-repository_id"]/@content') != [str(issue.repo_id)]):
            raise CollectionError("周刊正文的期号、标题、仓库编号或地址与目录不符")
        links = {}
        count = 0
        for row in heading.getparent().itersiblings():
            if row.xpath(".//h2"):
                break
            number = re.match(r"^([0-9]+)、", text(row))
            if not number:
                continue
            count += 1
            if row.tag != "p" or row.text != f"{count}、" or not len(row) or row[0].tag != "a":
                raise CollectionError("工具栏目顺序或项目链接格式变化")
            link = row[0]
            url = link.get("href", "")
            target = _repository(url)
            if not target or target[1] != "项目":
                continue
            repo = target[0]
            if repo in links or not text(link) or url.lower().rstrip("/") != "https://github.com/" + repo:
                raise CollectionError("周刊出现重复或无法核实的仓库入口")
            links[repo] = (count, text(link), url)
        else:
            raise CollectionError("周刊工具栏目缺少结束标记")
        if not links:
            raise CollectionError("工具栏目没有可核实的直接项目链接")
        return links, count
    except (AttributeError, ValueError, TypeError, etree.LxmlError) as exc:
        raise CollectionError("没能核实周刊工具栏目") from exc
