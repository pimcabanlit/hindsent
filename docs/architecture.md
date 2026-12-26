# Architecture

How the parts fit together, precisely enough to build from. What the product does is in [build-plan.md](build-plan.md), the
test in [history-test.md](history-test.md), and the safety rules in [safety.md](safety.md). Written on Dec 26, 2026, before any
code. **A line marked (spike) depends on something not yet tried on a real Sprite;** the spike log has the question.

## The parts

```mermaid
flowchart LR
  G[Demo Gmail]
  C[Composio]
  B[Box attic]
  A[Claude]
  subgraph main["Main Sprite, label ct-main: remembers"]
    O["owner service<br/>private address"]
    P["public service<br/>public address"]
    W["worker<br/>test, apply, undo, wake-ups"]
    OD[(owner.db)]
    PD[(practice.db)]
  end
  subgraph fork["Rehearsal fork, label ct-rehearsal: thrown away"]
    R["rehearsal service<br/>Fleur works here"]
  end
  Judge((Judge)) --> P
  Owner((Owner)) --> O
  O --> OD
  P --> PD
  W --> OD
  W --> PD
  W -- mail connector --> C --> G
  W -- Box connector --> B
  W -- cut copy, then regrets --> R
  R -- Claude connector --> A
```

| Sprite | Holds | Never holds |
|---|---|---|
| **Main** (`ct-main`) | Both databases, the site, the worker, the hourly automation | A Claude connector, a Fly token |
| **Starting rehearsal** (`ct-rehearsal`) | The rehearsal code, all outside traffic denied | Any mail, any token, any automation |
| **Fork** (`ct-rehearsal`, copied from the starting one) | One cut copy while a run lasts | Mail after the cutoff, an answer key, a mail connector, a Fly token |

Three Sprites is the Free plan's limit, so there is one fork at a time.

## Services

| Service | Address | Does | Can't |
|---|---|---|---|
| `public` | Public, once Pim allows it | The story, results, live runs on the practice mailbox, Fleur's current mood | Open `owner.db`, load the mail module, accept an owner action |
| `owner` | Private: Fly's sign-in lets in only the organization's admin | Review, approve, undo, diary, memory, the pause switch, and the narrow view for the Chrome panel | Call Composio or Claude. It writes a job, and the worker does the work |
| `worker` | None | Runs jobs one at a time: copy, test, apply, undo, wake-up | Take a request from outside |
| `rehearsal` | Private network only, from `ct-main` | Takes a cut copy, lets Fleur work, returns rules | Call the main Sprite, or anything but Claude's connector |

**The main Sprite always makes the call.** The rehearsal answers and never starts a conversation. What it returns is treated as
untrusted: the main Sprite checks the rules again before using them.

**`public` has no network of its own** (spike 11, tested Dec 26). On a Sprite, any program can reach that Sprite's connectors, so
leaving the mail module out of `public` would stop only our own code, not someone who breaks into it. So systemd listens on the
public port and hands the connection to `public`, which runs as its own user with `PrivateNetwork`, `ProtectHome`,
`NoNewPrivileges`, no capabilities and no sight of Fly's socket in `/.sprite`. It can answer a visitor and read `practice.db`, and it can't call out to
anything. A visitor's live run is a row in a table that the worker picks up.

## Code layout

```
backend/
  hindsent/
    core/         settings, time, hashing, errors. Imports nothing below
    domain/       plain code, no network and no database
      mailbox.py    message shapes
      cutcopy.py    makes a cut copy
      codes.py      finds one-time codes and password resets
      threads.py    which messages belong to one conversation
      numbers.py    finds reference numbers and dates in a text
      rules.py      the rules format, its checks and its runner
      periods.py    the cutoffs and the 90-day window
      regrets.py    signs of a need, the count and the verdict
      baselines.py  the simple rule and the 90-day look-back
      plan.py       a plan and its fingerprint
      fleur.py      Fleur's lines and moods, as templates
    infrastructure/
      mail.py       the only code that calls Composio
      mail_shape.py turns Gmail's shape of a message into ours. It calls nothing
      model.py      the only code that calls Claude
      attic.py      the only code that calls Box
      sprites.py    the only code that creates, forks, restores or deletes a Sprite
      db/           one folder for each database: its tables, migrations and repository classes
    services/
      public.py  owner.py  worker.py  rehearsal.py
      pages.py   hands out the built pages, with the browser rules below
      load_practice.py  a command that loads a practice mailbox, without its answers
  practice/       writes the practice mailboxes and checks them
  tests/
frontend/         Next.js, built to plain files that `public` and `owner` serve
extension/        the Chrome add-on: a settings file, one page and one button
```

