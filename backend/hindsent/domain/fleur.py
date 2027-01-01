"""Fleur's lines, as templates in code filled with counted numbers (look-and-feel.md, The lines). Nothing here is
written by the model: it picks which question it is, and these words say the answer.

A sentence never holds words that someone typed: a goal's name or a planner entry is given beside
it as `quote`, which the page shows as quoted plain text, cut to a fixed length.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from . import ask as asking
from . import brief as brief_
from . import corrections, schedule
from .afford import Counted
from .planner import Event
from .standing import Standing

INVESTING = "I can't help with investing. I can tell you whether something fits your plan."
OTHER = "I can only tell you whether something fits your plan, such as a ₱5,000 phone next month."
NO_PAY = "Your plan has no pay in it, so I can't count what it leaves."


@dataclass(frozen=True)
class Said:
    text: str
    quote: str | None = None
    # the quote leads, as what the sentence is about: a coming cost's planner entry (Pim, Dec 28)
    quote_first: bool = False


def pesos(amount: Decimal) -> str:
    """₱1,234 or ₱1,234.50: exact, with centavos only when there are some."""
    amount = amount.quantize(Decimal("0.01"))
    text = f"{abs(amount):,.2f}"
    return "₱" + (text.removesuffix(".00"))


def day(when: date) -> str:
    return f"{when:%b} {when.day}"


def afford(c: Counted) -> list[Said]:
    """The answer first, naming the price it counted, then each number it came from."""
    price = pesos(c.price)
    if c.verdict == "fits":
        first = f"Yes, {price} fits. Your plan leaves {pesos(c.left)} through {day(c.until)}, and {pesos(c.after)} after it."
    elif c.verdict == "short":
        leaves = f"leaves {pesos(c.left)}" if c.left > 0 else "leaves nothing spare"
        first = f"Not yet. Your plan {leaves} through {day(c.until)}, so {price} would be {pesos(-c.after)} short."
    else:
        some = "one planned cost has" if len(c.unknown) == 1 else f"{len(c.unknown)} planned costs have"
        first = (f"{price} fits on these numbers, with {pesos(c.after)} to spare through {day(c.until)}, but {some} no "
                 "amount yet, so I can't be sure.")  # fmt: skip
    out = [Said(first)]
    if c.amounts > 1:
        out.append(
            Said(
                f"Your question names more than one amount, so please check that {price} is the price you meant."
            )
        )
    over = "this month" if c.months == 1 else f"{c.months} months"
    if c.free_a_month >= 0:
        out.append(Said(f"Your pay is {pesos(c.pay)} a month and your lines take {pesos(c.lines)}, which leaves "
                        f"{pesos(c.free_a_month)} a month, {pesos(c.free)} over {over}."))  # fmt: skip
    else:
        out.append(
            Said(f"Your lines take {pesos(-c.free_a_month)} a month more than your pay of {pesos(c.pay)}.")
        )
    for need in c.goals:
        months = "1 month" if need.months == 1 else f"{need.months} months"
        out.append(Said(f"This goal needs {pesos(need.a_month)} a month more than its line gives, "
                        f"{pesos(need.total)} over {months}.", need.goal))  # fmt: skip
    for cost in c.costs:
        if cost.pesos is None:
            out.append(
                Said(f"A planned cost on {day(cost.day)} has no amount yet, so it isn't counted.", cost.title)
            )
            continue
        basis = "your own price" if cost.basis == "typed" else "what a similar time cost you"
        out.append(Said(f"A planned cost on {day(cost.day)} has no line: {pesos(cost.pesos)}, from {basis}.",
                        cost.title))  # fmt: skip
        if cost.goal is not None:
            out.append(Said("It may be part of a goal's savings too, so it may be counted twice.", cost.goal))
    if c.until < c.month_end:
        out.append(
            Said(
                f"I can see your planner only through {day(c.until)}, so later costs that month aren't counted."
            )
        )
    out.append(Said("This is your plan's view. Spending isn't counted until I keep your log."))
    return out


ASKED = {
    "answered": "Here is what I found.",
    "nothing_found": "I looked, and found nothing in your plan, planner or spending that answers this.",
    "investing": INVESTING,
    "not_money": "I can answer questions about your plan, your planner and your spending, and nothing else.",
}


def ask(reply: "asking.Reply", session: "asking.Session") -> list[Said]:
    """Her reply to an open question, after `ask.check`: a fixed lead, then each row she pointed at, in her order,
    said by a template. Every number is plain code's; every typed word is a quote beside a sentence."""
    asking.check(reply, session)  # again, so no caller can render a row she wasn't given
    out = [Said(ASKED[reply.kind])]
    by_n = {r.n: r for r in session.results}
    for fact in reply.facts:
        r = by_n[fact.result]
        if r.kind == "afford":
            out.extend(afford(r.summary))
        elif r.kind == "spending" and fact.row is None:
            count, total, first, last = r.summary
            payments = "1 payment" if count == 1 else f"{count} payments"
            out.append(Said(f"{payments} from {day(first)} to {day(last)} match, {pesos(total)} in all."))
        else:
            out.append(_row(r.kind, r.rows[fact.row - 1]))
    return out


def _row(kind: str, row) -> Said:
    if kind == "line":
        return Said(f"This line gets {pesos(row.monthly)} a month.", row.name)
    if kind == "spending":
        return Said(
            f"On {day(row.day)} you paid {pesos(row.pesos)}.",
            f"{row.shop} · {row.what}" if row.shop else row.what,
        )
    if kind == "planner":
        when = day(row.day) if row.last_day == row.day else f"{day(row.day)} to {day(row.last_day)}"
        price = "" if row.price is None else f", typed at {_typed(row.price)}"
        crossed = ", crossed out" if row.crossed_out else ""
        return Said(f"An entry in your planner on {when}{price}{crossed}.", row.title)
    # a goal
    if row.state == "reached":
        return Said(f"This goal is reached: {pesos(row.saved)} of {pesos(row.target)}.", row.title)
    short = (
        f", and its line leaves it {pesos(row.short_a_month)} a month short" if row.short_a_month > 0 else ""
    )
    return Said(f"This goal has {pesos(row.saved)} of {pesos(row.target)}, {row.percent}%, and needs "
                f"{pesos(row.a_month)} a month until {day(row.due)} {row.due.year}{short}.", row.title)  # fmt: skip


def follow_up(kind: str, entry: Event) -> Said:
    """One of her own follow-ups, asked on its day (schedule.py), about the entry as the planner holds it now."""
    when = day(entry.day) if entry.last_day == entry.day else f"{day(entry.day)} to {day(entry.last_day)}"
    if kind == schedule.KINDS["before"]:
        return Said(f"This is on {when}. Have you paid for anything for it yet, such as a deposit or a gift? I only "
                    "see what reaches your email.", entry.title)  # fmt: skip
    if kind == schedule.KINDS["after"]:
        return Said(f"This was on {when}. What did it cost you, cash included? I only see what reaches your email.",
                    entry.title)  # fmt: skip
    raise ValueError("not a follow-up's kind")


def why_changed(kind: str, shop_or_line: str | None, paid_on: date | None) -> Said:
    """Her question about one of the owner's corrections (corrections.py): what they changed, and why. The shop or the
    line is quoted beside it, never inside it."""
    if kind == corrections.ASK_ROW:
        on = f" on {day(paid_on)}" if paid_on is not None else ""
        return Said(f"You changed a payment I logged{on}. What made it different? I'll keep your reason with what "
                    "I learned from it.", shop_or_line)  # fmt: skip
    if kind == corrections.ASK_LINE:
        return Said("You changed this budget line. What made you change it? I'll keep your reason with what I "
                    "learned from it.", shop_or_line)  # fmt: skip
    raise ValueError("not a correction's question")


def _typed(price) -> str:
    text = pesos(price.low) if price.low == price.high else f"{pesos(price.low)} to {pesos(price.high)}"
    return f"about {text}" if price.guess else text


UNSURE = (
    "I can't tell whether this month is in budget: part of your sheet couldn't be read, so I counted nothing."
)


def standing(s: Standing) -> list[Said]:
    """Whether the month is in budget, counted from the plan as the sheet holds it, then each change waiting for a yes.
    A waiting change is never counted: the month stays as it is until the owner says yes."""
    month = f"{s.month:%B}"
    if s.verdict == "unsure":
        return [Said(UNSURE)]
    out = []
    if s.verdict == "in_budget":
        out.append(Said(f"{month} is in budget so far."))
    else:
        many = len(s.over)
        what = f"on {many} line{'s' if many != 1 else ''}" if many else "on spending with no line"
        out.append(Said(f"{month} is over budget {what}."))
        out += [Said(f"{pesos(x.spent)} spent of {pesos(x.budget)}, {pesos(-x.left)} over.", quote=x.name)
                for x in s.over]  # fmt: skip
        if s.no_line > 0:
            out.append(Said(f"{pesos(s.no_line)} went on no line in your plan."))
    for w in s.waiting:
        until = (
            "nothing changes"
            if s.verdict == "in_budget"
            else f"nothing changes and {month} stays over budget"
        )
        out.append(Said(f"A change to your plan waits for your yes. Until you say yes, {until}."))
        out += [
            Said(f"From {pesos(now)} to {pesos(after)} a month.", quote=name)
            for name, now, after in w.changes
        ]
        if s.pay is not None:
            beyond = w.lines_after - s.pay
            more = f", {pesos(beyond)} more than it" if beyond > 0 else ""
            out.append(
                Said(
                    f"With it, your lines would take {pesos(w.lines_after)} of your {pesos(s.pay)} pay{more}."
                )
            )
    return out


