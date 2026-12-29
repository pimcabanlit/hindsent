"""Her log writer (build plan, Phase 4, task 1): the sheet powers in the mail module, the rows she writes, and how a
write, a crash and an undo leave her tab and owner.db. Against a fake Sheets shaped like the real one. No network."""

import inspect
import re
import shutil
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from hindsent.domain import logbook
from hindsent.domain.logbook import LogRow, NotARow, cells, fingerprint, from_outcome, from_sheet
from hindsent.infrastructure import mail
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import LogWrites
from hindsent.infrastructure.db.owner.tables import ExpenseRow
from hindsent.infrastructure.mail import (
    LogWriter,
    PartialCopy,
    PlanWriter,
    Refused,
    SheetEditor,
    SheetReader,
    SheetSettings,
    TooMuch,
    Unavailable,
    WrongSheet,
)
from hindsent.services import logbook as book_service
from hindsent.services.logbook import Busy, Stuck

from .fake_gmail import FLY_REFUSES, TOO_FAST, failed, ok
from .fake_sheets import BUDGET, FLY_ALLOWS, HEADING, FakeSheets

NOW = datetime(2026, 12, 28, 23, tzinfo=UTC)  # 7:00 Manila


def row(n=1, **change) -> LogRow:
    fields = {
        "day": date(2026, 12, 27), "shop": f"Kalapati Cafe {n}", "what": "Flat white", "amount": Decimal("185.00"),
        "currency": "PHP", "pesos": Decimal("185.00"), "line": "Eating out", "source": f"19b2c3d4e5f6{n:04d}",
    }  # fmt: skip
    return LogRow(**(fields | change))


class Case(unittest.TestCase):
    def setUp(self):
        self.sheets = FakeSheets()
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        path = owner_db(folder)
        upgrade_owner(path)
        self.engine = open_db(path)
        self.addCleanup(self.engine.dispose)
        self.book = LogWrites(self.engine)

    def settings(self, **change):
        fields = {
            "connector": "custom_api/x",
            "account_id": "ca_s",
            "user_id": "u",
            "budget_id": BUDGET,
        } | change
        return SheetSettings(_env_file=None, **fields)

    def writer(self, kind=LogWriter, **change) -> LogWriter:
        return kind(self.settings(**change), self.sheets.send, self.sheets.slept.append)

    def write(self, rows, writer=None):
        return book_service.write(rows, writer or self.writer(), self.book, NOW)

    def tab(self):
        return self.sheets.tabs["Fleur"]

    def expenses(self):
        with self.engine.connect() as db:
            q = select(ExpenseRow.source_id, ExpenseRow.amount, ExpenseRow.state).order_by(
                ExpenseRow.source_id
            )
            return db.execute(q).all()