- Inner folders never import outer ones, and a test checks it. The same test proves that `public.py` and `rehearsal.py`
  can't reach `mail.py`, `attic.py` or `sprites.py`, even indirectly.
- `mail.py`, `model.py`, `attic.py` and `sprites.py` each have a recorded version for tests. **The whole app runs without any
  account.**
- `mail.py` comes as three classes, so a job gets only the powers it needs, and a test checks who uses which. `MailReader` reads and
  puts back: the wake-up gets this one. `MailApplier` adds trash and archive, for `apply.py`. `DemoLoader` adds invented mail, for
  `load_demo.py`. Each one first checks that the connected mailbox is the one in the settings.
- The rehearsal Sprite gets only `core`, `domain`, `model.py` and `rehearsal.py`.

## Data

Two SQLite files, so that a mistake in the public site can't show mail.

| File | Tables |
|---|---|
| **`owner.db`** | `messages`, `copies`, `plans`, `plan_items`, `approvals`, `changes`, `regrets`, `lessons`, `corrections`, `goal`, `diary`, `jobs`, `attic_items` |
| **`practice.db`** | `mailboxes`, `messages`, `runs`, `run_steps`, `rule_sets`, `results`, `visitor_limits`, `public_status` |

- A table is added by the task that first uses it. So far: `mailboxes` and `messages` in `practice.db`. `public` opens that file
  read-only, and SQLite itself refuses a change.
- `public_status` is how a judge sees Fleur living: the mood, the next wake-up and the last diary lines, written by the worker
  as a template name and numbers. It never holds a subject, a sender or an address.
- Access is through the repository classes, with parameters, never by building SQL from text. Changes to tables go through
  Alembic.
- Everything sent to a page is a response shape of its own, never a database row.

## The plan

What the owner approves is an exact list, not the rules that made it.

```json
{
  "plan_id": "p_01",
  "made_at": "2026-12-28T09:00:00+08:00",
  "rules_hash": "sha256:...",
  "copy_hash": "sha256:...",
  "action": "trash",
  "items": [{ "message_id": "18f...", "rule_id": "old-promos" }]
}
```

- **Fingerprint:** SHA-256 of the plan as JSON, with sorted keys, items sorted by `message_id` and no spaces.
- **Approval** stores the fingerprint, the time and the number of messages the owner was shown. It lasts 24 hours and works once.
- Changing anything makes a new plan with a new fingerprint, so the old approval no longer fits.
- The worker works the fingerprint out again right before it acts. If it doesn't match, nothing is applied.
- `trash` or `archive`. There is no third action.

## Reading a mailbox

- **All of it, or an error.** Composio leaves out a message it couldn't load and doesn't say so. So we list the IDs first, then check
  that each one arrived, and read a few missing ones singly. If any is still missing, the run stops.
- **A broken message is set aside, never guessed at.** Anyone can send one, so it must not stop the rest. The copy lists its ID as
  unreadable: nothing is ever planned for it, and the owner is told. If more than one in ten (and more than ten) can't be read, the
  fault is probably ours, and the run stops.
- **A change counts only once it is read back.** Composio says "accepted" even for a message that doesn't exist (tested Dec 26).
- **Putting back** touches only a message that is still in Trash, so it never overrides what the owner did since. Labels go on
  first and the message leaves Trash last, so a run that crashed halfway can be finished. Gmail takes a message out of Trash as
  soon as it gets the Inbox label, and trashing removes that label (tested Dec 26). A label the owner deleted is reported as lost.
- **A big change starts only if the calls left cover reading it all back.**
- Composio answers 200 for a Gmail error and puts the real code inside. A refusal is never tried again. "Too fast" waits as long as
  we are told, up to a minute each time, and stops after three tries.
- After silence, a later refusal says "may or may not have happened", because the first try may have worked. Whoever applies a plan
  reads the mailbox again after any error.
- Adding a message is never tried again after silence, because it might add it twice.
- **The text is what Gmail shows the owner.** When a message comes both as plain text and as a web page, we take the words of the web page, without
  the ones it hides. An email attached to it isn't part of it. Trash, Spam and drafts are left out.
- **The sender is the one address in the From line.** With none or several, the message is unreadable.
- **An answer is believed** only when Gmail put both messages in one thread, or we added both. A stranger can claim to answer anything.
  An answer to an added message that is in Trash, or older than the copy, loses that link.