def nudge(quiet_days: int, waiting: int) -> list[Said]:
    """Her one nudge after the quiet days (checkins.py): how long it has been, any of her questions still waiting, and
    what she can do with an answer. No begging, no feelings about the owner, nobody's typed words."""
    days = "a day" if quiet_days == 1 else f"{quiet_days} days"
    out = [Said(f"I haven't seen a change in your sheets or heard from you in {days}.")]
    if waiting:
        out.append(Said("One of my questions is waiting for you." if waiting == 1
                        else f"{waiting} of my questions are waiting for you."))  # fmt: skip
    out.append(Said("If you spent anything I can't see in your email, tell me and I'll log it."))
    return out


# The 8 AM note (brief.py). The notification holds counts and Fleur's own words only; the page adds each coming cost
# and each question, with the planner entry quoted beside it.

NOTE_TITLE = "Fleur"
SKIP_TO_PAGE = "Skip to the page"  # her pages' first link, for a keyboard: past the row of links to her pages
# the button that folds her side column away and back, on a wide screen (Pim, Dec 28)
SIDE_COLUMN = "Side column"
# Her site's side column (services/owner.py, _shell): her pages, her latest runs and the menu of her records
RECORDS = "My records"  # the menu at its foot: your budget, my limits, changes and my diary
SESSIONS = "Sessions"  # her latest daily runs, each linked to its steps
SESSIONS_EMPTY = "No runs yet. My first is at 7:00."


def when(on: date, today: date, hour: int | None = None, minute: int | None = None) -> str:
    """A day as her site names it beside a run or in her chat: Today, Yesterday or the date, with the time if given."""
    name = (
        "Today" if on == today else "Yesterday" if on == today - timedelta(days=1) else f"{on:%a}, {day(on)}"
    )
    return name if hour is None or minute is None else f"{name}, {clock(hour, minute)}"


def run_line(on: date, today: date, hour: int, minute: int, outcome: str) -> str:
    """Under a run in her sessions: when it ran and how it ended, in the diary's words."""
    return f"{when(on, today, hour, minute)} · {DIARY_OUTCOMES.get(outcome, outcome)}"


NOTE_MAX = 300  # characters of a notification's text, as her iPhone helper and the add-on cut it
TROUBLE = {
    "mail": "I couldn't read your email this morning, so I logged nothing new.",
    "sheets": "I couldn't read your sheets this morning, so I changed nothing after that.",
    "planner": "I couldn't read your planner this morning, so I didn't look ahead.",
    "thinking": "Part of my reading didn't finish this morning. What I didn't get to waits for tomorrow's run.",
    "spend": "I reached today's limit on what I may spend thinking, so some of my work waits for tomorrow's run.",
    "log": "I couldn't finish writing your log this morning, so I stopped there and changed nothing more.",
    "other": "Part of this morning's work didn't finish, so I changed nothing after it.",
    "no_start": "I haven't been told where to start reading your email yet, so I logged nothing.",
    "no_run": "I didn't get to this morning's work, so nothing is new since my last note.",
    # only her dream, the last step, didn't finish: everything this note says was done
    "memory": "I didn't finish tidying my notes this morning. Nothing else waited on it, and I'll try again tomorrow.",
    # her limits and the pause (services/limits.py)
    "paused": "You paused me, so I did no more of this morning's work. My limits page turns me back on.",
    "spend_hour": "I reached my hourly limit on what I may spend thinking, so some of my work waits for tomorrow's run.",
    "calls": "I reached today's limit on calls to your email and sheets, so I stopped there and changed nothing more.",
}


def _many(n: int, one: str, more: str | None = None) -> str:
    return f"1 {one}" if n == 1 else f"{n} {more or one + 's'}"


def note_lines(b: "brief_.Brief") -> list[str]:
    """Her words for the morning, from the brief's counts: what went wrong first, then what she logged, what she
    couldn't, the quiet days, what's coming and what waits for the owner."""
    out = []
    if b.trouble:
        out.append(TROUBLE[b.trouble])
    if b.nudge_days is not None:
        days = "a day" if b.nudge_days == 1 else f"{b.nudge_days} days"
        out.append(f"I haven't seen a change in your sheets or heard from you in {days}.")
    if b.logged:
        some = f"I logged {_many(b.logged, 'expense')} since my last note"
        if b.foreign == b.logged:
            out.append(
                f"{some}, in another currency, so {'it isn' if b.logged == 1 else 'they aren'}'t in pesos yet."
            )
        else:
            out.append(f"{some}, {pesos(Decimal(b.centavos) / 100)} in all.")
            if b.foreign:
                out.append(
                    "1 of them was in another currency, so it isn't in that sum."
                    if b.foreign == 1
                    else f"{b.foreign} of them were in another currency, so they aren't in that sum."
                )
    elif b.trouble not in ("mail", "no_start", "no_run"):
        out.append("I logged nothing new since my last note.")
    if b.not_logged:
        out.append(f"I wasn't sure of {_many(b.not_logged, 'receipt')}, so I didn't log "
                   f"{'it' if b.not_logged == 1 else 'them'}.")  # fmt: skip
    if b.looked_ahead and b.coming:
        has = "has" if b.coming == 1 else "have"
        out.append(f"{_many(b.coming, 'cost')} in your planner for the next two months {has} no budget line.")
    if b.asks:
        out.append("One of my questions is waiting for you." if b.asks == 1
                   else f"{b.asks} of my questions are waiting for you.")  # fmt: skip
    if not out or out == ["I logged nothing new since my last note."]:
        out.append("Nothing needs you this morning.")
    return out


def note(b: "brief_.Brief") -> tuple[str, str]:
    """The notification: a title, and a text of at most NOTE_MAX characters, with no typed word in it."""
    text = "Good morning."
    for line in note_lines(b):
        if len(text) + 1 + len(line) > NOTE_MAX:
            break
        text += " " + line
    return NOTE_TITLE, text


def coming_said(title: str, first: date, last: date, centavos: int | None, basis: str) -> Said:
    """One coming cost with no budget line, on the note's page and on her site. The planner entry leads, as what the
    sentence is about; the sentence itself holds no typed word."""
    when = day(first) if first == last else f"{day(first)} to {day(last)}"
    if basis == "past" and centavos is not None:
        cost = f"Something like {pesos(Decimal(centavos) / 100)}, from what a similar time cost you."
    elif basis == "typed" and centavos is not None:
        cost = f"You typed {pesos(Decimal(centavos) / 100)} for it."
    else:
        cost = "I have nothing yet to go on for what it may cost."
    return Said(f"On {when}. No budget line yet. {cost}", title, quote_first=True)


def coming_more(n: int) -> str:
    return f"{_many(n, 'more cost', 'more costs')} like these in the next two months."


def brief(b: "brief_.Brief") -> list[Said]:
    """The page: the note's lines, then each coming cost and each question it names, with the entry beside it."""
    out = [Said("Good morning."), *(Said(line) for line in note_lines(b))]
    out += [coming_said(c.title, c.first, c.last, c.centavos, c.basis) for c in b.coming_named]
    if b.coming > len(b.coming_named):
        out.append(Said(coming_more(b.coming - len(b.coming_named))))
    for a in b.asks_named:
        if (
            a.title is not None
            and a.first is not None
            and a.last is not None
            and a.kind in schedule.KINDS.values()
        ):
            entry = Event("", "", a.first, a.last, a.title, None, (), None)
            out.append(follow_up(a.kind, entry))
        elif a.kind in (corrections.ASK_ROW, corrections.ASK_LINE):
            out.append(why_changed(a.kind, a.title, a.first))
        else:
            out.append(
                Said("One of my questions is waiting, but I can't show it until I can read your planner.")
            )
    if b.asks > len(b.asks_named):
        out.append(Said(f"{_many(b.asks - len(b.asks_named), 'more question')} waiting."))
    if b.nudge_days is not None:
        out.append(Said("If you spent anything I can't see in your email, tell me and I'll log it."))
    return out


def sheet_mapped(lines: int, has_pay: bool, again: bool) -> list[Said]:
    """Her words on the morning she maps the owner's budget sheet (sheetmap.py): how many lines she found, whether
    the pay, and that nothing is read by the map until the owner says yes. `again` when it replaces a map the owner
    confirmed before, whose layout changed."""
    many = "one line" if lines == 1 else f"{lines} lines"
    found = f"your pay and {many}" if has_pay else f"{many}, and no pay"
    out = []
    if again:
        out.append(
            Said(
                "Your budget sheet's layout changed, so I count your plan as unsure until you check my new map."
            )
        )
    out.append(
        Said(f"I've mapped your budget sheet: {found}. Please check that I read it right and say yes.")
    )
    return out


