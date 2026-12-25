"""Read weekly subreddit rankings through Redlisten's free listing API."""

from datetime import datetime, timedelta, timezone
from html import unescape
from http.client import HTTPException, HTTPSConnection
import json
from pathlib import Path
import re
import time
from urllib.parse import urlencode

from . import reddit
from .http import CollectionError, Restricted, response_body

HOST = "api.redlisten.com"
KEY_FILE = Path.home() / ".config/my-ai-news/redlisten.key"
SIZE = 50
PAGES = 10


def _key():
    try:
        if KEY_FILE.stat().st_mode & 0o077:
            raise CollectionError("请将 ~/.config/my-ai-news/redlisten.key 的权限设为 600")
        key = KEY_FILE.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        raise CollectionError("请在 ~/.config/my-ai-news/redlisten.key 配置 Redlisten 免费密钥") from None
    if not re.fullmatch(r"rl_live_[a-zA-Z0-9_.-]{12,256}", key):
        raise CollectionError("Redlisten 密钥格式不对")
    return key


def key_status():
    """Describe local setup without sending a request or printing the credential."""
    try:
        _key()
    except CollectionError as exc:
        return str(exc)
    return "Redlisten 密钥已配置，未联网验证"


def _remaining(headers, prefix, count):
    # The service reports monthly usage BEFORE this page, including other clients.
    cap, before = (headers.get(f"x-{prefix}-{field}", "") for field in ("limit", "used"))
    if cap.isdigit() and before.isdigit():
        return max(0, int(cap) - int(before) - count)


def _exhausted():
    first = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    reset = (first + timedelta(days=32)).replace(day=1)
    return Restricted(f"Redlisten 本月免费额度不足一页，最早重试 {reset.isoformat()}")


def _post(child, name):
    if child["kind"] != "t3":
        raise CollectionError("Redlisten 周榜返回了非主帖条目")
    row = child["data"]
    stamp = row["created_utc"]
    if type(stamp) not in (int, float) or stamp <= 0:
        raise CollectionError("Redlisten 发帖时间格式异常")
    return reddit.parse_post(dict(row, id=row["id"].removeprefix("t3_"), title=unescape(row["title"]),
                                  created_utc=int(stamp), url=row.get("url_overridden_by_dest") or row.get("url")), name)