class Rows(unittest.TestCase):
    def test_a_receipts_row_becomes_hers(self):
        r = from_outcome(("2026-12-27", "Sundo Rides", "Ride to Makati", "353.50", "PHP", "353.50", "Transport", "19b2c3d4e5f60718"))  # fmt: skip
        self.assertEqual(r.typed(), [46383, "Sundo Rides", "Ride to Makati", 353.5, "PHP", 353.5, "Transport", "19b2c3d4e5f60718"])  # fmt: skip
        self.assertEqual(r.centavos, 35_350)
        dong = from_outcome(("2026-12-27", "Pho Hanoi", "", "2450000.00", "VND", "", "", "19b2c3d4e5f60719"))
        self.assertIsNone(dong.pesos)
        self.assertEqual(dong.typed()[5], "")

    def test_what_sheets_gives_back_is_the_same_row(self):
        """A number comes back as Sheets holds it: 1560.0 as 1560, 0.10 as 0.1."""
        for amount in ("1560.00", "0.10", "99999999.99", "185.5"):
            r = row(amount=Decimal(amount), pesos=Decimal(amount))
            back = [int(v) if isinstance(v, float) and v == int(v) else v for v in r.typed()]
            self.assertEqual(cells(back), r.cells(), amount)
            self.assertEqual(from_sheet(back), r)
        self.assertNotEqual(cells([46383, "185"]), cells([46383, 185]))  # text isn't a number
        self.assertNotEqual(cells(row().typed()), cells(row(line="Groceries").typed()))
        self.assertEqual(cells(["x"]), cells(["x", "", ""]))  # Sheets leaves empty cells at the end out

    def test_a_row_that_could_run_or_hide_is_refused(self):
        for change in (
            {"shop": "=1+1"}, {"shop": "+63 917"}, {"shop": "-5"}, {"shop": "@SUM"}, {"shop": "'quoted"},
            {"what": "=HYPERLINK(\"x\")"}, {"line": "=A1"}, {"shop": " Kalapati"}, {"shop": ""},
            {"shop": "K" * 61}, {"shop": "Kala\npati"}, {"shop": "Kala\u202epati"},
        ):  # fmt: skip
            with self.assertRaises(NotARow, msg=change):
                row(**change)

    def test_a_row_out_of_shape_is_refused(self):
        for change in (
            {"amount": Decimal(0)}, {"amount": Decimal(-5), "pesos": Decimal(-5)},
            {"amount": Decimal("1.005"), "pesos": Decimal("1.005")}, {"amount": Decimal("NaN")},
            {"amount": Decimal(100000000), "pesos": Decimal(100000000)}, {"pesos": Decimal(100)},
            {"currency": "php"}, {"currency": "XAU"}, {"source": "ana@example.com"}, {"source": "two words"},
            {"day": date(1999, 1, 1)}, {"pesos": None},
        ):  # fmt: skip
            with self.assertRaises(NotARow, msg=change):
                row(**change)

    def test_the_refusal_names_the_field_never_its_value(self):
        with self.assertRaises(NotARow) as caught:
            row(shop='=IMPORTXML("secret-shop")')
        self.assertNotIn("secret", str(caught.exception))

    def test_where_the_next_row_goes(self):
        self.assertEqual(logbook.next_row([HEADING]), 2)
        self.assertEqual(logbook.next_row([HEADING, row().typed(), [], ["", ""], row(2).typed()]), 6)
        self.assertEqual(logbook.next_row([HEADING, [], []]), 2)
        self.assertEqual(logbook.runs([5, 2, 3, 7, 8, 9]), [(2, 3), (5, 5), (7, 9)])