# The memory page (services/owner.py). Each note is shown as its own sentence (notes.text_of), with what the owner
# typed in quotes; these are the words around it. Forgetting and settling are changes, so they are said plainly.

MEMORY_TITLE = "What I remember"
MEMORY_KINDS = {
    "planner_entry": "From your planner",
    "shop_line": "Where you put a shop's payments",
    "shop_amount": "Amounts you changed",
    "line_amount": "Budget lines you changed",
    "month_end": "How each month ended",
    "owner_said": "What you told me in our chat",
}
MEMORY_OTHER_KIND = "Other notes"
MEMORY_SOURCES = {
    "planner": "From your planner",
    "correction": "From a change you made",
    "answer": "From your answer",
    "chat": "From our chat",
    "outcome": "From plain code's count of a month",
}
MEMORY_SAID = {
    "forgot": "Forgotten. I've stopped using it, and it leaves my search at my next run, at 7:00.",
    "used": "Settled. I'm using the note you chose, and I've forgotten the other.",
    "dropped": "Settled. I've forgotten that note, and I keep using the other.",
    "changed": "That note changed after you opened the page, so nothing changed. Here is how it is now.",
}
MEMORY_EMPTY = "I have no notes yet. They come from your planner, the changes you make to what I log, and how each month ends."
MEMORY_INTRO = "Everything I remember is here, as I use it. If you forget a note, I stop using it at once."
MEMORY_CLASH = "These two say different things. I'm using the newer one until you choose."
MEMORY_CLASH_ALONE = (
    "I set this note aside because it said something different from another note, which is gone now."
)
MEMORY_FORGET = (
    "Forget this note? I stop using it now, and it leaves my search at my next run. Reading your planner again "
    "won't bring it back."
)
MEMORY_NOT_OURS = "This didn't come from my page, so nothing changed."
MEMORY_STALE = "This page was open too long, or was sent twice, so nothing changed. Please try again."


def memory_counts(kept: int, forgotten: int, merged: int, set_aside: int) -> str:
    """The totals at the top of the page, in figures."""
    out = [_many(kept, "note") + " in use"]
    if set_aside:
        out.append(f"{set_aside} set aside")
    if merged:
        out.append(_many(merged, "repeat") + " folded in")
    if forgotten:
        out.append(f"{forgotten} forgotten")
    return ", ".join(out) + "."


def memory_repeats(n: int) -> str:
    return (
        "1 repeat of this note is folded into it."
        if n == 1
        else f"{n} repeats of this note are folded into it."
    )


MEMORY_OLD = "I haven't used this one in a while."


# Her budget page (services/owner.py, /budget): the month as the daily run last counted it from the sheet
# (services/site_copy.py). Each line's name is the owner's own words, shown beside these, never inside them.

BUDGET_TITLE = "Your budget"
BUDGET_TAG = "This month, as I last counted it"
BUDGET_NONE = "I haven't counted a month yet. I count this month each morning at 7:00, from your sheet."
BUDGET_NOT_KEPT = "I have no count for that month."
BUDGET_NO_LINE = "No line"
BUDGET_HEADINGS = ("Line", "A month", "Spent", "Left")
BUDGET_OTHER_MONTHS = "Other months"


def clock(hour: int, minute: int) -> str:
    return f"{hour % 12 or 12}:{minute:02d} {'AM' if hour < 12 else 'PM'}"


def budget_counted(month: date, on: date, hour: int, minute: int) -> str:
    """When the count was made, so a change made since isn't mistaken for one she missed."""
    return (
        f"I counted {month:%B} on {day(on)} at {clock(hour, minute)}, from your sheet as it was then. "
        "A change you made since shows after my next run."
    )


def budget_verdict(verdict: str, month: date, over_lines: int, no_line: Decimal) -> str:
    """The month in one sentence, as `standing` says it."""
    name = f"{month:%B}"
    if verdict == "unsure":
        return UNSURE
    if verdict == "in_budget":
        return f"{name} is in budget so far."
    if over_lines:
        what = f"on {over_lines} line{'s' if over_lines != 1 else ''}"
        if no_line > 0:
            what += ", and on spending with no line"
    else:
        what = "on spending with no line"
    return f"{name} is over budget {what}."


def budget_pay(pay: Decimal, lines: Decimal) -> str:
    beyond = lines - pay
    more = f", {pesos(beyond)} more than it" if beyond > 0 else ""
    return f"Your lines take {pesos(lines)} a month of your {pesos(pay)} pay{more}."


def budget_left(left: Decimal) -> str:
    return f"{pesos(-left)} over" if left < 0 else pesos(left)


# Her questions page (services/owner.py, /checkins): each question waiting, in her words, with the owner's answer. An
# answer here clears it everywhere: the note, the panel and the phone read the same table.

