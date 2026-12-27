"""Stands in for Composio and Google Sheets, for the budget sheet. The answers copy the shapes the real ones gave
through Fly on Dec 26 and 27, 2026, on "Andi's budget (invented)" in the demo account: a range comes back clipped to
the tab's grid, empty rows at the end and empty cells at the end of a row are left out, and Google's errors come back
as 200 with the code inside."""

import json
import re

from .fake_gmail import FLY_REFUSES, failed, ok

# The Sheets calls on the connector's allowed list (docs/safety.md, Google Sheets, through Composio)
FLY_ALLOWS = {
    "GOOGLESHEETS_GET_SHEET_NAMES", "GOOGLESHEETS_BATCH_GET", "GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND",
    "GOOGLESHEETS_VALUES_UPDATE", "GOOGLESHEETS_CLEAR_VALUES", "GOOGLESHEETS_GET_SPREADSHEET_INFO",
}  # fmt: skip
BUDGET = "1BudgetInventedAAAAAAAAAAAAAAAAAAAAAAAAAAA"
PLANNER = "1PlannerInventedAAAAAAAAAAAAAAAAAAAAAAAAAA"
HEADING = ["Date", "Shop", "What", "Amount", "Currency", "Pesos", "Line", "From"]
_RANGE = re.compile(r"^(?:'((?:[^']|'')+)'|([^!']+))!([A-Z]+)(\d+)(?::([A-Z]+)(\d*))?$")


def column(letters: str) -> int:
    n = 0
    for c in letters:
        n = n * 26 + ord(c) - 64
    return n - 1


def letters(col: int) -> str:
    out, col = "", col + 1
    while col:
        col, rest = divmod(col - 1, 26)
        out = chr(65 + rest) + out
    return out