class SheetPowers(Case):
    def test_who_can_do_what(self):
        def can(kind):
            return {n for n, _ in inspect.getmembers(kind, callable) if not n.startswith("_")}

        reads = {
            "values",
            "tabs",
            "has",
            "layout",
            "tab_ids",
        }  # tab_ids: each tab's number, for her chat's links
        self.assertEqual(can(SheetReader), reads)
        self.assertEqual(can(LogWriter), reads | {"tab", "rows", "append", "clear", "look", "dress"})
        # applying an approved change is a power of its own, one cell of the plan at a time (Phase 8, task 3)
        self.assertEqual(can(PlanWriter), reads | {"put"})
        # an edit card the owner approved in her chat, any cell, row or tab but her own (Pim, Dec 29)
        self.assertEqual(
            can(SheetEditor), reads | {"typed", "put", "insert_rows", "delete_rows", "add_tab", "delete_tab"}
        )
        used = set(re.findall(r"GOOGLESHEETS_[A-Z_]+", inspect.getsource(mail)))
        self.assertEqual(
            used,
            {
                "GOOGLESHEETS_GET_SHEET_NAMES",
                "GOOGLESHEETS_GET_SPREADSHEET_INFO",
                "GOOGLESHEETS_BATCH_GET",
                "GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND",
                "GOOGLESHEETS_CLEAR_VALUES",
                # her tab's look on a phone (Phase 6, task 4)
                "GOOGLESHEETS_UPDATE_SHEET_PROPERTIES",
                "GOOGLESHEETS_UPDATE_DIMENSION_PROPERTIES",
                "GOOGLESHEETS_FORMAT_CELL",
                "GOOGLESHEETS_VALUES_UPDATE",
                # her edit cards (Pim, Dec 29)
                "GOOGLESHEETS_INSERT_DIMENSION",
                "GOOGLESHEETS_DELETE_DIMENSION",
                "GOOGLESHEETS_ADD_SHEET",
                "GOOGLESHEETS_DELETE_SHEET",
            },
        )
        self.assertLessEqual(used, FLY_ALLOWS)

    def test_only_the_spreadsheets_in_the_settings(self):
        reader = self.writer(SheetReader)
        with self.assertRaises(WrongSheet):
            reader.values("planner", ["Planner!A1:B2"])  # no planner in these settings
        with self.assertRaises(WrongSheet):
            reader.values("anything", ["Fleur!A1:B2"])
        with self.assertRaises(Refused):
            self.writer(SheetReader, budget_id="1SomeoneElsesSheetAAAAAAAAAAAAAAA").values(
                "budget", ["Fleur!A1"]
            )
        with self.assertRaises(ValueError):
            SheetSettings(_env_file=None, connector="c", account_id="a", user_id="u", budget_id="../../x")
        with self.assertRaises(ValueError):  # it goes into the gateway's address
            self.settings(connector="custom_api/../../v1/other")

    def test_a_range_comes_back_whole_or_not_at_all(self):
        reader = self.writer(SheetReader)
        self.assertEqual(reader.values("budget", ["Fleur!A1:H"], shown=False), [[HEADING]])
        self.sheets.next = [ok({"spreadsheetId": BUDGET, "valueRanges": []})]
        with self.assertRaises(PartialCopy):
            reader.values("budget", ["Fleur!A1:H"])
        self.sheets.next = [
            ok({"spreadsheetId": BUDGET, "valueRanges": [{"range": "Budget!A1:H1000", "values": []}]})
        ]
        with self.assertRaises(WrongSheet):
            reader.values("budget", ["Fleur!A1:H"])
        self.sheets.next = [
            ok({"spreadsheetId": "1Other", "valueRanges": [{"range": "Fleur!A1:H1", "values": []}]})
        ]
        with self.assertRaises(WrongSheet):
            reader.values("budget", ["Fleur!A1:H"])
        self.sheets.next = [ok({"spreadsheetId": BUDGET, "valueRanges": [{"range": "Fleur!A1:H1", "values": [[{"a": 1}]]}]})]  # fmt: skip
        with self.assertRaises(Unavailable):
            reader.values("budget", ["Fleur!A1:H"])

    def test_her_tab_must_start_with_her_heading(self):
        self.sheets.tabs["Fleur"][0][1] = "Store"
        writer = self.writer()
        with self.assertRaises(WrongSheet):
            writer.tab()
        with self.assertRaises(WrongSheet):  # and no row goes in before it was read
            writer.append(2, [row().typed()])
        self.assertNotIn("GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND", self.sheets.actions())

    def test_only_her_rows_and_columns(self):
        writer = self.writer()
        writer.tab()
        for first, rows in ((1, [row().typed()]), (0, [row().typed()]), (20_000, [row().typed()] * 2)):
            with self.assertRaises(ValueError):
                writer.append(first, rows)
        for bad in (
            [row().typed() + ["extra"]],
            [row().typed()[:7]],
            [[True] * 8],
            [[None] * 8],
            [["x" * 201] * 8],
        ):
            with self.assertRaises(ValueError):
                writer.append(2, bad)
        with self.assertRaises(ValueError):
            writer.append(2, [row(n).typed() for n in range(201)])
        for first, last in ((1, 1), (1, 5), (3, 2), (2, 20_001)):
            with self.assertRaises(ValueError):
                writer.clear(first, last)
            with self.assertRaises(ValueError):
                writer.rows(first, last)
        self.assertEqual(self.sheets.actions(), ["GOOGLESHEETS_BATCH_GET"])

    def test_an_append_is_raw_and_exactly_where_planned(self):
        writer = self.writer()
        writer.tab()
        writer.append(2, [row(1, shop="Kalapati =1+1").typed()])
        (action, arguments) = self.sheets.asked[-1]
        self.assertEqual(action, "GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND")
        self.assertEqual(
            (arguments["range"], arguments["valueInputOption"], arguments["insertDataOption"]), ("Fleur!A2:H2", "RAW", "OVERWRITE")
        )  # fmt: skip
        self.sheets.wrapped = False  # Composio's other shape
        writer.append(3, [row(2).typed()])
        self.sheets.append_lands = 1  # Sheets put them below, as if it found another table
        with self.assertRaises(WrongSheet):
            writer.append(4, [row(3).typed()])

    def test_an_append_is_sent_once(self):
        writer = self.writer()
        writer.tab()
        self.sheets.next = [TimeoutError()]
        with self.assertRaises(Unavailable) as caught:
            writer.append(2, [row().typed()])
        self.assertIn("may or may not", str(caught.exception))
        self.assertEqual(self.sheets.actions().count("GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND"), 1)
        self.sheets.next = [TOO_FAST]  # too fast means it wasn't carried out, so it is tried again
        writer.append(2, [row().typed()])
        self.assertEqual(self.sheets.actions().count("GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND"), 3)

    def test_a_refusal_is_never_tried_again_and_says_nothing_of_the_sheet(self):
        writer = self.writer()
        self.sheets.next = [failed(400, "Unable to parse range: 'Kalapati Cafe' Ana Reyes")]
        with self.assertRaises(Refused) as caught:
            writer.tab()
        self.assertNotIn("Kalapati", str(caught.exception))
        self.assertEqual(len(self.sheets.asked), 1)
        self.sheets.next = [FLY_REFUSES]
        with self.assertRaises(Refused):
            writer.tab()

    def test_no_append_without_calls_to_read_it_back(self):
        writer = self.writer(calls_max=2)
        writer.tab()
        with self.assertRaises(TooMuch):
            writer.append(2, [row().typed()])
        self.assertNotIn("GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND", self.sheets.actions())