# The chat (domain/chat.py). Her reply is her own words, every number in it put there by plain code; these are the
# page's own lines around it, and where each number came from
CHAT_TITLE = "Ask me"
CHAT_TAG = "Anything about your budget and your plans"
CHAT_INTRO = (
    "Ask me anything about your budget sheet, your planner or the receipts in your email, in your own words. I read the "
    "tabs and emails your question needs, "
    "and every number I give you says where it came from."
)
CHAT_LABEL = "Your message"
CHAT_SEND = "Send"
CHAT_BUSY = "I'm answering your message"  # in the message box while she answers
CHAT_PLACEHOLDER = "Message Fleur"  # in the empty message box, as Claude Duet's says "Message Claude Duet"
CHAT_SOURCES = "Where these come from"
# Under her reply, as icons named for a screen reader and on hover, as in Gemini and ChatGPT (Pim, Dec 29)
CHAT_COPY = "Copy"
CHAT_COPIED = "Copied"  # said for a moment after a press, as the icon turns to a tick
CHAT_LINK = "Open in your sheet"  # a source's link to its cells, when it names one tab
CHAT_LINK_TAB = "Open the {tab} tab"  # one of a source's links, when it names more than one
CHAT_YOU = "You"
CHAT_ME = "Fleur"
CHAT_HELD = "I never take a message that holds a code, a password or a PIN, so I didn't send it."
CHAT_EMPTY = "There was nothing to send."
CHAT_OPEN = "I'm still answering your last message. Ask again once I've answered it."
CHAT_BACK = "Back to our chat"
CHAT_FAILED = {
    "paused": "I'm paused, so I didn't read anything. You can set me working again on my limits page.",
    "spend_cap": "I've reached today's limit on what I may spend thinking, so I didn't answer. I can again tomorrow.",
    "hour_cap": "I've reached this hour's limit on what I may spend thinking. Ask me again in a little while.",
    "composio_cap": "I've used today's reads of your sheets, so I couldn't look. I can again tomorrow.",
    "sheets_unreadable": "I couldn't read your sheets just now, so I didn't answer. Try again in a minute.",
    "no_sheets": "I don't have a budget sheet or a planner to read yet.",
    "busy": "My morning run kept me busy for too long. Ask me again.",
    "crashed": "Something stopped me halfway, so I didn't answer. Try again.",
    "refused_here": "My answer didn't pass my own checks, so I'm not showing it. Try asking another way.",
    "too_big": "Your sheets are larger than I can read in one go, so I didn't answer.",
    "fault_mail_unreadable": "I couldn't search your email just now, so I didn't answer. Try again in a minute.",
    "fault_mail_cap": "I've used today's reads of your email and sheets, so I couldn't search. I can again tomorrow.",
}
CHAT_FAILED_OTHER = "I couldn't finish my answer, so I'm not showing one. Try again in a minute."
CHAT_FILES = {"budget": "your budget sheet", "planner": "your planner", "fleur": "my own records"}
_CHAT_STEP = {
    "read_range": "I read {where}.",
    "find_words": "I looked for words in {where}.",
    "add_up": "I added up cells of {where}.",
    "run_code": "I ran my code on your tabs.",
    "suggest_change": "I put a change to your plan on a card for you.",
    "edit_sheet": "I put the edits on a card for you.",
    "log_expense": "I noted what you paid, to write it to my log.",
    "remember": "I noted what you told me, to remember it.",
    "hand_in": "I wrote my answer, and I'm checking it again.",
    "search_mail": "I searched your email.",
}
CHAT_STEP_OTHER = "I took another step."
# While she works, one line, what she is doing now, in place of the last, as in ChatGPT (Pim, Dec 29: "rather than
# displaying everything maybe just show the streaming"); her steps so far fold under "Worked for" once she answers
_CHAT_NOW = {
    "read_range": "Reading {where}",
    "find_words": "Looking for words in {where}",
    "add_up": "Adding up cells of {where}",
    "run_code": "Running my code on your tabs",
    "suggest_change": "Putting a change to your plan on a card",
    "edit_sheet": "Putting the edits on a card",
    "log_expense": "Noting what you paid",
    "remember": "Noting what you told me",
    "hand_in": "Checking my answer again",
    "search_mail": "Searching your email",
    # Her first lines, so the moment you send there are words, never a dot alone (Pim, Dec 29: "the dot was showing
    # for more than 5 seconds without saying anything"): the main Sprite's "begin" as her fork starts, and her fork's
    # "think" before her first call to Claude
    "begin": "Getting ready to answer",
    "think": "Thinking about your question",
}
CHAT_NOW_OTHER = "Working on it"
CHAT_NOW_WAITING = "Getting started"  # the moment you send, until the main Sprite takes your message
# Fly turned her fork away for now, and she tries again
CHAT_NOW_AGAIN = "Waiting for my workspace to be free"
CHAT_NOW_OPENING = "Opening your budget sheet and planner"  # the main Sprite reads both files for the turn
CHAT_NOW_HIDDEN = ("begin", "think")  # lines of her start, left out of the steps under "Worked for"
CHAT_WORKED = "Worked for {took}"  # above her reply, folded, opening to her steps
# Her card: a change she suggested in the chat, worded as on the changes page, with these beside it
CHAT_CARD = "A change I suggest to your budget"
CHAT_CARD_WAITING = "Nothing moves until you say so. You can undo it here afterwards."
CHAT_CARD_REPLACED = (
    "A newer change to your plan took this one's place, so this one no longer waits for your yes."
)
CHAT_CARD_REFUSED = {
    "changed": "I couldn't put that change on a card: your plan tab doesn't read as it did, so nothing was suggested.",
    "composio_cap": "I couldn't put that change on a card, as I've used today's reads of your sheets.",
    "sheets_unreadable": "I couldn't put that change on a card, as I couldn't read your plan tab just now.",
}
CHAT_CARD_REFUSED_OTHER = "I couldn't put that change on a card, so nothing was suggested."
# Her edit card: any edit to the sheets she suggests in the chat, each with what it changes, and how it stands
CHAT_EDIT = "Edits I'd make to your sheets"
CHAT_EDIT_WAITING = "Nothing is written until you say yes. You can undo it here afterwards."
CHAT_EDIT_ROWS_GONE = (
    "Undo puts back what the rows I take out held, as typed, but not their colours, and a formula elsewhere that "
    "read them stays as Sheets leaves it."
)
CHAT_EDIT_REPLACED = "A newer card of edits took this one's place, so this one no longer waits for your yes."
CHAT_EDIT_DECLINED = "You said not now, so I left your sheets as they are."
CHAT_EDIT_WRITING = "I'm making these edits now."
CHAT_EDIT_DONE = "I made these edits. You can undo them here."
CHAT_EDIT_STOPPED = "I stopped partway: {done} of {total} made. Undo puts back what I made."
CHAT_EDIT_UNDO = "Undo"
CHAT_EDIT_UNDOING = "I'm putting your sheets back now."
CHAT_EDIT_UNDONE = "I put back what these edits changed."
CHAT_EDIT_KEPT = "I left {n} as you changed {them} since."
CHAT_EDIT_UNDO_FAILED = (
    "I couldn't put everything back just now. Look at your sheet before you press Undo again."
)
CHAT_EDIT_REFUSED = {
    "changed": "A tab changed after I made this card, so nothing was written. Ask me again and I'll look afresh.",
    "expired": "This yes was more than 24 hours old, so nothing was written.",
    "used": "This yes was already used, so nothing more was written.",
}
CHAT_EDIT_REFUSED_OTHER = "I couldn't check your sheet when you said yes, so nothing was written."
CHAT_EDIT_NOT_MADE = {
    "changed": "I couldn't put those edits on a card: a tab doesn't read as it did, so nothing was suggested.",
    "composio_cap": "I couldn't put those edits on a card, as I've used today's reads of your sheets.",
    "sheets_unreadable": "I couldn't put those edits on a card, as I couldn't read your sheets just now.",
}
CHAT_EDIT_NOT_MADE_OTHER = "I couldn't put those edits on a card, so nothing was suggested."
CHAT_EDIT_FILES = {"budget": "your budget sheet", "planner": "your planner"}
CHAT_EDIT_CELL, CHAT_EDIT_NOW, CHAT_EDIT_AFTER = "Cell", "Now", "Would be"
CHAT_EDIT_ROW = "Row"
CHAT_EDIT_EMPTY = "(empty)"


def edit_button(n: int) -> str:
    """The button names the act and the count (look-and-feel.md, The button)."""
    return "Yes, make this edit" if n == 1 else f"Yes, make these {n} edits"


def edit_kept(n: int) -> str:
    return CHAT_EDIT_KEPT.format(n="1 edit" if n == 1 else f"{n} edits", them="it" if n == 1 else "them")


def edit_line(do: str, file: str, tab: str, first: int, count: int, cells: str) -> str:
    """What one edit does, in fixed words with the tab's name: the owner's own."""
    where = f"{tab}, in {CHAT_EDIT_FILES.get(file, file)}"
    if do == "set":
        return f"Change {cells} of {where}:"
    if do == "insert_rows":
        rows = "a new row" if count == 1 else f"{count} new rows"
        return f"Put {rows} in at row {first} of {where}, moving the rows from there down:"
    if do == "delete_rows":
        rows = f"row {first}" if count == 1 else f"rows {first} to {first + count - 1}"
        return f"Take out {rows} of {where}, moving the rows under them up:"
    return f"Make a new tab, {tab}, in {CHAT_EDIT_FILES.get(file, file)}:"


# What the owner told her they paid, beside her reply: each row as plain code checked it, and how its writing stands
CHAT_LOG = "What you told me you paid"
CHAT_LOG_NO_LINE = "no line"
CHAT_LOG_ASK = "Nothing is logged until you say so. You can undo it here afterwards."
CHAT_LOG_YES = "Log it"
CHAT_LOG_WRITING = "I'm writing it to my log on your budget sheet now."
CHAT_LOG_DONE = "It's in my log, the Fleur tab of your budget sheet. You can undo it here."
CHAT_LOG_ALREADY = "It was in my log already, so I didn't write it again."
CHAT_LOG_UNDO = "Undo"
CHAT_LOG_UNDOING = "I'm taking it out of my log now."
CHAT_LOG_UNDONE = "I took it out of my log."
CHAT_LOG_KEPT = "I left {rows} as you changed {them} since."
CHAT_LOG_FAILED = "I couldn't write it to my log just now. Look at the Fleur tab before you tell me again."
CHAT_LOG_UNDO_FAILED = (
    "I couldn't take it out of my log just now. You can undo the day's logging on your changes page."
)


# What the owner told her to remember, beside her reply: each note quoting their words, and whether it is kept
CHAT_REMEMBER = "What you told me to remember"
CHAT_REMEMBER_ASK = "Nothing is remembered until you say so. You can forget it on my memory page afterwards."
CHAT_REMEMBER_YES = "Remember it"
CHAT_REMEMBER_DONE = "I'll remember it. You can forget it on my memory page."
CHAT_REMEMBER_FORGOTTEN = "You had me forget it on my memory page."
CHAT_REMEMBER_LATE = (
    "That was more than a day ago, so it can't be kept from here. Tell me again if you'd like me to."
)
CHAT_REMEMBER_FULL = "My memory is full, so nothing was kept. Forget a few notes on my memory page first."
CHAT_REMEMBER_MEMORY = "My memory page"


def chat_remember_row(about: str, said: str) -> Said:
    """One note the owner told her to keep, as her site lists it: what it is about, and their words, as the quote."""
    return Said(f"About {about}:", said)


def chat_log_kept(rows: int) -> str:
    return CHAT_LOG_KEPT.format(
        rows="1 row" if rows == 1 else f"{rows} rows", them="it" if rows == 1 else "them"
    )


def chat_log_row(paid: date, shop: str, what: str, amount: Decimal, line: str) -> Said:
    """One expense the owner told her of, as her site lists it: the day, the amount and the line in fixed words, and
    the shop and what it was, the owner's own words, as the quote."""
    return Said(
        f"{day(paid)}, {pesos(amount)}, {line or CHAT_LOG_NO_LINE}:", f"{shop}, {what}" if what else shop
    )


def _chat_where(file: str | None, tab: str | None) -> str:
    place = CHAT_FILES.get(file or "")
    return f"the {tab} tab, in {place}" if tab and place else place or "your sheets"


def chat_step(tool: str, file: str | None, tab: str | None) -> str:
    """One of her steps on the chat page, once done, in fixed words: the tab's name is one plain code read in the
    workbook, and it is shown as plain text."""
    return _CHAT_STEP.get(tool, CHAT_STEP_OTHER).format(where=_chat_where(file, tab))


def chat_now(tool: str, file: str | None, tab: str | None) -> str:
    """Her step as she takes it, the one line the chat shows while she works, in fixed words as `chat_step`."""
    return _CHAT_NOW.get(tool, CHAT_NOW_OTHER).format(where=_chat_where(file, tab))


