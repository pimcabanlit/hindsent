# Architecture

How the parts fit together, precisely enough to build from. What Fleur does is in [build-plan.md](build-plan.md), the
practice test in [practice-test.md](practice-test.md), and the safety rules in [safety.md](safety.md). Rewritten on
Dec 26, 2026 for the finance agent. **A line marked (spike) depends on something not yet tried on a real Sprite;** the
build plan's Phase 1 names the spike. The inbox cleaner's code that is still in the repo is listed under Code layout.

## The parts

```mermaid
flowchart LR
  G[Demo Gmail]
  S[Demo Google Sheets]
  C[Composio]
  PC[Pinecone]
  A[Claude]
  X((Chrome add-on))
  I((iPhone web app))
  AP[Apple's push service]
  subgraph main["Main Sprite, label ct-main: remembers"]
    O["owner service<br/>private address"]
    P["public service<br/>public address"]
    W["worker<br/>wake-ups, logging, brief,<br/>dreaming, apply, undo"]
    OD[(owner.db)]
    PD[(practice.db)]
  end
  subgraph fork["Rehearsal fork, label ct-rehearsal: thrown away"]
    R["rehearsal service<br/>Fleur thinks here"]
  end
  Judge((Judge)) --> P
  Owner((Owner)) --> O
  Owner --> X --> O
  Owner --> I --> O
  W -- 8 AM note, spike 8 --> AP --> I
  O --> OD
  P --> PD
  W --> OD
  W --> PD
  W -- mail connector --> C
  C --> G
  C --> S
  W -- Pinecone connector --> PC
  W -- one task's slice --> R
  R -- Claude connector --> A
```

| Sprite | Holds | Never holds |
|---|---|---|
| **Main** (`ct-main`) | Both databases, the site, the worker, the automations, the Gmail, Sheets and Pinecone connectors | A Claude connector, a Fly token |
| **Starting rehearsal** (`ct-rehearsal`) | The rehearsal code, all outside traffic denied | Any of the owner's data, any token, any automation |
| **Fork** (`ct-rehearsal`, copied from the starting one) | One task's slice while the task lasts | A data connector, an answer key, data after a practice cutoff, a Fly token |

Three Sprites is the Free plan's limit, so there is one fork at a time. A fork takes about 4 seconds to make, load and
delete (spike 6, Dec 26), which is fine for a job that runs in the background.

## Services

| Service | Address | Does | Can't |
|---|---|---|---|
| `public` | Public, once Pim allows it | The judges' page (since Dec 29: its chat's recorded turns on practice set A, one real daily run and the practice-test counts, all from `frontend/lib/judges.json`), its public copy at `/try/` and its waitlist (Jan 1: Its public copy, below), later the live demo on practice data and Fleur's current mood | Open `owner.db`, load the mail, memory or sprites module, accept an owner action, keep anything but an email given to its waitlist |
| `owner` | Private: Fly's sign-in lets in only the organization's admin | The budget, what's coming, check-ins, approvals, undo, the diary, the memory page, the pause switch, the narrow view for the side panel, the note the add-on shows at 8 AM, and the iPhone web app's manifest, service worker and push sign-up | Call Composio, Pinecone or Claude. It writes a job, and the worker does the work |
| `worker` | None | Runs jobs one at a time (The main flows, below) | Take a request from outside |
| `chat` | None: `fleur-chat.service` on the main Sprite | Answers each chat turn its site keeps, one at a time, on a fork of its own (`services/chat.py`; The main flows, A chat turn) | Take a request from outside, write to the sheets, or start a turn around 7:00 or while its log is held |
| `note` | None: the automation `fleur-note` at 8:00 Manila | Sends the day's note to each phone, once (`services/note.py`) | Change anything but the note's state and the phones' answers |
| `rehearsal` | Private network only, from `ct-main` | Takes one task's slice, lets Fleur think, returns a proposal in a fixed format | Call the main Sprite, or anything but Claude's connector |

**The main Sprite always makes the call.** The rehearsal answers and never starts a conversation. What it returns is
untrusted: the main Sprite checks the format and that every item is one it sent before using it.

**`public` has no network of its own** (spike 11, tested Dec 26). On a Sprite, any program can reach that Sprite's
connectors, so leaving a module out of `public` would stop only our own code, not someone who breaks into it. So systemd
listens on the public port and hands the connection to `public`, which runs as its own user with `PrivateNetwork`,
`ProtectHome`, `NoNewPrivileges`, `ProtectProc=invisible`, no capabilities and no sight of Fly's socket in `/.sprite`.
`ProtectProc` hides other users' processes, because the daily run hands each task's file to a fork as the arguments of
a command, which any user could otherwise read in `/proc` (security review, Dec 27; still to set and test live when
`public` runs on the main Sprite). It can answer a visitor and
read `practice.db`, and it can't call out to anything. A visitor's live demo is a row in a table that the worker picks up.

**`owner` runs the same way, since Dec 27** (`fleur-owner.socket` and `.service` on the main Sprite, port 8080,
replacing spike 8's test server). It runs as the data folder's owner, `sprite`, with `PrivateNetwork`, `ProtectSystem`
strict, the home folder read-only apart from `data/owner/`, no capabilities, and no sight of `/.sprite`, the push key
or `settings.json`. So far it serves `/note.json` for the add-on, its page for the iPhone (`/`, `/iphone`) with its
helper, manifest and icons, the add-on's panel (`/panel`, the only page that may sit in a frame, the add-on's: the
note and links to its pages, which open in a tab, with no script and no form), `POST /push/subscribe`, `POST
/push/unsubscribe` (the iPhone's off switch, which deletes that phone's push address), the memory page (`/memory`),
its chat (`/chat`, which keeps the owner's message as a turn for the chat service and shows each reply, with
where each number came from, its cards with their yes and not now, and what the owner told it they paid with Log it and
Undo, and what they told it to remember with Remember it; `POST /chat/send`, `/chat/approve`, `/chat/decline`,
`/chat/finish`, `/chat/undo`, `/chat/log`, `/chat/undo-log` and `/chat/remember`; The
main flows, A chat turn), the budget page (`/budget`, the month as the daily run last
counted it, with the time it was counted; `?month=YYYY-MM` for an earlier one), what's coming (`/coming`, its last
look-ahead's costs with no budget line, worded as on the note's page, with when it read the planner), its questions (`/checkins`, each
waiting question by its check-in ID, `#c_...`, answered there: a reason for a correction through
`services/corrections.answer`, or "Nothing to add" for a nudge or a follow-up) and its diary (`/diary`, every line of
the diary table by Manila day, newest first, 100 a page by `?page=N`: what started each, its outcome, a summary of
its counts, why it ended so with the safety rule behind it, its cost and tokens, and every count and ID folded away;
never content. A run's steps and calls are on its own page, `/diary/run?job=ID`, linked from the run's line, and from
a yes and what the worker did with it: every line of its job in the order written. The proof, `/diary/proof`, linked
from the diary, shows only the owner's yes and not now, what the worker did with each, the switch, and every line that
was refused or held back for a reason, a run's refused calls included, each with why and its rule; Data, `diary`), and its limits (`/limits`: what it spent on Claude today and in the last hour and its calls to Composio and Pinecone today, each beside its limit, the runs a limit or the pause stopped, each linked to its run, and the pause switch, `POST /limits/pause` and `POST /limits/resume`, behind the same form token and cross-site check as its other forms; Limits, below). Its pages share one side column (`_nav` in `owner.py`): its three main pages (`MAIN_PAGES`), its latest five daily
runs from the diary's `wake_up` lines, each linked to its run page (`sessions`, put in by `memory_answer`), and its five
records in a menu that is a plain `details`, so it needs no script (`RECORD_PAGES`). On a wide screen a button folds the column away (`owner_files/site.js`, Pim, Dec 28), and it stays folded from page to page by one word in the browser's storage. Its chat shows each morning's note
among the turns, from `briefs`, at the time it was sent or made (`chat_page`). This morning's note is shown as things stand (`brief.as_now`, build plan, Phase 6, task 5):
its questions and its nudge are counted again from `checkins` each time its page, the panel or `/note.json` draws it,
and by the 8:00 sender before it pushes, so a question answered anywhere leaves every surface at once; nothing else in
the note changes. The layers test keeps it from loading the mail, model, sprites, attic or push modules.

## Where the AI thinks

Every task that needs judgement goes to a fresh fork with only what that task needs, then the fork is deleted.

| Task | The slice it gets | What comes back |
|---|---|---|
| Read new receipts | Up to 20 receipts, numbered: the sender, the day, the subject and the text cut to 3,000 characters (the first 1,000 and the last 2,000, where a total usually sits), with today's date and the budget lines' names. Plain code holds back codes, resets, full card or account numbers and receipts sent again first (`receipts.py`). Notes from its memory join in Phase 5 | For each receipt, in fixed fields: its kind (expense, refund, money in, asks to pay, not money), the amount as plain digits, the currency's code, the shop and what was bought in words from the email, and the line. Plain code checks each one against the email and logs only what it backs; the owner is asked about the rest (`receipts.py`, below) |
| Map the budget sheet | Every tab of the budget sheet but its own, up to 20 tabs of 500 rows and columns A to Z, 8,000 cells in all and 80 characters a cell, each cell by its place as the owner sees it, with the cells typed as a formula that reads other cells listed. A cell that names a password, a PIN or a code, a login typed with what follows it, or a number of 9 digits or more however spaced, such as a card or account number, is held back as `[held back]`, and so are the cells right of and under such a word (`sheetmap.py`) | The tab that holds the plan, or none; the pay's cells; and for each line the cell of its name, the cells whose amounts add up to its month, and its kind (need, want or savings) with the cell that says so, each cell with what it says it holds. Plain code checks every cell (Its map of the sheet, below), and the owner says yes before anything is read by it |
| Map the planner | Every tab of the planner, up to 20 tabs of 2,000 rows and columns A to Z, 8,000 cells in all and 80 characters a cell, each by its place as the owner sees it, held back as the budget's map holds back (`plannermap.py`) | Each month of a calendar in any grid (its heading's cell, its month and year with the cell that says the year, the cell of its 1st, its week's columns in order, and whether day numbers sit in their own cells) and each dated list (its dates' column and order, its entry columns, its amount column and first row, and a year with the cell that says it). Plain code counts every day from each 1st and reads every date in the order given (Its map of the planner, below), and the owner says yes before anything is read by it |
| Look ahead | The planner entries for the next two months, numbered, the budget lines' names and its past expenses (day, shop, what, pesos), numbered, the latest first, with no receipt that holds a code or a full number. Each entry's words and each expense's shop and what have every number of 9 digits or more masked to its last four, and go as `[held back]` when they hold a code or a password (`notes.shown`). With its memory, those from a month before to three days after the past planner entries it finds most like the coming ones, three for each (`lookahead.around`); without it, or when it finds none, the latest 400 | For each entry: whether it costs money, the line that covers it or none, and the past expenses of the occasion most like it, by number. Plain code adds those up into the suggested amount (`lookahead.py`) |
| Answer "can I afford this?" | The owner's question, cut to 300 characters, today's date and the names of this month and the two after it. None of the numbers | What it asks, in fixed fields: afford, investing or other; the price as written in the question, which plain code checks is one whole amount of it in pesos; and the month, of the three. Plain code works out what the plan leaves (`afford.py`), and the answer is a template filled with those numbers (`fleur.py`), so investing gets a fixed polite no |
| Ask anything | The owner's question, today's date and the budget lines' names. Everything else stays on a desk (`ask.py`) that its read-only tools hand over a little at a time, each result numbered | The kind of answer (answered, nothing found, investing, not about money) and which rows of which results answer it. Plain code says each row with Fleur's templates (`fleur.ask`) |
| Dreaming | Up to 80 notes, numbered, with no ID of ours: the ones made since the last dream (40 at most), beside each the kept notes of its kind that plain code thinks may be about the same thing (5 at most), and up to 10 that plain code says may look old. Each with its kind, subject, fixed fields, source, when it was made and last used (`dreaming.py`) | Note numbers only: groups that repeat, groups that clash, and notes that look old. Plain code checks each finding and makes the change (Its memory, Dreaming, below) |

**Its tools for an open question** (`ask.py`, build plan Phase 3, task 4). Each reads, none writes, and each hands
over a little: the context loads just in time, never the whole sheet.

| Tool | Why it has it | What it hands over, at most |
|---|---|---|
| `read_line` | What a line gets is the most asked thing about a budget | One line, by its exact name |
| `read_planner` | Most questions about money are about something planned | 20 entries between two days at most 62 days apart, up to two months on and a year back, with how many more there are |
| `search_spending` | "How much did I spend on..." needs its past payments, and a sum plain code makes | 20 payments matching up to five words, latest first, and a summary that counts and adds up every match. A word with no letter a to z or digit is refused rather than dropped, and the summary starts no earlier than the first day the desk holds whole, which it names |
| `read_goals` | Progress on a goal is plain code's numbers, which it shouldn't work out | Each goal's numbers from `goals.py` |
| `can_afford` | "Can I afford this?" inside a longer question | Plain code's count from `afford.py`, with the price checked against the question |
| `hand_in` | Ends the task | Nothing: it takes its reply and checks every fact points at a row it was given. The model module refuses a hand-in that comes in the same turn as another call, so it can only point at results it has read |

Searching its memory joins with the memory module (Phase 5). Logging an expense and proposing a change are not tools
here: logging is plain code's job when a receipt arrives (Phase 4), and a change is proposed by its own task with its
own approval, so an open question can never lead to a write. At most 12 results and 8 facts in one answer.

The desk goes to the rehearsal trimmed to what a tool could hand over (entries from a year back to two months on,
payments from a year back to today), with no ref, tab or cell of ours. Rows are numbered by day and then by place on
the desk, never by our IDs, so when the main Sprite runs its calls again on its own desk, row 3 is the row it saw.

