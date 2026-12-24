"""The listed X accounts with their numeric ids.

docs/sources/x/x.md decides which accounts are read. The ids live in a file of
their own because looking one up by name often answers 404 for an account that exists.
"""

from dataclasses import dataclass
from datetime import date, datetime, timezone
from functools import lru_cache
import re
import tomllib

from .catalog import ROOT
from .http import CollectionError, NotFound, Restricted

LIST = ROOT / "docs/sources/x/x.md"
CONFIG = ROOT / "config/x-accounts.toml"
_HEAD = """\
# X 固定名单的数字 ID。FxTwitter 按 ID 读时间线。按用户名查 ID 经常返回 404，所以存在这里。
# 收哪些账号以 docs/sources/x/x.md 为准，这个文件只补 ID。
#
# 新增账号或账号改名：先改 x.md，再运行 ./news x-accounts --fill。改名后 ID 不变，程序按旧 ID 认出新名字。
# checked 是写入时核对过用户名和 ID 对得上的日期（UTC）。
# 有的账号还有 feed，是它在采集库里用的名字，一般是改名前的旧名。删掉会让以前存的内容接不上。
# x.md 里已经没有的账号，程序不删它这一行。它可能是改了名，旧 ID 还要用来认人。

[accounts]
"""


@dataclass(frozen=True)
class Account:
    handle: str
    name: str = ""
    tier: str = ""  # The heading in the list, such as 一级：官方账号
    note: str = ""
    id: str = ""
    filed: str = ""  # The name the library knows it by, when the account has been renamed since

    @property
    def feed(self) -> str:
        return "x/" + (self.filed or self.handle.lower())


@dataclass(frozen=True)
class _Row:
    handle: str
    id: str
    checked: date
    feed: str = ""


def _saved(path=None) -> dict[str, _Row]:
    path = path or CONFIG
    if not path.is_file():
        return {}
    try:
        with path.open("rb") as file:
            data = tomllib.load(file)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{CONFIG.name} 写错了：{exc}") from exc
    rows, numbers, feeds = {}, set(), set()
    try:
        for handle, row in data["accounts"].items():
            number, checked, feed = row["id"], row["checked"], row.get("feed", "")
            place = feed or handle.lower()
            if (not re.fullmatch(r"[A-Za-z0-9_]{1,15}", handle) or not re.fullmatch(r"[1-9][0-9]{0,19}", number)
                    or type(checked) is not date or not re.fullmatch(r"[a-z0-9_]{1,15}(-[0-9]+)?", place)
                    or handle.lower() in rows or number in numbers or place in feeds):
                raise ValueError(f"{CONFIG.name} 里 {handle} 的 ID、日期或 feed 不对，或和别的账号重复")
            numbers.add(number)
            feeds.add(place)
            rows[handle.lower()] = _Row(handle, number, checked, feed)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"{CONFIG.name} 的格式不对，每个账号要有 id 和 checked") from exc
    return rows


def listed() -> dict[str, Account]:
    """Accounts in list order, by lower-case handle."""
    # The reader asks once per post. Read the files again only when one of them changed.
    stamps = [path.stat().st_mtime_ns if path.is_file() else 0 for path in (LIST, CONFIG)]
    return dict(_listed(LIST, CONFIG, *stamps))


def shown() -> dict[str, Account]:
    """The list for display. A mistake in the file of ids must not take down pages that do without them."""
    try:
        return listed()
    except ValueError:
        return dict(_listed(LIST, None, LIST.stat().st_mtime_ns))


@lru_cache(maxsize=2)
def _listed(path, config, *stamps) -> dict[str, Account]:
    saved = _saved(config) if config else {}
    found, tier = {}, ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            tier = line[3:].strip()
        if line.startswith("|") and len(cells := line.split("|")) >= 4:
            match = re.fullmatch(r"<?https://x\.com/([a-zA-Z0-9_]{1,15})>?", cells[2].strip())
            if match:
                key = match[1].lower()
                row = saved.get(key)
                found[key] = Account(match[1], cells[1].strip(), tier, cells[3].strip(),
                                     row.id if row else "", row.feed if row else "")
    return found


def chosen(names=None) -> list[Account]:
    """The named accounts, or the whole list."""
    known = listed()
    if not names:
        return list(known.values())
    result = {}
    for name in names:
        key = name.removeprefix("@").lower()
        if key not in known:
            raise ValueError(f"X 账号 {name} 不在清单中，请核对 docs/sources/x/x.md")
        result[key] = known[key]
    return list(result.values())


def _write(accounts, rows: dict[str, _Row]) -> None:
    """In the order of the list. Whatever is not on it any more goes last."""
    order = dict.fromkeys([key for key in accounts if key in rows] + list(rows))
    lines = [f'{(accounts.get(key) or rows[key]).handle} = {{ id = "{rows[key].id}", checked = {rows[key].checked}'
             + (f', feed = "{rows[key].feed}"' if rows[key].feed else "") + " }" for key in order]
    CONFIG.write_text(_HEAD + "\n".join(lines) + "\n", encoding="utf-8")


