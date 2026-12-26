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
_LONG_DATE = re.compile(
    rf"\b(?:(?P<day>{_DAY}) (?:of )?(?P<month>{_MONTH})|(?P<month2>{_MONTH}) (?P<day2>{_DAY}))(?!\w|-?\d)"
    rf"(?:,? ?(?P<year>(?:19|20)\d\d)\b)?|\b(?P<month3>{_MONTH}),? (?P<year3>(?:19|20)\d\d)\b",
    re.IGNORECASE,
)
_ISO_DATE = re.compile(r"\b((?:19|20)\d\d)-(\d\d)-(\d\d)\b")
_SLASH_DATE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/((?:19|20)\d\d)(?![\d/])")
_NOT_A_NUMBER = [
    _LONG_DATE,
    _ISO_DATE,
    re.compile(r"(?:\b(?:PHP|USD|EUR|SGD|P)|[₱$€£]) ?\d[\d,]*(?:\.\d\d?)?(?![\w-])|\b\d[\d,]*(?:\.\d\d)? ?(?:pesos|PHP|USD)\b"),
    re.compile(r"\+\d[\d ()-]{8,}\d|\(0\d{1,2}\) ?\d{3,4}[ -]?\d{4}\b|(?<![\w-])09\d\d[ -]?\d{3}[ -]?\d{4}(?![\w-])"),
    re.compile(r"\b(?:zip|postal) code:? \d+\b", re.IGNORECASE),
    re.compile(r"(?<![\w-])(?:19|20)\d\d(?![\w-])"),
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


def reference_numbers(subject: str, text: str) -> frozenset[str]:
    """The numbers that a message gives after a label such as "booking" or "invoice no."."""
    whole = f"{subject}\n{text}"
    any_label, airline = set(), set()
    for m in _LABEL.finditer(whole):
        reach = range(m.end(), m.end() + LABEL_REACH + 1)
        any_label.update(reach)
        if m.group(1):
            airline.update(reach)
    if not any_label:
        return frozenset()
    return frozenset(
        word
        for start, word in _pieces(whole)
        if start in any_label
        and word == word.upper()
        and (
            (SHORTEST <= len(word) <= LONGEST and _DIGIT.search(word))
            or (start in airline and re.fullmatch("[A-Z]{6}", word))
        )
    )


def whole_words(subject: str, text: str) -> frozenset[str]:
    """Every word that a reference number could match in a later message."""
    return frozenset(word for _, word in _pieces(f"{subject}\n{text}") if SHORTEST <= len(word) <= LONGEST)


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
        month, number = _month(m["month"] or m["month2"]), int(re.match(r"\d+", m["day"] or m["day2"])[0])
        years = [int(m["year"])] if m["year"] else [received.year - 1, received.year, received.year + 1]
        found = [d for year in years if (d := _date(year, month, number))]
        if not m["year"]:  # the first such day that wasn't already well past when the message came
            found = [d for d in found if d >= received - timedelta(days=60)][:1]
        if any(d >= day for d in found):
            return True
    for a, b, c in _ISO_DATE.findall(whole):
        if (d := _date(int(a), int(b), int(c))) and d >= day:
            return True
    return any(
        (d := _date(int(year), int(month), int(number))) and d >= day
        for a, b, year in _SLASH_DATE.findall(whole)
        for month, number in ((a, b), (b, a))
    )


def _month(name: str) -> int:
    return next(i for i, n in enumerate(_NAMES, 1) if n[:3].lower() == name[:3].lower())


def _date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None