**It reads every receipt; plain code checks each reading** (Pim, Dec 27: receipts change their layout too often for
fixed rules). A reading is logged only if the email backs it: the amount is written beside a mark of its currency (or,
for pesos, in an email with no currency mark at all), every word of the shop and of what was bought is in the email,
neither starts like a formula, and the line is exactly one of the plan's. A reading that fails, or a receipt it
didn't read, goes to the owner as a question and is never logged. The main Sprite runs these checks again on what
comes back, because the rehearsal's answer is untrusted.

**Its map of the owner's sheet** (Pim, Dec 27: any tracker's layout, not one template; build plan, Phase 4, task 7).
It reads the budget sheet's tabs once, and again when the layout changes, and hands in a map in fixed fields
(`domain/sheetmap.py`). Plain code checks every cell it names against what it was shown: it must be a cell it saw
that holds something, not held back, and hold exactly what it says; a name must have a letter and not be an amount;
an amount must be one plain amount, typed or worked out from numbers alone (`=2500*2`), never from other cells, so
never a total, a subtotal or a copy of another tab; no cell plays two parts, and no two lines share a name. A refusal
goes back to its naming fields and cells only. The main Sprite checks it again, keeps only the places of its cells and
a hash of the tab as typed with the mapped amounts left out (`sheet_maps`), and shows the owner the plan read by it,
with the amounts it left out between its lines, such as subtotals. Nothing is read by a map until the owner says yes to
it, by its ID and fingerprint, and a yes is refused if the tab changed since it mapped it (`services/sheet_map.py`).
From then on plain code reads the plan by the map: an amount the owner changes is read; anything else typed in that tab,
such as a line added, renamed or moved, makes the plan unsure, and it maps it again for a new yes. Until a map is
confirmed, the run reads a tab named `Recurring Allocations` with Amount and Type columns, as before maps, when the sheet
has one. A line whose month adds up two cells, such as the 15th and the 30th, can't yet be changed by a proposal. Its own
tab keeps its fixed columns, as the one place it writes.

**Most work needs no AI.** Sums, what's left, goal progress and the 8 AM note's numbers are always plain code. The model never does the
arithmetic that a page shows.

## Code layout

```
backend/
  hindsent/
    core/         settings, time, hashing, errors. Imports nothing below
    domain/       plain code, no network and no database
      money.py      amounts in centavos and currencies, never floats
      receipts.py   which mail it may read, its receipts' task file, and the check of each reading before it's logged
      logbook.py    a row of its tab in fixed fields, typed raw, and how a row read back is compared with what it wrote
      budget.py     reads the budget's plan by the layout before maps: each line, what it gets a month and its tag
      sheetmap.py   its map of the owner's budget sheet: what it is shown, the check of each cell it names, the
                    layout's hash, and the plan read by a confirmed map
      planner.py    reads a planner's calendar tabs and tables into dated entries, with problems it can't read
      goals.py      money goals from the planner: progress, what's left, what each needs a month and the line that feeds it
      lookahead.py  the entries coming in two months, its slice, the check of its answer, the suggested amount, and
                    the follow-ups it books in it
      ask.py        an open question's desk, its read-only tools, and the check of its reply
      afford.py     what the plan leaves through a purchase's month after goal savings and planned costs, and the check
                    of its reading of the question
      checkins.py   which questions to ask and when, and the quiet-days count: three whole days in Manila with no
                    sheet change and no answer give one nudge a quiet stretch
      schedule.py   its own follow-ups: the two questions, the rules for their day, an entry's key, and the cap
      notes.py      its memory's notes as fixed fields: five kinds, where each may come from, the one way to make
                    one, and the sentence each is searched by
      corrections.py  the owner's changes it learns from: a row of its own with another line or amount, a budget line
                    with another monthly amount, added or gone, and the notes each becomes
      dreaming.py   tidying its notes: plain code's exact repeats, what it is shown, the check of its findings, what
                    each changes, and the limit
      proposal.py   a proposed change to the plan's lines, its check and its fingerprint
      standing.py   whether a month is in budget, from every row of its tab; changes waiting for a yes, never counted
      outcomes.py   how a month ended, settled some days into the next: each line against the plan the month was
                    counted by, every row of the month, and what led to it by ID
      review.py     its weekly self-review: a week of its trace and the owner's corrections grouped into issues of
                    fixed kinds, each with one fix, its fingerprint, and a shop's name squashed for its rule
      codes.py      finds one-time codes, resets, and card or account numbers
      cutcopy.py    makes a cut copy at a date
      practice.py   the practice test's counts
      brief.py      the day's note in fixed fields: counts, what's coming with no line, its questions due, what went wrong
      fleur.py      Fleur's lines and moods, as templates. So far, the afford answer, open questions, a month's standing,
                    its follow-ups, its nudge, its map of the sheet, and the 8 AM note and its page
    infrastructure/
      mail.py       the only code that calls Composio, for Gmail and Sheets, and AgentMail, for its own inbox
      mail_shape.py turns Gmail's shape of a message into ours, and decides which messages in its inbox the owner
                    forwarded. It calls nothing
      memory.py     the only code that calls Pinecone: save, search, and delete by ID only
      model.py      the only code that calls Claude
      sprites.py    the only code that creates, forks, restores or deletes a Sprite. So far: a fork of the rehearsal
                    Sprite's checkpoint for one task, the task run in it, the fork deleted after, and the keep-awake lease
      push.py       Web Push to Apple's push service: the note encrypted for one phone (RFC 8291), the signature (RFC
                    8292) and the post. Only `services/note.py` uses it
      db/           one folder for each database, `owner/` and `practice/`: its tables, migrations and repository classes
    services/
      public.py  owner.py  worker.py  rehearsal.py
      logbook.py    its log on the budget sheet: write, finish what a crash left, undo, and undo a whole day. On
                    the main Sprite only
      apply.py      the owner's yes to a proposal checked against the sheet again and applied, a change stopped
                    halfway finished, and undo; `propose` and `show` by hand. On the main Sprite only, by the worker
      plan_tab.py   the plan tab as it is now, by the confirmed map or the layout before any map: read only, for the
                    worker's check of a yes and the chat's cards
      worker.py     the jobs its site writes, done one at a time within a minute, under its log's lock. On the main
                    Sprite only
      wake.py       the daily run: the cursor, the lock, its reading in forks, the log, the planner, its memory, its look-ahead,
                    the diary and the day's note. On the main Sprite only
      overnight.py  the run's planner read (values and layout), its past expenses from its tab, the look-ahead's slice,
                    and the day's note written to `briefs`
      note.py       the 8:00 sender: the day's note to each phone, once; `show` and `add-phone` by hand. On the main Sprite
      owner.py      the owner's site (Services, above), with its files in `owner_files/`
      followups.py  books the follow-ups its look-ahead asks for, and runs the ones due, for the daily run
      reach_out.py  the quiet-days count's step in the daily run: reads the owner's sheets as typed, keeps a hash,
                    books or drops its nudge. On the main Sprite only
      memory.py     its notes and the index in step: the planner seed, sync, rebuild and recall. On the main
                    Sprite only
      sheet_map.py  which plan the run reads, its map of the sheet in a fork when it needs one, and the owner's yes.
                    On the main Sprite only
      dreaming.py   one dream: plain code's merges, its task in a fork, the marks, the limit, and undo. On the main
                    Sprite only
      outcomes.py   its look-ahead's judgements kept for the month they fall in, and the month settled from its tab in
                    the daily run, with its links and notes; `months` and `show` by hand. On the main Sprite only
      review.py     the weekly self-review in the daily run, the owner's yes or no to each fix, the shop rules applied to
                    its readings, and undo; `weeks`, `show` and `rules` by hand. On the main Sprite only
      trace.py      the trace: a diary line for each call through the run's gateways (Composio, Pinecone, its forks)
                    and each call to Claude a task made, and the scan of the diary. On the main Sprite only
      pages.py   hands out the built pages, with the browser rules below
      load_demo.py  puts invented mail into the demo Gmail, on the main Sprite: the only user of `DemoLoader`
  practice/       writes the practice sets and their answer keys. Never copied to a rehearsal Sprite
    fleur/        Fleur's practice sets: set A (Andi Navarro) and its answer key, the check that reads the key and its
                  mail, sheet.py and budget.py, which lay out the planner and the budget sheet for Sheets and for a cut
                  copy, and receipts.py, which writes every email of the set
  tests/          never copied to a rehearsal Sprite either: they can rebuild the answer key, and their fixtures
                  hold the practice planner and budget sheet as they stood after every cutoff, and what the demo
                  Gmail gave back of set A's mail, as fields and hashes
frontend/         Next.js, built to plain files that `public` and `owner` serve
extension/        the Chrome add-on: a settings file, the side panel (its /panel page in a frame), the 8 AM notification
```

- **The inbox cleaner's code stays until it is replaced:** `domain/` `mailbox.py`, `threads.py`, `numbers.py`,
  `rules.py`, `periods.py`, `regrets.py` and `baselines.py`, the files directly in `practice/` for mailbox A, and `services/load_practice.py`.
  `codes.py`, `cutcopy.py` and `mail.py` carry over and grow.
- Inner folders never import outer ones, and a test checks it. The same test checks that `public.py` and `rehearsal.py`
  don't reach `mail.py`, `memory.py`, `sprites.py`, the owner's tables in `db/owner/` or the migration code in
  `db/migrate.py`, even indirectly, and that nothing they load names `owner.db`, uses `owner_db` or calls `importlib`
  or `__import__`. It reads the code, so it can't see every way in: a file name put together from pieces, a search of
  the data folder, or another module that imports by name would pass it. That is why `owner.db` also sits in a folder
  only its owner can open (Data, below).
- `mail.py`, `memory.py`, `model.py` and `sprites.py` each have a recorded version for tests. **The whole app runs
  without any account.**
- **A job gets only the powers it needs,** and a test checks who uses which. `mail.py` offers `MailReader` (reads mail
  and nothing else: its email is read-only, Pim, Dec 27), `InboxReader` (reads its own inbox, where the owner's Gmail
  forwards receipts, takes only what Google vouches the owner forwarded, and deletes a message from that inbox once
  handled: only GET and DELETE leave its gateway, never a send; the daily run uses it in place of `MailReader` when its
  settings file has an `inbox` key), `SheetReader` (reads ranges of the budget and the planner named in the settings), `LogWriter` (appends to its log tab and clears its own rows, gives that tab its look for a phone,
  nothing else: rows 2 and down, columns A to H, only after its tab was read with its heading), `PlanWriter` (writes one cell of the plan tab at a time, raw, as a number, never its log tab, and checks that the
  answer names that cell alone: for `services/apply.py` and the worker only) and `DemoLoader` (adds
  invented data, for the demo account only: text only, and every @ in any header or text followed by a reserved
  domain). Each first checks that the connected account is the one in the settings. Sheets has no call on the
  allowed list that names its account, so for the sheets the check is the file: only the spreadsheet IDs in the
  settings can be named, and an answer from another spreadsheet, tab or range is refused.
  The wake-up gets `MailReader`, `SheetReader` and `LogWriter`, and never `PlanWriter`; its site gets none of them. `LogWriter` is a
  `SheetReader` too, and the run reads the plan's lines through it.
- The rehearsal Sprite gets only `core`, `domain`, `model.py` and `rehearsal.py`.

## Data

Two SQLite files, and the waitlist's, so that a mistake in the public site can't show the owner's data.

| File | Tables |
|---|---|
| **`owner.db`** | `budget_lines`, `expenses`, `log_writes`, `sheet_copies`, `sheet_maps`, `memory_records`, `corrections`, `plan_seen`, `planner_events`, `goals`, `checkins`, `schedule`, `notes`, `proposals`, `approvals`, `changes`, `briefs`, `push_subscriptions`, `diary`, `jobs`, `mail_seen`, `cursors`, `dreams`, `note_marks`, `form_tokens`, `memory_choices`, `month_standing`, `coming_look`, `coming_costs`, `suggestions`, `month_ends`, `month_end_lines`, `month_end_links`, `reviews`, `review_issues`, `review_links`, `shop_rules`, `pauses`, `chat_turns`, `chat_steps`, `sheet_edits`, `edit_steps` |
| **`practice.db`** | `sets`, `runs`, `run_steps`, `results`, `visitor_limits`, `public_status`, and the inbox cleaner's `mailboxes` and `messages` until they go |
| **`waitlist.db`** | `waitlist`: an email and when it joined, nothing else. The public site's own file, in a folder only its user can open (Its public copy, below) |