def _post_id(address: str) -> str:
    match = re.fullmatch(r"https://(?:x|twitter)\.com/\w{1,15}/status/([1-9][0-9]{0,19})(?:[/?#].*)?", address)
    if not match:
        raise ValueError(f"需要一条帖子的链接，如 https://x.com/OpenAI/status/编号，收到 {address}")
    return match[1]


def fill(api, posts=()) -> int:
    """Find the missing ids by name, or through a post the account wrote. Each is read back before it is saved."""
    accounts, rows = listed(), _saved()
    missing = {key: a for key, a in accounts.items() if not a.id}
    if not missing:
        print(f"{len(accounts)} 个账号都有数字 ID，没有请求")
        return 0
    candidates = {}
    for key in rows.keys() - accounts.keys():
        # An id whose name left the list may belong to one that was renamed.
        try:
            candidates[api.profile("id:" + rows[key].id)[1].lower()] = rows[key].id
        except Restricted:
            raise
        except CollectionError:
            continue
    for address in posts:
        post = api.status(_post_id(address))
        if post.author.lower() not in missing:
            print(f"{address} 的作者 @{post.author} 不是缺 ID 的清单账号，已跳过")
            continue
        candidates[post.author.lower()] = post.author_id
    today = datetime.now(timezone.utc).date()
    for key, account in missing.items():
        try:
            number = candidates.get(key) or api.profile(account.handle)[0]
            name = api.profile("id:" + number)[1]
        except Restricted:
            raise
        except NotFound:
            print(f"@{account.handle} 按用户名没查到。接口常对存在的账号返回 404，"
                  "可以过一会儿再试，或加 --post 给一条它发的帖子")
            continue
        except CollectionError as exc:
            print(f"@{account.handle} 没查到。{exc}")
            continue
        old = next((row for row in rows.values() if row.id == number), None)
        if name.lower() != key or old and old.handle.lower() in accounts:
            print(f"@{account.handle} 查到的 ID {number} 现在属于 @{name}，没有保存，请核对 x.md")
            continue
        feed = ""
        if old:
            # The same account under a new name. Its posts stay where they are, so nothing is read or judged twice.
            feed = old.feed or old.handle.lower()
            del rows[old.handle.lower()]
        place, taken, n = feed or key, {row.feed or row.handle.lower() for row in rows.values()}, 1
        while place in taken:
            # Someone took over the name that a renamed account left behind.
            n += 1
            place = f"{key}-{n}"
        rows[key] = _Row(account.handle, number, today, "" if place == key else place)
        _write(accounts, rows)
        print(f"@{account.handle} 的 ID 是 {number}，"
              + (f"就是以前的 @{old.handle}，存过的内容接着用，" if old else "") + f"已写入 {CONFIG.relative_to(ROOT)}")
    left = [a.handle for key, a in accounts.items() if key not in rows]
    print(f"{len(accounts) - len(left)} / {len(accounts)} 个账号有数字 ID"
          + ("，还缺 " + "、".join("@" + h for h in left) if left else ""))
    return int(bool(left))


def check(api) -> int:
    """Read every account back by id. A new name shows up here. Nothing is written."""
    wrong = 0
    print(f"逐个核对 {len(listed())} 个账号，要几分钟", flush=True)
    for account in listed().values():
        if not account.id:
            print(f"@{account.handle} 没有数字 ID，请运行 ./news x-accounts --fill")
            wrong += 1
            continue
        try:
            name = api.profile("id:" + account.id)[1]
        except Restricted:
            raise
        except CollectionError as exc:
            print(f"@{account.handle} 没能核实。{exc}")
            wrong += 1
            continue
        if name.lower() != account.handle.lower():
            print(f"@{account.handle} 现在叫 @{name}，请核对 x.md 和 {CONFIG.relative_to(ROOT)}")
            wrong += 1
    print(f"核对了 {len(listed())} 个账号，{wrong} 个要处理" if wrong else f"{len(listed())} 个账号的用户名和 ID 都对得上")
    return int(wrong > 0)


def status() -> int:
    accounts = listed()
    left = [a.handle for a in accounts.values() if not a.id]
    extra = sorted(set(_saved()) - set(accounts))
    print(f"清单 {len(accounts)} 个账号，{len(accounts) - len(left)} 个有数字 ID")
    if left:
        print("缺 ID：" + "、".join("@" + h for h in left) + "。运行 ./news x-accounts --fill")
    if extra:
        print(f"{CONFIG.relative_to(ROOT)} 里多出来的：" + "、".join(extra))
    return int(bool(left))


def execute(args) -> int:
    if args.post and not args.fill:
        raise ValueError("--post 要和 --fill 一起用")
    if not args.fill and not args.check:
        return status()
    from .fxtwitter import connect
    return fill(connect(), args.post or ()) if args.fill else check(connect())