def chat_worked(seconds: float) -> str:
    """How long she worked on a turn, from your message to her answer: "Worked for 24s", "Worked for 1m 5s"."""
    s = max(1, round(seconds))
    return CHAT_WORKED.format(
        took=f"{s}s" if s < 60 else f"{s // 60}m {s % 60}s" if s % 60 else f"{s // 60}m"
    )


def _ranges(spans: Sequence[str]) -> str:
    named = [p.replace(":", " to ") for p in spans]
    return named[0] if len(named) == 1 else ", ".join(named[:-1]) + " and " + named[-1]


def chat_source(
    kind: str,
    file: str,
    tab: str,
    place: str,
    count: int,
    places: Sequence[Sequence] = (),
    more: int = 0,
    typed: Sequence[str] = (),
    rounded: bool = False,
) -> str:
    """Where one number of her reply came from, as plain code read it: a cell, a range it added up or counted, or the
    cells her code worked it out from, with the numbers she typed into it."""
    where = CHAT_FILES.get(file, "your sheets")
    cells = place.replace(":", " to ")
    if kind == "cell":
        return f"Cell {place} of the {tab} tab, in {where}"
    if kind == "worked":
        tabs = [
            f"{_ranges(spans)} of the {t} tab, in {CHAT_FILES.get(f, 'your sheets')}"
            for f, t, spans in places
        ]
        many = "1 cell" if count == 1 else f"{count} cells"
        said = f"Worked out by my code from {many}: " + "; ".join(tabs)
        if more:
            said += f"; and {more} more {'range' if more == 1 else 'ranges'}"
        said += "."
        if typed:
            said += f" I put in {_ranges(typed)} myself."
        if rounded:
            said += " Rounded to two places."
        return said
    many = "1 number" if count == 1 else f"{count} numbers"
    did = "Added up" if kind == "sum" else "Counted"
    return f"{did} {many} in {cells} of the {tab} tab, in {where}"


CHECKINS_TITLE = "My questions"
CHECKINS_TAG = "What I'd like to know from you"
CHECKINS_NONE = "No questions are waiting. I ask when your email and your sheets can't tell me something."
CHECKIN_NUDGE = (
    "I hadn't seen a change in your sheets or heard from you for a few days. If you spent anything I can't see in "
    "your email, I'd like to know."
)
CHECKIN_UNKNOWN = "One of my questions is waiting, but I can't show it until I can read your planner."
CHECKIN_ADD_ROW = (
    "To tell me an amount, add it as a row on my tab, Fleur, in your budget sheet. I count it at my next run."
)
CHECKIN_WHY_LABEL = "Your reason, in up to 100 characters"
CHECKIN_KEEP = "Keep my reason"
CHECKIN_NO_REASON = "No reason"
CHECKIN_NOTHING = "Nothing to add"
CHECKIN_SAID = {
    "kept": "I kept your reason with what I learned, and cleared the question.",
    "cleared": "I cleared that question.",
    "changed": "That question was already answered or cleared, so nothing changed.",
}
CHECKIN_HELD = "I never keep a reason that holds a code, a password or a long number, so nothing changed."
CHECKIN_ODD = (
    "I couldn't keep that reason with what I learned, so nothing changed and the question still waits."
)
CHECKIN_LONG = "A reason is at most 100 characters, so nothing changed."
CHECKIN_BACK = "Back to my questions"


def checkins_count(n: int) -> str:
    many = "1 question is waiting." if n == 1 else f"{n} questions are waiting."
    return f"{many} An answer here clears it everywhere I'd ask it."


# Her diary page (services/owner.py, /diary): every line of the trace, in counts and IDs, never content. A count's
# name is a word of our code, shown as it is under "Every count".

# What held a run back, as its line counts it, said as on the limits page (LIMITS_STOPPED, below, is the same list)
LIMITS_STOPPED_WORDS = (
    ("spend_cap", "my daily limit on what I may spend thinking"),
    ("dream_spend_cap", "my daily limit on what I may spend thinking, before dreaming"),
    ("map_spend_cap", "my daily limit on what I may spend thinking, before mapping your sheet"),
    ("hour_cap", "my hourly limit on what I may spend thinking"),
    ("dream_hour_cap", "my hourly limit on what I may spend thinking, before dreaming"),
    ("map_hour_cap", "my hourly limit on what I may spend thinking, before mapping your sheet"),
    ("composio_day_cap", "my daily limit on calls to your email and sheets"),
    ("pinecone_day_cap", "my daily limit on calls to my memory, so I went on without it"),
    ("agentmail_day_cap", "my daily limit on calls to the receipts you forward me"),
)

DIARY_TITLE = "My diary"
DIARY_TAG = "Every run, in counts"
DIARY_INTRO = "Each thing I did, when, what started it and what it cost. Counts only, never what an email or a sheet said."
DIARY_EMPTY = "Nothing yet. My first line comes with my first run."
DIARY_EVENTS = {
    "wake_up": "My daily run",
    "task": "A task on a fork",
    "dream": "Dreaming",
    "month_end": "How a month ended",
    "self_review": "My weekly self-review",
    "memory": "My memory's sync",
    "note": "The 8 AM note",
    "checkin": "A question for you",
    # the lines that follow one run (build plan, Phase 7, task 1), on its own page
    "step": "A step of my run",
    "tool_call": "A tool call",
    "model_call": "A call to Claude",
    # the owner's switch (services/limits.py)
    "pause": "My pause",
    "resume": "Back to work",
    # the owner's answers on the changes page, and what the worker did with each (build plan, Phase 8, tasks 3 and 6)
    "approval": "Your yes",
    "decline": "Your not now",
    "apply": "Applying your yes",
    "finish": "Finishing a change",
    "undo_change": "Undoing a change",
    "undo_day": "Undoing a day of my log",
    "chat_log": "Logging what you told me you paid",
    "undo_log": "Undoing what I logged from our chat",
    "edit": "Making the edits you said yes to",
    "undo_edit": "Undoing edits to your sheets",
    "chat_remember": "Remembering what you told me",
    "refusal": "Something I refused",
}
DIARY_OUTCOMES = {
    "done": "done",
    "nothing_to_do": "nothing needed you",
    "refused": "didn't start",
    "couldnt_finish": "couldn't finish",
    "crashed": "stopped on an error",
    "started": "started",
    "asked": "asked",
    "answered": "answered",
    "dropped": "dropped",
    # how a month ended (services/outcomes.py)
    "in_budget": "in budget",
    "over": "over budget",
    "unsure": "unsure",
}
# A call's own words where they differ: a call that was refused had started
DIARY_CALL_OUTCOMES = {"refused": "refused"}
# The same for an answer of the owner's, what the worker did with it, and something she refused
DIARY_PROOF_OUTCOMES = {"refused": "refused"}
DIARY_STARTED = {
    "automation": "on its schedule", "owner": "by you", "schedule": "by a follow-up",
    "browser": "sent to my site",
}  # fmt: skip
DIARY_TASKS = {"receipts": "receipt", "entries": "planner entry", "notes": "note", "tabs": "tab"}
DIARY_COUNTS = "Every count"
DIARY_IDS = "IDs"
# The counts a line's summary names, in this order, with how she says each
DIARY_SAYS = (
    ("mail_new", "new email", "new emails"),
    ("rows_written", "expense logged", "expenses logged"),
    ("tasks", "task", "tasks"),
    ("coming", "cost coming with no line", "costs coming with no line"),
    ("followups_booked", "follow-up booked", "follow-ups booked"),
    ("nudges", "nudge", "nudges"),
    ("dream_changed", "note changed while dreaming", "notes changed while dreaming"),
    ("months_settled", "month settled", "months settled"),
    ("review_issues", "issue from my week's review", "issues from my week's review"),
    ("pushed", "note sent to a phone", "notes sent to phones"),
)


# A step of her daily run (services/wake.py), as its line says it
DIARY_STEPS = {
    "settle": "Settling my log", "plan": "Reading your plan", "map": "Mapping your sheet",
    "corrections": "Looking for your corrections", "mail": "Reading your mail", "read": "Reading receipts on forks",
    "log": "Logging expenses", "record": "Noting what I read", "planner": "Reading your planner",
    "memory": "Syncing my memory", "followups": "My follow-ups", "reach_out": "Counting quiet days",
    "site_copy": "Counting the month for my site", "look_ahead": "Looking ahead", "dream": "Dreaming",
    "outcomes": "Settling how last month ended", "review": "Reviewing my week",
}  # fmt: skip
DIARY_FOLLOW = "Follow this run step by step"
DIARY_RUN_TITLE = "One run, step by step"
DIARY_RUN_TAG = "Every step, call and question, in order"
DIARY_RUN_INTRO = (
    "Each step of this run in the order I took it: every call to your mail, your sheets, my memory and my forks, "
    "every call to Claude, and every question for you. Counts and IDs only, never what an email or a sheet said."
)
DIARY_BACK = "Back to my diary"
DIARY_CODE_TITLE = "The code I ran"
DIARY_CODE_INTRO = (
    "To answer you in our chat, I ran this code on your tabs: in my fork, then again here, before you saw my answer. It "
    "is a small Python that can only read your tabs, and it is kept with our chat, not in my diary, as it can name "
    "your tabs and words from them."
)
DIARY_CODE_RESULT = "Result {n}"
DIARY_CODE_CUT = "Some of my code is too long to keep, and isn't shown."