class FakeSheets:
    def __init__(self, grid_rows=1000):
        self.grid_rows = grid_rows
        self.tabs: dict[str, list[list]] = {
            "Budget": [["Expense", "Budget", "Running Balance"], ["Starting money", 1000]],
            "Recurring Allocations": [["Pay", 30000], ["Groceries", 6000]],
            "Spent by month": [["Line", "Budget", "2026-11-01"], ["Groceries", 6000, 0]],
            "Fleur": [list(HEADING)],
        }
        self.planner: dict[str, list[list]] = {}  # the planner's tabs, when the settings name one
        # the planner's layout, by tab: merged ranges as Sheets gives them, and the cells crossed out, from 0
        self.layouts: dict[str, tuple[list[dict], list[tuple[int, int]]]] = {}
        # what a formula cell works out to, by (tab, row, column from 0): every read but one as typed shows this
        self.shows: dict[tuple[str, int, int], object] = {}
        self.next: list = []  # answers to give before the normal ones
        self.asked: list[tuple[str, dict]] = []
        self.slept: list[float] = []
        self.wrapped = True  # Composio puts some answers under response_data
        self.on_append = None  # called with the rows as they are stored, to change them as Sheets would
        self.append_lands = 0  # rows to move an append down by, as if Sheets found another table
        self.silent_after: set[str] = set()  # carry out the action, then give no answer

    def send(self, action, body):
        body = json.loads(body)
        assert set(body) == {"connected_account_id", "user_id", "arguments"}
        self.asked.append((action, body["arguments"]))
        if self.next:
            answer = self.next.pop(0)
            if isinstance(answer, Exception):
                raise answer
            if answer is not None:
                return answer
        if action not in FLY_ALLOWS:
            return FLY_REFUSES
        answer = getattr(self, action)(body["arguments"])
        if action in self.silent_after:
            raise TimeoutError("no answer in time")
        return answer

    def actions(self):
        return [a for a, _ in self.asked]

    # Cells

    def place(self, text, book=None):
        m = _RANGE.match(text)
        tab = (m[1] or m[2]).replace("''", "'") if m[1] else m[2]
        if tab not in (self.tabs if book is None else book):
            return None
        first_col, first_row = column(m[3]), int(m[4])
        last_col = column(m[5]) if m[5] else first_col
        last_row = int(m[6]) if m and m[6] else (first_row if not m[5] else self.grid_rows)
        return tab, first_col, first_row, last_col, min(last_row, self.grid_rows)

    def cell(self, tab, row, col, book=None):
        rows = (self.tabs if book is None else book)[tab]
        if row - 1 < len(rows) and col < len(rows[row - 1]):
            return rows[row - 1][col]
        return ""

    def set(self, tab, row, col, value):
        rows = self.tabs[tab]
        while len(rows) < row:
            rows.append([])
        while len(rows[row - 1]) <= col:
            rows[row - 1].append("")
        rows[row - 1][col] = value

    def block(self, tab, first_col, first_row, last_col, last_row, shown=False, typed=False, book=None):
        out = []
        for r in range(first_row, last_row + 1):
            row = [
                self.cell(tab, r, c, book)
                if typed
                else self.shows.get((tab, r, c), self.cell(tab, r, c, book))
                for c in range(first_col, last_col + 1)
            ]
            while row and row[-1] in ("", None):
                row.pop()
            out.append([str(v) if shown and v != "" else v for v in row])
        while out and not out[-1]:
            out.pop()
        return out

    def snapshot(self):
        return json.dumps(self.tabs, sort_keys=True)

    # The actions

    def _answer(self, data):
        return ok({"response_data": data} if self.wrapped else data)

    def book(self, spreadsheet):
        return {BUDGET: self.tabs, PLANNER: self.planner}.get(spreadsheet)

    def GOOGLESHEETS_BATCH_GET(self, a):
        book = self.book(a.get("spreadsheet_id"))
        if book is None:
            return failed(404, "Spreadsheet not found (ID: ...)")
        parts = []
        for text in a["ranges"]:
            got = self.place(text, book)
            if got is None:
                return failed(404, f"Sheet not found. {text}")
            tab, c1, r1, c2, r2 = got
            render = a.get("valueRenderOption")
            c2 = min(c2, 25)  # a grid of 26 columns, A to Z, as a new tab has
            # Sheets names a tab plainly when it can and quotes one with a space or a quote in it
            name = f"'{tab.replace(chr(39), chr(39) * 2)}'" if re.search(r"[^A-Za-z0-9_]", tab) else tab
            parts.append(
                {
                    "majorDimension": "ROWS",
                    "range": f"{name}!{letters(c1)}{r1}:{letters(c2)}{r2}",
                    "values": self.block(
                        tab, c1, r1, c2, r2, render == "FORMATTED_VALUE", render == "FORMULA", book
                    ),
                }
            )
        return ok({"spreadsheetId": a["spreadsheet_id"], "valueRanges": parts})

    def GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND(self, a):
        if a.get("spreadsheetId") != BUDGET or a.get("valueInputOption") != "RAW":
            return failed(400, "Bad request")
        tab, c1, r1, _, _ = self.place(a["range"])
        r1 += self.append_lands
        rows = [list(r) for r in a["values"]]
        if self.on_append:
            self.on_append(rows)
        for n, row in enumerate(rows):
            for c, value in enumerate(row):
                self.set(tab, r1 + n, c1 + c, value)
        last = r1 + len(rows) - 1
        self.grid_rows = max(self.grid_rows, last)  # Sheets adds rows at the end of the grid
        updated = f"{tab}!{letters(c1)}{r1}:{letters(c1 + len(rows[0]) - 1)}{last}"
        return self._answer(
            {
                "spreadsheetId": BUDGET,
                "tableRange": f"{tab}!A1:H{r1 - 1}",
                "updates": {"spreadsheetId": BUDGET, "updatedRange": updated, "updatedRows": len(rows),
                            "updatedColumns": len(rows[0]), "updatedCells": len(rows) * len(rows[0])},
            }
        )  # fmt: skip

    def GOOGLESHEETS_CLEAR_VALUES(self, a):
        if a.get("spreadsheet_id") != BUDGET:
            return failed(404, "Spreadsheet not found")
        tab, c1, r1, c2, r2 = self.place(a["range"])
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                if self.cell(tab, r, c) != "":
                    self.set(tab, r, c, "")
        return self._answer({"spreadsheetId": BUDGET, "clearedRange": a["range"]})

    def GOOGLESHEETS_GET_SHEET_NAMES(self, a):
        book = self.book(a.get("spreadsheet_id"))
        if book is None:
            return failed(404, "Spreadsheet not found (ID: ...)")
        # as it came back through Fly on Dec 27: the names, the same again under `sheets`, and a link
        names = list(book)
        return ok(
            {"display_url": "https://docs.google.com/spreadsheets/d/x", "sheet_names": names, "sheets": names}
        )

    def GOOGLESHEETS_GET_SPREADSHEET_INFO(self, a):
        book = self.book(a.get("spreadsheet_id"))
        if book is None:
            return failed(404, "Spreadsheet not found (ID: ...)")
        if not a.get("includeGridData") or "strikethrough" not in a.get("fields", ""):
            return ok(
                {"spreadsheetId": a["spreadsheet_id"], "sheets": [{"properties": {"title": t}} for t in book]}
            )
        sheets = []
        for text in a["ranges"]:
            got = self.place(text, book)
            if got is None:
                return failed(400, f"Unable to parse range: {text}")
            tab = got[0]
            merges, struck = self.layouts.get(tab, ([], []))
            rows = [{"values": [{"effectiveFormat": {"textFormat": {}}} for _ in r]} for r in book[tab]]
            for r, c in struck:
                rows[r]["values"][c]["effectiveFormat"]["textFormat"]["strikethrough"] = True
            sheets.append({"properties": {"title": tab}, "merges": [dict(m, sheetId=1) for m in merges],
                           "data": [{"rowData": rows}]})  # fmt: skip
        # as it came back through Fly on Dec 27, beside a link
        return ok({"display_url": "https://docs.google.com/spreadsheets/d/x", "sheets": sheets})