- A table is added by the task that first uses it. The skeleton (build plan, Phase 2, task 6) added the first seven:
  `goals`, `expenses`, `planner_events`, `checkins`, `schedule`, `notes` and `diary`. The 8 AM note added `briefs`, one
  row a Manila day: the counts it says, when it was made and by which run, up to three costs coming and five questions
  as fixed fields (a title of at most 80 characters, days, centavos), and whether it was sent and to how many phones;
  and `push_subscriptions`, a phone's push address (Apple's push service only), its two public keys, whether it is
  still in use and the last answer. At most five are in use. Turning notifications off on the phone deletes its row. No words of an email. The log writer added
  `log_writes`: for each write, where it went, how many rows, a hash of each row as it wrote it and the receipt of
  each (Gmail IDs), its state and the rows an undo left. No words of an email. Reaching out first added
  `sheet_copies`: for the budget sheet and the planner, a hash of every tab but its own as typed, how many tabs, when it
  first and last read it and when it last changed. No cell and no tab's name. The daily run added `mail_seen`, one
  row for each message it has handled: its Gmail ID, when Gmail says it arrived, a hash of its words (to hold back a
  receipt sent again) and the outcome, a word from a fixed list; and `cursors`, where the next run starts reading mail,
  and whether the owner or a run put it there. Its map of the sheet added `sheet_maps`: for each map it made, the tab,
  the places of its cells as JSON (never what they hold), a hash of the tab's layout, the fingerprint the owner says
  yes to, how many lines, and its state (waiting, confirmed, replaced or declined); SQLite lets one wait and one be
  confirmed at a time. Its map of the planner added `planner_maps`, kept the same way: where each month and dated list
  sits, by places, columns and numbers (never what a cell holds), a hash of the planner's layout, the fingerprint, how
  many months and lists, and its state. Its memory added `memory_records`: which notes the index holds, and the hash of each as it
  was sent, with no text, so a sync cut short is finished by the next. The owner's corrections added `corrections`:
  each change it learns from, a row of its own by its expense and a hash of the row as the owner left it (so it is
  recorded once), or a budget line, with the shop or line for its question to quote, what changed (a word from a fixed
  list) and its question's ID; and `plan_seen`, each line of the plan with its monthly amount as the last run read it,
  and by which map. Dreaming added `dreams`, each night's dream and the last new note it looked at, where the next one
  starts, and `note_marks`, each change a dream made to a note (merged into another, clashing with another, looking
  old, or retired) with the note's state before, IDs only, so a dream can be undone. The memory page added
  `form_tokens`, the hash of each one-time token its site's forms carry, the page it is for, and when it was made and
  used, and `memory_choices`, each note the owner forgot or settled there, with its state before and after, IDs only,
  kept apart from `note_marks` so undoing a dream never puts back what the owner chose. Its budget page added
  `month_standing`, each month's standing as the last run in it counted it from the sheet (in budget, over or unsure,
  the pay, what went on no line and how many cells couldn't be read), and `budget_lines`, its lines: each line's name as
  typed, what it gets a month and what was spent on it, in centavos. An unsure month keeps no line. What's coming
  added `coming_look`, the day and time of its last look-ahead and how many costs it found with no budget line, and
  `coming_costs`, up to 50 of them, soonest first: the planner entry's title capped as a title, its days and plain
  code's suggested amount in centavos with what it rests on (past, typed or none). Only the latest look is kept.
  Late outcomes added `suggestions`, its look-ahead's last judgement of each planner entry it said costs money, by the
  entry's key: its title capped as a title, its days, the line it said covers it or plain code's suggested amount, and
  whether a later look still finds it (`standing` or `gone`); `month_ends`, each month as it was settled, once: its
  verdict, the pay, what went on no line, its rows, those the owner typed and those logged after it ended, and which
  runs counted and settled it; `month_end_lines`, each line's planned and spent amounts in centavos, its rows and the ID
  of its note about it; and `month_end_links`, the decisions behind each line, or behind the month itself (position 0),
  by ID: `logged` for an expense, `corrected` for a correction, `suggested` for a judgement.
  The weekly self-review added `reviews`, each week reviewed once, by its Monday: how many trace lines and corrections
  it read and how many issues came of them; `review_issues`, each issue: its kind, its key (a shop's name squashed, or
  a name of our own), for a shop the shop and both lines capped as a title, how often and in how many runs, its one
  fix, its fingerprint and the owner's answer (`waiting`, `accepted`, `declined`, or `undone` for a rule taken back);
  `review_links`, what each rests on by ID: a correction, its expense, or a trace line as `dl_` and its number; and
  `shop_rules`, each shop fix the owner accepted, by the shop squashed, with its line.
  Its limits added `pauses`, each turn of the owner's pause switch: when, paused or not (0 or 1), and from where
  (`site` or `command`); the latest row is the switch. Its limits themselves need no table, as each is counted from the
  diary.
  Its chat added `chat_turns` (0021): each turn's message as `chat.message` keeps it (masked, at most 500 characters,
  never one holding a code or a password), its state (`waiting`, `working`, `answered` or `failed`), its reply as plain
  code rendered it (its words as parts and each value with its source, as JSON), our word for why one failed, and its
  tries, steps and cost. At most one turn waits and one is worked on, by two partial unique indexes, and its site asks
  only while none is open. `chat_steps` (0022) holds each step of a turn as it works: our name for the tool it
  started, and the file and tab it reads only when the workbook holds that tab, at most 40 a turn.
  Its log from the chat added two kinds of `jobs` (0023, which makes the table again with its rows): `chat_log`, about
  a turn (`ct_...`), and `undo_log`, about a write (`w_...`), each rule checked by SQLite. What the owner told it
  they paid is kept with its reply, so it needs no table of its own, and its expenses are `answer`s in `expenses`.
  Remembering what the owner says in the chat added `chat` to the sources of `notes` (0024, which makes the table
  again with its rows), for the `owner_said` notes their "Remember it" keeps.
  Its edit cards added `sheet_edits` and `edit_steps` (0025, Dec 29), and two kinds of `jobs`, `edit` and `undo_edit`,
  each about a card (`ed_...`), SQLite checking both (the table made again with its rows). `sheet_edits` keeps each
  card as canonical JSON with its fingerprint, its state (`waiting`, `replaced`, `declined`, `approved`, `refused`,
  `applied`, `stopped` or `undone`) and when it was answered, approved and used; one waits at a time, by a partial
  unique index. `edit_steps` keeps each edit of a card as the worker does it (`sent`, `done`, `undone` or `kept`),
  with what it changed saved before it was written and what the sheet held after, for the undo.
  `public` opens
  `practice.db` read-only, and SQLite itself refuses a change.
- **SQLite itself refuses a row that breaks a rule,** whatever code wrote it:
  - an amount is a whole number of centavos, and a currency three capital letters;
  - text is capped: 80 characters for a shop, a title, a subject or a place in a sheet, 200 for a note's value;
  - a kind is a word from our code (small letters and `_`), and a state, a source or a namespace one of a fixed list;
  - each table's own ID, and what a check-in or a follow-up is about or became, is letters, digits and `_.:!#-` only,
    so never a sentence or an address. Where a receipt or a note came from (`source_id`) is capped text, as it can be
    a place in a sheet;
  - the same receipt is logged once, and each place in the planner holds one entry;
  - the diary's counts are names of small letters and `_` with whole numbers of 0 or more, its IDs a list of IDs and
    its job an ID, so no space, @ or escape such as `\u0040`. Counts and IDs are written as JSON with no spaces, so
    these rules can say which characters they may hold;
  - a time or a day is in the shape SQLAlchemy writes it, the time in UTC, and nothing else.

  SQLite's `length()` and `GLOB` stop at a NUL character, so each rule on text also refuses one. A time without its zone
  is refused by our code before it is written. A pattern can't tell an ID from a number shaped like one, so callers pass
  only IDs from our own records and Gmail's. `tests/test_owner_db.py` tries each rule, and checks that the migration
  writes the same rules as the tables.
- **`owner.db` sits in a folder of its own,** `data/owner/`, beside `practice.db`, which `public` has to read.
  `upgrade_owner` leaves that folder open to its owner only (`0700`, SQLite's own `-wal` and `-journal` files included)
  and the file `0600`, so once `public` runs as its own user (above), it can't open the owner's data, whatever its code
  does. Its place and its upgrade are in `db/owner/migrate.py`, which the layers test keeps `public` and `rehearsal`
  from loading. A live test as `public`'s user comes with the main Sprite's services.
- **Fixed fields, not free text.** An expense is a date, an amount in centavos, a currency, a shop name (capped), a line,
  where it came from (a receipt's ID, an owner's answer, a sheet row) and who logged it. A note is a kind, a subject, a
  value, its source, when it was made and last used, and its state. Text from an email is never a field that is read
  back as an instruction.
- `diary` is the trace: for every wake-up, task, model call, tool call and check-in, what started it, counts, IDs,
  tokens, cost and the outcome. Never content or addresses. A job sets itself as the current one for its whole length
  (`repository.job`), so every line written meanwhile names it, and the lines of one job are followed in the order they
  were written (build plan, Phase 7, task 1):
  - `step`: the daily run reached a step (`step_mail`, ...), written as the step starts;
  - `tool_call`: one request to Gmail, Sheets or Pinecone, each try included (`tool_gmail_fetch_emails`, with Sheets'
    actions as `sheets_...`, the status, the bytes each way and the milliseconds), a fork made, a task run or a fork
    deleted (with the fork's name), the keep-awake lease, and each of its tool calls on a fork (`on_fork`, by our tool's
    name, any other as `unknown`). `services/trace.py` writes them from the gateways the run is given, so no call goes
    out without its line;
  - `model_call`: one call to Claude in a task, from what the model module says each step used (`model.Used.calls`):
    its step, its stop reason (`stop_tool_use`, any other as `stop_other`), its tool calls, tokens, cost and
    milliseconds, with the fork's and the model's names as its IDs. A fork made before this gives one line for all its
    calls, marked `each_unknown`; the task's own line still holds the total;
  - `checkin`: a question asked, answered or dropped, by its kind and ID, written by `Checkins` in the same step as the
    question, so none is asked without its line. One the owner answers on its site has no job.

  The proof (build plan, Phase 8, task 6): who approved what, which rule applied, and what was refused.
  - `approval` and `decline`: the owner's yes or not now on `/changes`, written by `Approvals` in the same step as the
    answer, so none is given without its line. A yes names the proposal, the approval and the fingerprint it was given
    for, and the number of cells, under the `apply` job it starts, so the job's page follows it from the yes through
    each Sheets call to the worker's `apply` line. A yes or a not now that finds nothing waiting with that fingerprint
    is `refused`, with `why_changed` (another fingerprint, or a proposal replaced or declined since), `why_used` (a yes
    sent twice) or `why_answered` (a not now sent twice).
  - `apply`, `finish`, `undo_change`, `undo_day`, `chat_log`, `undo_log`: the worker's line for each job, with the approval and the proposal as
    IDs and its own word as `why_...` (`why_applied`, `why_changed`, `why_formula`, `why_expired`, ...).
  - `refusal`: something held back before it was done. A call its limits held back at a day's cap is one, with the
    call's name and `why_composio_day_cap` or `why_pinecone_day_cap`, under the run's job; it is not a `tool_call`, so
    it isn't counted as a call made. A form its site refused is one, started by `browser`, with the form by its
    address (`form_changes_approve`) and `why_not_her_page`, `why_not_a_form` or `why_stale`, never what it carried;
    at most 50 a Manila day, so a flood of them can't bury the rest.
  - A `tool_call` that was refused says why: Fly's list (`why_not_on_list`), its label (`why_wrong_label`), a path it
    refused (`why_traversal`), or the service itself (`why_service`). Only Fly's own words are looked for at the start
    of the answer, and only our word is kept.

  Each reason is said on its site with the safety rule it comes from (`fleur.DIARY_WHY`, by the rule's number and its
  name here in safety.md), and a run's own counts that held it back (`paused`, each cap, `held_code`,
  `held_full_number`, `busy`) are said the same way.

  `python -m hindsent.services.trace scan` reads every line as SQLite holds it, through `DiaryLine`'s own rules, and
  looks in it for every value of the owner's that `owner.db` keeps (`repository.TEXTS`: shops, lines, titles, places,
  notes, tabs, push addresses and keys), whole, as typed or with spaces as `_`, from 5 characters on. It prints counts,
  line IDs and the column, never the value; `show JOB_ID` prints one job's lines in order.
- `public_status` is how a judge sees Fleur living: the mood, the next wake-up and the last diary lines, written as a
  template name and numbers.
- Access is through the repository classes, with parameters, never by building SQL from text. Changes to tables go
  through Alembic. Everything sent to a page is a response shape of its own, never a database row.

## Its map of the planner

The core principle (CLAUDE.md, Core principle: any layout, any tab): it reads the owner's planner as they keep it.
`domain/plannermap.py` and `services/planner_map.py`, the build plan's Phase 4, task 8, part 1.

- **It maps it in a fork** (`rehearsal planner-map`), from every tab as shown, and hands in each month (its heading,
  its month and year, the cell of its 1st, its week's columns, whether a day number has its own cell) and each dated
  list (its date column and the order a date is written in, its entry and amount columns, its first row).
- **Plain code checks every cell**, on the fork, where a refusal goes back to it, and again on the main Sprite. A
  heading must name that month alone and its year must be said by it, by a cell it names or by the tab's name; no other
  heading may sit between it and its 1st. From the 1st, every day of the month must be where the count puts it, week by
  week down its columns, and the cell after the last day must not go on counting, so a heading can't take another
  month's days. With seven columns, every month of a tab must start its week on the same day, and under a row of day
  names the 1st must sit under its own. No two months share a cell. A list's dates must read in the order it gave,
  most of them at least, and none in another order only.
- **The owner says yes** (`planner_map show`, `confirm`, `decline`), and only to a map that still fits the planner as
  it is. Until then the run reads the planner by spike 3's reader, as before.
- **Read by the map,** each line of an entry is an event on its day, merged and crossed out as the layout read says,
  and each row of a list an event on its date, carried down from the row above, with an amount from its column. Every
  other tab is read as a table, as before, for its goals. The look-ahead, its follow-ups and its memory read the result
  as they read spike 3's.
- **When it changes.** The layout's hash covers the tabs' names and every cell that reads as a month's heading, so new
  entries change nothing, while a tab, a month or a moved heading makes the map unsure; so does a month whose days no
  longer count from its 1st. The run reads what still fits and it maps it again, within the day's spend, for the owner's
  yes. A map waiting for the planner as it is isn't made again.
- **Not yet:** a calendar with no month headings, weeks running down a column, lists of costs and goals by its map
  (part 2), and how tabs connect, such as a trip tab pricing a planner entry (part 3).

## Its memory

- **`notes` in `owner.db` is the source of truth.** A person can read it on the memory page, and so can a test.
- **A note is fixed fields** (`domain/notes.py`): a kind, a subject (80 characters), the kind's own fields as short
  JSON (200 characters), its source and where in that source, when it was made and last used, and its state. Its ID
  comes from its namespace, kind, source and place, so a note made again from the same place is the same note, and
  one the owner forgot stays forgotten. `notes.make` is the only way to one, and each kind names the sources it may
  come from. None is an email:

  | Kind | Namespace | Source | Subject, and fields |
  |---|---|---|---|
  | `planner_entry` | `owner` | `planner` | The entry's title; its first and last day, and its price as typed |
  | `shop_line` | `owner` | `correction`, `answer` | A shop as it logged it; the line the owner put it on, the line before, and the owner's reason |
  | `shop_amount` | `owner` | `correction` | A shop; the amount it logged, the owner's amount, the currency and the reason |
  | `line_amount` | `owner` | `correction` | A budget line; its monthly amount before and after (none for a line added or gone) and the reason |
  | `month_end` | `fleur` | `outcome` | A budget line; the month, what was planned and what was spent, as plain code counted them |

  "Things it finds" are counted outcomes: plain code's counts, never its own words. A note whose text holds a code,
  a password or PIN, a login, or a number of 9 digits or more is never made. It keeps 2,000 notes at most.
- **Pinecone is the search over it.** Each kept note is one document in the index `fleur-notes`, made on Dec 28 for
  Pinecone's Documents API (`memory.INDEX`): its ID, its sentence (`text`, a template in `notes.py`, with text from
  outside in quotes), its subject (`subject`) and its kind, source and day to filter by. Pinecone's own model
  (`llama-text-embed-v2`) turns the sentence into numbers when it is saved, and the subject is indexed by its words
  (BM25, English, with stemming and stop words). A search asks both ways in one request (API version 2026-10), by
  meaning on the sentence and by words on the subject, and Pinecone merges the two rankings with reciprocal rank
  fusion; `MemorySettings.search` can ask one way only, to count each (practice-test.md, Its memory's ways of
  searching). Saves are upserts of at most 96 documents, and deletes name IDs only. The first index, `fleur-memory`
  (Dec 26), was made for Pinecone's older records calls and searched by meaning only; Starter can't convert it, and
  Fly can't delete it, so it stays as it was and nothing reads it.