# The proof (build plan, Phase 8, task 6): who said yes to what, which rule applied, and what was refused. Each reason
# is a count of the line, as a word of our code, said here with the safety rule it comes from (docs/safety.md, whose
# names for the rules tests/test_proof.py checks against these). The line's counts and IDs stay under "Every count"
DIARY_PROOF_TITLE = "What you approved and what I refused"
DIARY_PROOF_TAG = "Each yes and not now, and each refusal, with why"
DIARY_PROOF_INTRO = (
    "Every yes and not now you gave on my changes page and what I did with each, every call and form that I or Fly "
    "refused, and every run a limit or your pause held back, each with why and the safety rule behind it. Counts "
    "and IDs only, never what an email or a sheet said."
)
DIARY_PROOF_EMPTY = "Nothing yet: no yes, no not now, and nothing refused."
DIARY_PROOF_LINK = "Only what you approved and what I refused"
DIARY_PROOF_CAP = (
    "I keep at most {n} refused forms a day in my diary, so one flood of them can't bury the rest."
)
SAFETY_RULES = {
    1: "The AI can't reach Gmail, Sheets or Pinecone",
    6: "No money moves, nothing is sent or deleted for good, and its email is read-only",
    7: "Only the approved change is applied",
    8: "An approval works once",
    9: "Everything Fleur writes can be undone",
    12: "Email can't write to memory",
    13: "Bad output is refused whole",
    14: "Codes, resets and card or account numbers are never shared",
    17: "Another site can't press approve",
    20: "Spending stops at a limit",
    21: "A step that can't finish changes nothing",
}
# A reason as a count's name, to what she says and the rule it comes from (None: no safety rule, a fact of the run)
DIARY_WHY: dict[str, tuple[str, int | None]] = {
    # the worker, on a yes, a finish or an undo (services/apply.py)
    "why_applied": ("Your sheet still held what you said yes to, cell for cell, so I wrote it.", 7),
    "why_undone": ("I put back what each cell held, apart from any you had changed since.", 9),
    "why_changed": ("What you said yes to had changed since you saw it, so nothing was written.", 7),
    "why_formula": ("A cell held a formula, which I never write over, so nothing was written.", 7),
    "why_used": ("That yes had been used already, so nothing was written.", 8),
    "why_expired": ("That yes was more than a day old, so nothing was written.", 8),
    "why_answered": ("You had answered it already, so nothing changed.", None),
    "why_not_stopped": ("That change wasn't stopped halfway, so there was nothing to finish.", None),
    "why_not_applied": ("That change was never applied, so there was nothing to undo.", None),
    "why_plan": ("I couldn't read your plan tab, so I changed nothing.", 21),
    "why_crashed": ("I stopped on an error partway, so the rest waits for you to finish or undo.", 21),
    "why_not_written": ("A cell didn't come back as I wrote it, so I stopped there.", 21),
    "why_not_put_back": ("A cell didn't come back as it was, so I stopped there.", 21),
    # the worker, on what the owner told her in the chat (services/worker.py)
    "why_logged": ("You told me in our chat, with the amount in your own words, so I wrote it to my log.", 9),
    "why_no_log": ("My reply held nothing I could write as a row of my log, so nothing was written.", 13),
    # the worker, on an edit card from the chat (services/edit_apply.py)
    "why_not_approved": ("That card had no yes waiting, so nothing was written.", 8),
    "why_nothing_saved": ("I had nothing saved to put back, so I stopped there.", 21),
    "why_no_editor": ("I can't write edits here, so nothing was written.", 21),
    # her site, on what the owner told her to remember in the chat (services/owner.py)
    "why_remembered": (
        "You told me in our chat, in your own words, and pressed Remember it, so I kept it.",
        12,
    ),
    # a call refused by Fly or a service (services/trace.py), or held back by her limits (services/limits.py)
    "why_not_on_list": ("Fly's list for that connector doesn't hold this call, so Fly refused it.", 6),
    "why_wrong_label": ("The Sprite that asked lacks the label that connector needs, so Fly refused it.", 1),
    "why_traversal": ("The call's path tried to step around Fly's list, so Fly refused it.", 6),
    "why_service": ("The service itself said no.", None),
    "why_composio_day_cap": ("Today's calls to your email and sheets were used, so I didn't send it.", 20),
    "why_agentmail_day_cap": (
        "Today's calls to the receipts you forward me were used, so I didn't send it.",
        20,
    ),
    "why_pinecone_day_cap": (
        "Today's calls to my memory were used, so I didn't send it and went on without it.",
        20,
    ),
    # a form sent to her site that didn't come from her own page as she sent it (services/owner.py)
    "why_not_her_page": ("It didn't come from my own page, so nothing changed.", 17),
    "why_not_a_form": ("It wasn't one of my forms as my page sends it, so nothing changed.", 17),
    "why_stale": ("Its page was open too long, or it was sent twice, so nothing changed.", 17),
    # a run: what held it back, or what it didn't read (services/wake.py)
    "paused": ("You paused me, so I did no more.", 20),
    **{k: (f"Held back by {words}.", 20) for k, words in LIMITS_STOPPED_WORDS},
    "held_code": ("I didn't read an email that held a one-time code or a password reset.", 14),
    "held_full_number": ("I didn't read an email that held a full card or account number.", 14),
    "busy": ("Another job held my log, so I didn't start.", None),
    "no_start": ("I haven't been told where to start reading your email, so I didn't start.", None),
}
# the reasons a line can hold, as GLOBs on its counts' names, for the proof's own page
DIARY_WHY_NAMES = ("why_*", "paused", "*_cap", "held_*", "busy", "no_start")
DIARY_PROOF_EVENTS = (
    "approval",
    "decline",
    "apply",
    "finish",
    "undo_change",
    "undo_day",
    "chat_log",
    "undo_log",
    "edit",
    "undo_edit",
    "chat_remember",
    "pause",
    "resume",
    "refusal",
)
DIARY_YES = (
    (
        "You said yes to this exact change: its fingerprint is the last ID under Every count. Nothing is written "
        "unless your sheet still matches it."
    ),
    7,
)
DIARY_HANDED_IN = ("Plain code refused what I handed in, so nothing of it was kept.", 13)


def diary_rule(rule: int) -> str:
    return f"Safety rule {rule}: {SAFETY_RULES[rule]}."


def diary_why(event: str, counts: dict[str, int], outcome: str) -> list[tuple[str, int | None]]:
    """Why a line ended as it did, and the safety rule behind it, for each reason it holds, in the order above. A
    reason of the worker's that isn't above, the kind of a fault, is said by its name, as the rule of a step that
    can't finish."""
    found = [DIARY_WHY[k] for k in DIARY_WHY if counts.get(k)]
    if event == "approval" and outcome == "done":
        found.insert(0, DIARY_YES)
    if event == "tool_call" and outcome == "refused" and counts.get("tool_hand_in") and counts.get("on_fork"):
        found.append(DIARY_HANDED_IN)
    if (
        event in ("apply", "finish", "undo_change", "undo_day", "chat_log", "undo_log", "edit", "undo_edit")
        and outcome == "couldnt_finish"
    ):
        for k in sorted(counts):
            if k.startswith("why_") and k not in DIARY_WHY:
                found.append((f"It stopped on {k.removeprefix('why_')}, so I changed nothing more.", 21))
    return found


def diary_said_why(said: str, rule: int | None) -> str:
    return said if rule is None else f"{said} {diary_rule(rule)}"


def _named(counts: dict[str, int], prefix: str) -> str | None:
    return next((k.removeprefix(prefix) for k in sorted(counts) if k.startswith(prefix)), None)


def _trace_summary(event: str, counts: dict[str, int]) -> str:
    """A step, a tool call, a call to Claude or a question, by the names of our code, in figures."""
    if event == "step":
        step = _named(counts, "step_")
        return f"{DIARY_STEPS.get(step, step)}." if step else ""
    if event == "checkin":
        kind = next((k for k in sorted(counts) if not k.startswith("became_")), None)
        became = _named(counts, "became_")
        return f"{kind}{f', became {became}' if became else ''}." if kind else ""
    if event == "model_call":
        if counts.get("each_unknown"):
            return f"{_many(counts.get('steps', 0), 'call')}, not counted one by one."
        stop = _named(counts, "stop_")
        parts = [f"Step {counts.get('step', 0)}", f"stopped for {stop}" if stop else None,
                 _many(counts.get("tool_uses", 0), "tool call"), f"{counts.get('ms', 0):,} ms"]  # fmt: skip
        return ", ".join(p for p in parts if p) + "."
    tool = _named(counts, "tool_")
    if not tool:
        return ""
    if counts.get("on_fork"):
        return f"{tool}, on a fork, step {counts.get('step', 0)}."
    parts = [f"answered {counts['status']}" if "status" in counts else None,
             f"exit {counts['exit']}" if "exit" in counts else None,
             "no answer" if counts.get("no_answer") else None,
             f"{counts['bytes_in']:,} bytes back" if "bytes_in" in counts else None,
             f"{counts.get('ms', 0):,} ms"]  # fmt: skip
    return f"{tool}: " + ", ".join(p for p in parts if p) + "."


