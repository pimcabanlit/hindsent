"""Finds booking, order and invoice numbers, and dates, in the words of a message.

docs/history-test.md, Reference numbers, says what counts. `practice/check.py` works the same things out in its own
way, and a test compares the two on a whole mailbox.
"""

import re
from datetime import date, timedelta

LABEL_REACH = 40  # characters after a label in which a number may start
SHORTEST, LONGEST = 5, 24

_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")  # fmt: skip
_MONTH = "|".join([*_NAMES, *(f"{n[:3]}\\.?" for n in _NAMES), "Sept\\.?"])
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_GAP = r"\s{1,3}"  # mail is wrapped at any space
_LONG_DATE = re.compile(
    rf"\b(?:(?P<day>{_DAY}){_GAP}(?:of{_GAP})?(?P<month>{_MONTH})"
    rf"|(?P<month2>{_MONTH}){_GAP}(?P<day2>{_DAY})(?:\s?[-–]\s?(?P<end>\d{{1,2}}))?)(?!\w|-\d)"
    rf"(?:,?\s{{0,3}}(?P<year>(?:19|20)\d\d)\b)?|\b(?P<month3>{_MONTH}),?{_GAP}(?P<year3>(?:19|20)\d\d)\b",
    re.IGNORECASE,
)
_SHORT_DATE = re.compile(
    rf"(?<![\w-])(\d{{1,2}})-?({_MONTH})-?((?:19|20)\d\d)(?![\w-])", re.IGNORECASE
)  # 05-SEP-2026
_ISO_DATE = re.compile(r"(?<![\w-])((?:19|20)\d\d)-(\d\d)-(\d\d)(?:T[\d:.]+Z?)?(?![\w-])")
_SLASH_DATE = re.compile(r"(?<![\d/.-])(\d{1,2})([/.-])(\d{1,2})\2((?:19|20)\d\d)(?![\d/-])")
_CURRENCY = "PHP|USD|EUR|GBP|SGD|AUD|CAD|HKD|JPY"
_NOT_A_NUMBER = [
    _LONG_DATE,
    _SHORT_DATE,
    _ISO_DATE,
    _SLASH_DATE,
    # Money. A bare P needs a comma or cents, because P48213 may well be an order
    re.compile(
        rf"(?:\b(?:{_CURRENCY})|[₱$€£]) ?\d[\d,]*(?:\.\d\d?)?(?![\w-])"
        rf"|\bP ?\d{{1,3}}(?:(?:,\d{{3}})+(?:\.\d\d)?|\.\d\d)(?![\w-])"
        rf"|(?<![\w-])\d[\d,]*(?:\.\d\d)? ?(?:pesos|{_CURRENCY})\b(?! ?\d)",
        re.IGNORECASE,
    ),
    # Phones: with a country or area code, a mobile, 415-555-0100, or any number after "call us at"
    re.compile(
        r"\+\d[\d ()-]{8,}\d|\(0\d{1,2}\) ?\d{3,4}[ -]?\d{4}\b|(?<![\w-])09\d\d[ -]?\d{3}[ -]?\d{4}(?![\w-])"
        r"|(?<![\w-])(?:1-)?\d{3}([.-])\d{3}\1\d{4}(?![\w-])"
        r"|\b(?:call|phone|telephone|tel|mobile|landline|hotline|fax|text|viber)\b"
        r"(?:[ .:]|\b(?:us|at|on|or|no|number|our|the|hotline)\b){0,8}\d[\d ()-]{5,}\d",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:zip|postal)(?: code)?:? \d+\b", re.IGNORECASE),
    re.compile(r", [A-Z]{2} \d{5}(?:-\d{4})?\b"),  # Austin, TX 78701
    re.compile(r"(?<![\w-])(?:19|20)\d\d(?:-(?:19|20)?\d\d)?(?![\w-])"),  # 2026, SY 2025-2026
]  # fmt: skip
_LABEL = re.compile(
    r"\b(?:(booking|confirmation|pnr)|reservation|order|invoice|reference|ref|ticket|tracking|receipt|claim|case"
    r"|warranty|serial|policy)\b",
    re.IGNORECASE,
)
_PIECE = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")
_DIGIT = re.compile(r"\d")