## The main flows

### A learning run

1. The worker cuts the copy in plain code and hashes it.
2. It forks the starting rehearsal, saves a checkpoint of the fork and sends the copy. The checkpoint must be the fork's own: it
   can't be reset to one of the starting Sprite's. All of this takes about four seconds (spike 6).
3. Fleur works: up to 30 steps with four read-only tools (`summary`, `search`, `read_message`, `try_rules`) and one to hand in its
   rules. Each result is capped, and email arrives as quoted data.
4. The worker checks the rules, runs them and counts regrets.
5. It restores the checkpoint, sends the copy with the regrets, and Fleur tries again.
6. At the next cutoff, it restores and sends the next copy. After the third, it freezes the rules and deletes the fork, also when a
   step failed.

If a step fails, the run is marked "couldn't finish" with the reason, and no rules from it can be used.

### Approve, apply, undo

1. The present check runs the frozen rules on a copy of today's inbox. The owner reviews, corrects and approves.
2. **Before touching a message,** the worker saves its labels in `changes`, and its copy in the attic.
3. It reads the message again. If the owner has starred, labelled or answered it since the plan was made, it leaves it alone and
   says so. So it may do less than was approved, never more.
4. It acts in batches of up to 100, then reads each message back. Only then is a change marked done.
5. **Undo** walks `changes` backwards and puts every saved label back. It works after a crash halfway, and running it twice changes
   nothing more. The page shows the date Gmail empties its Trash.

Each row in `changes` moves `planned` → `sent` → `done`, or `undone`. After a crash, every row still at `sent` is read from
Gmail before anything else happens.

### The hourly wake-up

1. The automation starts the job. If another job holds the lock, or the owner has pressed pause, it writes one diary line and ends.
2. It reads mail since the last message it handled, with an hour's overlap. A message already seen is skipped.
3. It compares the new mail with what was trashed in the last 30 days, using the same signs as the history test.
4. A **strong** sign: put the message back, add the label "Put back by Fleur", record the regret and tell the owner. A **weak** sign:
   a line in the diary and on the page, and nothing moves.
5. If there is enough to clear, it prepares a plan and asks once. It never applies one.
6. It writes the diary, updates `public_status` and lets the Sprite sleep.

The job is given a mail client that can read, make a label and put mail back, and nothing else. A test fails if the wake-up can load the code
that trashes, which also asks for a matching approval.

## Limits

All in one settings file, with a test for each.

| Limit | First value |
|---|---|
| Steps Fleur may take in one try | 30 |
| One tool result | 50 messages, 20,000 characters |
| One message body sent to Fleur | 4,000 characters |
| Money for one try | $2. An answer is made shorter to fit what is left |
| Time for one try | 20 minutes, even in the middle of an answer |
| Length of one conversation, and of one answer | 200,000 and 32,000 tokens |
| Spend on one full learning run | $8, then it stops as "couldn't finish" |
| Tries for a failed outside call | 3, with a growing wait, and never after a refusal. For Claude, only when it was too busy to start, because anything later may have been paid for |
| Calls to the mail service in one job | 3,000 |
| Messages in one copy | 20,000 |
| Messages in one plan | 2,000 |
| Unasked notes to the owner | 1 a day, except for a message put back |
| Live runs by visitors | 1 at a time. Limits per visitor, per day and in dollars are set in Phase 6 |

## What the browser may do

`pages.py` sends these with every answer: only our own files run, no page of ours sits in a frame, and nothing is loaded from or sent to another
site. Next puts small scripts inside each page, so each is allowed by its hash, worked out when the service starts. So restart it after every build, or the new page's scripts are refused. Fleur's drawing
carries its own styles, so inline styles are allowed and inline scripts aren't. The `owner` service will allow one frame: our add-on's.

What is open lives in the address (`?category=`, `?page=`, `?message=`), so Back works. An email is text in the page, never HTML,
and links in it aren't clickable.

## Signing in

- `owner` sits on its own private Fly address. Fly checks the visitor before the request arrives (tested Dec 26).
- Every request that changes something must also come from our own page: the worker's jobs are created only by a `POST` with a
  matching origin and a one-time form token.
- Only our own add-on may show the owner's page inside a frame (spike 10).
- There is one owner. Before a second person uses Hindsent it needs real accounts, and this page has to change first.

## What is still open

| Question | Spike |
|---|---|
| Does the hourly wake-up finish and let the Sprite sleep? | 5 |
| Does the owner's page work in Chrome's side panel? | 10 |
