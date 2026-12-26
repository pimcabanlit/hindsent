"""Finds one-time codes and password-reset mail. Such a message is taken out before Claude or Box could see it.

A plain word and pattern check (docs/history-test.md, The cut copy), for English and Tagalog. It leans towards taking a
message out: that costs little, because the message stays in the mailbox and is listed for the owner. A warning such as
"never share your OTP" isn't enough by itself, or half of a bank's mail would go.
"""

import re
import unicodedata

# Words that name a code by themselves
NAMES_A_CODE = (
    r"(?:one[- ]?time|single[- ]use|pang-?isahang(?: gamit(?: na)?)?|verification|verify|security|log[- ]?in|sign[- ]?in|"
    r"access|authentication|authori[sz]ation|activation|unlock|recovery|backup|2fa|mfa|two[- ](?:factor|step))"
    r" (?:pass ?codes?|codes?|numbers?|passwords?|pins?)|\botps?\b"
    r"|\b(?:temporary|new|pansamantalang|bagong) (?:password|pin|passcode)\b(?! (?:policy|policies|rules?))"
)
# "Code" and "PIN" alone count too, but only with digits nearby
MAY_BE_ONE = rf"(?:{NAMES_A_CODE}|\b(?:pass ?)?code\b(?! (?:review|base|of|editor|sample|snippet|block|freeze))|\bm?pin\b|\btac\b)"
PASSWORD = r"\b(?:password|passcode|m?pin)\b"

# 4 to 8 digits, perhaps split in two, spaced out, or with letters and a hyphen in front. Not a phone number or a price
DIGITS = (
    r"(?<![\w-])(?<!\d )(?<!php )(?<!usd )(?<![₱$])"
    r"(?<!order )(?<!invoice )(?<!reference )(?<!ref )(?<!receipt )(?<!ending )(?<!ending in )(?<!account )(?<!room )"
    r"(?:(?:[a-z]{1,3}-)?\d{4,8}|\d{3}[- ]\d{3,4}|\d(?: \d){3,7})(?![\w-]|[ ]\d)(?!,\d)"
)
NOT_A_YEAR = r"(?!(?:19|20)\d\d\b)"
MIXED = r"(?<![\w-])(?=[a-z]*\d)(?=\d*[a-z])[a-z0-9]{6,8}(?![\w-])"  # 9f3k2m7p
SAME_SENTENCE = r"(?:[^.!?]|\.(?=\d))"

SHOWN = re.compile(
    rf"(?:{NAMES_A_CODE}) ?(?:is|ay)? ?: ?[a-z0-9]+(?:-[a-z0-9]+)+\b"  # plum-ivory-salt
    rf"|{NOT_A_YEAR}{DIGITS}.{{0,60}}?\b(?:expires?|valid (?:for|lang))\b.{{0,20}}?\b\d+ ?min"
    rf"|"
    rf"(?:{NAMES_A_CODE}){SAME_SENTENCE}{{0,80}}?(?:{DIGITS}|{MIXED})"
    rf"|{MAY_BE_ONE}.{{0,120}}?{NOT_A_YEAR}{DIGITS}"
    rf"|{DIGITS} ?(?:is|as|ay|ang|yung|-|:) .{{0,40}}?{MAY_BE_ONE}"
    rf"|{DIGITS}{SAME_SENTENCE}{{0,30}}(?:{NAMES_A_CODE})"
    rf"|\b(?:enter|use|type|gamitin|ilagay|i-enter)\b.{{0,20}}?{DIGITS} (?:to|para) .{{0,20}}?\b"
    rf"(?:confirm|verify|ma-?verify|log[- ]?in|mag-?log[- ]?in|sign[- ]?in|continue)\b"
    rf"|\b(?:verify|confirm) your (?:identity|account|e-?mail|phone|number|log-?in)\b.{{0,60}}?{NOT_A_YEAR}{DIGITS}"
)
# "Type 73914 on the sign-in page": no word for a code, but the message is about getting in
ASKED_FOR = re.compile(
    rf"\b(?:enter|type|input|key in|approve|ilagay|i-enter|gamitin)\b.{{0,20}}?{NOT_A_YEAR}{DIGITS}|{NOT_A_YEAR}{DIGITS} is what you need\b"
)
GETTING_IN = re.compile(
    r"\bfinish (?:logging|signing) in\b|"
    r"\b(?:log|sign)(?:ging|ning)?[- ]?in\b|\bverif\w+|\b(?:confirm|kumpirmahin)\b|\b(?:is this|was this|it's) you\b|\bnew device\b"
    r"|\bma-?verify\b|\bmag-?log"
)
IN_SUBJECT = re.compile(
    rf"{NAMES_A_CODE}|\bverify (?:that )?it[' ]?i?s you\b"
    r"|\b(?:reset|resetting|i-reset|recover|forgot|forgotten|nakalimutan|change|palitan|create|set(?: up)?|choose)\b"
    rf".{{0,20}}{PASSWORD}"
    rf"|{PASSWORD} (?:reset|recovery|change)\b|\b(?:e-?mail|account|identity) verification\b|\b(?:log|sign)[- ]?in link\b|\bmagic link\b"
)

