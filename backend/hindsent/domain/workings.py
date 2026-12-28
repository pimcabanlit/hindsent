"""Her code (build plan, Phase 9, task 4, part 2): a small Python that plain code runs on the tabs of her chat, in her
fork and again on the main Sprite, so she can subtract, compare and work across tabs of any layout without a new tool
for each question (Pim's yes, Dec 28: "May she run her own code on your tabs?").

It is not Python run by Python. Plain code reads her code with `ast` and walks it itself, allowing only what is below:

- **No way out.** No import, no file, no network, no class, no `def`, no attribute but a few methods of text, lists and
  dicts, no dunder, no `exec`, `eval`, `open` or `getattr`. A name she didn't set is one of the few functions listed in
  `BUILTINS`, or refused. Nothing she writes is ever handed to Python's own `exec` or `eval`.
- **Bounded.** At most `STEPS_MAX` steps, where a list made counts each of its items; at most `ITEMS_MAX` items in one
  list or dict, `TEXT_MAX` characters in one text, `DEPTH_MAX` calls of a lambda inside each other, and numbers below
  `NUMBER_MAX`. No `**`, and no repeating a list.
- **The same every time.** No sets, whose order changes between runs; dicts keep the order items were put in; numbers
  are `Decimal`, never floats. So the main Sprite, running her code again on its own copy of the tabs, gets the same
  values in the same order (`chat.replay`).
- **Every number remembers where it came from.** A number read from a cell carries that cell; one worked out from
  others carries all of theirs, and every number she typed into it (`Num.typed`). A text read from a cell carries its
  cell, and keeps it through `lower`, `strip`, `split` and slicing, so `amount()` of part of a planner entry, such as
  the "[15k]" of "Baguio trip [15k]", is still that cell's. Text she writes herself carries nothing.
- **She shows what the owner sees** with `show(value)`: a number, or a cell's text exactly as it is. A number made only
  of numbers she typed is refused, so a value shown always comes from the sheets, and the site says which cells it
  came from and which numbers she typed into it (`fleur.chat_source`). Every number she types is named, 0, 1 and 100
  too, and a count is the cells' only when each thing counted is cells of its own (security review, Dec 28). What this
  can't prove is that her sums mean what she says: a cell cancelled out, as in `c - c`, still counts as a source, which
  is why her code is kept and shown on her diary's run page.
"""

from __future__ import annotations

import ast
import calendar
import datetime as dt
import functools
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, DivisionByZero, InvalidOperation, Overflow, localcontext

from .planner import cell_name
from .sheetmap import place

CODE_MAX = 4_000  # characters of one piece of her code
LINES_MAX = 150
STEPS_MAX = 300_000
ITEMS_MAX = 20_000  # items of one list or dict
TEXT_MAX = 2_000  # characters of one text she builds
DEPTH_MAX = 30  # calls of a lambda inside each other
NESTING_MAX = 60  # how deep an expression may nest
NUMBER_MAX = Decimal(10) ** 15
POWER_MAX = 100  # the largest power, as in (1 + rate) ** months
SHOWN_MAX = 20  # values one piece of code shows
PRINTED_MAX = 3_000  # characters she prints for herself
CELLS_READ_MAX = 40_000  # cells one piece of code reads, empty ones included

Cell = tuple[str, str, str]  # (file, tab, place)
# (file, tab, range or None for the whole tab) -> the range as read, and its rows of (place, text, or None when empty)
ReadCells = Callable[[str, str, str | None], tuple[str, list[list[tuple[str, str | None]]]]]


class Fault(Exception):
    """Her code was refused or stopped: our words, with the line, for her to fix it."""


@dataclass(frozen=True, eq=False)
class Num:
    value: Decimal
    cells: frozenset[Cell] = frozenset()
    typed: frozenset[Decimal | dt.date] = frozenset()


class Text(str):
    """A cell's text, or a part of it: `whole` while it is exactly what the cell holds."""

    cell: Cell
    whole: bool

    def __new__(cls, value: str, cell: Cell, whole: bool = True):
        t = super().__new__(cls, value)
        t.cell, t.whole = cell, whole
        return t


@dataclass(frozen=True, eq=False)
class Day:
    """A date, read from a cell's text with date(), or today's, with the cells it came from and what she typed into it:
    a date she wrote herself, or a number of days or months."""

    value: dt.date
    cells: frozenset[Cell] = frozenset()
    typed: frozenset[Decimal | dt.date] = frozenset()


@dataclass(frozen=True)
class Shown:
    value: Decimal | str
    money: bool
    cells: frozenset[Cell]
    typed: tuple[
        Decimal | dt.date, ...
    ]  # the numbers and dates she typed into it: numbers first, smallest first
    rounded: bool = False  # cut to two places after the point


@dataclass
class Outcome:
    shown: list[Shown] = field(default_factory=list)
    printed: str = ""
    read: list[tuple[str, str, str]] = field(default_factory=list)  # (file, tab, range) of each cells() call
    steps: int = 0


@dataclass(frozen=True)
class _Builtin:
    name: str


@dataclass(frozen=True, eq=False)
class _Method:
    obj: object
    name: str


@dataclass(frozen=True)
class _Lambda:
    params: tuple[str, ...]
    body: ast.expr
    scope: _Scope


class _Dict:
    """Her dict: keys are numbers, text, None, True or False, or tuples of them, kept in the order put in."""

    def __init__(self):
        self.items: dict[object, list] = {}  # our key -> [her key, value]


class _Scope:
    def __init__(self, parent: _Scope | None = None):
        self.names: dict[str, object] = {}
        self.parent = parent

    def get(self, name: str):
        s = self
        while s is not None:
            if name in s.names:
                return s.names[name]
            s = s.parent
        raise KeyError(name)

    def set(self, name: str, value) -> None:
        self.names[name] = value


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


_MISSING = object()


def _typed(d: Decimal) -> frozenset[Decimal]:
    """A number she wrote, as named beside a value it went into. Every one is named, 0, 1 and 100 too: small numbers
    put together make any other, so none of them is free."""
    return frozenset({d})


def _number(value: Decimal, cells=frozenset(), typed=frozenset()) -> Num:
    if not value.is_finite() or abs(value) >= NUMBER_MAX:
        raise Fault("a number grew too large")
    return Num(value, cells, typed)


def _worked(value: Decimal, *parts: Num) -> Num:
    """A number worked out from others: their cells, and every number she typed into them."""
    return _number(
        value, frozenset().union(*(x.cells for x in parts)), frozenset().union(*(x.typed for x in parts))
    )