def diary_summary(event: str, counts: dict[str, int]) -> str:
    """The counts worth a sentence, in figures; a task names what it read."""
    if event in ("step", "tool_call", "model_call", "checkin"):
        return _trace_summary(event, counts)
    if event == "month_end":
        parts = [_many(counts.get("lines", 0), "line"), f"{counts.get('over', 0)} over",
                 _many(counts.get("rows", 0), "row"), f"{counts.get('late', 0)} logged after the month ended"]  # fmt: skip
        return ", ".join(parts) + "."
    if event == "self_review":
        if counts.get("too_big"):
            return f"More lines than one review reads, {counts.get('lines', 0):,} at most."
        return (f"{_many(counts.get('issues', 0), 'issue')} from {_many(counts.get('lines', 0), 'line')} and "
                f"{_many(counts.get('corrections', 0), 'correction')}.")  # fmt: skip
    if event in ("pause", "resume"):
        return "From my site." if counts.get("from_site") else "From a command on my Sprite."
    if event == "refusal":
        call, form = _named(counts, "tool_"), _named(counts, "form_")
        return f"The call {call}." if call else f"The form {form}." if form else ""
    if event in ("approval", "decline"):
        return f"A change of {_many(counts['cells'], 'cell')}." if counts.get("cells") else ""
    if event in ("apply", "finish"):
        return f"{counts.get('cells_done', 0)} of {_many(counts.get('cells', 0), 'cell')} written."
    if event == "undo_change":
        return (f"{counts.get('cells_done', 0)} of {_many(counts.get('cells', 0), 'cell')} put back, "
                f"{counts.get('cells_kept', 0)} left as you made them.")  # fmt: skip
    if event == "edit":
        return f"{counts.get('edits_done', 0)} of {_many(counts.get('edits', 0), 'edit')} made."
    if event == "undo_edit":
        return (f"{counts.get('edits_done', 0)} of {_many(counts.get('edits', 0), 'edit')} put back, "
                f"{counts.get('edits_kept', 0)} left as you made them.")  # fmt: skip
    if event == "undo_day":
        return (f"{_many(counts.get('writes', 0), 'write')}: {_many(counts.get('rows_cleared', 0), 'row')} cleared, "
                f"{counts.get('rows_kept', 0)} left as you made them.")  # fmt: skip
    if event == "chat_log":
        return (f"{_many(counts.get('rows_written', 0), 'row')} written, "
                f"{counts.get('rows_skipped', 0)} in my log already.")  # fmt: skip
    if event == "chat_remember":
        return (
            f"{_many(counts.get('notes_added', 0), 'note')} kept, {counts.get('notes_had', 0)} kept already."
        )
    if event == "undo_log":
        return (f"{_many(counts.get('rows_cleared', 0), 'row')} cleared, "
                f"{counts.get('rows_kept', 0)} left as you made them.")  # fmt: skip
    if event == "task":
        for kind, one in DIARY_TASKS.items():
            if kind in counts:
                n = counts[kind]
                many = "planner entries" if one == "planner entry" else one + "s"
                return f"{n} {one if n == 1 else many}."
        return ""
    parts = [f"{counts[k]} {one if counts[k] == 1 else many}" for k, one, many in DIARY_SAYS if counts.get(k)]
    return (", ".join(parts) + ".") if parts else ""


def diary_cost(cost: int, tokens_in: int, tokens_out: int) -> str:
    """A cost in millionths of a dollar, to the cent, with the tokens it came from."""
    dollars = f"${cost / 1_000_000:,.2f}" if cost >= 5_000 else "Under $0.01"
    return f"{dollars}, {tokens_in:,} tokens in and {tokens_out:,} out."


# What's coming (services/owner.py): her last look-ahead's costs with no budget line, each worded as on the note's page
COMING_TITLE = "What's coming"
COMING_TAG = "Your next two months, as I last read them"
COMING_NONE = "I haven't looked ahead yet. I read your planner for the next two months each morning at 7:00."


def coming_read(on: date, hour: int, minute: int, upto: date) -> str:
    return (
        f"I read your planner on {day(on)} at {clock(hour, minute)}, for the days up to {day(upto)}. "
        "A change you made since shows after my next look."
    )


def coming_count(n: int) -> str:
    if n == 0:
        return "Nothing in those days needs money without a budget line."
    return f"{_many(n, 'cost')} in those days {'has' if n == 1 else 'have'} no budget line."


# Her weekly self-review (services/review.py): each issue and its fix, said with counted numbers and the names of our
# code, a shop and its lines quoted as the owner's sheet has them. Accepting a fix that only says what to look at
# changes nothing by itself, and says so
REVIEW_TOOLS = {"gmail": "Gmail", "sheets": "Sheets", "pinecone": "Pinecone", "sprite": "my forks"}


def _times(n: int) -> str:
    return "once" if n == 1 else "twice" if n == 2 else f"{n} times"


def review_issue(
    kind: str, key: str, times: int, runs: int, again: int, shop: str | None, line: str | None, was: str | None
) -> str:  # fmt: skip
    if kind == "shop_line":
        mine = f'on "{was}"' if was else "on no line"
        return (f'I put "{shop}" {mine} and you moved it to "{line}", {_times(times)}: '
                f"{_times(again)} after you had shown me.")  # fmt: skip
    if kind == "tool_refused":
        place = REVIEW_TOOLS.get(key.partition("_")[0], "a connector")
        return f"The call {key} to {place} failed {_times(times)}, in {_many(runs, 'run')}."
    if kind == "task_fault":
        task, _, why = key.partition(":")
        one = DIARY_TASKS.get(task, task)
        return f"A {one} task on a fork stopped {_times(times)} for {why}, in {_many(runs, 'run')}."
    return f"My daily run couldn't finish, for {key}, on {_many(runs, 'morning')}."


def review_fix(fix: str, key: str, shop: str | None, line: str | None) -> str:
    if fix == "shop_rule":
        return (f'Put every receipt from "{shop}" on "{line}", however its name is written: spaces, dots, dashes '
                "and capitals aside.")  # fmt: skip
    if fix == "check_connector":
        return f"Check that its connector still allows {key}, and that its account is still signed in."
    if fix == "check_task":
        return (
            "Look at those runs in my diary, step by step, and tell me which of the task's limits to change."
        )
    return "Look at those mornings in my diary, step by step: each run's page shows where it stopped."


def review_answered(state: str, fix: str) -> str:
    if state == "declined":
        return "Declined. I won't raise it again for four weeks."
    if fix == "shop_rule":
        return "Accepted. From the next receipt, that shop goes on that line. To take it back: review undo, with its ID."
    return "Accepted. This one changes nothing by itself: it is yours to look at. I won't raise it again for four weeks."


def review_undone(done: bool) -> str:
    return "Taken back. That shop is read as before." if done else "Nothing to take back with that ID."


# Changes to the sheet (services/owner.py, /changes): a change to the plan waiting for the owner's yes, what became of
# each yes, and her log by day, each to undo. In plain words, with no joke and no mood: approval and undo are serious
# screens (build plan, Who Fleur is). A line's name is the owner's own, quoted beside the sentence.

CHANGES_TITLE = "Changes to your sheet"
CHANGES_TAG = "Nothing changes until you say yes"
CHANGES_NONE = "No change to your plan is waiting for you."
CHANGES_WAITING = "One change to your budget. Nothing moves until you say so."
CHANGES_UNDO_LATER = "You can undo it here afterwards."
CHANGES_NOT_NOW = "Not now"
CHANGES_AGAIN = (
    "I couldn't read your sheet when you said yes, so nothing changed. Say yes again when you like."
)
CHANGES_ON_ITS_WAY = "I'm making this change now. This page shows it once it's done."
CHANGES_WORKING = "I'm working on this change now. This page shows it once it's done."
CHANGES_DECIDED = "Changes you answered"
CHANGES_LOG = "What I logged, by day"
CHANGES_LOG_INTRO = (
    "Each day's rows in my tab of your sheet. Undoing a day clears only the rows I wrote that day."
)
CHANGES_LOG_NONE = "I haven't logged anything in the last 7 days."
CHANGES_UNDO = "Undo"
CHANGES_FINISH = "Finish it"
CHANGES_UNDO_DAY = "Undo this day's logging"
CHANGES_KEEP_DAY = "Keep it"
CHANGES_UNDOING_DAY = "I'm clearing this day's rows now. This page shows it once it's done."
CHANGES_BACK = "Back to changes"
CHANGES_SAID = {
    "approved": "Thank you. I'm making the change now, and this page shows it once it's done.",
    "declined": "I left your plan as it is.",
    "finishing": "I'm finishing the change now.",
    "undoing": "I'm putting the change back now.",
    "undoing_day": "I'm clearing that day's rows now.",
    "logging": "Thank you. I'm writing it to my log now.",
    "undoing_log": "I'm taking it out of my log now.",
    "remembered": "Thank you. I'll remember it.",
    "too_late": CHAT_REMEMBER_LATE,
    "memory_full": CHAT_REMEMBER_FULL,
    "declined_edit": "I left your sheets as they are.",
    "undoing_edit": "I'm putting your sheets back now.",
    "changed": "That change had already moved on, so nothing changed. Here is how it stands now.",
}
CHANGES_REFUSED = {
    "changed": "This change no longer fits your sheet, so nothing was changed. A cell or a line changed after I "
    "proposed it.",
    "formula": "One of these cells is worked out by a formula now, so nothing was changed.",
    "expired": "This approval is more than 24 hours old, so nothing was changed.",
    "used": "This approval was already used, so nothing more was changed.",
    "plan": "I couldn't find your plan in your sheet, so nothing was changed.",
}
CHANGES_REFUSED_OTHER = "This change was refused, so nothing was changed."


