"""Choose reading links for the daily digest. These groups never become event evidence."""
from collections import defaultdict
from itertools import combinations
import re
from typing import NamedTuple
import unicodedata


def followups(rows):
    """Only compare stories already related and folded together on this day."""
    best = {}
    for row in rows:
        if row["nested"] and row.get("relation") == "后续" and (row["top"] or row["count"] > 1):
            # The reader supplies siblings in descending weight order.
            best.setdefault(row["root"], row)
    return best


_NAME = re.compile(r"(?<![a-z0-9.-])(?=([a-z][a-z0-9-]{2,})\s+([a-z][a-z0-9-]{2,})(?![a-z0-9.-]))")
_NUMBER = re.compile(r"(?<![a-z0-9.])\d{2,}(?:\.\d+)*(?![a-z0-9.])%?")
_HAN = re.compile(r"[\u3400-\u9fff]+")
_BYLINE = re.compile(r"^(?:发帖人|开发者|作者|用户)称?")


class _Signals(NamedTuple):
    names: set
    numbers: set
    words: set
    details: set
    context: set
    phrases: set
    original: set


def _signals(row, original):
    def words(text, n):
        return {run[i:i + n] for run in _HAN.findall(text) for i in range(len(run) - n + 1)}

    def numbers(text):
        return {s for s in _NUMBER.findall(text) if not re.fullmatch(r"(19|20)\d\d", s)}

    def clean(field):
        return _BYLINE.sub("", unicodedata.normalize("NFKC", row.get(field, "")).casefold())

    title = clean("title")
    text = title + " " + clean("summary")
    names = set(_NAME.findall(title))
    extra = set(re.findall("[a-z]{5,}", original.casefold())) - {word for pair in names for word in pair}
    return _Signals(names, numbers(title), words(title, 2), numbers(text), words(text, 2), words(title, 4), extra)


def _anchors(a, b):
    """A name alone often connects different announcements about the same product."""
    common = _Signals(*(x & y for x, y in zip(a, b)))
    anchors = common.numbers if len(common.words) >= 4 else set()
    if (common.phrases and common.original) or (common.details and len(common.context) >= 4):
        anchors.update(common.names)
    return anchors


def _eligible(a, b):
    if a["channel"] == b["channel"] == "producthunt":
        return False  # A shared platform name often describes two different tools.
    return any(r["pending"] and r["places"][0] in ("新闻", "社区") for r in (a, b))


def _groups(rows, signals):
    # Every link in a group must match one central card on *the same* name or figure.
    # Never join two groups by following a chain of shared names.
    peers = defaultdict(set)
    for i, j in combinations(range(len(rows)), 2):
        if not _eligible(rows[i], rows[j]):
            continue
        for anchor in _anchors(signals[i], signals[j]):
            peers[i, anchor].add(j)
            peers[j, anchor].add(i)
    return sorted({tuple(sorted({i, *others})) for (i, _), others in peers.items()},
                  key=lambda group: (-len(group), group))


def _previous(library, row):
    if row.get("relation") == "后续" and not row["pending"]:
        parent = library.told.get(row.get("parent"))
        if parent and (day := parent.info.get("collected_day")) and day < row["collected_day"]:
            return parent.info
    return None


def developments(library, ranked):
    """Reserve at most one place after the first two for a well-covered change in an earlier story."""
    seen = set()
    for i, row in enumerate(ranked):
        family = row.get("root") or row["id"]
        if family in seen:
            continue
        seen.add(family)
        if row.get("relation") != "后续" or row["pending"] or row["count"] < 3:
            continue
        parent = _previous(library, row)
        if not parent or parent["count"] < 2:
            continue
        desks = {c.feed for c in library.told[row["id"]].story.cards
                 if c.channel == "news" and not library.entries[c.id].info.get("more")}
        if len(desks) >= 3:
            if i <= 2:
                break
            # Keep high-priority stories on the first page when an update takes a place.
            # Compare just the displaced candidates, without the digest's first-hand bonus.
            rest = [r for r in ranked[2:5] if r["id"] != row["id"]]
            rest.sort(key=lambda r: (not r["top"], -r["weight"]))
            tail = [r for r in ranked[5:] if r["id"] != row["id"]]
            return [*ranked[:2], row, *rest, *tail]
    return ranked


def _siblings(rows):
    """An earlier parent may be off this day's page. Retain each distinct follow-up as a link."""
    families = defaultdict(list)
    for i, row in enumerate(rows):
        if (not row["pending"] and row.get("parent") and row.get("relation") == "后续"
                and (row["count"] > 1 or row["top"])):
            families[row["parent"]].append(i)
    return [tuple(indices) for indices in families.values() if len(indices) > 1]


def digest(library, ranked):
    """Keep earlier coverage reachable without treating it as another source of today's development."""
    picks = _grouped(library, ranked)
    for i, row in enumerate(picks):
        if earlier := _previous(library, row):
            picks[i] = dict(row, earlier={k: earlier[k] for k in ("id", "title", "collected_day")})
    return picks


def _grouped(library, ranked):
    """Keep every original link. Only use a shared slot when another readable story can fill it."""
    top = ranked[:10]
    siblings = _siblings(top)
    if len(ranked) <= 10 or not (siblings or any(row["pending"] for row in top)):
        return top

    def signals_for(row):
        lead = library.told[row["id"]].story.cards[0]
        return _signals(row, getattr(lead, "original", ""))

    signals = [signals_for(r) for r in top]
    groups = siblings + _groups(top, signals)
    if not groups:
        return top
    spares = []
    for row in ranked[10:20]:
        cards = library.told[row["id"]].story.cards
        if all(library.entries[c.id].info.get("more") for c in cards):
            continue
        if row.get("root") and any(r.get("root") == row["root"] for r in top + spares):
            continue
        candidate = signals_for(row)
        if any(_anchors(candidate, s) or candidate.names & s.names for s in signals):
            continue
        spares.append(row)
        signals.append(candidate)
    used, skipped = set(), set()
    for group in groups:
        if used.intersection(group) or len(skipped) + len(group) - 1 > len(spares):
            continue
        main, *others = group
        links = [dict(id=top[i]["id"], title=top[i]["title"]) for i in others]
        if group in siblings:
            for link, i in zip(links, others):
                link.update(related=True, summary=top[i]["summary"])
        top[main] = dict(top[main], also=links)
        skipped.update(others)
        used.update(group)
    chosen = [row for i, row in enumerate(top) if i not in skipped] + spares[:len(skipped)]
    # When two developments share a slot, avoid filling that opening on the first page
    # with another branch of the same story. Keep its position on the second page.
    families = {r["root"] for r in chosen[:5] if r.get("root") and
                any(a.get("related") for a in r.get("also", ()))}
    if families:
        original = {r["id"] for r in top[:5]}
        for i, row in enumerate(chosen[:5]):
            if row["id"] in original or row["top"] or row.get("root") not in families:
                continue
            for j, other in enumerate(chosen[5:], 5):
                if other.get("root") in families or (not other["top"] and other["count"] < 2):
                    continue
                if any(not library.entries[c.id].info.get("more") for c in library.told[other["id"]].story.cards):
                    chosen[i], chosen[j] = other, row
                    break
    return chosen