class Writing(Case):
    def test_rows_go_in_read_back_and_logged(self):
        before = self.sheets.snapshot()
        got = self.write([row(1), row(2, currency="VND", amount=Decimal(2450000), pesos=None, line="")])
        self.assertEqual((len(got.writes), got.rows, got.skipped), (1, 2, ()))
        self.assertEqual(self.tab()[1], [46383, "Kalapati Cafe 1", "Flat white", 185.0, "PHP", 185.0, "Eating out", "19b2c3d4e5f60001"])  # fmt: skip
        self.assertEqual(self.tab()[2][4:], ["VND", "", "", "19b2c3d4e5f60002"])
        (w,) = self.book.recent(5)
        self.assertEqual((w.place, w.state, w.rows), ("Fleur!A2:H3", "done", 2))
        self.assertEqual(self.expenses(), [("19b2c3d4e5f60001", 18_500, "logged"), ("19b2c3d4e5f60002", 245_000_000, "logged")])  # fmt: skip
        # nothing outside her tab moved
        self.sheets.tabs["Fleur"] = [list(HEADING)]
        self.assertEqual(self.sheets.snapshot(), before)

    def test_what_she_keeps_of_a_write_holds_no_words(self):
        self.write([row(1, shop="Secret Shop")])
        with self.engine.connect() as db:
            saved = str(db.exec_driver_sql("SELECT * FROM log_writes").all())
        self.assertNotIn("Secret", saved)
        self.assertNotIn("Flat", saved)

    def test_twice_logs_nothing_more(self):
        self.write([row(1), row(2)])
        again = self.write([row(1), row(2), row(1)])
        self.assertEqual(
            (again.writes, again.rows, set(again.skipped)), ((), 0, {row(1).source, row(2).source})
        )
        self.assertEqual(len(self.tab()), 3)

    def test_the_same_receipt_twice_in_one_write_goes_in_once(self):
        self.write([row(1), row(1)])
        self.assertEqual(len(self.tab()), 2)

    def test_a_receipt_already_on_her_tab_isnt_written_again(self):
        self.tab().append(row(7).typed())  # typed in by hand, or by a job before owner.db was lost
        got = self.write([row(7), row(8)])
        self.assertEqual((got.rows, got.skipped), (1, (row(7).source,)))
        self.assertEqual(len(self.tab()), 3)

    def test_after_the_last_row_never_between(self):
        self.tab().extend([["by hand"], [], [], ["also by hand", "", "", 5]])
        self.write([row(1)])
        self.assertEqual(self.tab()[5][7], row(1).source)
        self.assertEqual(self.tab()[1:5], [["by hand"], [], [], ["also by hand", "", "", 5]])

    def test_many_rows_in_writes_of_200(self):
        got = self.write([row(n) for n in range(250)])
        self.assertEqual((len(got.writes), got.rows), (2, 250))
        self.assertEqual(
            [w.place for w in reversed(self.book.recent(5))], ["Fleur!A2:H201", "Fleur!A202:H251"]
        )
        self.assertEqual(len(self.tab()), 251)
        self.assertEqual(len(self.expenses()), 250)

    def test_past_the_end_of_the_grid(self):
        self.sheets.grid_rows = 3
        self.write([row(1), row(2)])
        self.write([row(3), row(4)])
        self.assertEqual([r[7] for r in self.tab()[1:]], [row(n).source for n in (1, 2, 3, 4)])

    def test_rows_that_come_back_different_stop_the_log(self):
        self.sheets.on_append = lambda rows: rows[0].__setitem__(3, 185.01)
        with self.assertRaises(Stuck):
            self.write([row(1)])
        (w,) = self.book.recent(5)
        self.assertEqual(w.state, "sent")
        self.assertEqual(self.expenses(), [])
        self.sheets.on_append = None
        with self.assertRaises(Stuck):  # nothing more is written on top of it
            self.write([row(2)])
        self.assertEqual(self.sheets.actions().count("GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND"), 1)