- **Two namespaces:** `owner` for what it knows about the owner (the planner, answers, corrections), and `fleur` for
  its own lessons about the job (how a month ended). There is one owner (build plan, open decision 2). A live test puts a
  prefix before each (`t1-owner`), so it never touches its own.
- **A search gives back IDs.** The notes are read from `owner.db`, and only kept ones in that namespace are used, so a
  record the index still holds after its note was forgotten is never used, and the words it sees are the notes'.
- **The planner seeds it** (`services/memory.py`, `seed`): each entry that isn't crossed out becomes a note, keyed by
  where it sits and what it says. Read again, only new entries are added and a changed price updates its note. An
  entry that leaves the planner stays in its memory, because a planner often loses its past months and the past is
  what it remembers it for; only the owner forgets a note (the memory page, Phase 5, task 4).
- **Sync** deletes, by ID, each record whose note isn't kept, and saves each kept note the index doesn't hold as it is
  now, 96 to a call. `memory_records` moves only after Pinecone says yes.
- **The index can be rebuilt** from `notes` at any time: every note that isn't kept is deleted by its ID and every kept
  one saved again under its own. A test checks that a rebuild finds the same things, and it did live (Phase 5, task 1).
- **The look-ahead searches it** (`overnight.like_before`): for each coming entry, its words, for the three
  planner notes most like it from before today. Only their first and last days are used, to pick the past expenses
  around them, so no note's words reach the rehearsal. An entry whose words hold a code, a password or a long number
  isn't searched for. With no memory, a fault or nothing found, it gets the latest 400 expenses, as before.