def _from(*values) -> tuple[frozenset[Cell], frozenset[Decimal | dt.date]]:
    """The cells and typed numbers of everything given, lists and dicts included."""
    cells, typed, todo, seen = set(), set(), list(values), 0
    while todo:
        x = todo.pop()
        seen += 1
        if seen > CELLS_READ_MAX * 2:
            break
        if isinstance(x, Num):
            cells |= x.cells
            typed |= x.typed
        elif isinstance(x, Text):
            cells.add(x.cell)
        elif isinstance(x, Day):
            cells |= x.cells
            typed |= x.typed
        elif isinstance(x, list | tuple):
            todo.extend(x)
        elif isinstance(x, _Dict):
            for k, v in x.items.values():
                todo.extend((k, v))
    return frozenset(cells), frozenset(typed)


def _kind(x) -> str:
    if x is None:
        return "None"
    if isinstance(x, bool):
        return "True or False"
    if isinstance(x, Num):
        return "a number"
    if isinstance(x, Day):
        return "a date"
    if isinstance(x, str):
        return "text"
    if isinstance(x, list):
        return "a list"
    if isinstance(x, tuple):
        return "a tuple"
    if isinstance(x, _Dict):
        return "a dict"
    return "a function"


def _key(x):
    if x is None or isinstance(x, bool):
        return ("o", x)
    if isinstance(x, Num):
        return ("n", x.value.normalize())
    if isinstance(x, Day):
        return ("d", x.value)
    if isinstance(x, str):
        return ("s", str(x))
    if isinstance(x, tuple):
        return ("t", tuple(_key(i) for i in x))
    raise Fault(f"{_kind(x)} can't be a dict's key")


