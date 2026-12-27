"""Fleur's lines, as templates in code filled with counted numbers (look-and-feel.md, The lines). Nothing here is
written by the model: it picks which question it is, and these words say the answer.

A sentence never holds words that someone typed: a goal's name or a planner entry is given beside
it as `quote`, which the page shows as quoted plain text, cut to a fixed length.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .afford import Counted

INVESTING = "I can't help with investing. I can tell you whether something fits your plan."
OTHER = "I can only tell you whether something fits your plan, such as a ₱5,000 phone next month."
NO_PAY = "Your plan has no pay in it, so I can't count what it leaves."


@dataclass(frozen=True)
class Said:
    text: str
    quote: str | None = None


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
