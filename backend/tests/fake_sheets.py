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
    # her tab's look on a phone, with Pim's yes on Dec 27 (Phase 6, task 4)
    "GOOGLESHEETS_UPDATE_SHEET_PROPERTIES", "GOOGLESHEETS_UPDATE_DIMENSION_PROPERTIES", "GOOGLESHEETS_FORMAT_CELL",
    # her edit cards in the chat, with Pim's yes on Dec 29: rows and tabs, as a person edits a sheet
    "GOOGLESHEETS_INSERT_DIMENSION", "GOOGLESHEETS_DELETE_DIMENSION", "GOOGLESHEETS_ADD_SHEET",
    "GOOGLESHEETS_DELETE_SHEET",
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
        # each tab's look, as a new tab has it: nothing frozen, 26 columns of 100 pixels, no format. Formats are kept
        # by (tab, row from 0, column from 0). The IDs are like the demo sheet's, with her tab's last
        self.ids = {
            "Budget": 0,
            "Recurring Allocations": 1021605168,
            "Spent by month": 765328702,
            "Fleur": 1933385192,
        }
        self.frozen = {t: (0, 0) for t in self.ids}
        self.widths = {t: [100] * 26 for t in self.ids}
        self.formats: dict[tuple[str, int, int], dict] = {}
        self.ignores: set[str] = set()  # actions that answer as if done, and change nothing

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

    def GOOGLESHEETS_VALUES_UPDATE(self, a):
        # Composio's own names for it, snake case (its Google Sheets page, read Dec 28)
        if a.get("spreadsheet_id") != BUDGET or a.get("value_input_option") != "RAW":
            return failed(400, "Bad request")
        got = self.place(a["range"])
        if (
            got is None
        ):  # Composio may fall back to the first tab for a name it doesn't match; the code reads back
            return failed(400, "Unable to parse range")
        tab, c1, r1, _, _ = got
        rows = a["values"]
        for n, row in enumerate(rows):
            for c, value in enumerate(row):
                self.set(tab, r1 + n, c1 + c, value)
                # the cell keeps its format, such as 3,000 with a comma
                if (tab, r1 + n, c1 + c) in self.shows:
                    shown = f"{value:,}" if isinstance(value, int | float) else value
                    self.shows[(tab, r1 + n, c1 + c)] = shown
        name = f"'{tab.replace(chr(39), chr(39) * 2)}'" if re.search(r"[^A-Za-z0-9_]", tab) else tab
        cells = sum(len(r) for r in rows)
        last = f":{letters(c1 + len(rows[0]) - 1)}{r1 + len(rows) - 1}" if cells > 1 else ""
        return self._answer(
            {"spreadsheetId": BUDGET, "updatedRange": f"{name}!{letters(c1)}{r1}{last}", "updatedRows": len(rows),
             "updatedColumns": len(rows[0]), "updatedCells": cells}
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
        if "columnMetadata" in a.get("fields", ""):  # a tab's look, as it came back on Dec 27
            sheets = []
            for text in a["ranges"]:
                got = self.place(text, book)
                if got is None:
                    return failed(400, f"Unable to parse range: {text}")
                tab, c1, r1, c2, r2 = got
                rows, frozen = [], self.frozen[tab]
                for r in range(r1 - 1, r2):
                    cells = [{"userEnteredFormat": self.formats[(tab, r, c)]} if (tab, r, c) in self.formats else {}
                             for c in range(c1, c2 + 1)]  # fmt: skip
                    while cells and not cells[-1]:
                        cells.pop()
                    rows.append({"values": cells} if cells else {})
                while rows and not rows[-1]:
                    rows.pop()
                grid = {"columnCount": 26, "rowCount": self.grid_rows}
                grid.update({k: v for k, v in zip(("frozenRowCount", "frozenColumnCount"), frozen) if v})
                sheets.append({
                    "properties": {"sheetId": self.ids[tab], "title": tab, "gridProperties": grid},
                    "data": [{"columnMetadata": [{"pixelSize": w} for w in self.widths[tab][c1 : c2 + 1]],
                              "rowData": rows}],
                })  # fmt: skip
            return ok({"display_url": "https://docs.google.com/spreadsheets/d/x", "sheets": sheets})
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

    # Her tab's look, with the argument names that worked through Fly on Dec 27

    def _tab_named(self, a):
        return a.get("sheet_name") if a.get("sheet_name") in self.ids else None

    def _done(self):
        return self._answer(
            {"spreadsheetId": BUDGET, "replies": [{}], "commentUpdateState": "NO_UPDATES_REQUESTED"}
        )

    def GOOGLESHEETS_UPDATE_SHEET_PROPERTIES(self, a):
        update = a.get("updateSheetProperties", {})
        props = update.get("properties", {})
        tab = next((t for t, i in self.ids.items() if i == props.get("sheetId")), None)
        if a.get("spreadsheetId") != BUDGET or tab is None:
            return failed(400, "No grid with id")
        if "GOOGLESHEETS_UPDATE_SHEET_PROPERTIES" not in self.ignores:
            grid = props.get("gridProperties", {})
            for field in update.get("fields", "").split(","):
                if field == "gridProperties.frozenRowCount":
                    self.frozen[tab] = (grid.get("frozenRowCount", 0), self.frozen[tab][1])
                elif field == "gridProperties.frozenColumnCount":
                    self.frozen[tab] = (self.frozen[tab][0], grid.get("frozenColumnCount", 0))
                else:
                    raise AssertionError(f"a field she never sets: {field}")
        return self._done()

    def GOOGLESHEETS_UPDATE_DIMENSION_PROPERTIES(self, a):
        tab = self._tab_named(a)
        if a.get("spreadsheet_id") != BUDGET or tab is None or a.get("dimension") != "COLUMNS":
            return failed(400, "Bad request")
        assert "hidden_by_user" not in a, "she never hides a column"
        if "GOOGLESHEETS_UPDATE_DIMENSION_PROPERTIES" not in self.ignores:
            for c in range(a["start_index"], a["end_index"]):
                self.widths[tab][c] = a["pixel_size"]
        return self._done()

    def GOOGLESHEETS_FORMAT_CELL(self, a):
        tab = self._tab_named(a)
        if a.get("spreadsheet_id") != BUDGET or tab is None:
            return failed(400, "Bad request")
        if a["end_row_index"] > self.grid_rows or a["end_column_index"] > 26:
            return failed(400, "Range exceeds grid limits")
        style = {k: v for k, v in a.items() if k in ("bold", "number_format_type", "number_format_pattern")}
        assert set(a) - set(style) == {
            "spreadsheet_id",
            "sheet_name",
            "start_row_index",
            "end_row_index",
            "start_column_index",
            "end_column_index",
        }, "only the look she sets"
        if "GOOGLESHEETS_FORMAT_CELL" not in self.ignores:
            for r in range(a["start_row_index"], a["end_row_index"]):
                for c in range(a["start_column_index"], a["end_column_index"]):
                    f = self.formats.setdefault((tab, r, c), {})
                    if "bold" in style:
                        f["textFormat"] = {"bold": style["bold"]}
                    if "number_format_type" in style:
                        f["numberFormat"] = {
                            "type": style["number_format_type"],
                            "pattern": style["number_format_pattern"],
                        }
        return self._done()
