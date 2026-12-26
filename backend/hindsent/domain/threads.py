"""Works out which messages belong to one conversation."""

from collections.abc import Iterable

from .mailbox import Message


def threads(messages: Iterable[Message]) -> dict[str, int]:
    """Message ID to thread number, counted from 1 in the order the threads began.

    Two messages share a thread when Gmail says so, or when one answers the other: Gmail doesn't join mail that was
    added to a mailbox. Only the messages given here count, so a later one can never tie two earlier ones together.
    """
    messages = sorted(messages, key=lambda m: (m.received_at, m.id))
    known = {m.id for m in messages}
    leads: dict[tuple[str, str], tuple[str, str]] = {}

    def first(name: tuple[str, str]) -> tuple[str, str]:
        while leads.setdefault(name, name) != name:
            leads[name] = leads[leads[name]]
            name = leads[name]
        return name

    for m in messages:
        leads[first(("message", m.id))] = first(("thread", m.thread_id))
        if m.in_reply_to in known:
            leads[first(("message", m.id))] = first(("message", m.in_reply_to))
    numbers: dict[tuple[str, str], int] = {}
    return {m.id: numbers.setdefault(first(("message", m.id)), len(numbers) + 1) for m in messages}