class Crashes(Case):
    def test_silence_after_the_rows_went_in(self):
        self.sheets.silent_after = {"GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND"}
        with self.assertRaises(Unavailable):
            self.write([row(1), row(2)])
        (w,) = self.book.recent(5)
        self.assertEqual(w.state, "sent")
        self.assertEqual(self.expenses(), [])
        self.sheets.silent_after = set()
        got = self.write([row(1), row(2), row(3)])  # the next job reads it first, and finds it done
        self.assertEqual((got.rows, got.skipped), (1, (row(1).source, row(2).source)))
        self.assertEqual([w.state for w in self.book.recent(5)], ["done", "done"])
        self.assertEqual([r[7] for r in self.tab()[1:]], [row(n).source for n in (1, 2, 3)])
        self.assertEqual(len(self.expenses()), 3)

    def test_silence_before_the_rows_went_in(self):
        self.sheets.next = [None, TimeoutError(), TimeoutError()]  # her tab read, then the append unanswered
        with self.assertRaises(Unavailable):
            self.write([row(1)])
        self.assertEqual(len(self.tab()), 1)
        with self.assertRaises(Busy):  # it may still be on its way
            book_service.finish(self.writer(), self.book, NOW + timedelta(minutes=9))
        finished = book_service.finish(self.writer(), self.book, NOW + timedelta(minutes=11))
        self.assertEqual((len(finished.done), len(finished.not_written)), (0, 1))
        got = self.write([row(1)])  # a write that left nothing frees its receipts
        self.assertEqual(got.rows, 1)
        self.assertEqual([w.state for w in self.book.recent(5)], ["done", "not_written"])

    def test_a_crash_between_planned_and_sent(self):
        writer = self.writer()
        self.book.plan(2, [fingerprint(row(1).typed())], [row(1).source], NOW)
        self.assertEqual(
            book_service.finish(writer, self.book, NOW).not_written, (self.book.recent(1)[0].id,)
        )
        self.assertEqual(self.write([row(1)]).rows, 1)

    def test_rows_moved_by_the_owner_stop_the_log(self):
        self.sheets.silent_after = {"GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND"}
        with self.assertRaises(Unavailable):
            self.write([row(1)])
        self.sheets.silent_after = set()
        self.tab().insert(1, ["owner's own row"])  # so her row is one lower than planned
        with self.assertRaises(Stuck):
            book_service.finish(self.writer(), self.book, NOW)
        with self.assertRaises(Stuck):
            self.write([row(2)])

    def test_the_owner_settles_a_stuck_write_with_an_undo(self):
        self.sheets.on_append = lambda rows: rows[0].__setitem__(1, "Kalapati Caf")
        with self.assertRaises(Stuck):
            self.write([row(1)])
        self.sheets.on_append = None
        (w,) = self.book.recent(1)
        undone = book_service.undo(w.id, self.writer(), self.book, NOW)
        self.assertEqual((undone.cleared, undone.kept), (0, 1))  # not what she wrote, so not hers to clear
        self.assertEqual(self.tab()[1][1], "Kalapati Caf")
        self.assertEqual(self.write([row(2)]).rows, 1)  # the log goes on
        self.assertEqual(self.write([row(1)]).skipped, (row(1).source,))  # and an undone receipt stays out