# Links that let somebody in
RUNS_OUT = r"(?:\d+|one|an|a few|isang) ?(?:min(?:ute)?s?|minuto|h(?:ou)?rs?|oras)\b"
URL = r"https?://"
LETS_IN = re.compile(
    rf"\b(?:forgot|forgotten) your {PASSWORD}.{{0,60}}{URL}|\bapprove (?:the|this|your) (?:new )?(?:device|log-?in|sign-?in)\b.{{0,40}}{URL}"
    rf"|\b(?:log|sign) (?:you )?in\b.{{0,60}}{URL}.{{0,60}}\bonce\b"
    rf"|"
    rf"\blink\b.{{0,40}}\b(?:expires?|valid|works?|mag-?e?-?expire)\b.{{0,20}}\b{RUNS_OUT}"
    rf"|\b(?:reset|set|create|choose|pick|recover|i-reset|gumawa|palitan|nakalimutan)\b.{{0,30}}{PASSWORD}.{{0,40}}{URL}"
    rf"|\bregain access\b|\b(?:(?:log|sign)[- ]?in link|link to (?:log|sign) in)\b.{{0,60}}{URL}|\bmagic link\b"
    rf"|\b(?:verify|confirm|activate) your (?:identity|account|e-?mail)\b.{{0,60}}{URL}|{URL}\S* to (?:verify|confirm|activate)\b"
    rf"|\bcode\b.{{0,30}} (?:to|para) (?:mag-?)?(?:log|sign)[- ]?in\b"
    rf"|\b(?:verify|confirm) your (?:identity|account|e-?mail)\b.{{0,60}}{URL}"
    rf"|\b(?:log|sign) (?:you )?in\b.{{0,60}}{URL}.{{0,60}}\b(?:valid|expires?)\b.{{0,20}}\b{RUNS_OUT}"
)
LINK = re.compile(
    rf"\b(?:reset|recover|choose a new|create a new|set a new|change|palitan|i-reset)\b.{{0,30}}{PASSWORD}"
    r"|\b(?:log|sign)[- ]?in link\b|\b(?:link|button)\b.{0,40}\b(?:log|sign) (?:you )?in\b"
)
# What a real reset or sign-in link says and an ordinary email about passwords doesn't: it runs out, or was asked for
SHORT_LIVED = re.compile(
    rf"\b(?:expires?|mag-?e?-?expire|valid|works?|within|for|loob ng)\b.{{0,20}}\b{RUNS_OUT}"
    r"|\b(?:didn't|did not|wasn't|was not|weren't) (?:you|request|ask|make|try)|\byou (?:have )?(?:asked|requested)\b"
    r"|\b(?:someone|we) (?:has |have )?(?:asked|requested|received a request)\b|\bif (?:it|this) was(?:n't| not)? you\b"
)

# "Code" in these is something else, and so is an airline's or a hotel's confirmation code
OTHER_CODES = re.compile(
    r"\b(?:promo|discount|voucher|coupon|gift|referral|zip|postal|area|qr|dress|bar|colou?r|product|item|store|branch|error|"
    r"source|country|swift|tax|booking|reservation|order|tracking|reference|student|class|course) codes?\b"
    r"|\b(?:to|learn|we) code\b|\bcode (?:ng|we|you|they) (?:dress|wrote|write)\b|\bm?pin (?:of|number of|on the map|code of)\b"
)
TRAVEL = re.compile(
    r"\b(?:flight|airlines?|airways|booking|reservation|itinerary|passengers?|hotel|check-?in|boarding)\b"
)
CONFIRMATION = re.compile(r"\bconfirmation codes?\b")
WARNING = re.compile(
    r"\b(?:never|do not|don't|will not|won't|huwag|wag)\b[^.!?]{0,60}\b(?:share|give|ask|disclose|send|ibigay|ibahagi|ishare)\b[^.!?]*"
    r"|\b(?:never|huwag|wag)\b[^.!?]*"
)


def is_code(subject: str, text: str) -> bool:
    subject, text = _plain(subject), _plain(text)
    if TRAVEL.search(subject) or TRAVEL.search(text):
        subject, text = CONFIRMATION.sub("offer", subject), CONFIRMATION.sub("offer", text)
    if IN_SUBJECT.search(WARNING.sub(" ", subject)):
        return True
    whole = f"{subject} . {text}"
    calm = WARNING.sub(" ", whole)  # what is left when the warnings are gone
    if re.fullmatch(rf" ?{DIGITS}\.? ?", text) and re.search(rf"{MAY_BE_ONE}|{GETTING_IN.pattern}", subject):
        return True
    if ASKED_FOR.search(calm) and GETTING_IN.search(calm):
        return True
    if SHOWN.search(calm) or LETS_IN.search(calm):
        return True
    return bool(LINK.search(calm) and SHORT_LIVED.search(calm)) or bool(_IN_A_WARNING.search(whole))


# "Do not share 482913, your OTP, with anyone"
_IN_A_WARNING = re.compile(
    rf"(?:{NAMES_A_CODE}){SAME_SENTENCE}{{0,40}}?{DIGITS}|{DIGITS}{SAME_SENTENCE}{{0,20}}(?:{NAMES_A_CODE})"
)


def _plain(text: str) -> str:
    """Small letters, straight quotes and single spaces, and look-alike or invisible characters undone."""
    text = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")
    text = re.sub(r"\s+", " ", text.casefold().replace("’", "'"))
    return OTHER_CODES.sub("offer", text)
