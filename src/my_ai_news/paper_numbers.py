"""Check that the figures of a finding stand in its quote, without treating model versions as measurements.

The same quantity written another way passes: "seven" as 7, 600K as 60 万, "38-54%" as 38% 到 54%,
"by -11.7 points" as 下降 11.7 个百分点. What is turned down is a figure the quote does not hold, one of
another size (6 万 for 600K), and one in another known unit (15 秒 for 15%).
"""

from decimal import MAX_EMAX, MIN_EMIN, Decimal, DecimalException, Inexact, InvalidOperation, localcontext
import re

from .brief_clients import InvalidOutput

# Mask identifiers on BOTH sides. GPT-4.1 cannot supply evidence for a measured 4.1.
_VERSION = re.compile(r"""
    (?<![a-z0-9])(?:
        (?:gpt|chatgpt|claude|opus|sonnet|haiku|fable|mythos|gemini|llama|qwen|deepseek|gemma|mistral|phi|grok)
        [\s_‐‑–-]*(?:v|r)?\d+(?:\.\d+)*[a-z]?(?:-\d+(?:\.\d+)?[bmt])?
        | (?:[a-z][a-z0-9_-]*[-_])?v\d+(?:\.\d+)*
        | (?-i:[A-Z])[a-z_]+[-_]?\d+(?:\.\d+)+[a-z]?(?P<size>-\d+(?:\.\d+)?(?-i:[BMT]))?
        | o[134]
    )(?![a-z0-9])
""", re.IGNORECASE | re.ASCII | re.VERBOSE)
# No sign is read. "Degrades by -11.7 points" is 下降 11.7 分 in Chinese, and which way a figure points is
# said in words on both sides, which no comparison of numbers can check.
_NUMBER = re.compile(r"(?:(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-]?\d+)?")
# "A 2.3--24.1 times reduction" can be reported as a remaining fraction of the original.
# Require the same factor or pair of factors, the direction, and an explicit comparison.
_FACTOR = r"([0-9]+(?:\.[0-9]+)?)"
_REDUCTION = re.compile(r"(?<![\w./+-])" + _FACTOR + r"(?:\s*(?:--?|–|—|to)\s*" + _FACTOR
                        + r")?\s*(?:times|[x×]|-fold)\s+reduction\b", re.IGNORECASE)
_REMAINS = re.compile(r"(?:降到|降至|减至|减少到|减少至|缩减到|缩减至)(?:原来|对照|基线|原先)的\s*1\s*/\s*" + _FACTOR
                      + r"(?:\s*(?:至|到|~|～|–|—|-)\s*1\s*/\s*" + _FACTOR + r")?(?=\s*(?:$|[，。；,;)）]))")
# name: (kind, how many of the kind's base one of it is, other spellings). Kind "" is a plain count, whose
# unit only says how large the number is. Two figures of one kind agree when they come to the same amount.
_UNITS = {
    "个百分点": ("pp", 1, ("percentage points", "percentage point", "pp", "个点")),
    "points": ("points", 1, ("point", "pts")),
    "%": ("%", 1, ("％", "percent", "per cent")),
    "倍": ("times", 1, ("times", "×", "x", "X", "fold")),
    "ms": ("time", Decimal("0.001"), ("毫秒", "milliseconds", "millisecond", "msec")),
    "s": ("time", 1, ("秒", "seconds", "second", "sec", "secs")),
    "min": ("time", 60, ("分钟", "minutes", "minute", "mins")),
    "h": ("time", 3600, ("小时", "个小时", "hours", "hour", "hr", "hrs")),
    "天": ("time", 86400, ("days", "day")),
    "KB": ("bytes", 10**3, ()), "MB": ("bytes", 10**6, ("兆字节",)), "GB": ("bytes", 10**9, ("吉字节",)),
    "TB": ("bytes", 10**12, ()), "MiB": ("bytes", 2**20, ()), "GiB": ("bytes", 2**30, ()),
    "MB/s": ("bytes a second", 10**6, ()), "GB/s": ("bytes a second", 10**9, ()),
    "fps": ("frames a second", 1, ("帧/秒", "frames per second")),
    "tokens/s": ("tokens a second", 1, ("token/s", "tokens per second", "词元/秒")),
    "hundred": ("", 100, ()), "k": ("", 10**3, ("K", "千", "thousand")), "万": ("", 10**4, ()),
    "十万": ("", 10**5, ("hundred thousand",)), "M": ("", 10**6, ("百万", "million")), "千万": ("", 10**7, ()),
    "亿": ("", 10**8, ("hundred million",)), "B": ("", 10**9, ("十亿", "billion")), "百亿": ("", 10**10, ()),
    "千亿": ("", 10**11, ()), "T": ("", 10**12, ("万亿", "trillion")),
}
# A single letter counts only as written. "5 m" is five metres, and "3b" is a part of a figure.
_EXACT = {alias: name for name, (_, _, others) in _UNITS.items() for alias in (name, *others)
          if len(alias) == 1 and alias.isascii() and alias.isalpha()}
_LOOSE = {alias.casefold(): name for name, (_, _, others) in _UNITS.items() for alias in (name, *others)
          if alias not in _EXACT}
_UNIT = re.compile(r"(?P<gap>\s*[-‑]?)(?:(?P<loose>(?i:" + "|".join(map(re.escape, sorted(_LOOSE, key=len, reverse=True)))
                   + r"))|(?P<exact>" + "|".join(_EXACT) + r"))(?![A-Za-z])")
