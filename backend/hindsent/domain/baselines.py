"""The two plain rules that Fleur has to beat (docs/history-test.md, Compared with). Neither can see past the cutoff."""

from datetime import timedelta

from .regrets import signs_before
from .rules import Mail, Outcome, RuleSet, run

LOOK_BACK = timedelta(days=90)
SIMPLE_RULE = RuleSet.model_validate_json(
    '{"version":1,"rules":[{"id":"simple-rule","action":"trash",'
    '"when":{"category":["promotions"],"older_than_days":365}}]}'
)


def simple_rule(mail: Mail) -> Outcome:
    return run(SIMPLE_RULE, mail)


def look_back(mail: Mail) -> Outcome:
    """Checks each bulk sender on its last 90 days, then trashes what is older. A sender with nothing in those
    90 days is left alone, because nothing was checked."""
    start = mail.copy.cutoff - LOOK_BACK
    bulk = {f.sender for f in mail.candidates if f.message.is_bulk}
    recent = {
        f.message.id: f.sender for f in mail.candidates if f.sender in bulk and f.message.received_at >= start
    }
    needed = {recent[i] for i in signs_before(mail.copy, frozenset(recent), start).needs}
    safe = set(recent.values()) - needed
    cleared = {
        f.message.id: "look-back"
        for f in mail.candidates
        if f.sender in safe and f.message.received_at < start
    }
    return Outcome(len(mail.candidates), cleared, {"look-back": len(cleared)})