def _pieces(text: str) -> list[tuple[int, str]]:
    """Where each word starts, and the word without hyphens. Parts split by a space are also joined up, when each
    holds a digit: "1234 5678" gives 1234, 5678 and 12345678."""
    for pattern in _NOT_A_NUMBER:
        text = pattern.sub(lambda m: "." * len(m.group()), text)
    found = [(m.start(), m.end(), m.group().replace("-", "")) for m in _PIECE.finditer(text)]
    joined, runs = [], []
    for start, end, word in found:
        if not _DIGIT.search(word):
            runs = []
        else:
            if runs and text[runs[0][1] : start].strip(" "):
                runs = []
            # Longer than any number we look for: no need to carry it on
            runs = [(s, end, w + word) for s, _, w in runs if len(w + word) <= LONGEST]
            joined += [(s, w) for s, _, w in runs]
            runs.append((start, end, word))
    return [(start, word) for start, _, word in found] + joined


def _after_labels(text: str) -> tuple[set[int], set[int]]:
    """Every place where a number may start: after any label, and after a label that airlines use."""
    any_label, airline = set(), set()
    for m in _LABEL.finditer(text):
        reach = range(m.end(), m.end() + LABEL_REACH + 1)
        any_label.update(reach)
        if m.group(1):
            airline.update(reach)
    return any_label, airline


def _shouted(text: str) -> set[int]:
    """Where a word starts that is in capitals because its neighbours are: "BOOKING PROMO: FLY TO MANILA"."""
    found = set()
    for line in re.finditer(r".+", text):
        words = [(line.start() + m.start(), m.group()) for m in re.finditer(r"[^\W\d_]+", line.group())]
        for i, (start, _) in enumerate(words):
            before = words[i - 1][1] if i else ""
            after = words[i + 1][1] if i + 1 < len(words) else ""
            if (before.isupper() and len(before) > 1 and before not in _BEFORE_A_NUMBER) or (
                after.isupper() and len(after) > 3
            ):
                found.add(start)
    return found


_BEFORE_A_NUMBER = {
    "BOOKING",
    "CONFIRMATION",
    "PNR",
    "REFERENCE",
    "REF",
    "NUMBER",
    "NO",
    "CODE",
    "LOCATOR",
    "IS",
}


def reference_numbers(subject: str, text: str) -> frozenset[str]:
    """The numbers that a message gives after a label such as "booking" or "invoice no."."""
    whole = f"{subject}\n{text}"
    any_label, airline = _after_labels(whole)
    if not any_label:
        return frozenset()
    shouted = _shouted(whole) if airline else set()
    return frozenset(
        word
        for start, word in _pieces(whole)
        if start in any_label
        and word == word.upper()
        and (
            (SHORTEST <= len(word) <= LONGEST and _DIGIT.search(word))
            or (start in airline and start not in shouted and re.fullmatch("[A-Z]{6}", word))
        )
    )


def whole_words(subject: str, text: str) -> frozenset[str]:
    """Every word that a reference number could match in a later message, in capitals.

    People don't type capitals, so "inv-2026-0042" matches. Six letters with no digit are different: "manila" is a
    word. They match in capitals, or in small letters after "booking", "confirmation" or "PNR"."""
    whole = f"{subject}\n{text}"
    airline = _after_labels(whole)[1]
    return frozenset(
        word.upper()
        for start, word in _pieces(whole)
        if SHORTEST <= len(word) <= LONGEST and (_DIGIT.search(word) or word.isupper() or start in airline)
    )


def mentions_date_from(day: date, subject: str, text: str, received: date) -> bool:
    """Whether the message names a day that is `day` or later. An unclear date counts when any reading is later."""
    whole = f"{subject}\n{text}"
    for m in _LONG_DATE.finditer(whole):
        if m["month3"]:
            year, month = int(m["year3"]), _month(m["month3"])
            last = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
            if last >= day:
                return True
            continue
        month, first = _month(m["month"] or m["month2"]), int(re.match(r"\d+", m["day"] or m["day2"])[0])
        years = [int(m["year"])] if m["year"] else [received.year - 1, received.year, received.year + 1]
        for number in {first, int(m["end"] or first)}:  # both ends of "October 5-7"
            found = [d for year in years if (d := _date(year, month, number))]
            if not m["year"]:  # the first such day that wasn't already well past when the message came
                found = [d for d in found if d >= received - timedelta(days=60)][:1]
            if any(d >= day for d in found):
                return True
    named = [_date(int(year), int(month), int(number)) for year, month, number in _ISO_DATE.findall(whole)]
    named += [
        _date(int(year), _month(month), int(number)) for number, month, year in _SHORT_DATE.findall(whole)
    ]
    for a, _, b, year in _SLASH_DATE.findall(whole):
        named += [_date(int(year), int(a), int(b)), _date(int(year), int(b), int(a))]
    return any(d >= day for d in named if d)


def _month(name: str) -> int:
    return next(i for i, n in enumerate(_NAMES, 1) if n[:3].lower() == name[:3].lower())


def _date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None