def change_button(n: int) -> str:
    """The button names the act and the count (look-and-feel.md, The button)."""
    return "Yes, change 1 line" if n == 1 else f"Yes, change {n} lines"


def change_item(before: str, after: Decimal) -> Said:
    """One cell of a change: what the line gets a month as the sheet shows it, and what it would get."""
    return Said(f"From {before} to {pesos(after)} a month:")


def change_applied(n: int, on: date) -> str:
    cells = "1 line" if n == 1 else f"{n} lines"
    return f"Changed {cells} on {day(on)}. You can undo it here."


def change_stopped(done: int, total: int) -> str:
    return f"This stopped after {done} of {total} lines. You can finish it or undo it."


def change_undone(total: int, kept: int) -> str:
    out = f"Put back as it was: {total - kept} of {total} lines."
    if kept == 1:
        out += " 1 you changed since, so I left it as you made it."
    elif kept:
        out += f" {kept} you changed since, so I left them as you made them."
    return out


def change_declined(on: date) -> str:
    return f"You said not now on {day(on)}, so nothing changed."


def log_day(on: date, rows: int) -> str:
    many = "1 row" if rows == 1 else f"{rows} rows"
    return f"{day(on)}: {many} I logged."


def undo_day_ask(on: date, rows: int) -> str:
    many = "the row" if rows == 1 else f"the {rows} rows"
    return (
        f"This clears {many} I logged on {day(on)} from my tab of your sheet, and nothing else. A row you changed "
        "since stays as you made it. I won't log those receipts again."
    )


# Her limits and the pause (services/owner.py, /limits; services/limits.py). Plain words, no jokes: it is a safety page

LIMITS_TITLE = "My limits"
LIMITS_TAG = "What I may spend and call, and my pause"
LIMITS_SWITCH = "My pause"
LIMITS_WORKING = "I'm working. Each morning at 7:00 I read your new receipts, log them and look ahead."
LIMITS_PAUSE = "Pause me"
LIMITS_RESUME = "Turn me back on"
LIMITS_PAUSE_DOES = (
    "Paused, my 7:00 run reads no email, logs nothing, calls nothing and spends nothing until you turn me back on. "
    "A run already going stops before its next step. My 8 AM note still comes, to say I'm paused."
)
LIMITS_PAUSE_KEEPS = (
    "Pausing stops only what I do on my own. Your changes page still works: a yes you give is applied, and an undo "
    "still undoes."
)
LIMITS_SAID = {
    "paused": "Paused. My next run does nothing until you turn me back on.",
    "working": "I'm working again, from my next run at 7:00.",
    "changed": "It was already so, so nothing changed.",
}
LIMITS_TODAY = "Today, so far"
LIMITS_ROOM = "A task on a fork starts only when both leave room for the most it may cost. Otherwise it waits for my next run."
LIMITS_DAY = (
    "A new day starts at midnight in Manila. What you ask on my changes page counts here too, but a limit never stops "
    "it, so an undo always works."
)
# Where the numbers above come from (services/limits.py, LiveLimits)
LIMITS_FROM_CODE = "These are the limits I started with. A change to them on my Sprite counts from my next call, with no restart."
LIMITS_REFUSED = "My Sprite's file of limits isn't one I can trust, so these are the limits I started with."
LIMITS_STOPS = "When a limit last stopped me"
LIMITS_NONE = "No limit or pause has stopped a run of mine yet."
# What stopped a run, from the counts of its diary line, in the order they are said
LIMITS_STOPPED = (("paused", "your pause"), *LIMITS_STOPPED_WORDS)
LIMITS_FOLLOW = "See that run step by step"


def dollars(millionths: int) -> str:
    """Millionths of a dollar, to the cent: $0.05."""
    return f"${millionths / 1_000_000:,.2f}"


def limits_paused(on: date, hour: int, minute: int, from_site: bool) -> str:
    where = "from this page" if from_site else "with a command on my Sprite"
    return f"I'm paused. You paused me {where} on {day(on)} at {clock(hour, minute)}."


def limits_spent(spent: int, cap: float) -> str:
    return f"Thinking today: {dollars(spent)} of my {dollars(round(cap * 1_000_000))} a day."


def limits_spent_hour(spent: int, cap: float) -> str:
    return f"Thinking in the last hour: {dollars(spent)} of my {dollars(round(cap * 1_000_000))} an hour."


def limits_calls(used: int, cap: int, of: str) -> str:
    return f"Calls to {of} today: {used:,} of {cap:,}."


def limits_from_file(on: date, hour: int, minute: int) -> str:
    return (
        f"These were last set on my Sprite on {day(on)} at {clock(hour, minute)}. A change there counts from my next "
        "call, with no restart."
    )


def limits_stopped(on: date, hour: int, minute: int, why: list[str]) -> str:
    said = why[0] if len(why) == 1 else ", ".join(why[:-1]) + " and " + why[-1]
    return f"My run on {day(on)} at {clock(hour, minute)} was held back by {said}."


def planner_mapped(months: int, lists: int, again: bool) -> list[Said]:
    """Her words on the morning she maps the owner's planner (plannermap.py): how many months and dated lists she
    found, and that nothing is read by the map until the owner says yes. `again` when it replaces a map the owner
    confirmed before, whose layout changed."""
    parts = [
        p
        for p in (_many(months, "month") if months else "", _many(lists, "dated list") if lists else "")
        if p
    ]
    out = []
    if again:
        out.append(Said("Your planner's layout changed, so I've mapped it again. Until you check my new map, I read "
                        "what still fits the old one."))  # fmt: skip
    out.append(
        Said(
            f"I've mapped your planner: {' and '.join(parts)}. Please check that I read it right and say yes."
        )
    )
    return out


# Its public copy (services/public_copy.py, the public site's /try/, Pim, Jan 1): its own site read-only, with its
# morning notes and runs on the demo account and replays of questions it really answered there. Nothing typed here
# reaches it, so what it says to a question of the visitor's own is fixed, and says so.
TRY_TITLE = "Fleur, on a sample household"
TRY_LEAD = "Ask me one I've answered"  # above the questions to replay
TRY_REPLAYS = "These are replays of my real answers, on a sample household's sheets."  # under the message box
TRY_JOIN = "Join the waitlist"
TRY_OWN = (
    "I can only replay answers I've already given here, on a sample household. To ask me about your own money, "
    "join the waitlist."
)
TRY_YOURS = "That page shows your own sheets. Join the waitlist to see yours."
TRY_CARD = "This replays what happened then. With your own sheets, the yes is yours."
TRY_ACT = "That button changes your own Fleur. Join the waitlist to try it on your sheets."  # Nothing to add, Forget
TRY_NEW_CHAT = "New chat"  # the + beside its sessions: today's note and the questions to replay
TRY_SESSION_NOTE = "My 8 AM note"  # a day's session with no chat, named by the note that opens it


def try_session_when(on: date, chats: int) -> str:
    """Under a day's session in its public copy: the day, and how many chats followed its note."""
    name = f"{on:%a}, {day(on)}"
    return name if not chats else f"{name} · {chats} chat{'s' if chats != 1 else ''}"


TRY_WAIT_TITLE = "Try Fleur on your own sheets"
TRY_WAIT_TEXT = (
    "Fleur isn't open to everyone yet. Leave your email and you'll get an invite when a place opens."
)
TRY_WAIT_KEPT = "Only your email and when you joined are kept, and only to invite you. To be taken off, reply to the invite."
TRY_WAIT_EMAIL = "Your email"
TRY_WAIT_NOT_NOW = "Not now"
TRY_WAIT_THANKS = "Thanks, you're on the list. You'll get an invite when a place opens."
TRY_WAIT_ALREADY = "You're on the list. You'll get an invite when a place opens."
TRY_WAIT_BAD = "That doesn't look like an email address."
TRY_WAIT_FAILED = "That didn't go through. Please try again in a minute."
TRY_WAIT_FULL = "The list is full for now. Please try again another day."
TRY_WAIT_CLOSE = "Close"