class Client:
    """One run shares a rate limit and a stop signal across all its subreddits."""

    def __init__(self, skip_hosts=()):
        self.skip = HOST in skip_hosts
        self.stopped = self.down = False
        self.requests = self.items = 0
        self.remaining = self.remaining_items = None
        self.next_request = 0

    def _request(self, name, after):
        if self.remaining == 0 or (self.remaining_items is not None and self.remaining_items < SIZE):
            raise _exhausted()
        query = dict(limit=SIZE, t="week")
        if after:
            query["after"] = after
        key = _key()
        if (wait := self.next_request - time.monotonic()) > 0:
            time.sleep(wait)
        self.next_request = time.monotonic() + 2.1  # Free keys allow 30 requests per minute.
        conn = HTTPSConnection(HOST, timeout=24)
        try:
            self.requests += 1
            # A fixed HTTPS host and no redirects. No key in URLs, errors, progress or the shared client.
            conn.request("GET", f"/r/{name}/top.json?{urlencode(query)}",
                         headers={"Authorization": "Bearer " + key, "Accept": "application/json",
                                  "User-Agent": "my-ai-news/0.1 (public news reader)", "Accept-Encoding": "gzip"})
            resp = conn.getresponse()
            status, headers = resp.status, resp.headers
            if (300 <= status < 400 or status in (202, 401, 403, 407, 429, 451)
                    or "Retry-After" in headers or "cf-mitigated" in headers):
                notice = f"Redlisten HTTP {status}，本轮停止请求，请检查密钥或额度"
                if re.fullmatch(r"\d{1,7}", seconds := headers.get("Retry-After", "")):
                    retry = datetime.now(timezone.utc) + timedelta(seconds=int(seconds) + 1)
                    notice += f"，最早重试 {retry.isoformat(timespec='seconds')}"
                raise Restricted(notice)
            if status >= 500:
                raise reddit.Outage(f"Redlisten HTTP {status}，本轮停止请求")
            if status != 200:
                raise CollectionError(f"Redlisten HTTP {status}")
            data = json.loads(response_body(resp))["data"]
            rows, cursor = data["children"], data["after"]
            if not isinstance(rows, list) or len(rows) > SIZE:
                raise CollectionError("Redlisten 周榜列表异常")
            self.items += len(rows)
            self.remaining = _remaining(headers, "quota", 1)
            self.remaining_items = _remaining(headers, "items", len(rows))
            if self.remaining_items == 0 and len(rows) < SIZE:
                # Redlisten shortens the final page to fit the monthly allowance.
                raise _exhausted()
            if headers.get("x-ratelimit-remaining") == "0":
                self.next_request = time.monotonic() + 60
            if any(headers.get(h) == "1" for h in ("x-data-stale", "x-data-partial")):
                raise CollectionError("Redlisten 标记本页为旧缓存或不完整结果")
            if cursor is not None and (not re.fullmatch(r"[-\w=.~+/]{1,500}", cursor) or "rl_live_" in cursor):
                raise CollectionError("Redlisten 翻页标记异常")
            return rows, cursor
        except (OSError, HTTPException):
            raise reddit.Outage("连接 Redlisten 失败，本轮停止请求") from None
        finally:
            conn.close()

    def week(self, name):
        if self.skip:
            raise Restricted(f"按指定跳过 {HOST}，未发起请求", host=HOST)
        if self.stopped:
            raise Restricted("同域名本轮已遇到访问限制，跳过", host=HOST)
        if self.down:
            raise CollectionError("Redlisten 服务出错，本轮未请求此版块")
        try:
            return self._week(name)
        except Restricted as exc:
            self.stopped = True
            raise Restricted(str(exc), host=HOST) from None
        except reddit.Outage:
            self.down = True
            raise
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError, RecursionError, OSError):
            raise CollectionError("无法核对 Redlisten 返回的帖子数据") from None

    def _week(self, name):
        now = datetime.now(timezone.utc)
        start = now - timedelta(days=7)
        found, cursors, after, check_next = {}, set(), None, False
        for _ in range(PAGES):
            rows, after = self._request(name, after)
            if not rows and not after and found:
                return list(found.values())
            low = high = 0
            before = len(found)
            for child in rows:
                post = _post(child, name)
                if post.created > now + timedelta(minutes=5):
                    raise CollectionError("Redlisten 返回了未来的发帖时间")
                if post.id in found:
                    continue
                row = child["data"]
                removed = row.get("removed_by_category") or any(
                    (s or "").strip().lower() in ("[removed]", "[deleted]", "[removed by reddit]")
                    for s in (post.title, row.get("selftext")))
                if post.created < start or removed:
                    continue
                found[post.id] = post
                if post.score >= reddit.MIN_SCORE:
                    high += 1
                elif not row.get("stickied"):
                    low += 1
            if len(found) == before or after in cursors:
                raise CollectionError("Redlisten 周榜为空或翻页没有进展")
            # Rankings fluctuate around 50. Read the whole page, then check beyond it.
            if not after or (check_next and high == 0):
                return list(found.values())
            cursors.add(after)
            check_next |= low >= 3
        raise CollectionError("Redlisten 周榜超过本次分页上限，未读完")

    def usage(self):
        note = f"Redlisten 本轮请求 {self.requests} 次，返回 {self.items} 条"
        if self.remaining is not None and self.remaining_items is not None:
            note += f"，本月预计还可用 {self.remaining} 次、{self.remaining_items} 条"
        if self.requests >= 30:
            note += "，达到每日 30 次提醒线，请留意月额度"
        return note