- **Dreaming** tidies the notes once a night (`domain/dreaming.py`, `services/dreaming.py`; build plan, Phase 5,
  task 3). Corrections make one note for each payment the owner moves, so two Grab rides moved to Transport are two
  notes that say the same thing; a planner read for a year holds the same trip on two tabs; and a later correction can
  say the opposite of an earlier one.
  1. Plain code merges exact repeats itself: one kind and namespace, subjects the same once case, spaces and signs are
     left out, and fields that say the same (each kind's `claim`: a shop's line, an entry's days and price, a payment's
     amounts, a month's counts, a line's new amount). The newest stays kept.
  2. It is shown the notes made since the last dream beside the ones they may be about (Where the AI thinks, above),
     in one fork, and hands in note numbers: repeats plain code can't see ("GRAB*PH" and "Grab"), clashes (a shop on two
     lines, an entry with two dates) and notes that look old.
  3. Plain code checks each finding: one kind and namespace, subjects that share a word, the same month for a month's
     end, the same claim for a repeat, different claims for a clash, and only kinds that can clash (each amount the
     owner changed is its own payment, and a line's later amount is its newer state). Old means neither made nor used
     for 180 days; the day a note is about doesn't count, since a past planner entry is what it remembers it for.
     Any refused finding refuses the whole answer, and nothing changes.
  4. A repeat's older notes become `merged` into its newest. In a clash the newest stays in use, the owner's latest
     word, and the older ones become `clashing`, out of use until the owner settles it on the memory page (Phase 5,
     task 4). An old note is only marked, for the owner to see.
  5. Past 1,800 kept notes, plain code retires its own lessons (`fleur`) that are old by its rule, oldest first, so
     there is always room under the 2,000. The owner's notes are never retired: only the owner forgets them, and the
     dream counts how far over it is.
  6. `note_marks` keeps each change with the state before. `dreaming undo` puts a dream back, apart from a note the
     owner changed since. The next sync deletes the records of every note that isn't kept, by ID, so a search never
     finds a merged or clashing note. The owner's reason for a correction whose note was merged joins the kept note it
     was merged into (`Notes.merged_into`).

  Nothing it hands in can write a note, change its words or change how it works: it is note numbers, and the only
  changes are the states above, made by plain code. A dream reads no email.
- **The memory page** (`services/owner.py`, `/memory`; build plan, Phase 5, task 4) shows every kept note as its own
  sentence, with where it came from, when it was made and last used, how many repeats a dream folded into it, and
  whether a dream thinks it looks old; the owner's notes first, then its own lessons, 100 to a page. At the top are
  the clashes to settle: the note in use beside the one set aside. The page has no script; its forms post to the site
  itself (Signing in, below).
- **Forgetting** is the owner's: the note becomes `forgotten` at once, so no search uses it, and the next sync deletes
  its record by its ID (spike 17), in its daily run. The site itself never calls Pinecone. The repeats a dream merged
  into the note are forgotten with it, so undoing that dream can't bring its words back, and a planner read again
  can't either. **Settling a clash** keeps one of the two: the set-aside note goes back in use and the other is
  forgotten, or the set-aside note is forgotten. If either changed since the page was opened, nothing changes. Each is
  written in `memory_choices`, never in `note_marks`, and a dream's undo puts back only a note still as the dream left
  it, so it leaves what the owner chose. `memory.py` has no way to send a delete without IDs, because Fly lets a delete
  of a whole namespace through. The index itself can't be deleted through Fly.

## The proposal

What the owner approves is an exact change to exact cells, not an idea.

```json
{
  "proposal_id": "c_01",
  "made_at": "2026-12-28T07:30:00+08:00",
  "kind": "budget_change",
  "items": [
    { "sheet": "Recurring Allocations", "range": "B7", "line": "Gifts", "before": "3,000", "after": "4500", "why": "event:wedding-2027-05" }
  ]
}
```

- **Fingerprint:** SHA-256 of the proposal as JSON, with sorted keys, items sorted by range and no spaces. Its proposal
  IDs are `pr_` and 20 hex digits.
- **Where it waits:** `proposals` keeps its JSON whole and its fingerprint, and at most one waits at a time: a new one
  replaces it, and a yes on the old page is then refused. One its chat made shows as a card under its reply too
  (A chat turn, step 8), and a replaced one says so there. Its site shows it on `/changes`, with each line's name and
  its amount before and after, and a yes and a no as forms behind the same one-time token, origin and size checks
  as the memory page (What the browser may do, below). The yes carries the fingerprint the page showed.
- **The `before` values are part of it.** If the owner changed a cell since, the proposal no longer fits and is refused.
- **So is each line's name.** If the owner moved rows so that the cell now holds another line's amount, even an equal
  one, the proposal is refused: a yes is for a line, not only for a cell.
- **Approval** stores the fingerprint and the time in `approvals`, only if the proposal still waits and the
  fingerprint is its own. It lasts 24 hours and works once. The stored proposal must still give that fingerprint when
  the worker takes it.
- The worker reads every cell again and works the fingerprint out again right before it writes. If anything differs,
  nothing is written.
- **A cell that holds a formula is never written over,** and each new amount is written raw, as a number, one cell a
  call.
- After writing, it reads each cell back. Only then is a change marked done.
- **When the sheet can't be read,** nothing is written and the yes is not used: the proposal waits again for another
  yes (S23).
- **Only a line's monthly amount in the plan tab** can be in a proposal (`proposal.check`). No item can touch its log,
  the pay or any other cell, so leaving an expense out is not a change anyone can approve.
- **A proposal changes no count.** Whether a month is in budget (`standing.py`) is counted from the plan as the sheet
  holds it and every row of its tab, which it has no way to leave out. A change waiting for a yes is shown beside the
  count, with what the lines would then add up to against the pay, and the month stays as it is until the change is
  applied (build plan, Phase 3, task 5).

## Reading mail and sheets

- **All of it, or an error.** Composio leaves out a message it couldn't load and doesn't say so. So we list the IDs first, then check
  that each one arrived, and read a few missing ones singly. If any is still missing, the run stops.
- **A broken message is set aside, never guessed at.** Anyone can send one, so it must not stop the rest. The copy lists its ID as
  unreadable: nothing is logged from it, and the owner is told. If more than one in ten (and more than ten) can't be read, the
  fault is probably ours, and the run stops.
- **A change counts only once it is read back.** Composio says "accepted" even for a message that doesn't exist (tested Dec 26).
- **A sheet is read whole or not at all.** An error or a cut-off answer stops the step. Sheets leaves out empty rows at the end of a
  range, which is normal and not a fault. A range comes back cut to the tab's grid (`A1:H` as `A1:H1000`), so its tab
  and first cell are checked, never its end; an answer for another spreadsheet, tab or first cell is refused.
- **A big change starts only if the calls left cover reading it all back.**
- **The planner takes two reads.** The values read gives the text the owner sees, and the layout read
  (`GOOGLESHEETS_GET_SPREADSHEET_INFO`, asking only for merges and strikethrough) gives what the values leave out: an event
  merged across days, and a crossed-out event. Without the second, `domain/planner.py` reads each merged event as its first
  day, marks crossed-out as unknown and says so; the look-ahead then asks the owner instead of counting it (build plan, Spike
  log 14).
- **The planner reader reports what it can't read instead of guessing.** A day number under the wrong weekday, text under an
  empty day box, a price it can't read, a Total row that doesn't match its items and a formula error each become a problem
  with its cell, for the owner to see.
- Composio answers 200 for a Gmail error and puts the real code inside. A refusal is never tried again. "Too fast" waits as long as
  we are told, up to a minute each time, and stops after three tries.
- After silence, a later refusal says "may or may not have happened", because the first try may have worked. Whoever writes reads the sheet
  again after any error.
- Adding a message or appending a row is never tried again after silence, because it might add it twice. The rows are read back
  first.
- **The text is what Gmail shows the owner.** When a message comes both as plain text and as a web page, we take the words of the web page, without
  the ones it hides. An email attached to it isn't part of it. Trash, Spam and drafts are left out.
- **The sender is the one address in the From line.** With none or several, the message is unreadable.

## The main flows

### The daily run

Once a day, at 7:00 Manila, before the 8 AM note. There is no hourly wake-up (Pim, Dec 27).

The automation `fleur-daily` runs `~/fleur-app/run.sh run --by automation` on the main Sprite, which runs
`python -m hindsent.services.wake` (`services/wake.py`). Fly keeps the Sprite awake while the command runs, and the job
also holds a keep-awake lease of 30 minutes, renewed at half.

1. The automation starts the job. If another job holds the lock, it writes one diary line (`refused`, `busy`) and ends.
   With no cursor yet it refuses too: the first start is the owner's, `wake start --from`, which is refused once any
   mail has been handled. With the owner's pause on (Limits, below), it writes one diary line (`refused`, `paused`)
   inside the lock and before any lease, calls nothing, and the 8 AM note says it is paused. A pause turned on while it
   runs is read again before each step and each of its tasks, so it stops there as `couldnt_finish`, keeping what
   it logged and read back.
2. It settles any write left open (step 4), and reads the plan's lines from the budget sheet, by the map the owner
   confirmed (`services/sheet_map.py`; Where the AI thinks, Its map of the owner's sheet): the tab names, then the mapped
   tab as shown and as typed. With no map confirmed, or one the layout no longer fits, it maps the sheet on a fork of
   its own, within the run's spend, unless a map already waits for the sheet as it is; the map waits for the owner's
   yes, and a map that fails or is refused changes nothing and ends the run as `couldnt_finish` after the rest of it.
   With no lines it changes nothing more. Then it reads its whole tab and looks for the owner's corrections since the
   last run (Corrections, below), so the day's receipts are read with what they teach.
3. It reads mail since the cursor in `cursors`, less an hour when the run last moved it, for mail Gmail files late. A
   message already in `mail_seen` is skipped, so the hour's overlap is never logged twice.
4. Plain code holds back codes, full numbers and receipts sent again (by the hash of their words in `mail_seen`, over
   the last 40 days). It reads the rest, 20 to a task, each task in a new fork of the rehearsal Sprite's checkpoint,
   deleted after even when the task fails (`infrastructure/sprites.py`). Each fork's name is noted in `forks`, beside
   `owner.db`, until it is gone, and a fork a killed run left is deleted before the next is made. The fork is told the
   task's limits on time and spend after its own `model.env`, so that file can't raise them. Each task also gets the
   owner's notes about amounts at its receipts' shops, and plain code puts a shop the owner moved on the owner's line
   (Corrections, below). Plain code checks each reading (Where the AI
   thinks). A task that fails stops the reading: only the receipts before the first one it couldn't read go on, and
   the rest wait for the next run.
5. Before writing, it saves the range in `log_writes` as `planned`, with a hash of each row. It appends with raw text,
   reads the rows back, and marks them `done` only if each holds exactly what it wrote; its expenses join `expenses`
   in that step. The rows go after the last row that holds anything, so never between rows already there. A receipt
   already in `expenses`, in a write that may have reached the sheet, or in its tab's From column isn't written again.
   After a crash or any error, every write still at `planned` or `sent` is read from the sheet first, before anything
   else is written: rows that hold what it wrote make it `done`; empty rows, with none of its receipts anywhere in its
   tab, make it `not_written` and free its receipts, but never within 10 minutes of sending, when it may still be on
   its way; anything else stops the log until the owner looks (`services/logbook.py`). One job at a time holds its
   log, by a lock beside `owner.db` that goes with the process if it dies. Only after the write are those messages
   added to `mail_seen`, with their outcome, and the cursor moved to the latest of them. A crash between the two writes
   nothing twice: the next run finds those receipts in `expenses` and marks them `already_logged`.
6. It reads the planner: its values and its layout, in groups of 20 tabs, so merged
   cells and crossed-out entries count (`overnight.planner`). One that can't be read changes nothing and is said in the
   note; the run goes on without it.
   Then, when the settings name its memory, each planner entry becomes a note and the index is synced with its notes
   (`services/memory.py`, Its memory, above). Nothing in this step reads an email. Pinecone out of reach is counted in
   the diary and changes nothing more: the notes stay, it works on without its memory, and the next run's sync
   finishes the index.
7. It runs any follow-up in `schedule` that is due, and books check-ins for planner events that just ended, still
   inside the lock (`followups.run_due`). A due follow-up becomes one waiting check-in, never two about the same entry,
   and is `done` in the same step; one whose planner entry was moved, renamed or crossed out since is `cancelled`. Its
   entry is named by a key made from its tab, cell and title (`schedule.py`), checked against the planner as read that
   morning; without it, nothing runs. At most one runs in a day, the earliest due first, and the rest wait for the next
   runs.
8. It reads the planner and the budget for changes since the last copy, and updates the quiet-days count
   (`services/reach_out.py`, `step`, inside the lock). Every tab but its own is read as typed, a formula as its formula, so
   a total that moves because it logged isn't the owner's change. Only a hash is kept. After three quiet days it books
   one nudge; a sheet it can't read changes nothing, and the run goes on.
   Then its site's copy of the month (`services/site_copy.py`, `step`): its tab is read once more, after today's
   logging, as Sheets holds it, and the month's standing is counted from it and the plan read in step 2 (the same
   count as `domain/standing.py`, a day as Sheets' day number or as YYYY-MM-DD text) and kept in `month_standing` and
   `budget_lines`, since its site can't read the sheet. A cell it can't read keeps the month as unsure with no line; a
   tab it can't read is counted, changes nothing, and the run goes on.
   Then, on a morning a month is due, how it ended (How a month ended, below): its tab is read once more and the month
   is settled, with what led to it. Its tab out of reach, a row of it it can't read, or no room for its notes leaves
   the month for the next run, and the run goes on.
   Then, on the first run on or after a Monday, its weekly self-review (Its weekly self-review, below): the week before
   is read from owner.db and grouped into issues for the owner. Owner.db refusing it leaves the week for the next run,
   and the run goes on.
9. Its look-ahead, when the settings name a planner: the next two months' entries, the plan's lines and its past
   expenses from its own tab go to one fork as a slice with no tab, cell or row of ours (`overnight.make_slice`). What
   comes back is checked against the slice; what's coming with no line goes to the note, and the follow-ups it asks
   for are booked within the cap. It needs a task's spend left in the day, like its reading. With its memory, the
   past expenses sent are those around the past entries it finds like the coming ones (Its memory, above); one that
   can't be reached is counted, and the slice keeps the latest 400.
   When it ran, what it found with no line is kept for its site in place of the last look (`services/site_copy.py`,
   `look`: `coming_look` and `coming_costs`), all of it where the note names three, rounded as the note rounds; when it
   didn't run, or owner.db refused the look, the last one stays, its page says when it was read, and the run goes on.
   Its judgement of each entry it says costs money is kept in `suggestions` too, for the month it falls in (How a
   month ended, below).
10. Its dreaming, last, and only when every step before it finished (Its memory, Dreaming): plain code merges exact
   repeats, it looks at the notes made since the last dream on one fork within the day's spend, at most $0.50, and
   plain code checks each finding before a note changes. With its memory, the index is synced in the same step, so a
   merged or clashing note is out of every search before the note goes. A task that fails or is refused changes no
   note, the run ends as `couldnt_finish` and the next dream looks at the same notes, and the note says only that it
   didn't finish tidying its notes (`memory`), as everything before it finished; with no room in the day's spend
   only plain code's part runs. The dream's own counts go in a `dream` diary line under the run's job.
11. It writes one `wake_up` diary line with the counts, and one `task` line for each of its tasks with its tokens and
   cost. Along the way, under the run's job, a `step` line as each step starts, a `tool_call` line for each call to
   Gmail, Sheets, Pinecone and its forks, a `model_call` line for each call to Claude in a task, and a `checkin` line
   for each question booked or dropped (Data, `diary`). Whatever happened, it then writes the day's note to `briefs` (Overnight, below). Then the lease is released
   and Fly lets the Sprite sleep. `public_status` is still to come.

A run that can't finish (mail, the sheet, a fork, its answer) ends as `couldnt_finish` with the error's name, and a
crash writes `crashed` and stops. Either way the cursor stays where it was. `wake status` prints the cursor and the
last run's line.

At the start of each run, inside the lock, any fork that the ledger still names is deleted, and its task, whose spend
nobody saw, counts against the day's spend as $2. Fly still counts a deleted fork for about 2 s (measured Dec 27),
after a sweep and after any task that ends just before the next (its dream asked 13 ms after its look-ahead on Dec 28),
so a fork Fly refuses is always tried again, at most five times, 2 s apart. One that got no answer is never asked for
again, as a fork may have been made all the same. A task whose fork was refused every time spent nothing, and counts
as nothing against the day's spend (`not_forked`, `sprites.what_it_spent`); any other task that failed without saying
what it spent counts as the most it may cost.

### Overnight, then the 8 AM note

1. **Dreaming**, once a night: the notes made since the last dream go to a fork, which says which repeat, clash or look
   old. Plain code merges repeats, marks clashes for the owner and keeps the number of notes under its limit (Its
   memory, Dreaming). Its answer is note numbers, so nothing in it can change how it works. It is the daily run's
   last step (The daily run, step 10), and `python -m hindsent.services.dreaming run` runs one by hand.
2. **Look ahead:** the next two months of the planner are checked for costs with no line (The daily run, step 9).
   For now each goes to the note; a proposal for each comes with Phase 6.
3. **The note:** plain code writes `briefs` at the end of the daily run, from counts the tables hold: what it logged
   since the last note, receipts it wasn't sure of, what's coming with no line, its questions due, the nudge, and one
   fixed line for anything that went wrong. What waits for a yes comes with approvals. The notification holds counts
   only, in 300 characters; a planner title is shown on its page beside its sentence, as text.
4. At 8:00 Manila the add-on, signed in through Fly, asks `owner` for the note and shows it as a Chrome notification
   (spike 5, tested Dec 27 with a test page). A click on it opens the side panel, or its page in a tab. At 8:00 the automation `fleur-note` also sends it to each iPhone that
   signed up, as a web push through Apple's push service (spike 8; live on Dec 27 with its own note on Pim's iPhone).
   It runs `note.sh send` as root, which reads the key and then becomes the data folder's owner. It takes the day's
   note once, so a second send is refused; with no run that morning it sends a note saying so. A phone that answers
   404 or 410 is dropped. The Web Push standard encrypts the note for that phone, so Apple carries it without reading
   it. If neither is on, the note waits on the website.

**The web push signing key** (VAPID) is made on the main Sprite and readable only by root, so the 8:00 sender signs each note
there and the services that face a browser can't read it. A Fly connector can't do this job: it adds the same header to
every request, and each signature must be fresh, last at most a day and name the push service. The page saves only the
phone's push address, and only for Apple's push service. The push address is a secret of its own: with the key, it lets
anyone send that phone a note, so neither is logged.

### Check-ins

A question is a row in `checkins` with what it is about and when to ask. It shows in the 8 AM note, the side panel and
the website, and an answer in any one clears it everywhere. An answer becomes an expense or a note in fixed fields.
On its questions page (`/checkins`, since Dec 27) a correction's question takes a reason or none, and a nudge or a
follow-up takes "Nothing to add", which clears it as `nothing`; an amount is, for now, a row the owner adds to its
tab, which the next run counts. An answer as an expense, logged by the worker, is still to come. After
the agreed quiet days with no sheet change and no answer, it adds one nudge, a check-in of kind `nudge` about
nothing. One quiet stretch gets one; a change or an answer drops a nudge still waiting and starts the count again.
Nothing else is sent unasked.

### Corrections

What the owner changes is how it learns (build plan, Phase 5, task 2; `domain/corrections.py`,
`services/corrections.py`). In the daily run, inside the lock, after the plan is read and before any mail:

1. **A row of its own.** Each row it wrote has its hash in `log_writes`. A row whose cells hash otherwise was changed by
   the owner, and is compared with its expense in `expenses`. Another line, if it is one of the plan's in any case of
   letters, becomes a `shop_line` note; another amount in the same currency, a `shop_amount` note, even with the pesos
   left as they were. Both notes are keyed by the expense, so a second change to the row updates them. A row emptied,
   holding another receipt or another currency, with a line the plan doesn't have, or changed only in its day, shop
   or words teaches nothing it could apply and is counted. Each change is recorded once in `corrections`, by its
   expense and the hash of the row as the owner left it, 50 a run.
2. **A budget line.** Each line's monthly amount is compared with `plan_seen`, the plan as the last run read it by the
   same map. A changed amount, a new line or a line gone becomes a `line_amount` note. Only a plan read whole counts:
   one with a problem, read by another map or with two lines of one name changes nothing, and more than 10 changes
   at once is a new plan, kept as the new start with no note. Changes it applies itself, once approvals exist, will
   be left out by `changes`.
3. **Notes at once, then why.** The notes are made without a reason, so the next receipt has them. Each
   correction gets one question, a check-in of kind `ask_why_row` or `ask_why_line` about it, which the 8 AM note
   counts and its page shows with the shop or line quoted; at most three wait, and one a shop or line. The owner's
   answer (`corrections answer`, or its questions page, `/checkins`) adds the reason to the same notes and clears the
   question; a reason with a code, a password or a long number is refused and changes nothing.
4. **Read back.** A line is plain code's: after it reads a task, each expense whose shop is, word for word, the shop
   of a kept `shop_line` note goes on that note's line, the newest note first, if the plan still has it
   (`corrections.on_lines`), and plain code checks the reading against the email as always. Its task holds no note
   about a line: on set A, a note about the landlord in its task put every rent payment on Rent but also took the line
   off two other bank transfers in the same task, each time (`practice-test.md`, A correction on set A). An amount
   needs reading, so for each receipt plain code gives it the kept `shop_amount` notes whose shop has every one of
   its words in that email, the newest first, three at most, as quoted sentences (`receipts.Remembered`). It follows
   one only when its shop is the one the email says was paid, and a note never logs an amount or a shop the email
   doesn't hold. Both matches are exact because the shop it logged was copied from an email like it, so they need no
   call to the index; its memory's search is for the planner, where a match has to be loose. A task with no amount
   notes gets the same instruction and opening as before its memory, word for word. Amount notes in its task have not
   been run live yet.

No step reads a note from an email: a note's shop is the one it logged, and its line, amount and reason are the
owner's. The diary gets counts and IDs.

### How a month ended

How a month ended is known late, after the decisions that led to it (build plan, Phase 7, task 5; `domain/outcomes.py`,
`services/outcomes.py`). Receipts for its last days are logged the next morning, and some later, so:

1. **Its judgements are kept as it makes them.** Each look-ahead's judgement of a coming entry it says costs money
   goes to `suggestions`, in place of the last one for that entry: the line it said covers it, or, with no line, plain
   code's suggested amount and what it rests on. An entry the look covered and no longer counts as a cost is `gone`;
   one whose first day has come keeps the last judgement made before it. With 60 entries, as many as a look takes,
   only the days up to its last entry count as covered.
2. **A month is settled once,** by the first daily run on or after the 3rd of the month after, inside the lock, after
   its site's copy of the new month (The daily run, step 8). Only a month a run counted from inside it can be settled,
   and a run settles 12 at most, the oldest first. Each line is counted against its monthly amount as the last run in
   the month kept it in `budget_lines`, so a change the owner makes in the new month doesn't change the old one; what
   was spent is every row of its tab dated in the month as Sheets holds it now, receipts logged late included, matched
   to a line as the sheet's SUMIFS matches it. Spending on no line of that plan counts against the month, as in
   `standing.py`. A month whose last count was unsure is settled as unsure, with no line.
3. **Each line is linked to what led to it,** by ID, in `month_end_links`: the expenses it logged on it, by the
   receipt in each row's From column as `expenses` has it; each correction the owner made to one of them, and to the
   line's monthly amount from the month's first day to its last count; and its last judgement of each entry starting
   in the month that it said the line covers. The month itself (position 0) gets the expenses on no line and the
   entries no line of its plan covers, with their suggested amounts. A row whose From column isn't one of its receipts
   is the owner's own, and is counted, not linked. At most 500 links of a kind a line; the rest are counted.
4. **Each line becomes a note of its own,** a `month_end` note in the `fleur` namespace (Its memory, above): plain code's
   planned and spent amounts, never its words, keyed by the month and the line, so it is made once. The next sync puts
   it in the index. A line whose spent amount is below zero, or whose name holds a code, gets no note.
5. **When it can't finish, nothing changes** (S23): its tab out of reach, any row of it it can't read (it could be any
   month's), or no room left for its notes leaves the month for the next run. Settling writes the month, its lines and
   their links in one step, so a month is never half settled.

Each settled month gets a `month_end` diary line under the run's job, with its verdict as the outcome and counts only
(lines, over, rows, typed, late, links of each kind, notes), and the month and its notes' IDs. `python -m
hindsent.services.outcomes show 2026-11` prints a month as settled, each line with what led to it; `months` lists them.
What is left: a proposal the owner approves (Approve, apply, undo, below) is a decision too, and joins the links once
approvals exist (Phase 8); its site and the 8 AM note don't show a month's end yet.

### Its weekly self-review

Once a week it looks back at what went wrong more than once (build plan, Phase 7, task 4; `domain/review.py`,
`services/review.py`). Plain code does the grouping, from what owner.db holds; no model is called and no email or
sheet is read:

1. **The week before is reviewed once,** by the first daily run on or after its Monday in Manila, after how a month
   ended (The daily run, step 8). A week missed isn't made up, and a week before its first run isn't its own to review.
   What is read: its trace's lines of the week (`task`, `tool_call` and `wake_up`: names, whole numbers and IDs only,
   at most 50,000) and the owner's corrections of a row's line seen in the week or the four weeks before, each with
   its expense and the owner's line from its note of it, merged or not (a note the owner forgot is left out).
2. **What repeats becomes one issue, of a fixed kind:**
   - `shop_line`: one shop moved by the owner onto the same line twice or more, with at least one correction seen in
     the week, and at least once logged by it after an earlier correction of it had been seen. A shop is its name
     squashed, letters and digits in small letters, so "Grab Mart", "GRAB-MART" and "GrabMart" are one shop, while
     its notes match a shop word for word (Corrections, above).
   - `tool_refused`: the same call to Gmail, Sheets, Pinecone or a fork refused or unfinished three times or more, in
     two runs or more.
   - `task_fault`: tasks of the same kind on a fork that stopped for the same reason in two runs or more.
   - `run_fault`: its daily run that couldn't finish for the same fault on two mornings or more, when no task of that
     run stopped, so one failure is one issue.

   Each issue keeps the IDs of every correction, expense and trace line behind it, 100 at most with the rest counted,
   and a week raises 20 at most, shops first, then the most frequent. One the owner answered in the four weeks before
   the week's end isn't raised again.
3. **Each issue has one fix, for the owner to accept or decline,** with a fingerprint of the issue as shown, its fix
   and every link: `shop_rule` for a shop, "put every receipt from this shop on this line, however its name is
   written"; `check_connector`, `check_task` and `check_step` say what to look at. A yes names the fingerprint, and
   plain code checks that what owner.db holds still gives it, so a changed issue is refused and nothing changes.
4. **Only a shop's fix changes what it does.** Accepted, it becomes a row of `shop_rules`, applied by plain code to
   each task's readings before its notes: an expense whose shop, squashed, has a rule goes on its line, if the plan
   still has it, and plain code still checks the rest of the reading against the email. A note made from a later
   correction, word for word, still wins. `undo` takes the rule back. Accepting one of the other fixes records only
   that the owner took it on.

Each week reviewed gets a `self_review` diary line under the run's job, counts only (lines, corrections, issues of each
kind, those left out), with the week and its issues' IDs. `python -m hindsent.services.review show [WEEK]` prints a
week's issues, each in its words with its fix, its fingerprint and its links; `accept ID FINGERPRINT`, `decline ID`
and `undo ID` are the owner's answers, and `weeks` and `rules` list them. What is left: its site doesn't show the
issues yet, so the owner answers by the command on the main Sprite; its own words for an issue stay templates, and
it doesn't rank the fixes.

### Approve, apply, undo

Its site never reaches the sheet. A yes, a finish, an undo, a day's undo or an undo of what it logged from the chat
there writes a row in `jobs`, as do "Log it" and an edit card's yes under its reply (A chat turn, steps 9 and 11), and the
worker (`services/worker.py`) does it within a minute: it looks every 5 seconds, takes 5 jobs a look in the order
asked, and holds its log's lock while it does, so it never runs beside the daily run. Each job has its diary line,
counts and IDs only, with a line for each Sheets call under it.

1. The owner reviews a proposal on `/changes`, and approves it. The approval and its `apply` job are written together.
2. **Before touching a cell,** the worker checks everything in The proposal, above, takes the yes and saves each cell's
   value as typed, its line and the new amount in `changes`. Then it writes each cell and reads it back.
3. **A change stopped halfway,** by a write that failed or a crash, stays `stopped` on its site, with two choices:
   finish writes the cells still to write, each only if it still holds what it held and is still that line's amount;
   undo puts it all back. A crash before the yes was taken just runs the job again.
4. **Undo** walks `changes` backwards and puts every saved value back, unless the owner changed that cell since, which it
   reports. It works after a crash halfway, and running it twice changes nothing more.
5. Undoing its logging clears only the rows `log_writes` says it wrote, and only if they still hold what it wrote:
   each row is compared with its hash, cleared, and read back empty. A row the owner changed since is left, counted,
   and its expense stays logged. A receipt whose row sits elsewhere in its tab, moved or put lower by Sheets, stops the
   undo for the owner to look. It works after a crash halfway, and running it twice changes nothing more. An undone
   receipt is never logged again.
6. **A day's logging** can be undone from `/changes` for any of the last 7 Manila days with rows still its own: after a
   confirm page, the worker finishes what a crash left of that day's writes and undoes each, newest first, as in 5.

Each row in `changes` and `log_writes` moves `planned` → `sent` → `done`, or `undone`. A write also ends
`not_written` when a crash left nothing in the sheet.

### A chat turn

Pim, Dec 28 (build plan, Phase 9, task 4). Its chat reads any tab of either file, whatever its layout, with no map.

1. **The owner writes** on `/chat`, behind the site's cross-site check. `chat.message` masks every number of 9 digits
   or more and refuses a message that holds a code or a password; `Chats.ask` keeps it as a turn waiting, and refuses
   while another is open. Its chat's script (`owner_files/chat.js`) shows the message and its first line, "Getting
   started", the moment it is sent, sends the form's own fields with its token as the browser would, and while the turn
   is open looks at `/chat` every second and swaps in only the chat and its box, so the page never loads again (Pim,
   Dec 29). That
   look is a fetch of its own page's, which the browser marks `Sec-Fetch-Dest: empty` and `Sec-Fetch-Site:
   same-origin`, headers no other site can set; any other fetch of `/chat` is refused. With no script, the page loads
   again every two seconds by itself (a refresh inside `<noscript>`), each time from a new address
   (`/chat?look=…#latest`), since a browser only scrolls for an address that differs by its `#` part alone. The message
   box stays in view, greyed, with no form.
2. **The chat service takes it within half a second**, unless its log's lock is held or it is 8 minutes either side of 7:00
   Manila (a turn in two parts can take that long), so a turn never takes the fork or the lock the daily run needs (Fly allows three Sprites). Its forks have a
   ledger of their own, `forks-chat`, as the daily run's sweep deletes every fork its own ledger names.
3. **It checks the pause and its limits** (`limits.paused`, `limits.room` with the turn's $0.50). Stopped, the turn
   fails with our word why and spends nothing.
4. **It reads both files whole**: every tab, as shown and as typed, two calls for every 20 tabs, each counted against
   its day's Composio cap, and keeps them 10 minutes for the next turns. The two files are read at once, each in a
   thread with a reader of its own, and its records and its memory's search for the message are gathered at the same
   time in a thread of their own, every call under the turn's job, so each keeps its diary line (`read_files`,
   `run_turn`; Pim, Dec 28: "the latency is also too long"). In a turn its memory gets two tries of 5 seconds
   (`MEMORY_IN_A_TURN`), since its first search after a quiet spell can hang until Fly's gateway gives up at 15 s
   (fly-notes.md); without it it still answers from the files. `chat.workbook` holds back what `sheetmap`
   holds back (a code, a password, a long number, and the cells beside a label naming one), keeps the formulas that
   read other cells, and caps tabs, rows, columns and cells. While it reads, the page says "Opening your budget sheet
   and planner".
5. **Its turn runs on a fresh fork** (`rehearsal chat`) within its own spend and 150 seconds: the owner's message, the
   chat so far, and a sketch of each tab (its size, its first rows, the other tabs its formulas read). It reads with
   `read_range`, `find_words` and `add_up`, each result numbered, and hands in its words with a marker for each number
   and its source. The fork checks it (`chat.check`) and sends back its reply and its calls. The main Sprite writes a
   step of its own, `begin`, as it asks Fly for the fork, and its fork writes `think` once its code is loaded, before
   its first call to Claude, so the page always has a line in the 5 to 15 seconds before its first tool (measured Dec
   29: 2 s to read the files, 2 s to fork, 6 s to start and load its code, 3 s for its first call). As each tool starts it
   writes a step line on stderr (`rehearsal.step`: the tool's name, and its file and tab when it names them), which Fly
   streams back as it comes (fly-notes.md); the main Sprite takes each line whole (`sprites.StepLines`), keeps it only
   as our tool name and a tab its workbook holds (`chat.stepper`), and the page, which looks again every second, shows
   the latest as one line in fixed words (`fleur.chat_now`), and once it answers folds them all but `begin` and
   `think`, in fixed words (`fleur.chat_step`), under "Worked for" above its reply (Pim, Dec 29, after ChatGPT). A turn
   whose fork Fly turned away waits again with its steps cleared, and the page says "Waiting for my workspace to be
   free".
6. **The main Sprite checks it again.** It replays its calls on its own workbook without Claude (`chat.replay`), so a
   result it points at is one plain code made here, and `chat.render` checks every marker, source and digit again and
   copies each value. A reply that fails is never kept: the owner sees our words why.
7. **It keeps the reply** in `chat_turns`, and writes one `task` line in its diary with its cost, counts and IDs only,
   so its limits count the chat. The page shows each value in bold with a number, and under the reply where each came
   from in plain words (`fleur.chat_source`): a cell of a tab, the numbers added up in a range, or the cells its code
   worked a value out from, tab by tab, with the numbers it typed into it. The code it ran is kept with the turn and
   shown on its diary's run page for that turn. Each source links to its cells in Google Sheets (part 2, Dec 28): the
   chat service reads each file's tab numbers once in 10 minutes (`SheetReader.tab_ids`, one call a file, asking for
   nothing but each tab's title and number) and keeps with the reply the spreadsheet's ID and the numbers of the tabs
   its sources name (`with_links`). The site builds each link itself from those checked parts and the source's range,
   never from text in a cell or from it; they stay in `owner.db`, never in a fork, a prompt or its diary. A turn whose
   tab numbers can't be read is answered without links.
8. **Its card** (part 4, Dec 28). When the owner asks for a change to their budget, or one answers them, it can put
   it on a card (`suggest_change`): each line by its exact name and its new monthly amount as plain digits, at most
   10 lines, one card a turn. It is given the plan's lines in its first message, read from the budget sheet's tabs
   just read by the owner's confirmed map, or the fixed layout before any map (`chat.plan_lines`); a plan tab plain
   code can't read whole gives it none, and the tool says so. The fork checks the card against those lines. Here,
   after its reply passes, the plan tab is read again (`services/plan_tab.py`, two calls) and plain code makes a
   proposal of exactly those lines and amounts against it as it is now (`proposal.budget_change`, why
   `chat:<turn ID>`), which waits like any other (The proposal): one at a time, so it replaces any that waited. Its
   reply keeps the proposal's ID, or our word for why none was made (`card_refused`: the plan tab changed, couldn't be
   read, or the day's reads were used). The page shows the card under its reply with each line from what it gets now
   to what it would get, and "Yes, change 1 line" and "Not now" for its fingerprint, posting to `/chat/approve` and
   `/chat/decline`, which do what `/changes/approve` and `/changes/decline` do, behind the same checks, and come back
   to the card; once applied it has Undo (`/chat/undo`), or Finish and Undo when it stopped halfway. The worker
   applies it as it applies any yes, checking it against the sheet again first. Its words never hold the card's
   amounts, a card is never a source of its own, and no message can approve it: the yes is a form of the site's, and the
   chat service never loads the code that writes a change.
9. **What the owner tells it they paid** (part 4, Dec 28). When their message says they paid for something, or asks
   it to log a payment, it can log it (`log_expense`): up to 5 expenses, once a turn, each with its day, shop, what
   it was, amount and line. Plain code checks each against this turn's message alone, on the fork and again here: the
   amount is a number the owner wrote in it (250, 1,250.50, P250, ₱250 or 9k), used no more often than they wrote it;
   the shop and what it was are words of theirs in it, kept as they wrote them; the day is today or one of the 31
   before; the line is one of the plan's lines it was given, by its exact name, or none; and the row passes every
   rule of a row of its log (`logbook.LogRow`: no formula, no control character). So no cell, email or earlier
   message can put an amount or a name of its own in its log. Plain code can't tell a payment from a question with an
   amount in it, though, nor its obeying a planted cell from its reading the owner (security review, Dec 28), so
   nothing is logged on its word: its reply keeps the expenses (`log`), and the page shows each under it with "Log it",
   a form of the site's behind the same checks as a yes (`/chat/log`). Only that press asks the worker's `chat_log` job
   (`Approvals.ask`: a reply that holds expenses, within 24 hours, once, or again after a try that stopped). The
   worker alone writes them, under
   its log's lock, through `services/logbook.write` like a receipt's rows: each a payment in pesos, its source
   `<turn ID>:<n>`, so it is written once however often the job runs, and its expense kept as `answer`, not
   `receipt`, so corrections and month-end outcomes, which learn from receipts, leave it out. The page lists each
   under its reply (the day, the amount and the line in Fleur's words, the shop and what it was the owner's own, as
   text) with how its writing stands, and once it is in, an Undo (`/chat/undo-log`), which asks an `undo_log` job for
   that write only: `Approvals.ask` refuses one for a write that isn't done or holds a receipt's row, which a day's
   undo on `/changes` covers. The undo is `logbook.undo`, so a row the owner changed since stays theirs. Its words
   never hold the amount, and a log is never a source of its own.
10. **What the owner tells it to remember** (part 4, Dec 28). When their message asks it to remember something, or
   tells it something about themselves to keep in mind, it can keep it (`remember`): up to 3 notes, once a turn,
   each with what it is about and what they said. Plain code checks each against this turn's message alone, on the
   fork and again here: both are words of theirs in it, kept as they wrote them, each note says something the others
   don't, and none holds a code, a password or a long number (`notes.make`, safety promise 14). So no cell, email or
   earlier message can put a word of its own in its memory. As with its log, plain code can't tell a wish from a
   question, so nothing is kept on its word: its reply keeps the notes (`remember`), and the page shows each under it,
   quoting the owner, with "Remember it", a form of the site's behind the same checks as a yes (`/chat/remember`).
   That press, within 24 hours of its reply, makes each note through `notes.make` as an `owner_said` note from the
   chat, its source `<turn ID>:<n>`, so pressing again keeps it once and a note the owner forgot on its memory page is
   never kept again from there (`Notes.add`). The site writes it itself, as the memory page forgets one, with a
   `chat_remember` line in its diary, counts and IDs only. The note is in its records from its next turn, and in its
   memory's search after the next sync. Dreaming leaves these notes alone, as no rule of its own says when two of them
   repeat or clash. A note is never a source of its own in the turn that keeps it.
11. **Any edit a person could make** (Pim, Dec 29: "she can do anything in the sheet just like what a normal human can
   do"). When the owner asks it to change their sheets, it hands in one card a turn (`edit_sheet`, `domain/chat.py`,
   `domain/sheet_edit.py`): up to 10 edits in order, each one of four kinds, on any tab of the budget sheet or the
   planner but its own log: `set` cells (a range of at most 200, each a number, a date as YYYY-MM-DD, a percent, text
   or a formula), `insert_rows` with their values above a row, `delete_rows` (at most 50), and `add_tab` with its
   rows. Each edit is checked on the tab as the edits before it leave it, on the fork and again here: the tab exists
   (or, for a new tab, doesn't), the place is inside it, no cell held back from its (a code or a long number) is
   written over or taken out, and every value passes the rules of a value. Text never holds a link, an email address,
   a code, a password or a number of 9 digits or more, and is sent with a `'` first so Sheets keeps it as text. A
   formula is one line whose functions are all on a list of those that work on the spreadsheet's own cells (`FUNCTIONS`):
   no `IMPORTXML`, `IMPORTRANGE`, `IMAGE`, `HYPERLINK`, `GOOGLEFINANCE` or anything that reaches a page, an image, a
   link or another spreadsheet, and no link or long number in its quoted text. As with a change, nothing is written on
   its word. The chat service reads each tab the card touches again (`services/edit_card.py`), and makes the card only
   if every edit still fits: the edits, each one's cells as the owner sees them now, and a hash of each tab as typed
   (`Seen`), fingerprinted together, one waiting at a time. The page shows it under its reply: each edit in Fleur's
   words, the cells before and after as text, "Yes, make N edits" and "Not now", forms of the site's for that
   fingerprint behind the same checks as a yes (`/chat/edit/approve`, `/chat/edit/decline`). The yes asks the worker's
   `edit` job (`services/edit_apply.py`, through `SheetEditor`, the one writer that may touch any tab but its own). It
   reads each tab again, and writes nothing unless every hash still matches, so a sheet the owner changed after the
   card was made refuses it whole. Then edit by edit, it saves what the edit changes, writes it, reads the tab back
   and keeps what it now holds; an edit that doesn't read back as the card says stops the card there. A card that
   stopped or was applied has Undo (`/chat/edit/undo`, an `undo_edit` job), newest edit first: cells put back only
   where they still hold what the edit left, rows taken out only if they hold exactly that, deleted rows put back
   only if the rows above and below are still theirs, a new tab deleted only if it holds exactly what it was given.
   What the owner changed since is left as they made it, and so is every earlier edit on that tab, as its rows may
   have moved. Undo puts back values and formulas, not formatting, and a formula elsewhere that read deleted rows
   stays as Sheets left it; the card says so before the yes.

Its code (`run_code`, `domain/workings.py`, part 2) is a small Python that plain code reads with `ast` and walks itself,
the same in its fork and here: no import, file, network, class, def or attribute but a few methods of text, lists and
dicts; `cells()` reads only the workbook it was given; numbers are `Decimal`, dicts keep their order and sets are
refused, so the replay gives the same values. Each number carries the cells it was worked out from and the numbers and
dates it typed into it, every one, 0, 1 and 100 included (security review, Dec 28: small numbers put together make any
other), and `show()` refuses one from no cell. A count (`len`) is the cells' only when each thing counted is cells of its
own; counting a cell twice, an empty cell or something it wrote is a number it chose, named as typed. What plain code
can't prove is that its sums mean what it says: a cell cancelled out, as in `c - c`, still counts as a source. That is
why its code is kept with the turn and shown on its diary's run page, and why every number it typed is named under the
reply.

**Its records and its mail** (part 3, Dec 28, `domain/chat_records.py`, `domain/chat_mail.py`,
`services/chat_records.py`). Beside the owner's two files it reads a third, `fleur`: its own records as read-only tabs
the chat service builds from `owner.db` before each turn, so `read_range`, `find_words`, `add_up` and its code work on
them unchanged and every source is still a cell. Memory holds its kept notes, 300 at most: first the five its memory
finds for the owner's message, ranked in its last column, then the newest (`recall`, through the memory module and its
Pinecone cap; a search that can't be made leaves the column empty and is counted). Months and Lines hold the last three
months' standing as its daily run counted it (`Standings`), Coming its last look-ahead (`Looks`). Its log is already
the Fleur tab of the budget sheet. Goals stay in the owner's own tabs, read like any other. A tab with nothing in it is
left out, and the file is capped at 8,000 cells. Every cell passes `notes.shown`, so a code or a long number in a note
never reaches it.

Its mail takes the turn in two parts. When the message needs email, it calls `search_mail` on its own as its first call,
with up to five searches of a few words and the days to look between; it ends its part on the fork, and nothing it
read before it is replayed (a search after any reading is refused, because the second part reads it all again). The
main Sprite writes each Gmail query itself (`chat_mail.gmail_query`): never a draft, spam or trash, its days as Manila's
midnights, and only its words' letters and digits, at most six, never an operator. `MailReader.search` makes one call a
search for at most 10 whole emails, each counted against its day's Composio cap. Plain code screens them as it screens
receipts (`receipts.screen`): an email holding a one-time code, a password reset or a full card or account number is
held back whole and only counted, and the rest are masked, their links cut out and their text cut to 700 characters.
They become the Mail found tab, one email a row: the search, the day, the sender's name (never the address), the
subject, the quote, the order's total and up to eight amounts written beside a currency mark, each found by plain code.
The second part runs on a fresh fork with the same message, the tab added and `search_mail` refused, within what the
first part left of the turn's $0.50. The main Sprite replays its second part's calls on that same workbook, so a
number from an email is a cell of Mail found like any other. Email text is the sender's words: it reaches it only as
quoted cells, and its chat has no tool that writes, sends, approves or keeps a note. The last 10 messages, five turns
of the owner's and its own, go with each turn.

### A practice run

1. The worker cuts the practice set at the cutoff in plain code and hashes the cut copy.
2. It forks the starting rehearsal, saves a checkpoint of the fork and sends the copy.
3. The period is replayed day by day: receipts arrive, the simulated owner answers its questions from the answer key, and
   it logs, asks and looks ahead with the same code as the live worker.
4. Plain code counts the mistakes ([practice-test.md](practice-test.md)). The fork is deleted, also when a step failed.

If a step fails, the run is marked "couldn't finish" with the reason, and nothing from it is used.

## Limits

In one settings file, with a test for each, apart from the readers' own caps, which sit in their files with theirs. First
values, changed only in a PR that says so.

| Limit | First value |
|---|---|
| Steps Fleur may take in one task | 30 answers from Claude |
| Receipts in one task | 20 |
| Its tasks in one daily run (`wake.py`) | 10, so 200 receipts. The rest wait for the next run. A task's file reaches the fork as at most 60 pieces of 8,000 bytes, packed |
| One receipt's text sent to Fleur | 3,000 characters: the first 1,000 and the last 2,000 (`receipts.py`), and the subject's first 200 |
| Memory results in one task | 10 |
| Money for one task | $2. An answer is made shorter to fit what is left. The daily run gives each fork this limit, and counts a task whose spend didn't come back at $2 against the day's $5 |
| Time for one task | 10 minutes, Fly's longest exec in a fork (`sprites.py`), and 9 for Claude inside it, even in the middle of an answer. 20 minutes for a practice task run by hand |
| One chat turn (`services/chat.py`, `domain/chat.py`) | $0.50 and 150 seconds on its fork (`HINDSENT_CHAT_*`), counted against its day's and hour's spend; 30 looks for a fork before it ends as busy. It reads at most 400 cells a range, finds at most 50 cells a search, adds up at most 2,000 cells a range, and has 24 results a turn. Its mail: 5 searches a turn, once, 10 emails a search; its records: 8,000 cells. Its code: 4,000 characters and 150 lines a piece, 300,000 steps, 20,000 items a list,
2,000 characters a text, 40,000 cells read, 20,000 a `cells()` call, powers up to 100 and numbers below 10^15, 20 values
shown. It is shown at most 60 tabs a file, 2,000 rows by 52 columns a tab, 40,000 cells in all, 200 characters a cell. The owner writes at most 500 characters; its words are at most 1,500 with 20 sources. The files read serve the next turns for 10 minutes |
| Length of one conversation, and of one answer | 200,000 and 32,000 tokens |
| Spend on Claude (`services/limits.py`) | $5 a Manila day and $4 in any 60 minutes, counted from the diary's `task` lines across runs and commands; a task starts only while both leave room for its $2. $8 for one practice run. Then it stops as "couldn't finish", its site's `/limits` page says which, and the 8 AM note says so. The values are read again at each check, from one file only root can write, `/etc/fleur/limits.json` (`LiveLimits`), so a change counts from its next call in the run, its chat, its dream, its maps and its site alike, with no restart; what the file leaves out comes from `HINDSENT_LIMITS_*`, then the code. Never a run's settings file. The file is trusted only while root owns it and its folder, neither is open to others' writes, it isn't a link, and it passes the same check as the code's numbers, ceilings included ($20 a day or an hour, 10,000 calls); otherwise every limit is the environment's or the code's, and its `/limits` page says which. Its site and its runs are `sprite`, and the site has no new privileges, so neither can raise a limit. `python -m hindsent.services.limits set NAME VALUE`, as root, writes it whole after the same check. Pim's own limit in the Claude Console holds above them all: $40 a month (Pim, Dec 28) |
| Calls to Composio and to Pinecone in a Manila day (`services/limits.py`) | 300 each, read from the same file as the spend before each call, counted from its trace's `tool_call` lines, each try included. Its daily run's next call at the cap is refused before it is sent: for Composio the run stops as "couldn't finish" with nothing more read or written; for Pinecone it works on without its memory. The worker's calls count in the day too, but it isn't stopped by them, as it only does what the owner asked, an undo included |
| The pause (`pauses` in owner.db) | One switch, on its site's `/limits` page or `python -m hindsent.services.limits pause`. Its daily run reads it before anything else and again before each step and each task: paused, it takes no lease, reads no mail, calls no service and spends nothing, and the 8 AM note still goes, saying it is paused. The worker still does what the owner asks |
| Tries for a failed outside call | 3, with a growing wait, and never after a refusal. For Claude, only when it was too busy to start, because anything later may have been paid for |
| Calls to Composio in one job | 500. The one-off load of a practice set into the demo Gmail names its own in its settings file: 600 for set A, whose load and read-back took 504 |
| Calls to Pinecone in one job | 200 |
| One write to its tab (`mail.py`) | 200 rows, of 8 cells, 200 characters at most in a cell. It starts only with two calls left, to read it back. Its tab: 20,000 rows, read whole or not at all |
| Its tab's look (`mail.py`, `services/logbook.py`) | One read of its sizes and formats, rows 1 and 2 only and no value; at most 13 calls to set what it lacks, started only with one more left to read it back. Its tab only, and only the parts in `logbook.LOOK` |
| Notes in memory | 2,000. A dream retires its own old lessons past 1,800, never the owner's notes |
| The owner's corrections (`corrections.py`) | 50 rows noted in a run, the rest the next run; 10 budget line changes at once, more is a new plan with no note; 3 of its questions about corrections waiting, and one a shop or line; 3 notes given with one receipt; a reason of 100 characters |
| A dream (`dreaming.py`) | One task a night, of at most 80 notes (40 new, 5 beside each, 10 that may be old) and $0.50, within the day's $5. Groups of at most 10 notes, 40 repeats and 40 clashes an answer |
| Its own follow-ups (`schedule.py`) | 1 a day (Pim, Dec 27): one booked in a day, one due on a day and one run in a day, each at the daily run on its day. A `before` question before the entry's first day, an `after` one within 14 days after its last; one of each for an entry, ever |
| Unasked notifications | The 8 AM note, and one nudge after the quiet days, once a quiet stretch |
| The 8 AM note (`fleur.py`, `brief.py`, `push.py`) | Once a Manila day, 300 characters, 3 costs coming named and 5 questions, 4,000 characters of fixed fields in `briefs`; 5 phones, Apple's push service only, a push kept 4 hours and signed for 12, and a sign-up of at most 4,096 bytes |
| Its look-ahead in the daily run | One task a run, within the day's spend |
| One read of the owner's sheets (`mail.py`, `reach_out.py`) | 60 tabs a spreadsheet, 20 in one call; two calls a sheet a day when it has 20 tabs or fewer |
| Cells in one proposal | 50, each one cell of the plan tab, at most 80 characters before and 11 after; 20,000 characters of JSON |
| A yes (`proposal.py`, `services/apply.py`) | 24 hours and once; one proposal waiting at a time; 20 cells read back in one call |
| The worker (`services/worker.py`) | A look every 5 seconds, 5 jobs a look, one job at a time; one job waiting or running for one change or one day; a keep-awake lease of 10 minutes while a job runs |
| A day's undo from its site | The last 7 Manila days, and only a day with rows still its own |
| Its map of the sheet (`sheetmap.py`) | Shown: 20 tabs, 500 rows and columns A to Z a tab, 8,000 cells in all, 80 characters a cell; a tab cut says so. Handed in: 100 lines, 4 cells added up for a line's month or for the pay, ₱10,000,000 a month for a line. One task, counted in the day's spend |
| Its map of the planner (`plannermap.py`) | Shown: 20 tabs, 2,000 rows and columns A to Z a tab, 8,000 cells in all, 80 characters a cell. Handed in: 60 months and 10 lists, 3 entry columns a list; a week of 5 to 7 columns, a 1st within 8 rows of its heading and 25 rows from one week to the next. One task, counted in the day's spend |
| One look-ahead (`lookahead.py`) | 60 entries, 400 past expenses, 30 named for one entry, 200 characters of an entry and 60 of a shop or what was bought |
| One open question (`ask.py`) | 300 characters of the question; 20 rows in a result, 62 days in a range, a year back; 12 results and 8 facts in one answer |
| One month's standing (`standing.py`) | 20,000 rows of its tab, read whole or not at all; any row it can't read makes the month unsure |
| How a month ended (`outcomes.py`) | Settled once, by the first run on or after the 3rd of the month after; 12 months a run, the oldest first; 500 links of a kind a line, the rest counted; any row of its tab it can't read leaves the month for the next run |
| Its weekly self-review (`review.py`) | Once a week, the week before; 50,000 trace lines and 2,000 corrections read, a week with more lines kept as `couldnt_finish` with no issue; 20 issues a week and 100 links an issue, the rest counted; three failures of a call, two of anything else; an answered issue not raised again for four weeks |
| One afford question (`afford.py`) | 300 characters of the question and 40 of the price; a purchase this month or one of the next two |
| Live demos by visitors | 1 at a time. Limits per visitor, per day and in dollars are set in Phase 9 |

## Its public copy

The link in its public post (Pim, Jan 1) opens its own site, read-only, at `/try/` on the public site: its chat page
as its site draws it, opening with its latest morning note, and seven questions it really answered in its chat on the
demo account (invented data). A visitor picks one, sees its step lines one after another, then its reply as its chat
showed it: "Worked for", its words, where each number came from, and its card, whose buttons show the line its site
showed then. Its sessions at the side are its latest five days, each opening with that day's 8 AM note and then that
day's real chats, with a + that starts a new chat (Pim, Jan 1). What's coming, its questions and what it remembers are
open to read, and a button there that would change something ("Nothing to add", "Forget", settling a clash) opens the
waitlist. It calls no model, and nothing a visitor types reaches it: a question of their own gets a fixed line and the
waitlist. Its other records, which read the owner's sheets, open the waitlist too.

- **Drawn by its own site's code.** `services/public_copy.py` calls `owner.py`'s own parts (its frame, sessions, note,
  reply, steps and cards) on a record, then points its design files at `/try/`, its days at `/try/day/<date>/`, its
  open pages at `/try/coming/`, `/try/checkins/` and `/try/memory/`, and its other records at the waitlist. It turns
  an open page's forms into buttons that open the waitlist, and refuses a page that keeps a form or a link to its own
  site.
- **Two steps, so `public` never opens `owner.db`.** `record` runs on the main Sprite as `sprite`, reads `owner.db`
  read-only and keeps the latest notes, the turns in `TURNS` (offered to replay) and `SHOWN` (more of those days'
  chats, shown in their day; greetings, tests and questions its chat couldn't yet act on are left out), and its three
  open pages as its site draws them, with each note's ID swapped for one of the page alone. It drops each reply's
  `sheets`, so no link to a sheet is made, and refuses a record holding a link, an email address, a long number or a
  sheet's ID. `make` draws the pages into a folder. The copy in the repo (`frontend/public/try/`, from
  `backend/tests/try_demo_2027-01-01.json`) is built into the site, and a test fails if it differs; each morning, the
  main Sprite makes it again into `/srv/fleur-public/copies/current`, which `public` serves in its place
  (`HINDSENT_PUBLIC_COPY`), so its notes and pages stay true for judges on the days after.
- **Dates by name.** Each note and day is named by its date ("Fri, Jan 1, 8:00 AM"), never Today or Yesterday, since
  the copy is read for days.
- **The waitlist.** `POST /api/v1/waitlist` takes JSON from its own page only (`Sec-Fetch-Site`), an email and a field
  no person sees; a program that fills it gets the same yes and nothing is kept. An email is kept once, in lower case,
  with its time, in `waitlist.db` (`infrastructure/db/waitlist.py`, made by its own table's definition, since `public`
  may not load the migrations). The answer is the same for an email it has and one it hasn't. Tries are counted in
  memory only, five an hour from one address and 300 from everyone, and the list holds at most 5,000; past either the
  dialog says so. Emails are never logged. Pim reads and trims the list with `python -m hindsent.services.waitlist` on
  the main Sprite, and invites people by hand: nothing is sent to anyone.

## What the browser may do

`pages.py` sends these with every answer: only our own files run, no page of ours sits in a frame, and nothing is loaded from or sent to another
site. Next puts small scripts inside each page, so each is allowed by its hash, worked out when the service starts. So restart it after every build, or the new page's scripts are refused. Fleur's drawing
carries its own styles, so inline styles are allowed and inline scripts aren't. The `owner` service will allow one frame: our add-on's.

What is open lives in the address (`?month=`, `?line=`, `?item=`), so Back works. Text from an email or a cell is text in the page, never HTML, and links in it aren't clickable.

## Signing in

- `owner` sits on its own private Fly address. Fly checks the visitor before the request arrives (tested Dec 26).
- Every request that changes something must also come from our own page (safety promise 17). The push sign-up needs
  the site's own `Origin`, `Sec-Fetch-Site: same-origin` and a JSON body, which a form on another site can't send
  without asking first. The memory page's forms, the first plain forms, and the questions page's since, need the site's own `Origin`,
  `Sec-Fetch-Site: same-origin` when the browser sends it, a form body of at most 512 bytes with exactly the fields
  the form has, and a one-time form token (`FormTokens`): 32 random bytes made with each page, kept only as a hash,
  good once and for an hour, at most 100 waiting. Anything else changes nothing and is refused in plain words. The
  memory pages send `Referrer-Policy: same-origin`, because a browser sends `Origin: null` for a form on a page that
  sends no referrer (tried in Chromium on Dec 27), and their policy allows forms that post only to the site and scripts
  from its site's own files only (`script-src 'self'`), never one written into a page. There are two, both Pim's asks on
  Dec 28: `owner_files/site.js` on every page folds its side column away and keeps the one word "folded" in the
  browser's storage while it is folded, and `owner_files/chat.js` in its chat presses the form's own Send on Enter and
  lets Shift+Enter start a new line, and under each of its replies its Copy (Pim, Dec 29) puts that reply's own words on
  the clipboard when pressed, and is shown only where the browser can copy. Since Dec 29 it also sends the message box's
  own form, with its own token, and looks at `/chat` again while it answers, so the page never reloads: those two
  addresses on its own site are all it fetches, which its chat's policy alone allows (`connect-src 'self'`); the page
  it gets back is read as a document and never run, and your message is shown as text. site.js sends and fetches
  nothing, and neither reads the clipboard (`test_site_column.py`).
  Its site serves only fixed files as scripts, each `nosniff`, and every answer that carries the owner's data is HTML
  or JSON. Its pages load styles, pictures and fonts from its own site only (`font-src 'self'`, added Dec 28 for
  design E's two fonts, served from `owner_files/fonts/`). Jobs and approvals will use the same check.
- Only our own add-on may show the owner's page inside a frame, and no other website can read the 8 AM note: the note
  carries no CORS header, so only a page on Fleur's own address, or the add-on once the owner allows it, can read it
  (spike 5). The add-on's ID comes from a public key in its settings file, so anyone can load a copy with the same ID:
  the ID keeps other websites out, not other people. Fly's sign-in is still the gate. The add-on only reads, with
  `GET`: in its side panel a yes is given on its page in the frame, and a form there sends the site's own `Origin`
  and `Sec-Fetch-Site: same-origin` (Chromium, Dec 27), so it meets the same check. Its other pages refuse every
  frame, so `/panel` links to them in a tab.
- The iPhone web app is the owner site itself, added to the Home Screen. Fly's sign-in carried over from Safari when
  it was added (spike 8, tested Dec 27). Its helper (service worker) only shows notes: it has no fetch handler, so it
  keeps no page and no data, and every answer of its site says `Cache-Control: no-store` and sets no cookie, apart
  from its design files: its styles, fonts, drawing and scripts, which hold nothing of the owner's, are named by each
  page at a version of their own (`?v=`, the first 16 hex of their SHA-256) and kept by the browser at that address
  for a year (`private, max-age=31536000, immutable`, `owner.KEPT`), so a page loads only itself from Virginia (Pim,
  Dec 28: "everything is taking some time to load"). The helper, the manifest and the icons are never kept. The page's
  script uses no storage; on a wide screen, its pages' own keeps one word while its column is folded (above). What stays on the phone is the page while it is shown, the helper, the push address iOS holds
  for the notes and the last note on the lock screen (`test_iphone.py`, `tests/iphone.test.mjs`). Turning notifications
  off on its page deletes the push address on its Sprite first, so no note can go to it, then on the phone. Turning them
  off in iOS's Settings does the same the next time its page is opened, since Apple may keep accepting notes for that phone.
  A tap on a note opens the page it is about (`brief.tap`): only a path of its own site, checked by the sender and
  again by the helper.
- There is one owner, by Pim's choice on Dec 27 (build plan, open decision 2): a second person is dropped. Should that
  change, it needs real accounts first, and this page has to change too.

## Hosting consumers (design, Dec 29; built after the contest)

Open decision 10 chose one main and one rehearsal Sprite for each owner. This is how, from what Fly's docs say on
Dec 29 (`sprites-2/scoped-tokens.mdx`, `sprites-2/spend-limits.mdx`, `concepts/connectors.mdx`). Nothing here is
built yet; *to check* marks what wasn't tried.

**Each owner's pair.** `fleur-o-<id>-main`, labelled `fo-<id>-main`, and `fleur-o-<id>-rehearsal`, labelled
`fo-rehearsal`, made from a template rehearsal that holds code and no data. The rehearsal's egress policy allows
Claude's connector only, as today. Each Sprite gets a spend limit (`PUT /sprites/<name>` with `spend_limit`), so one
owner's Sprites stop at their own cap and never run up another's, beside Fleur's own limits on Claude, calls and the pause.

**Each owner's connectors, each allowed only to `fo-<id>-main`.** The rule is the one the demo keeps: no connector
that holds one owner's data is usable by another owner's Sprite. That decides how each service is split:

| Service | Split by | Why |
|---|---|---|
| Fleur's inbox (AgentMail) | An inbox and a key for that inbox alone, per owner, as `fleur-demo` has (setup.md) | The key refuses any other inbox. AgentMail's free plan has three inboxes, so consumers need a paid plan (*cost to measure*) |
| Sheets (Composio) | A Composio project, with its own key, per owner (*to check* that projects keep keys apart) | Composio names the owner's account in the request's body (`connected_account_id`, `mail.py`), and Fly's list can limit only paths, so one shared key would let one owner's Sprite name another's account |
| Memory (Pinecone) | An index per owner, named in the connector's allowed paths, as `fleur-notes` is | The index is in the path, so Fly's list can hold it; a namespace is in the body, so it can't. Pinecone's Starter plan caps the number of indexes (*cost to measure*) |
| The key to Fleur's records (secret store) | One secret per owner, with a token for that secret alone | Deleting the secret makes every copy of that owner's records unreadable, checkpoints included |
| Claude | One connector for every rehearsal, `fo-rehearsal` | A rehearsal holds only a task's slice. What each owner spends is counted in Fleur's diary and capped by the spend limit |

**Sign-up is plain code, run by Pim at first.** Setting a spend limit and making connectors need a token with full
access to the organization, which must never sit inside a Sprite. So the first owners are set up by a script on Pim's
own computer, with the dashboard token, one owner at a time:
1. The Sprites.
2. Their labels and spend limits.
3. The owner's inbox, its key and its connector.
4. Their Composio project and connector.
5. Their Pinecone index and connector.
6. Their secret and connector.
7. The automations at 7:00 and 8:00.

The owner then signs in to Fly's site for their own Fleur, sets their Gmail filter, and picks their sheets. A
sign-up page that does this unattended waits until it can run off Fly's Sprites with a token that may only make
`fleur-o-` Sprites (a child token with `name_prefix` and `max_sprites`). Whether such a token can also set a spend
limit and make connectors is *to check*.

**Leaving deletes everything:** both Sprites with their checkpoints (*to check* that deleting a Sprite deletes its
checkpoints), each of the owner's connectors, their inbox, index, Composio project and secret. Deleting the secret first
means anything missed is noise.

**Updates** go to every owner's pair from a new template rehearsal and a deploy script that runs on each main Sprite
in turn, stopping at the first that fails its checks.

## What is still open

From the build plan's Phase 1 spikes: the add-on's 8 AM note fetched while the Sprite is fully asleep (spike 5's last
check, Monday 8:00), and how long Fly's sign-in lasts inside the iPhone's Home Screen app (spike 8). The other spikes
are done.
