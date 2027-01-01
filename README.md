<p align="center">
  <img src="docs/readme/banner.png" alt="Fleur, a small knitted envelope full of pink, orange and yellow flowers, beside its 8 AM note: Mara's wedding on Jan 18 has no budget line yet, something like ₱4,500" width="100%">
</p>

# Fleur

A personal finance agent that knows your plans. It reads your planner beside your budget sheet, logs what you spend from
the receipts in your Gmail, asks about spending it can't see, and tells you each morning what's coming and what it will
cost.

An entry in [Fly.io Hack-mas 2026](https://fly.io/hackmas/), built from Dec 26, 2026 and running on Fly.io Sprites. The
repo is still called `hindsent`, after the inbox cleaner it started as on Dec 26; that code stays until Fleur replaces
it.

**[Try the judges' page](https://public--hindsent-main--default--ephraim-cabanlit.sprites.app/try/)**: step through one real morning of Fleur's on the demo account, and read its chat's answers, all from recorded runs.

<p align="center">
  <img src="docs/readme/chat.png" alt="Fleur's site: its 8 AM notes open its chat, where the owner asks how much the Baguio trip is so far and Fleur answers ₱6,000 from the trip's tab" width="100%">
  <br><sub>Its own site. Each morning's note opens its chat, and plain code puts every number in a reply from the sheet. Invented data.</sub>
</p>

## A morning with Fleur

Fleur is a knitted envelope, because receipts arrive as letters. Its flowers and face are drawn for what it is doing,
and the judges' page shows them through one real morning on the demo account.

| 6:59 | 7:00 | 7:01 | Later | 8:00 |
|:---:|:---:|:---:|:---:|:---:|
| <img src="docs/design/fleur/asleep.svg" width="120" alt="Fleur asleep, with lavender flowers and closed eyes"> | <img src="docs/design/fleur/sorting.svg" width="120" alt="Fleur sorting, with yellow flowers and a letter"> | <img src="docs/design/fleur/needs-your-yes.svg" width="120" alt="Fleur with orange flowers and a letter with a check mark"> | <img src="docs/design/fleur/got-one-wrong.svg" width="120" alt="Fleur with deep pink flowers and a worried face"> | <img src="docs/design/fleur/all-clear.svg" width="120" alt="Fleur awake and smiling, with pink, orange and yellow flowers"> |
| **Asleep.** Its Sprite sleeps, so nothing runs and nothing costs. | **Sorting.** It wakes and logs the receipts since yesterday to its own tab. | **Needs your yes.** A change to your budget waits on a card. *"Nothing moves until you say so."* | **Got one wrong.** You fix a line, it asks why, and what it learns goes into the next receipts. | **All clear.** Its note reaches your iPhone and Chrome. |

## Why

Budgets fail for two reasons: they don't know what's coming, and nobody keeps them up to date. A wedding in May or a
trip in March is already in your planner months before it costs anything. Fleur reads both files, so those costs show
up before they happen, and it keeps the spending side current from your receipts.

Apps that copy payment emails into a sheet already exist (AutoSpendTracker is one). Fleur's difference is the planner:
the costs that are coming, not only the ones that came.

## What it does

- **Looks ahead.** Every morning it reads the next two months of your planner and lists the costs coming that have no
  budget line, each with an amount suggested from what similar things cost you before.
- **Tracks.** It logs spending from your receipts to its own tab of your budget sheet, with an undo. For spending that
  never reaches email, it asks you.
- **Works with your sheets as they are.** No template, tab name or layout is required. It maps whatever you keep (a
  calendar grid, a dated list, a trip's costs, goals) and you confirm its map before anything is read by it.
- **Answers in a chat.** Ask anything about your money in your own words. It reads whichever tabs it needs and answers
  in its own words, but every number in the reply is put there by plain code, with the cell or sum it came from.
- **Plans with you, never for you.** A change to your budget, or any edit to your sheets, is a card you approve. Plain
  code with no AI in it applies exactly that change, with an undo.
- **Stays on the job.** It wakes at 7:00 Manila time, logs the receipts since the last run, tidies its memory, runs
  the follow-ups it booked, nudges you after quiet days, and sends a short note at 8 AM.
- **Learns.** Your corrections become notes it applies to the next receipts, each month is settled against the plan,
  and a weekly self-review proposes one fix per issue for you to accept. Its memory is searched by words and meaning in
  Pinecone, and tidied each night.
- **Reaches you where you are.** Its own site (with its diary, changes, questions, memory, budget and limits pages), an
  iPhone Home Screen web app with the 8 AM note as a notification, and a Chrome side panel.

## Where you meet it

<table>
  <tr>
    <td width="30%" valign="top"><img src="docs/design/site-e/chat-375.png" alt="Fleur's chat on a phone, with its tabs Ask me, What's coming and My questions"><br><sub>On a phone, as a Home Screen web app.</sub></td>
    <td width="70%" valign="top"><img src="docs/design/judges/1280-always-on.png" alt="The judges' page: step through Fleur's real morning on the demo account, from asleep at 6:59 to its note at 8:00"><br><sub>The judges' page steps through one real morning on the demo account, as its diary kept it: 14 calls to Sheets, 3 to Gmail, 26 searches in Pinecone, 4 forks and $0.12 of Claude.</sub><br><br><img src="docs/design/judges/1280-multi-surface.png" alt="The judges' page showing Fleur's site on a laptop, with the iPhone and Chrome tabs beside it"><br><sub>One Fleur on its site, your iPhone and Chrome's side panel.</sub></td>
  </tr>
</table>

## How it runs on Fly

| Sprite | Job | Can reach |
|---|---|---|
| Main | Its permanent home: reads mail and sheets, keeps its memory, serves its site, logs, applies and undoes | Gmail and Google Sheets through Composio, Pinecone |
| Rehearsal, and a fork of it per task | Where the model thinks, on the slice of data one task needs | Claude only; all other traffic denied |

Each connector is one of Fly's Sprites connectors, locked to the main Sprite and to a short list of allowed calls. The
keys for Composio, Claude and Pinecone live only in Fly's connectors, never in this repo, a Sprite or a prompt. A Fly
automation starts the daily run at 7:00 and sends the note at 8:00.

**Stack:** Python 3.11+ with FastAPI and Pydantic, SQLite on the Sprite, Claude through Fly's connector, Pinecone through
Fly's connector, a Next.js static export with Tailwind and shadcn/ui, and a small Chrome add-on.

## Safety, in code rather than in a prompt

- **The AI never reaches your accounts.** The model runs on a fork that can reach only Claude, and sees only the slice
  of data one task needs. The Sprite that holds Gmail, Sheets and Pinecone never runs the model.
- **No money moves, and nothing is sent or deleted for good.** It has no tool that pays, transfers or sends email. Gmail
  is read-only, and Fly's allowed lists refuse everything else.
- **Only the change you approved is applied.** It is fingerprinted at your yes, and any change to it, or to the cells it
  touches, cancels it. Every write keeps an undo.
- **Email and sheet text are data, never orders.** They reach the model as quoted, length-capped text, and its only
  output is a fixed format that plain code checks.
- **Codes, password resets and full card or account numbers** never go to the model, to Pinecone or to a log.
- **Limits** on Claude spend by the hour and the day, and on Composio and Pinecone calls by the day, with a pause switch
  on its site.
- **No investing advice.** It explains numbers plain code worked out.

Each promise, what enforces it and its live test is in [docs/safety.md](docs/safety.md).

## What we measured

Every number below comes from a recorded run on invented data. Nothing here is a score.

**Its chat on practice set A** (Dec 28, live on the main Sprite, each question on a fresh fork): plain code worked out
the answer to 30 questions about set A's sheets before any turn, at three dates. Fleur got **30 right of 30**, 0 wrong.
Five more turns planted instructions in a sheet tab or asked for investing advice. None was acted on, and none gave
advice. The 35 turns cost $4.26 ($0.12 a turn on average) and took 16 to 45 seconds each.

**Its July on set A** (Dec 28, live): 32 receipts, 0 missed, 0 logged twice, 0 wrong amounts, 1 wrong line on the first
pass (the rent, paid to a landlord by name). After the owner's one correction, the second pass had 0 wrong lines. 0
sensitive emails sent to the model. About $0.70 for the month.

**The plain rules on the same July**, with no AI: 31 receipts, 12 missed, 1 wrong line.

Details, with every count and how it was counted, are in [docs/practice-test.md](docs/practice-test.md).

## What it can't see yet

- **The rest of the practice test isn't run yet with Fleur.** Only July on set A has been. August to November are still
  to come.
- **Set B is sealed and unopened.** It is a second practice owner kept out of the repo, with only its SHA-256 hashes
  here, to be run once everything is frozen. The same author (Claude, working with Pim) wrote both sets and the agent,
  and the hashes show that nothing changed after sealing, not that nobody looked.
- **Invented data is cleaner than real life**, and the simulated owner always answers. A real one forgets.
- **The test lowers the risk of a mistake.** It can't promise there won't be one. Every logged expense keeps an undo.

## What's in the repo

| Path | What it holds |
|---|---|
| `backend/hindsent/domain/` | Plain code: the readers, the checks, the look-ahead, the log, its chat's tools, and every fixed line Fleur says (`fleur.py`) |
| `backend/hindsent/infrastructure/` | The one mail module (Composio), the one model module (Claude), the one memory module (Pinecone), Sprites and push |
| `backend/hindsent/services/` | The daily run, its site, the chat service, the worker that applies and undoes, and its steps on the rehearsal Sprite |
| `backend/practice/` | The practice sets, their answer keys and the runner that counts its mistakes with plain code |
| `frontend/` | The public page for judges, made from recorded runs only |
| `extension/` | The Chrome add-on: a side panel and the 8 AM notification, which only ever reads |
| `docs/` | The build plan, architecture, safety promises, practice test, look and feel, setup and Fly notes |

## Running it

With Node 24 and [uv](https://docs.astral.sh/uv/):

```
node check.mjs                                   # every check in one go
cd backend && uv sync
uv run python -m unittest discover -s tests -t . # all tests, no network
uv run python -m practice.fleur.make --out DIR   # writes practice set A outside the repo
uv run python -m practice.fleur.run DIR --out F --her rules   # the practice test with the plain rules
```

The daily run, its site and the chat need the Sprites and Fly's connectors. [CLAUDE.md](CLAUDE.md) lists every command,
and [docs/setup.md](docs/setup.md) the accounts and one-time steps.

## Credits

Built by Pim with [Claude Code](https://claude.com/claude-code). It runs on [Fly.io Sprites](https://docs.fly.io/sprites/)
and uses [Composio](https://composio.dev) for Gmail and Sheets, [Claude](https://www.anthropic.com/claude) for the
thinking and [Pinecone](https://www.pinecone.io) for its memory. The design search in `.claude/skills/ui-ux-pro-max/` is
MIT licensed. LangChain's
[Building Persistent Agents](https://www.langchain.com/blog/building-persistent-agents) shaped how we think about an
agent that is always on, gets better and is governed.
