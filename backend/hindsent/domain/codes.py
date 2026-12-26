"""Finds one-time codes and password-reset mail. Such a message is taken out before Claude or Box could see it.

A plain word and pattern check (docs/history-test.md, The cut copy). It leans towards taking a message out: that
costs nothing, because the message stays in the mailbox and is listed for the owner. A warning such as "never share
your OTP" isn't enough by itself, or half of a bank's mail would go.
"""

import re
import unicodedata

NAMES_A_CODE = (
    r"(?:one[- ]?time|verification|verify|security|log[- ]?in|sign[- ]?in|access|authentication|authori[sz]ation|"
    r"activation|unlock|recovery|backup|2fa|mfa|two[- ](?:factor|step))"
    r" (?:pass ?codes?|codes?|passwords?|pins?)|\botps?\b|\b(?:temporary|new) (?:password|pin|passcode)\b"
)
IN_SUBJECT = re.compile(
    rf"{NAMES_A_CODE}|\bverify (?:that )?it[' ]?i?s you\b"
    r"|\b(?:reset|recover|forgot|forgotten|change)\b.{0,20}\b(?:password|passcode|m?pin)\b"
    r"|\b(?:password|passcode|m?pin) (?:reset|recovery|change)\b|\b(?:log|sign)[- ]?in link\b|\bmagic link\b"
)
# A code beside the words that name it: 4 to 8 digits, perhaps split or with a letter in front, or 6 to 8 mixed.
DIGITS = r"(?<![\w-])(?:(?:[a-z]{1,3}-)?\d{4,8}|\d{3}[- ]\d{3,4})(?![\w-])"
CODE = rf"(?:{DIGITS}|(?<![\w-])(?=[a-z]*\d)(?=\d*[a-z])[a-z0-9]{{6,8}}(?![\w-]))"
SAME_SENTENCE = r"(?:[^.!?]|\.(?=\d))"
# Shops and airlines say "booking code" and "confirmation code" too. Those are what the owner needs, so for the
# first there must be no such word, and for the second only digits count.
PLAIN_CODE = r"\b(?:your|this|the|following) (?:(?!booking|reservation|order|tracking|reference|confirmation)\w+ )?(?:pass)?code\b"
BESIDE = re.compile(
    rf"(?:{NAMES_A_CODE}|{PLAIN_CODE}){SAME_SENTENCE}{{0,80}}?{CODE}"
    rf"|{CODE}{SAME_SENTENCE}{{0,30}}(?:{NAMES_A_CODE})"
    rf"|\bconfirmation code\b{SAME_SENTENCE}{{0,8}}?{DIGITS}"
)
LINK = re.compile(
    r"\b(?:reset|recover|choose a new|create a new|set a new|change)\b.{0,30}\b(?:password|passcode|m?pin)\b"
    r"|\b(?:log|sign)[- ]?in link\b|\bmagic link\b|\b(?:link|button)\b.{0,40}\b(?:log|sign) (?:you )?in\b"
)
# What a real reset or sign-in link says and an ordinary email about passwords doesn't: it runs out, or was asked for.
SHORT_LIVED = re.compile(
    r"\b(?:expires?|valid|works?|within|for)\b.{0,20}\b(?:\d+|one|an|a few) ?(?:min(?:ute)?s?|h(?:ou)?rs?)\b"
    r"|\b(?:didn't|did not|wasn't|was not|weren't) (?:you|request|ask|make|try)|\byou (?:have )?(?:asked|requested)\b"
    r"|\b(?:someone|we) (?:has |have )?(?:asked|requested|received a request)\b|\bif (?:it|this) was(?:n't| not)? you\b"
)
SHOPPING = re.compile(r"\b(?:promo|discount|voucher|coupon|gift|referral|zip|postal|area|qr|dress) codes?\b")


def is_code(subject: str, text: str) -> bool:
    subject, text = _plain(subject), _plain(text)
    if IN_SUBJECT.search(subject):
        return True
    return bool(
        BESIDE.search(text) or BESIDE.search(subject) or (LINK.search(text) and SHORT_LIVED.search(text))
    )


def _plain(text: str) -> str:
    """Small letters, straight quotes and single spaces, and look-alike or invisible characters undone."""
    text = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")
    text = re.sub(r"\s+", " ", text.casefold().replace("’", "'"))
    return SHOPPING.sub("offer", text)