def _eq(a, b) -> bool:
    if (isinstance(a, Num) and isinstance(b, Num)) or (isinstance(a, Day) and isinstance(b, Day)):
        return a.value == b.value
    if isinstance(a, Num | Day) or isinstance(b, Num | Day):
        return False
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, str) and isinstance(b, str):
        return str(a) == str(b)
    if isinstance(a, list | tuple) and isinstance(b, list | tuple):
        return type(a) is type(b) and len(a) == len(b) and all(_eq(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, _Dict) and isinstance(b, _Dict):
        return a.items.keys() == b.items.keys() and all(_eq(a.items[k][1], b.items[k][1]) for k in a.items)
    return a is b


def _cmp(a, b) -> int:
    if (isinstance(a, Num) and isinstance(b, Num)) or (isinstance(a, Day) and isinstance(b, Day)):
        return (a.value > b.value) - (a.value < b.value)
    if isinstance(a, str) and isinstance(b, str):
        return (str(a) > str(b)) - (str(a) < str(b))
    if isinstance(a, list | tuple) and isinstance(b, list | tuple):
        for x, y in zip(a, b, strict=False):
            c = _cmp(x, y)
            if c:
                return c
        return (len(a) > len(b)) - (len(a) < len(b))
    raise Fault(f"{_kind(a)} and {_kind(b)} can't be put in order (an empty cell is None)")


def _truth(x) -> bool:
    if isinstance(x, Num):
        return x.value != 0
    if isinstance(x, _Dict):
        return bool(x.items)
    return bool(x)


def _plain(d: Decimal) -> str:
    text = f"{d:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _text(x) -> str:
    if x is None:
        return "None"
    if isinstance(x, bool):
        return str(x)
    if isinstance(x, Num):
        return _plain(x.value)
    if isinstance(x, Day):
        return x.value.isoformat()
    if isinstance(x, str):
        return str(x)
    if isinstance(x, list | tuple):
        inner = ", ".join(repr(str(i)) if isinstance(i, str) else _text(i) for i in x)
        return f"[{inner}]" if isinstance(x, list) else f"({inner})"
    if isinstance(x, _Dict):
        return "{" + ", ".join(f"{_text(k)}: {_text(v)}" for k, v in x.items.values()) + "}"
    return "<function>"


# What she may call by name. Each takes (run, args, kwargs) and gives a value.

BUILTIN_NAMES = (
    "cells", "tabs", "show", "print", "amount", "price_range", "where",
    "date", "today", "year_of", "month_of", "day_of", "weekday_of", "month_name", "add_months", "days_in_month",
    "len", "sum", "min", "max", "abs", "round", "sorted", "reversed", "range", "enumerate", "zip", "any", "all",
    "list", "dict", "tuple", "str", "int", "is_number", "is_text",
)  # fmt: skip

_TEXT_METHODS_KEEP = (
    "lower",
    "upper",
    "casefold",
    "strip",
    "lstrip",
    "rstrip",
    "title",
    "split",
    "splitlines",
)
_TEXT_METHODS = (*_TEXT_METHODS_KEEP, "replace", "startswith", "endswith", "find", "count", "isdigit", "join")
_LIST_METHODS = ("append", "extend", "pop", "index", "count", "insert", "reverse", "sort")
_DICT_METHODS = ("get", "items", "keys", "values", "setdefault", "pop", "update")


class Run:
    """One piece of her code, run on the tabs `read` gives."""

    def __init__(
        self,
        read: ReadCells,
        tabs: Sequence[tuple[str, str]],
        amount: Callable[[str], Decimal | None],
        today: dt.date | None = None,
        price: Callable[[str], tuple[Decimal, Decimal] | None] | None = None,
    ):
        self._read, self._tabs, self._amount, self._price = read, list(tabs), amount, price
        self._today = today or dt.date(2000, 1, 1)
        self.out = Outcome()
        self._depth = 0
        self._nesting = 0
        self._cells_read = 0
        self._line = 0

    # Steps and sizes

    def _step(self, n: int = 1) -> None:
        self.out.steps += n
        if self.out.steps > STEPS_MAX:
            raise Fault(f"it took more than {STEPS_MAX:,} steps; read fewer cells or loop less")

    def _made(self, x):
        """A list or text just made: its size checked, and its items counted as steps."""
        self._step(len(x.items) if isinstance(x, _Dict) else len(x) // 10 if isinstance(x, str) else len(x))
        return self._sized(x)

    def _sized(self, x):
        if isinstance(x, list | tuple):
            if len(x) > ITEMS_MAX:
                raise Fault(f"a list grew past {ITEMS_MAX:,} items")
        elif isinstance(x, _Dict):
            if len(x.items) > ITEMS_MAX:
                raise Fault(f"a dict grew past {ITEMS_MAX:,} items")
        elif isinstance(x, str) and len(x) > TEXT_MAX:
            raise Fault(f"a text grew past {TEXT_MAX:,} characters")
        return x

    # Statements

    def run(self, code: str) -> Outcome:
        if not code.strip():
            raise Fault("there is no code")
        if len(code) > CODE_MAX or code.count("\n") >= LINES_MAX:
            raise Fault(f"at most {CODE_MAX:,} characters and {LINES_MAX} lines")
        try:
            tree = ast.parse(code, mode="exec")
        except SyntaxError as e:
            raise Fault(f"line {e.lineno or 0}: it isn't Python ({e.msg})") from None
        except (ValueError, RecursionError, MemoryError):
            raise Fault("it isn't Python we can read") from None
        scope = _Scope()
        try:
            with localcontext() as ctx:
                ctx.prec = 28
                ctx.traps[DivisionByZero] = ctx.traps[InvalidOperation] = ctx.traps[Overflow] = True
                self._block(tree.body, scope)
        except (_Break, _Continue):
            raise Fault(f"line {self._line}: break and continue go inside a loop") from None
        except Fault as f:
            raise Fault(f"line {self._line}: {f}") from None
        except (DivisionByZero, InvalidOperation):
            raise Fault(f"line {self._line}: a number was divided by zero, or isn't one") from None
        except Overflow:
            raise Fault(f"line {self._line}: a number grew too large") from None
        except RecursionError:
            raise Fault(f"line {self._line}: it nests too deep") from None
        return self.out

    def _block(self, body: Sequence[ast.stmt], scope: _Scope) -> None:
        for node in body:
            self._stmt(node, scope)

    def _stmt(self, node: ast.stmt, scope: _Scope) -> None:
        self._line = getattr(node, "lineno", self._line)
        self._step()
        if isinstance(node, ast.Expr):
            self._expr(node.value, scope)
        elif isinstance(node, ast.Assign):
            value = self._expr(node.value, scope)
            for target in node.targets:
                self._assign(target, value, scope)
        elif isinstance(node, ast.AugAssign):
            target = node.target
            if isinstance(target, ast.Name):
                now = self._name(target.id, scope)
            elif isinstance(target, ast.Subscript):
                now = self._subscript(self._expr(target.value, scope), self._index(target.slice, scope))
            else:
                raise Fault("+= and the like go on a name or an item")
            self._assign(target, self._binop(node.op, now, self._expr(node.value, scope)), scope)
        elif isinstance(node, ast.If):
            self._block(node.body if _truth(self._expr(node.test, scope)) else node.orelse, scope)
        elif isinstance(node, ast.For):
            if node.orelse:
                raise Fault("a for loop can't have an else")
            for item in list(self._iter(self._expr(node.iter, scope))):
                self._assign(node.target, item, scope)
                try:
                    self._block(node.body, scope)
                except _Break:
                    break
                except _Continue:
                    continue
        elif isinstance(node, ast.While):
            if node.orelse:
                raise Fault("a while loop can't have an else")
            while _truth(self._expr(node.test, scope)):
                self._step()
                try:
                    self._block(node.body, scope)
                except _Break:
                    break
                except _Continue:
                    continue
        elif isinstance(node, ast.Break):
            raise _Break
        elif isinstance(node, ast.Continue):
            raise _Continue
        elif isinstance(node, ast.Pass):
            pass
        else:
            raise Fault(
                f"{type(node).__name__} isn't allowed: no import, def, class, try, with, return or delete"
            )

    def _assign(self, target: ast.expr, value, scope: _Scope) -> None:
        if isinstance(target, ast.Name):
            if target.id.startswith("_"):
                raise Fault(f"{target.id} can't be set: a name can't start with _")
            scope.set(target.id, value)
        elif isinstance(target, ast.Tuple | ast.List):
            items = list(self._iter(value))
            if len(items) != len(target.elts):
                raise Fault(f"{len(target.elts)} names for {len(items)} values")
            for t, v in zip(target.elts, items, strict=True):
                self._assign(t, v, scope)
        elif isinstance(target, ast.Subscript):
            box, at = self._expr(target.value, scope), self._index(target.slice, scope)
            if isinstance(box, list):
                if isinstance(at, slice):
                    raise Fault("a slice can't be set")
                box[self._position(at, len(box))] = value
            elif isinstance(box, _Dict):
                box.items.setdefault(_key(at), [at, None])[1] = value
                self._sized(box)
            else:
                raise Fault(f"{_kind(box)} can't have its items set")
        else:
            raise Fault("only names and items can be set")

    # Expressions

    def _expr(self, node: ast.expr, scope: _Scope):
        self._step()
        self._nesting += 1
        try:
            if self._nesting > NESTING_MAX:
                raise Fault("it nests too deep")
            return self._sized(self._value(node, scope))
        finally:
            self._nesting -= 1

    def _value(self, node: ast.expr, scope: _Scope):
        if isinstance(node, ast.Constant):
            v = node.value
            if v is None or isinstance(v, bool):
                return v
            if isinstance(v, int | float):
                d = Decimal(repr(v)) if isinstance(v, float) else Decimal(v)
                return _number(d, typed=_typed(d))
            if isinstance(v, str):
                return self._sized(v)
            raise Fault("only numbers, text, None, True and False can be written")
        if isinstance(node, ast.Name):
            return self._name(node.id, scope)
        if isinstance(node, ast.BinOp):
            return self._binop(node.op, self._expr(node.left, scope), self._expr(node.right, scope))
        if isinstance(node, ast.UnaryOp):
            x = self._expr(node.operand, scope)
            if isinstance(node.op, ast.Not):
                return not _truth(x)
            if not isinstance(x, Num):
                raise Fault(f"- and + go before a number, not {_kind(x)}")
            if isinstance(node.op, ast.USub):
                return Num(-x.value, x.cells, x.typed)
            if isinstance(node.op, ast.UAdd):
                return x
            raise Fault("~ isn't allowed")
        if isinstance(node, ast.BoolOp):
            last = None
            for part in node.values:
                last = self._expr(part, scope)
                if isinstance(node.op, ast.And) and not _truth(last):
                    return last
                if isinstance(node.op, ast.Or) and _truth(last):
                    return last
            return last
        if isinstance(node, ast.Compare):
            left = self._expr(node.left, scope)
            for op, right_node in zip(node.ops, node.comparators, strict=True):
                right = self._expr(right_node, scope)
                if not self._compare(op, left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return self._expr(node.body if _truth(self._expr(node.test, scope)) else node.orelse, scope)
        if isinstance(node, ast.List | ast.Tuple):
            if any(isinstance(e, ast.Starred) for e in node.elts):
                raise Fault("* isn't allowed in a list")
            items = [self._expr(e, scope) for e in node.elts]
            return items if isinstance(node, ast.List) else tuple(items)
        if isinstance(node, ast.Dict):
            d = _Dict()
            for k, v in zip(node.keys, node.values, strict=True):
                if k is None:
                    raise Fault("** isn't allowed in a dict")
                key = self._expr(k, scope)
                d.items[_key(key)] = [key, self._expr(v, scope)]
            return d
        if isinstance(node, ast.ListComp | ast.GeneratorExp):
            out: list = []
            self._comprehend(
                node.generators, 0, _Scope(scope), lambda s: out.append(self._expr(node.elt, s)), out
            )
            return out
        if isinstance(node, ast.DictComp):
            d = _Dict()

            def put(s: _Scope) -> None:
                key = self._expr(node.key, s)
                d.items[_key(key)] = [key, self._expr(node.value, s)]
                self._sized(d)

            self._comprehend(node.generators, 0, _Scope(scope), put, None)
            return d
        if isinstance(node, ast.Subscript):
            return self._subscript(self._expr(node.value, scope), self._index(node.slice, scope))
        if isinstance(node, ast.Call):
            return self._called(node, scope)
        if isinstance(node, ast.Lambda):
            a = node.args
            if a.posonlyargs or a.vararg or a.kwonlyargs or a.kwarg or a.defaults or a.kw_defaults:
                raise Fault("a lambda takes plain names only")
            names = tuple(p.arg for p in a.args)
            if any(n.startswith("_") for n in names):
                raise Fault("a lambda's names can't start with _")
            return _Lambda(names, node.body, scope)
        if isinstance(node, ast.JoinedStr):
            parts = []
            for v in node.values:
                if isinstance(v, ast.Constant):
                    parts.append(str(v.value))
                elif isinstance(v, ast.FormattedValue):
                    if v.format_spec is not None or v.conversion not in (-1, None):
                        raise Fault("an f-string takes {name} only, with no format")
                    parts.append(_text(self._expr(v.value, scope)))
            return self._sized("".join(parts))
        if isinstance(node, ast.Attribute):
            raise Fault("attributes are only methods called at once, such as text.lower()")
        raise Fault(f"{type(node).__name__} isn't allowed")

    def _name(self, name: str, scope: _Scope):
        if name.startswith("_"):
            raise Fault(f"name {name} isn't allowed")
        try:
            return scope.get(name)
        except KeyError:
            if name in BUILTIN_NAMES:
                return _Builtin(name)
            raise Fault(f"name {name} isn't set") from None

    def _comprehend(
        self, gens, i: int, scope: _Scope, each: Callable[[_Scope], None], out: list | None
    ) -> None:
        if i == len(gens):
            each(scope)
            if out is not None and len(out) > ITEMS_MAX:
                raise Fault(f"a list grew past {ITEMS_MAX:,} items")
            return
        g = gens[i]
        if g.is_async:
            raise Fault("async isn't allowed")
        for item in list(self._iter(self._expr(g.iter, scope))):
            self._step()
            self._assign(g.target, item, scope)
            if all(_truth(self._expr(c, scope)) for c in g.ifs):
                self._comprehend(gens, i + 1, scope, each, out)

    def _index(self, node: ast.expr, scope: _Scope):
        if isinstance(node, ast.Slice):
            parts = [None if p is None else self._expr(p, scope) for p in (node.lower, node.upper, node.step)]
            for p in parts:
                if p is not None and not isinstance(p, Num):
                    raise Fault("a slice is made of numbers")
            return slice(*(None if p is None else self._whole(p) for p in parts))
        return self._expr(node, scope)

    def _whole(self, x) -> int:
        if not isinstance(x, Num) or x.value != x.value.to_integral_value():
            raise Fault(f"a whole number is needed here, not {_kind(x)}")
        n = int(x.value)
        if abs(n) > ITEMS_MAX * 10:
            raise Fault("that number is too large here")
        return n

    def _position(self, at, size: int) -> int:
        n = self._whole(at)
        if not -size <= n < size:
            raise Fault(f"item {n} is beyond the list's {size} items (they count from 0)")
        return n

    def _subscript(self, box, at):
        if isinstance(box, list | tuple | str):
            if isinstance(at, slice):
                if at.step == 0:
                    raise Fault("a slice's step can't be 0")
                part = box[at]
                if isinstance(box, Text):
                    return Text(str(part), box.cell, whole=False)
                return part
            item = box[self._position(at, len(box))]
            return Text(item, box.cell, whole=False) if isinstance(box, Text) else item
        if isinstance(box, _Dict):
            k = _key(at)
            if k not in box.items:
                raise Fault(f"the dict has no key {_text(at)!r}; use .get() when it may not")
            return box.items[k][1]
        if box is None:
            raise Fault("an empty cell is None, and has no items")
        raise Fault(f"{_kind(box)} has no items")

    def _binop(self, op: ast.operator, a, b):
        if isinstance(a, Day) or isinstance(b, Day):
            return self._date_op(op, a, b)
        if isinstance(op, ast.Pow) and isinstance(a, Num) and isinstance(b, Num):
            if abs(b.value) > POWER_MAX:
                raise Fault(f"a power of at most {POWER_MAX}")
            if a.value < 0 and b.value != b.value.to_integral_value():
                raise Fault("a negative number can't be raised to a part")
            if a.value == 0 and b.value < 0:
                raise Fault("a number was divided by zero")
            return _worked(a.value**b.value, a, b)
        if isinstance(a, Num) and isinstance(b, Num):
            if isinstance(op, ast.Add | ast.Sub):
                # a total started at a 0 she typed owes nothing to that 0
                keep = [x for x in (a, b) if x.cells or x.value != 0] or [a, b]
                value = a.value + b.value if isinstance(op, ast.Add) else a.value - b.value
                return _worked(value, *keep)
            if isinstance(op, ast.Mult):
                return _worked(a.value * b.value, a, b)
            if isinstance(op, ast.Div | ast.FloorDiv | ast.Mod) and b.value == 0:
                raise Fault("a number was divided by zero")
            if isinstance(op, ast.Div):
                return _worked(a.value / b.value, a, b)
            if isinstance(op, ast.FloorDiv):
                return _worked((a.value / b.value).to_integral_value(rounding="ROUND_FLOOR"), a, b)
            if isinstance(op, ast.Mod):
                return _worked(a.value - b.value * (a.value / b.value).to_integral_value("ROUND_FLOOR"), a, b)
            raise Fault(f"{type(op).__name__} isn't allowed; use + - * / // % **")
        if isinstance(op, ast.Add) and isinstance(a, str) and isinstance(b, str):
            return self._made(str(a) + str(b))
        if isinstance(op, ast.Add) and isinstance(a, list | tuple) and type(a) is type(b):
            return self._made(a + b)
        if isinstance(op, ast.Mod) and isinstance(a, str):
            raise Fault("% on text isn't allowed; use an f-string")
        hint = " (an empty cell is None; skip it with `if x is not None`)" if a is None or b is None else ""
        raise Fault(f"{_kind(a)} and {_kind(b)} can't be put together that way{hint}")

    def _date_op(self, op: ast.operator, a, b):
        if isinstance(op, ast.Sub) and isinstance(a, Day) and isinstance(b, Day):
            days = Decimal((a.value - b.value).days)
            return Num(days, a.cells | b.cells, a.typed | b.typed)
        if isinstance(op, ast.Add | ast.Sub) and isinstance(a, Day) and isinstance(b, Num):
            n = self._whole(b) * (1 if isinstance(op, ast.Add) else -1)
            return Day(self._shift(a.value, days=n), a.cells | b.cells, a.typed | b.typed)
        if isinstance(op, ast.Add) and isinstance(a, Num) and isinstance(b, Day):
            return self._date_op(op, b, a)
        raise Fault("dates take - between two dates (the days between), or + and - a number of days")

    @staticmethod
    def _shift(d: dt.date, days: int = 0, months: int = 0) -> dt.date:
        try:
            if months:
                m = d.month - 1 + months
                y, m = d.year + m // 12, m % 12 + 1
                d = d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))
            return d + dt.timedelta(days=days)
        except (ValueError, OverflowError):
            raise Fault("that date is out of range") from None

    def _compare(self, op: ast.cmpop, a, b) -> bool:
        if isinstance(op, ast.Eq):
            return _eq(a, b)
        if isinstance(op, ast.NotEq):
            return not _eq(a, b)
        if isinstance(op, ast.Is):
            if b is not None and not isinstance(b, bool):
                raise Fault("is goes only before None, True or False")
            return a is b
        if isinstance(op, ast.IsNot):
            if b is not None and not isinstance(b, bool):
                raise Fault("is not goes only before None, True or False")
            return a is not b
        if isinstance(op, ast.In | ast.NotIn):
            if isinstance(b, str):
                if not isinstance(a, str):
                    raise Fault(f"in text, only text can be looked for, not {_kind(a)}")
                found = str(a) in str(b)
            elif isinstance(b, list | tuple):
                self._step(len(b) // 10)
                found = any(_eq(a, x) for x in b)
            elif isinstance(b, _Dict):
                found = _key(a) in b.items
            else:
                raise Fault(f"in goes before text, a list or a dict, not {_kind(b)}")
            return found if isinstance(op, ast.In) else not found
        c = _cmp(a, b)
        if isinstance(op, ast.Lt):
            return c < 0
        if isinstance(op, ast.LtE):
            return c <= 0
        if isinstance(op, ast.Gt):
            return c > 0
        if isinstance(op, ast.GtE):
            return c >= 0
        raise Fault("that comparison isn't allowed")

    def _iter(self, x):
        if isinstance(x, list | tuple):
            return x
        if isinstance(x, Text):
            return [Text(ch, x.cell, whole=False) for ch in x]
        if isinstance(x, str):
            return list(x)
        if isinstance(x, _Dict):
            return [k for k, _ in x.items.values()]
        if x is None:
            raise Fault("an empty cell is None, and can't be looped over")
        raise Fault(f"{_kind(x)} can't be looped over")

    # Calls

    def call(self, f, args: list, kwargs: dict):
        """Calls one of hers: a lambda, a function by name or a method."""
        if isinstance(f, _Lambda):
            if kwargs or len(args) != len(f.params):
                raise Fault(f"the lambda takes {len(f.params)} values")
            self._depth += 1
            try:
                if self._depth > DEPTH_MAX:
                    raise Fault("lambdas call each other too deep")
                s = _Scope(f.scope)
                for name, value in zip(f.params, args, strict=True):
                    s.set(name, value)
                return self._expr(f.body, s)
            finally:
                self._depth -= 1
        if isinstance(f, _Builtin) and f.name in BUILTIN_NAMES:
            return getattr(self, f"_b_{f.name}")(args, kwargs)
        if isinstance(f, _Method):
            return self._method(f.obj, f.name, args, kwargs)
        raise Fault(f"{_kind(f)} can't be called")

    def _called(self, node: ast.Call, scope: _Scope):
        if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
            raise Fault("* and ** aren't allowed in a call")
        if isinstance(node.func, ast.Attribute):
            obj, name = self._expr(node.func.value, scope), node.func.attr
            allowed = (
                _TEXT_METHODS if isinstance(obj, str)
                else _LIST_METHODS if isinstance(obj, list)
                else _DICT_METHODS if isinstance(obj, _Dict)
                else ()
            )  # fmt: skip
            if name not in allowed:
                raise Fault(f"{_kind(obj)} has no method {name} we allow")
            f = _Method(obj, name)
        else:
            f = self._expr(node.func, scope)
        args = [self._expr(a, scope) for a in node.args]
        kwargs = {k.arg: self._expr(k.value, scope) for k in node.keywords}
        return self.call(f, args, kwargs)

    @staticmethod
    def _takes(args: list, kwargs: dict, low: int, high: int, names: tuple[str, ...] = ()) -> None:
        if not low <= len(args) <= high:
            raise Fault(f"it takes {low} to {high} values" if low != high else f"it takes {low} values")
        if set(kwargs) - set(names):
            raise Fault(f"it takes no {', '.join(sorted(set(kwargs) - set(names)))}=")

    def _key_of(self, kwargs: dict):
        key = kwargs.get("key")
        if key is None:
            return lambda x: x
        return lambda x: self.call(key, [x], {})

    # Hers to read the tabs and show values

    def _b_cells(self, args, kwargs):
        self._takes(args, kwargs, 2, 3)
        if not all(isinstance(a, str) for a in args):
            raise Fault('cells("budget" or "planner", "tab name", "A1:D20") takes text')
        file, tab = str(args[0]), str(args[1])
        where = str(args[2]) if len(args) == 3 else None
        try:
            read, rows = self._read(file, tab, where)
        except Fault:
            raise
        except (KeyError, ValueError) as e:
            raise Fault(str(e.args[0]) if e.args else "those cells can't be read") from None
        size = sum(len(r) for r in rows)
        self._cells_read += size
        if self._cells_read > CELLS_READ_MAX:
            raise Fault(f"at most {CELLS_READ_MAX:,} cells in one piece of code, empty ones included")
        self._step(size)
        out = []
        for row in rows:
            values = []
            for at, text in row:
                if text is None:
                    values.append(None)
                    continue
                cell = (file, tab, at)
                d = self._amount(text)
                values.append(Num(d, frozenset({cell})) if d is not None else Text(text, cell))
            out.append(values)
        self.out.read.append((file, tab, read))
        return out

    def _b_tabs(self, args, kwargs):
        self._takes(args, kwargs, 0, 0)
        return [(f, n) for f, n in self._tabs]

    def _b_show(self, args, kwargs):
        self._takes(args, kwargs, 1, 1, ("money",))
        x, money = args[0], kwargs.get("money", False)
        if not isinstance(money, bool):
            raise Fault("money= is True or False")
        if len(self.out.shown) >= SHOWN_MAX:
            raise Fault(f"at most {SHOWN_MAX} values shown by one piece of code")
        if isinstance(x, Num):
            if not x.cells:
                raise Fault("show: this number comes from no cell of the sheets, only from what you wrote")
            value = x.value
            rounded = (
                value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if value.as_tuple().exponent < -2
                else value
            )
            self.out.shown.append(
                Shown(
                    rounded,
                    money,
                    x.cells,
                    tuple(sorted(x.typed, key=lambda t: (isinstance(t, dt.date), t))),
                    rounded != value,
                )
            )
        elif isinstance(x, Text) and x.whole:
            self.out.shown.append(Shown(str(x), False, frozenset({x.cell}), ()))
        elif isinstance(x, str):
            raise Fault(
                "show: text is shown only as a cell holds it, whole; put your own words in your reply"
            )
        else:
            raise Fault(f"show: a number or a cell's text, not {_kind(x)}")

    def _b_print(self, args, kwargs):
        self._takes(args, kwargs, 0, 20)
        line = " ".join(_text(a) for a in args) + "\n"
        left = PRINTED_MAX - len(self.out.printed)
        self.out.printed += line[: max(0, left)]

    def _b_amount(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        x = args[0]
        if isinstance(x, Num):
            return x
        if x is None:
            return None
        if not isinstance(x, str):
            raise Fault(f"amount() reads text, not {_kind(x)}")
        d = self._amount(str(x))
        if d is None:
            return None
        if isinstance(x, Text):
            return Num(d, frozenset({x.cell}))
        return _number(d, typed=_typed(d))

    def _b_price_range(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        x = args[0]
        if x is None:
            return None
        if isinstance(x, Num):
            return (x, x)
        if not isinstance(x, str):
            raise Fault(f"price_range() reads text, not {_kind(x)}")
        price = self._price(str(x)) if self._price else None
        if price is None:
            return None
        cells = frozenset({x.cell}) if isinstance(x, Text) else frozenset()
        low, high = price
        return tuple(Num(d, cells) if cells else _number(d, typed=_typed(d)) for d in (low, high))

    def _b_where(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        x = args[0]
        if isinstance(x, Text):
            return x.cell[2]
        if isinstance(x, Num) and len(x.cells) == 1 and not x.typed:
            return next(iter(x.cells))[2]
        return None

    # Dates

    def _day(self, x, name: str) -> Day:
        if not isinstance(x, Day):
            raise Fault(f"{name}() takes a date, from date() or today(), not {_kind(x)}")
        return x

    def _b_date(self, args, kwargs):
        self._takes(args, kwargs, 1, 3, ("year",))
        if len(args) == 3:
            y, m, d = (self._whole(a) for a in self._numbers(args, "date()"))
            try:
                value = dt.date(y, m, d)
            except ValueError:
                raise Fault("date(year, month, day) of a day that doesn't exist") from None
            cells, typed = _from(*args)
            return Day(value, cells, typed if cells else typed | {value})
        x = args[0]
        if isinstance(x, Day) or x is None:
            return x
        if not isinstance(x, str) or len(args) != 1:
            raise Fault('date() reads text, such as "2027-02-12", "Feb 12, 2027" or "Fri, Feb 12"')
        year = kwargs.get("year")
        year = self._whole(year) if year is not None else self._today.year
        value = read_date(str(x), year)
        if value is None:
            return None
        return (
            Day(value, frozenset({x.cell})) if isinstance(x, Text) else Day(value, typed=frozenset({value}))
        )

    def _b_today(self, args, kwargs):
        self._takes(args, kwargs, 0, 0)
        return Day(self._today)

    def _part(self, args, kwargs, name: str, pick: Callable[[dt.date], int]) -> Num:
        self._takes(args, kwargs, 1, 1)
        d = self._day(args[0], name)
        n = Decimal(pick(d.value))
        return Num(n, d.cells, d.typed)

    def _b_year_of(self, args, kwargs):
        return self._part(args, kwargs, "year_of", lambda v: v.year)

    def _b_month_of(self, args, kwargs):
        return self._part(args, kwargs, "month_of", lambda v: v.month)

    def _b_day_of(self, args, kwargs):
        return self._part(args, kwargs, "day_of", lambda v: v.day)

    def _b_days_in_month(self, args, kwargs):
        return self._part(args, kwargs, "days_in_month", lambda v: calendar.monthrange(v.year, v.month)[1])

    def _b_weekday_of(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        return calendar.day_name[self._day(args[0], "weekday_of").value.weekday()]

    def _b_month_name(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        return calendar.month_name[self._day(args[0], "month_name").value.month]

    def _b_add_months(self, args, kwargs):
        self._takes(args, kwargs, 2, 2)
        d = self._day(args[0], "add_months")
        (n,) = self._numbers(args[1:], "add_months()")
        return Day(self._shift(d.value, months=self._whole(n)), d.cells | n.cells, d.typed | n.typed)

    # Python's own, ours

    def _b_len(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        x = args[0]
        if isinstance(x, list | tuple | str):
            n = len(x)
        elif isinstance(x, _Dict):
            n = len(x.items)
        else:
            raise Fault(f"{_kind(x)} has no length")
        d = Decimal(n)
        if isinstance(x, str):
            return Num(d, frozenset({x.cell})) if isinstance(x, Text) else Num(d, typed=_typed(d))
        # a count is the cells' only when each thing counted is cells of its own: counting one cell twice, an empty
        # one, or something she wrote is a number she chose, and named as typed
        items = [(k, v) for k, v in x.items.values()] if isinstance(x, _Dict) else list(x)
        cells, typed, own = set(), set(), True
        for item in items:
            these, more = _from(item)
            own = own and bool(these) and not (these & cells)
            cells |= these
            typed |= more
        if own:
            return Num(d, frozenset(cells), frozenset(typed))
        return Num(d, frozenset(cells), frozenset(typed) | _typed(d))

    def _numbers(self, items, what: str) -> list[Num]:
        out = []
        for x in items:
            if not isinstance(x, Num):
                hint = " (an empty cell is None; leave it out)" if x is None else ""
                raise Fault(f"{what} takes numbers, and one is {_kind(x)}{hint}")
            out.append(x)
        return out

    def _b_sum(self, args, kwargs):
        self._takes(args, kwargs, 1, 2)
        items = self._numbers(self._iter(args[0]), "sum()")
        if len(args) == 2:
            items = [*self._numbers([args[1]], "sum()"), *items]
        self._step(len(items))
        total = Decimal(0)
        cells, typed = set(), set()
        for x in items:
            total += x.value
            cells |= x.cells
            typed |= x.typed
        return _number(total, frozenset(cells), frozenset(typed))

    def _pick(self, args, kwargs, sign: int, name: str):
        self._takes(args, kwargs, 1, 20, ("key", "default"))
        items = list(self._iter(args[0])) if len(args) == 1 else list(args)
        if not items:
            if "default" in kwargs:
                return kwargs["default"]
            raise Fault(f"{name}() of nothing; give default=")
        key = self._key_of(kwargs)
        best, best_key = items[0], key(items[0])
        for x in items[1:]:
            k = key(x)
            if _cmp(k, best_key) * sign > 0:
                best, best_key = x, k
        self._step(len(items))
        return best

    def _b_min(self, args, kwargs):
        return self._pick(args, kwargs, -1, "min")

    def _b_max(self, args, kwargs):
        return self._pick(args, kwargs, 1, "max")

    def _b_abs(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        (x,) = self._numbers(args, "abs()")
        return Num(abs(x.value), x.cells, x.typed)

    def _b_round(self, args, kwargs):
        self._takes(args, kwargs, 1, 2)
        (x,) = self._numbers(args[:1], "round()")
        places = self._whole(args[1]) if len(args) == 2 else 0
        if not -6 <= places <= 6:
            raise Fault("round() to at most 6 places")
        return Num(x.value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP), x.cells, x.typed)

    def _b_sorted(self, args, kwargs):
        self._takes(args, kwargs, 1, 1, ("key", "reverse"))
        items = list(self._iter(args[0]))
        self._step(len(items) * 4)
        key = self._key_of(kwargs)
        keyed = [(key(x), x) for x in items]
        keyed.sort(
            key=functools.cmp_to_key(lambda a, b: _cmp(a[0], b[0])), reverse=_truth(kwargs.get("reverse"))
        )
        return [x for _, x in keyed]

    def _b_reversed(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        return self._made(list(reversed(list(self._iter(args[0])))))

    def _b_range(self, args, kwargs):
        self._takes(args, kwargs, 1, 3)
        nums = self._numbers(args, "range()")
        start, stop, step = (0, self._whole(nums[0]), 1) if len(nums) == 1 else (
            self._whole(nums[0]), self._whole(nums[1]), self._whole(nums[2]) if len(nums) == 3 else 1)  # fmt: skip
        if step == 0:
            raise Fault("range()'s step can't be 0")
        if len(range(start, stop, step)) > ITEMS_MAX:
            raise Fault(f"a range of more than {ITEMS_MAX:,} numbers")
        cells, typed = _from(*nums)
        return self._made(
            [Num(Decimal(i), cells, typed) if cells else Num(Decimal(i), typed=_typed(Decimal(i)))
             for i in range(start, stop, step)]
        )  # fmt: skip

    def _b_enumerate(self, args, kwargs):
        self._takes(args, kwargs, 1, 2, ("start",))
        first = args[1] if len(args) == 2 else kwargs.get("start", Num(Decimal(0)))
        start = self._whole(first)
        return self._made(
            [
                (Num(Decimal(start + i), typed=_typed(Decimal(start + i))), x)
                for i, x in enumerate(self._iter(args[0]))
            ]
        )

    def _b_zip(self, args, kwargs):
        self._takes(args, kwargs, 1, 5)
        return self._made([tuple(t) for t in zip(*(list(self._iter(a)) for a in args), strict=False)])

    def _b_any(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        return any(_truth(x) for x in self._iter(args[0]))

    def _b_all(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        return all(_truth(x) for x in self._iter(args[0]))

    def _b_list(self, args, kwargs):
        self._takes(args, kwargs, 0, 1)
        return self._made(list(self._iter(args[0]))) if args else []

    def _b_tuple(self, args, kwargs):
        self._takes(args, kwargs, 0, 1)
        return self._made(tuple(self._iter(args[0]))) if args else ()

    def _b_dict(self, args, kwargs):
        self._takes(args, kwargs, 0, 1)
        d = _Dict()
        if args:
            src = args[0]
            pairs = list(src.items.values()) if isinstance(src, _Dict) else list(self._iter(src))
            for pair in pairs:
                if not isinstance(pair, list | tuple) or len(pair) != 2:
                    raise Fault("dict() takes pairs of a key and a value")
                d.items[_key(pair[0])] = [pair[0], pair[1]]
        return self._made(d)

    def _b_str(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        return _text(args[0])

    def _b_int(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        x = args[0]
        if isinstance(x, str):
            x = self._b_amount([x], {})
            if x is None:
                raise Fault("int() of text that isn't an amount")
        (n,) = self._numbers([x], "int()")
        return Num(n.value.to_integral_value(rounding="ROUND_DOWN"), n.cells, n.typed)

    def _b_is_number(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        return isinstance(args[0], Num)

    def _b_is_text(self, args, kwargs):
        self._takes(args, kwargs, 1, 1)
        return isinstance(args[0], str)

    # Methods

    def _method(self, obj, name: str, args: list, kwargs: dict):
        self._step()
        if isinstance(obj, str):
            return self._text_method(obj, name, args, kwargs)
        if isinstance(obj, list):
            return self._list_method(obj, name, args, kwargs)
        return self._dict_method(obj, name, args, kwargs)

    def _text_method(self, s: str, name: str, args: list, kwargs: dict):
        if kwargs:
            raise Fault(f"text.{name}() takes no name=value")
        if not all(isinstance(a, str) or a is None or isinstance(a, Num) for a in args) or len(args) > 2:
            raise Fault(f"text.{name}() takes at most two values")
        plain_args = [str(a) if isinstance(a, str) else a if a is None else self._whole(a) for a in args]
        self._step(len(s) // 50)
        if name == "join":
            if len(args) != 1:
                raise Fault("text.join() takes one list")
            parts = list(self._iter(args[0]))
            if not all(isinstance(p, str) for p in parts):
                raise Fault("text.join() joins text only; use str() on numbers")
            return self._made(str(s).join(str(p) for p in parts))
        if name == "replace" and not (len(plain_args) == 2 and all(isinstance(a, str) for a in plain_args)):
            raise Fault("text.replace() takes two texts")
        try:
            out = getattr(str(s), name)(*plain_args)
        except (TypeError, ValueError):
            raise Fault(f"text.{name}() can't take those values") from None
        if isinstance(out, bool):
            return out
        if isinstance(out, int):
            d = Decimal(out)
            return Num(d, frozenset({s.cell})) if isinstance(s, Text) else Num(d, typed=_typed(d))
        keep = isinstance(s, Text) and (
            name in _TEXT_METHODS_KEEP
            or (name == "replace" and not any(ch.isdigit() for ch in plain_args[1]))
        )
        if isinstance(out, list):
            self._made(out)
            return [Text(p, s.cell, whole=False) for p in out] if keep else out
        return Text(self._sized(out), s.cell, whole=out == str(s) and s.whole) if keep else self._sized(out)

    def _list_method(self, box: list, name: str, args: list, kwargs: dict):
        if name == "sort":
            self._takes(args, kwargs, 0, 0, ("key", "reverse"))
            box[:] = self._b_sorted([box], kwargs)
            return None
        self._takes(args, kwargs, 0, 2)
        if name == "append":
            self._takes(args, kwargs, 1, 1)
            box.append(args[0])
        elif name == "extend":
            self._takes(args, kwargs, 1, 1)
            box.extend(self._iter(args[0]))
        elif name == "insert":
            self._takes(args, kwargs, 2, 2)
            box.insert(self._whole(args[0]), args[1])
        elif name == "pop":
            if not box:
                raise Fault("pop() from an empty list")
            return box.pop(self._position(args[0], len(box)) if args else -1)
        elif name == "reverse":
            box.reverse()
        elif name == "index":
            self._takes(args, kwargs, 1, 1)
            for i, x in enumerate(box):
                if _eq(x, args[0]):
                    return Num(Decimal(i), typed=_typed(Decimal(i)))
            raise Fault("index(): the list doesn't hold it")
        elif name == "count":
            self._takes(args, kwargs, 1, 1)
            hits = [x for x in box if _eq(x, args[0])]
            return self._b_len([hits], {})
        self._sized(box)
        return None

    def _dict_method(self, d: _Dict, name: str, args: list, kwargs: dict):
        self._takes(args, kwargs, 0, 2)
        if name == "items":
            return self._made([(k, v) for k, v in d.items.values()])
        if name == "keys":
            return self._made([k for k, _ in d.items.values()])
        if name == "values":
            return self._made([v for _, v in d.items.values()])
        if name == "get":
            self._takes(args, kwargs, 1, 2)
            hit = d.items.get(_key(args[0]))
            return hit[1] if hit else (args[1] if len(args) == 2 else None)
        if name == "setdefault":
            self._takes(args, kwargs, 1, 2)
            hit = d.items.setdefault(_key(args[0]), [args[0], args[1] if len(args) == 2 else None])
            self._sized(d)
            return hit[1]
        if name == "pop":
            self._takes(args, kwargs, 1, 2)
            hit = d.items.pop(_key(args[0]), _MISSING)
            if hit is _MISSING:
                if len(args) == 2:
                    return args[1]
                raise Fault("pop(): the dict has no such key")
            return hit[1]
        self._takes(args, kwargs, 1, 1)  # update
        src = args[0]
        if not isinstance(src, _Dict):
            raise Fault("update() takes a dict")
        for k, pair in src.items.items():
            d.items[k] = list(pair)
        self._sized(d)
        return None


def run(
    code: str,
    read: ReadCells,
    tabs: Sequence[tuple[str, str]],
    amount: Callable[[str], Decimal | None],
    today: dt.date | None = None,
    price: Callable[[str], tuple[Decimal, Decimal] | None] | None = None,
) -> Outcome:
    """Runs one piece of her code. Raises Fault, in our words with its line, when it is refused or stops. `price`
    reads a price's low and high ends from text, such as "around 7-8k", for price_range()."""
    return Run(read, tabs, amount, today, price).run(code)


_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH_WORD = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_WEEKDAY = r"(?:(?:mon|tue|wed|thu|fri|sat|sun)\w*\.?,?\s+)?"
_YEAR_AFTER = r"(?:,?\s+((?:19|20)\d\d))?"
_ISO = re.compile(r"^((?:19|20)\d\d)-(\d\d)-(\d\d)(?:[ T].*)?$")
_WORDS_FIRST = re.compile(
    rf"^{_WEEKDAY}{_MONTH_WORD}\s+(\d{{1,2}})(?:st|nd|rd|th)?{_YEAR_AFTER}$", re.IGNORECASE
)
_DAY_FIRST = re.compile(
    rf"^{_WEEKDAY}(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MONTH_WORD}{_YEAR_AFTER}$", re.IGNORECASE
)
_MONTH_YEAR = re.compile(rf"^{_MONTH_WORD},?\s+((?:19|20)\d\d)$", re.IGNORECASE)


def read_date(text: str, year: int) -> dt.date | None:
    """A date as a sheet shows one: 2027-02-12, Feb 12, 2027, Fri, Feb 12, 12 February 2027, or Jun 2027 (its first
    day). Without its year, `year`'s. Anything else, or a day that doesn't exist, is None."""
    text = " ".join(text.split())[:40]
    try:
        if m := _ISO.match(text):
            return dt.date(int(m[1]), int(m[2]), int(m[3]))
        if m := _WORDS_FIRST.match(text):
            return dt.date(int(m[3] or year), _MONTHS.index(m[1][:3].lower()) + 1, int(m[2]))
        if m := _DAY_FIRST.match(text):
            return dt.date(int(m[3] or year), _MONTHS.index(m[2][:3].lower()) + 1, int(m[1]))
        if m := _MONTH_YEAR.match(text):
            return dt.date(int(m[2]), _MONTHS.index(m[1][:3].lower()) + 1, 1)
    except ValueError:
        return None
    return None


def spans(places: Sequence[str]) -> list[str]:
    """Cells as short ranges, such as ["D5:D10", "F3", "B2:C4"]: each column's runs of rows, and neighbouring columns
    with the same runs put together. In reading order of their first cell."""
    by_col: dict[int, list[int]] = {}
    for p in places:
        r, c = place(p)
        by_col.setdefault(c, []).append(r)
    runs: dict[int, list[tuple[int, int]]] = {}
    for c, rows in by_col.items():
        rows = sorted(set(rows))
        out, start, prev = [], rows[0], rows[0]
        for r in rows[1:]:
            if r != prev + 1:
                out.append((start, prev))
                start = r
            prev = r
        out.append((start, prev))
        runs[c] = out
    boxes: list[tuple[int, int, int, int]] = []  # r0, c0, r1, c1
    for c in sorted(runs):
        for r0, r1 in runs[c]:
            joined = next(
                (i for i, b in enumerate(boxes) if b[3] == c - 1 and b[0] == r0 and b[2] == r1), None
            )
            if joined is None:
                boxes.append((r0, c, r1, c))
            else:
                b = boxes[joined]
                boxes[joined] = (b[0], b[1], b[2], c)
    boxes.sort()
    return [
        cell_name(r0, c0) if (r0, c0) == (r1, c1) else f"{cell_name(r0, c0)}:{cell_name(r1, c1)}"
        for r0, c0, r1, c1 in boxes
    ]
