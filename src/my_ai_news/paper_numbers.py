"""Check numeric evidence in a finding without treating model versions as measurements."""

from decimal import Decimal, InvalidOperation
import re

from .brief_clients import InvalidOutput

# Mask identifiers on BOTH sides. GPT-4.1 cannot supply evidence for a measured 4.1.
_VERSION = re.compile(r"""
    (?<![a-z0-9])(?:
        (?:gpt|chatgpt|claude|opus|sonnet|haiku|gemini|llama|qwen|deepseek|gemma|mistral|phi|grok)
        [\s_‐‑–-]*(?:v|r)?\d+(?:\.\d+)*[a-z]?(?:-\d+(?:\.\d+)?[bmt])?
        | (?:[a-z][a-z0-9_-]*[-_])?v\d+(?:\.\d+)*
        | (?-i:[A-Z])[a-z_]+[-_]?\d+(?:\.\d+)+[a-z]?
        | o[134]
    )(?![a-z0-9])
""", re.IGNORECASE | re.ASCII | re.VERBOSE)
_NUMBER = re.compile(r"(?:(?P<sign>[+\-−正负])\s*)?(?P<number>"
                     r"(?:(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+\-]?\d+)?)")
# Compare common units as written, without inferring conversions or calculating new figures.
_UNITS = {
    "个百分点": ("percentage points", "percentage point", "pp"),
    "%": ("％", "percent", "per cent"),
    "倍": ("times", "×", "x"),
    "ms": ("毫秒", "milliseconds", "millisecond", "msec"),
    "s": ("秒", "seconds", "second", "sec", "secs"),
    "min": ("分钟", "minutes", "minute", "mins"),
    "h": ("小时", "hours", "hour", "hr", "hrs"),
    "天": ("days", "day"),
    "GB": ("吉字节",), "MB": ("兆字节",), "KB": (), "TB": (),
    "GiB": (), "MiB": (), "GB/s": (), "MB/s": (),
    "fps": ("帧/秒", "frames per second"),
    "tokens/s": ("token/s", "tokens per second", "词元/秒"),
    "k": ("千", "thousand"), "M": ("百万", "million"), "B": ("十亿", "billion"), "T": ("万亿", "trillion"),
    "亿": (), "万": (),
}
_ALIASES = {alias.casefold(): key for key, variants in _UNITS.items() for alias in (key, *variants)}
_UNIT = re.compile(r"\s*[-‑]?(" + "|".join(map(re.escape, sorted(_ALIASES, key=len, reverse=True)))
                   + r")(?![a-z])", re.IGNORECASE | re.ASCII)


def _measurements(text, field):
    text = _VERSION.sub(" ", text).replace(r"\%", "%").replace(r"\times", "×")
    # A hyphen between range endpoints is not the sign of the second endpoint.
    text = re.sub(r"(?<=[\d%％])\s*-\s*(?=\d)", " ", text)
    for match in _NUMBER.finditer(text):
        try:
            number = Decimal(match["number"].replace(",", ""))
        except InvalidOperation as exc:
            raise InvalidOutput(field, "无法解析数值") from exc
        if match["sign"] in ("-", "−", "负"):
            number = number.copy_negate()
        unit = _UNIT.match(text, match.end())
        yield number, _ALIASES[unit[1].casefold()] if unit else ""


def check_numbers(finding, quote, field):
    evidence = set(_measurements(quote, field))
    for number, unit in _measurements(finding, field):
        if (number, unit) in evidence:
            continue
        same = sorted(u or "无已识别单位" for n, u in evidence if n == number)
        if same:
            reason = f"数字 {number} 的单位不符，发现为 {unit or '无已识别单位'}，引文为 {'、'.join(same)}"
        elif any(n == number.copy_negate() for n, _ in evidence):
            reason = f"数字 {number} 的正负号与引文不符"
        else:
            reason = f"对应引文中找不到数字 {number}{unit}"
        raise InvalidOutput(field, reason)