class Undoing(Case):
    def test_undo_clears_only_what_she_wrote(self):
        self.tab().append(["by hand", "", "", 12])
        self.write([row(1), row(2), row(3)])
        self.write([row(4)])
        before_tabs = {k: v for k, v in self.sheets.tabs.items() if k != "Fleur"}
        first, second = reversed(self.book.recent(5))
        self.tab()[3][3] = 999  # the owner changed row 2's amount
        undone = book_service.undo(first.id, self.writer(), self.book, NOW)
        self.assertEqual((undone.cleared, undone.empty, undone.kept, undone.again), (2, 0, 1, False))
        self.assertEqual(self.tab()[0], HEADING)
        self.assertEqual(self.tab()[1], ["by hand", "", "", 12])
        self.assertTrue(logbook.is_empty(self.tab()[2]))
        self.assertEqual(self.tab()[3][3], 999)
        self.assertTrue(logbook.is_empty(self.tab()[4]))
        self.assertEqual(self.tab()[5][7], row(4).source)
        self.assertEqual({k: v for k, v in self.sheets.tabs.items() if k != "Fleur"}, before_tabs)
        self.assertEqual(
            [s for _, _, s in self.expenses()], ["undone", "logged", "undone", "logged"]
        )  # 1 and 3 undone; 2 is the owner's now; 4 is another write's
        self.assertEqual(self.book.get(first.id).state, "undone")
        self.assertEqual(self.book.get(first.id).kept, 1)
        self.assertEqual(self.book.get(second.id).state, "done")

    def test_undo_twice_changes_nothing_more(self):
        self.write([row(1)])
        (w,) = self.book.recent(1)
        book_service.undo(w.id, self.writer(), self.book, NOW)
        asked = len(self.sheets.asked)
        self.assertTrue(book_service.undo(w.id, self.writer(), self.book, NOW).again)
        self.assertEqual(len(self.sheets.asked), asked)

    def test_an_undo_stopped_halfway_finishes_next_time(self):
        self.write([row(1), row(2), row(3)])
        self.tab()[2][3] = 1  # row 2 is the owner's, so the undo clears two runs: 2 and 4
        (w,) = self.book.recent(1)
        self.sheets.next = [None, None, failed(403, "The caller does not have permission")]
        with self.assertRaises(Refused):
            book_service.undo(w.id, self.writer(), self.book, NOW)
        self.assertTrue(logbook.is_empty(self.tab()[1]))
        self.assertEqual(self.book.get(w.id).state, "done")
        undone = book_service.undo(w.id, self.writer(), self.book, NOW)
        self.assertEqual((undone.cleared, undone.empty, undone.kept), (1, 1, 1))
        self.assertEqual([s for _, _, s in self.expenses()], ["undone", "logged", "undone"])

    def test_after_an_undo_at_the_end_the_next_write_reuses_the_rows(self):
        self.write([row(1)])
        self.write([row(2), row(3)])
        latest = self.book.recent(1)[0]
        book_service.undo(latest.id, self.writer(), self.book, NOW)
        self.write([row(4)])
        self.assertEqual(self.book.recent(1)[0].place, "Fleur!A3:H3")
        self.assertTrue(book_service.undo(latest.id, self.writer(), self.book, NOW).again)
        self.assertEqual(
            self.tab()[2][7], row(4).source
        )  # a later undo of the old write can't touch the new row

    def test_rows_found_elsewhere_stop_an_undo(self):
        """Sheets put them lower than planned, or the owner moved them: the undo must not call them gone."""
        self.sheets.append_lands = 2
        with self.assertRaises(WrongSheet):
            self.write([row(1), row(2)])
        self.sheets.append_lands = 0
        (w,) = self.book.recent(1)
        with self.assertRaises(Stuck):
            book_service.undo(w.id, self.writer(), self.book, NOW)
        self.assertEqual(self.book.get(w.id).state, "sent")
        del self.tab()[3:]  # the owner deletes them by hand
        self.assertEqual(book_service.undo(w.id, self.writer(), self.book, NOW).empty, 2)
        self.assertEqual(self.book.get(w.id).state, "undone")

    def test_one_job_at_a_time(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        with (
            book_service.held(folder / "owner.db"),
            self.assertRaises(Busy),
            book_service.held(folder / "owner.db"),
        ):
            pass
        with book_service.held(folder / "owner.db"):  # and free again once the job ends
            pass

    def test_a_write_record_takes_ids_only(self):
        for sources in (["ana@example.com"], ["a,b"], [""], ["two words"]):
            with self.assertRaises(ValueError):
                self.book.plan(2, ["0" * 64], sources, NOW)
        with self.assertRaises(ValueError):
            self.book.plan(2, ["0" * 64, "1" * 64], ["a"], NOW)

    def test_an_unknown_write(self):
        with self.assertRaises(KeyError):
            book_service.undo("w_nothing", self.writer(), self.book, NOW)


if __name__ == "__main__":
    unittest.main()


class PhoneLook(Case):
    """Her tab on a phone (build plan, Phase 6, task 4): a heading, the Date and the Shop that stay on screen, widths
    that fit, a bold heading, and dates and amounts that read as 2026-11-20 and 1,234.50."""

    def other_tabs(self):
        return {
            t: (self.sheets.frozen[t], list(self.sheets.widths[t])) for t in self.sheets.ids if t != "Fleur"
        }

    def test_a_new_tab_lacks_every_part_and_gets_them_all(self):
        before, values = self.other_tabs(), self.sheets.snapshot()
        writer = self.writer()
        self.assertEqual(logbook.missing(writer.look()), logbook.LOOK_PARTS)
        dressed = book_service.dress(writer)
        self.assertEqual(dressed.set, logbook.LOOK_PARTS)
        self.assertEqual(
            dressed.calls, 1 + 13 + 1
        )  # read, freeze, 8 widths, heading, dates, 2 amounts, read back
        self.assertEqual(self.sheets.frozen["Fleur"], (1, 2))
        self.assertEqual(self.sheets.widths["Fleur"][:8], [84, 120, 150, 84, 64, 84, 120, 96])
        self.assertEqual(self.sheets.widths["Fleur"][8:], [100] * 18)
        self.assertTrue(all(self.sheets.formats[("Fleur", 0, c)]["textFormat"]["bold"] for c in range(8)))
        for c, (kind, pattern) in (
            (0, logbook.DATE_FORMAT),
            (3, logbook.AMOUNT_FORMAT),
            (5, logbook.AMOUNT_FORMAT),
        ):
            for r in (1, 999):  # row 2 and the grid's last
                self.assertEqual(
                    self.sheets.formats[("Fleur", r, c)]["numberFormat"], {"type": kind, "pattern": pattern}
                )
        self.assertNotIn(("Fleur", 1, 1), self.sheets.formats)  # Shop: as the owner had it
        self.assertEqual(self.other_tabs(), before)  # no other tab's look
        self.assertFalse(any(t != "Fleur" for t, _, _ in self.sheets.formats))
        self.assertEqual(self.sheets.snapshot(), values)  # and no value anywhere

    def test_a_dressed_tab_costs_one_read(self):
        book_service.dress(self.writer())
        self.sheets.asked.clear()
        again = book_service.dress(self.writer())
        self.assertEqual((again.set, again.calls), ((), 1))
        self.assertEqual(self.sheets.actions(), ["GOOGLESHEETS_GET_SPREADSHEET_INFO"])

    def test_only_what_is_missing_is_set(self):
        book_service.dress(self.writer())
        self.sheets.frozen["Fleur"] = (0, 0)  # the owner unfroze it
        self.sheets.widths["Fleur"][6] = 300  # and widened the Line
        self.sheets.asked.clear()
        dressed = book_service.dress(self.writer())
        self.assertEqual(dressed.set, ("frozen", "widths"))
        self.assertNotIn("GOOGLESHEETS_FORMAT_CELL", self.sheets.actions())

    def test_the_owners_own_formats_elsewhere_are_kept(self):
        self.sheets.formats[("Fleur", 1, 2)] = {"numberFormat": {"type": "TEXT", "pattern": "@"}}  # What
        book_service.dress(self.writer())
        self.assertEqual(
            self.sheets.formats[("Fleur", 1, 2)], {"numberFormat": {"type": "TEXT", "pattern": "@"}}
        )

    def test_each_call_names_her_tab_and_only_her_look(self):
        book_service.dress(self.writer())
        for action, a in self.sheets.asked:
            if action == "GOOGLESHEETS_UPDATE_SHEET_PROPERTIES":
                self.assertEqual(
                    a["updateSheetProperties"]["properties"]["sheetId"], self.sheets.ids["Fleur"]
                )
                self.assertEqual(
                    a["updateSheetProperties"]["fields"],
                    "gridProperties.frozenRowCount,gridProperties.frozenColumnCount",
                )
                self.assertEqual(set(a["updateSheetProperties"]["properties"]), {"sheetId", "gridProperties"})
            elif action in ("GOOGLESHEETS_UPDATE_DIMENSION_PROPERTIES", "GOOGLESHEETS_FORMAT_CELL"):
                self.assertEqual(a["sheet_name"], "Fleur")
                self.assertNotIn("worksheet_id", a)  # Composio would fall back to a tab by its place
                self.assertNotIn("sheet_id", a)
            elif action == "GOOGLESHEETS_GET_SPREADSHEET_INFO":
                self.assertEqual(a["ranges"], ["Fleur!A1:H2"])
                self.assertNotIn("effectiveValue", a["fields"])
                self.assertNotIn("formattedValue", a["fields"])
                self.assertNotIn("userEnteredValue", a["fields"])
            else:
                self.fail(f"a call she doesn't make: {action}")

    def test_a_look_that_doesnt_take_is_an_error(self):
        self.sheets.ignores = {"GOOGLESHEETS_FORMAT_CELL"}
        with self.assertRaises(Unavailable):
            book_service.dress(self.writer())

    def test_it_is_set_only_after_her_tab_was_read_in_this_job(self):
        with self.assertRaises(WrongSheet):
            self.writer().dress(["frozen"])
        self.assertEqual(self.sheets.asked, [])

    def test_only_the_parts_she_knows(self):
        writer = self.writer()
        writer.look()
        for parts in ([], ["frozen", "frozen"], ["hidden"], ["title"]):
            with self.assertRaises(ValueError):
                writer.dress(parts)
        self.assertEqual(self.sheets.actions(), ["GOOGLESHEETS_GET_SPREADSHEET_INFO"])

    def test_it_stops_before_it_starts_without_calls_to_finish(self):
        writer = self.writer(calls_max=10)
        writer.look()
        with self.assertRaises(TooMuch):
            writer.dress(logbook.LOOK_PARTS)
        self.assertEqual(len(self.sheets.asked), 1)

    def test_a_dates_and_amounts_reach_a_grid_sheets_grew(self):
        self.sheets.grid_rows = 1500
        book_service.dress(self.writer())
        self.assertIn(("Fleur", 1499, 3), self.sheets.formats)
        self.assertNotIn(("Fleur", 1500, 3), self.sheets.formats)

    def test_an_answer_that_isnt_her_tab_is_refused(self):
        for shape in (
            {"sheets": []},
            {"sheets": [{"properties": {"title": "Budget", "sheetId": 0, "gridProperties": {"rowCount": 1000}}}]},
            {"sheets": [{"properties": {"title": "Fleur", "sheetId": 7, "gridProperties": {"rowCount": 1000}},
                         "data": [{"columnMetadata": [{"pixelSize": 100}] * 3, "rowData": []}]}]},
            {"sheets": [{"properties": {"title": "Fleur", "sheetId": True, "gridProperties": {"rowCount": 1000}},
                         "data": [{"columnMetadata": [{"pixelSize": 100}] * 8, "rowData": []}]}]},
        ):  # fmt: skip
            self.sheets.next = [ok(shape)]
            with self.assertRaises((WrongSheet, Unavailable)):
                self.writer().look()

    def test_her_values_read_the_same_after(self):
        self.write([row(1), row(2, currency="USD", amount=Decimal("12.50"), pesos=Decimal("731.25"))])
        before = self.writer().tab()
        book_service.dress(self.writer())
        self.assertEqual(self.writer().tab(), before)