# A range or a list names its unit once, after the last number: 38-54%, 5, 10 and 20 ms, 3 到 5 万.
_JOINED = re.compile(r"\s*(?:-{1,2}|[‐‑–—~～、,，]|,?\s*(?:and|or)|to|through|至|到|和|或|与|及)\s*[+\-−]?\s*", re.IGNORECASE)
# An abstract spells its small numbers out, and a reading in Chinese writes them as digits.
_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
         "sixteen seventeen eighteen nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_SPELLED = re.compile(
    r"(?<![A-Za-z0-9])(?:(?P<tens>" + "|".join(_TENS) + r")(?:-(?P<ones>" + "|".join(_ONES[1:10]) + r"))?"
    r"|(?P<small>" + "|".join(sorted(_ONES, key=len, reverse=True)) + r")"
    r"|(?P<one>an?(?=\s+(?:hundred|thousand|million|billion|trillion)(?![A-Za-z]))|single|once)"
    r"|(?P<two>both)|(?P<twice>twice|doubl(?:e[sd]?|ing))|(?P<thrice>tripl(?:e[sd]?|ing)))"
    r"(?=fold(?![A-Za-z])|[^A-Za-z]|$)", re.IGNORECASE)


def _digits(match):
    if match["tens"]:
        return str(20 + 10 * _TENS.index(match["tens"].lower())
                   + (_ONES.index(match["ones"].lower()) if match["ones"] else 0))
    if match["small"]:
        return str(_ONES.index(match["small"].lower()))
    if match["one"] or match["two"]:
        return "1" if match["one"] else "2"
    return "2 times" if match["twice"] else "3 times"


def _figures(text, field, quote=False, *, variants=()):
    """Resolve each number's explicit or shared unit. Read spelled-out numbers only in quotes,
    so a reading which names a "one-shot" method owes no figure for it."""
    def mask(match):
        # A generic dotted name is weaker evidence than a known family. Keep the size as a
        # number unless the abstract actually names that exact variant, including its suffix.
        if match["size"] and not quote and match[0] not in variants:
            return " " + match["size"]
        return " "

    text = _VERSION.sub(mask, text).replace(r"\%", "%").replace(r"\times", "×")
    if quote:
        text = _SPELLED.sub(_digits, text)
    rows = []
    for match in _NUMBER.finditer(text):
        try:
            number = Decimal(match[0].replace(",", ""))
        except InvalidOperation as exc:
            raise InvalidOutput(field, "无法解析数值") from exc
        unit = _UNIT.match(text, match.end())
        name = (_EXACT.get(unit["exact"]) or _LOOSE[unit["loose"].casefold()]) if unit else ""
        units = {name}
        if quote and unit and unit["exact"] and unit["gap"] and not _UNITS[name][0]:
            units.add("")  # "5 M" may be five million, or five of something whose name is M.
        rows.append((number, name, units, match.start(), unit.end() if unit else match.end()))
    # Work backwards through lists. Once 10 inherits "points" in "10 to 36 points",
    # it cannot also serve as a bare 10 that would match 10%.
    for i in range(len(rows) - 2, -1, -1):
        number, own, _, start, end = rows[i]
        _, shared, _, following, _ = rows[i + 1]
        if not own and shared and _JOINED.fullmatch(text, end, following):
            rows[i] = (number, shared, {shared}, start, end)
    return [(number, own, units) for number, own, units, _, _ in rows]


def _same(found, held):
    """Whether two figures, each a number with the unit written after it, say one quantity."""
    (a, m), (b, n) = found, held
    (kind, size), (other, scale) = (_UNITS[m][:2] if m else ("", 1)), (_UNITS[n][:2] if n else ("", 1))
    if kind == other:
        if size == scale:
            return a == b
        # A scale factor has at most 13 significant digits. Default Decimal precision
        # can round two distinct large measurements to the same value.
        with localcontext() as ctx:
            ctx.prec = max(len(a.as_tuple().digits), len(b.as_tuple().digits)) + 13
            ctx.Emax, ctx.Emin = MAX_EMAX, MIN_EMIN
            ctx.traps[Inexact] = True
            try:
                return a * size == b * scale
            except DecimalException:
                return False  # Another figure in this quote could still match exactly.
    if not m or not n:
        # One side names no unit this program knows: 每秒 30 帧 for 30 fps, 24.5% for a bare 24.5 that
        # stands beside other percentages. Only the number can be compared.
        return a == b
    return {kind, other} == {"pp", "points"} and a == b  # Points of accuracy are percentage points.


def _equivalent_factors(finding, quote):
    def factors(match):
        return tuple(Decimal(n) for n in match.groups() if n)

    reductions = {factors(m) for m in _REDUCTION.finditer(quote)}

    def compare(match):
        values = factors(match)
        if values not in reductions or min(values) <= 1:
            return match[0]
        return " 到 ".join(n + "倍" for n in match.groups() if n)

    return _REMAINS.sub(compare, finding)


def check_numbers(finding, quote, field, *, abstract=""):
    variants = {m[0] for m in _VERSION.finditer(abstract or quote) if m["size"]}
    if "/" in finding:
        finding = _equivalent_factors(finding, quote)
    evidence = {(number, unit) for number, _, units in _figures(quote, field, quote=True) for unit in units}
    for number, own, units in _figures(finding, field, variants=variants):
        if any(_same((number, unit), held) for unit in units for held in evidence):
            continue
        same = sorted({unit or "无已识别单位" for held, unit in evidence if held == number})
        if same:
            reason = f"数字 {number} 的单位不符，发现为 {own or '无已识别单位'}，引文为 {'、'.join(same)}"
        else:
            reason = f"对应引文中找不到数字 {number}{own}"
        raise InvalidOutput(field, reason)
