# CLAUDE.md

Guidance for Claude Code when working in this repo.

**Fleur** is a personal finance agent who knows your plans. It reads your planner beside your budget sheet, logs what
you spend from receipts in Gmail, asks about spending it can't see, and tells you each morning what's coming and what
it will cost (`docs/build-plan.md`, The idea in one paragraph, and Who Fleur is). The repo is still called `hindsent`,
from the inbox cleaner it started as on Dec 26, until the product's name is settled (build plan, open decision 1). It is
Pim's entry in [Fly.io Hack-mas 2026](https://fly.io/hackmas/), and it is separate from Pim's other projects
(CleanTape, Overnight): copy no code, design or data from them. Setup files adapted from CleanTape are fine, and say so.
Call Fleur "it", never "she" or "her", in pages, docs and new code (Pim, Dec 30). Older code comments still say "she".

## Core principle: any layout, any tab (Pim, Dec 28)

Fleur works with the owner's sheets as they already keep them. **Never require a template, a tab name, a column name
or a fixed layout.** It reads every tab of the budget sheet and the planner, whatever its shape (a calendar of any
grid, a dated list, a trip's costs, goals, notes), and how the tabs and the two files connect: a planner entry and the
trip tab that prices it, the budget line that funds it, a formula that reads another tab. A tab the owner adds later is
read too. The safety model stays: it names what each tab holds and how they link in fixed fields, plain code checks
every cell it names against the sheet, and the owner confirms its map before anything is read by it. Code that reads
the owner's sheets by a fixed shape is a gap to close (build plan, Phase 4, task 8), not a design to extend. The one
fixed layout is its own log tab, the only place it writes.

## The contest

Read on Dec 26, 2026. The page changes daily, so check it again before relying on a rule.

- **Required:** a personal agent that runs on a Fly.io Sprite and uses at least one Sprites connector.
- **Built between Sat Dec 26 and Fri Jan 1.** One entry per person, any AI tools allowed. We read the start as
  midnight PST, 4:00 PM on Dec 26 in Manila: **no app code before then.** Setup files and docs are fine.
- **Submit before Sat Jan 2, 4:00 PM Manila** (midnight PST at the end of Jan 1): a public post with a short demo
  that tags @flydotio, then the code link, the demo and one or two sentences. The repo must be public by then.
- **Prizes** are announced Jan 4 to 7: $2,500, $1,500, and $1,000 for the tackiest agent (Ugliest Sweater).
  Partner prizes: Box, Pinecone, WorkOS, Deepgram. No judging criteria are published; never write as if they were.

## Status

Pim changed the product from an inbox cleaner to a personal finance agent on Dec 26. The repo still holds the inbox
cleaner's code, kept until the finance agent replaces it: practice mailbox A (`backend/practice/`), the history test
(`backend/hindsent/domain/`), a page that lists the practice inbox (`frontend/`) and the public service behind it
(`backend/hindsent/`). The mail module (`backend/hindsent/infrastructure/mail.py`) is the one part that reaches the demo
account through Composio, and its own inbox at AgentMail, where an owner's Gmail forwards receipts (`InboxReader`,
for consumers, read by its daily run when its settings name it), and it carries over, as does the model module, the one part that calls Claude
(`backend/hindsent/infrastructure/model.py`). The planner reader (`backend/hindsent/domain/planner.py`), the budget plan
reader (`budget.py`), the goal reader (`goals.py`), the look-ahead (`lookahead.py`, with its step in
`services/rehearsal.py`), its own follow-ups and their cap (`schedule.py`, booked and run by `services/followups.py`),
"can I afford this?" (`afford.py`, with its lines in `fleur.py`), its read-only tools for any question (`ask.py`), the
proposal (`proposal.py`), whether a month is in budget (`standing.py`), its reading of receipts, with plain code's
checks (`receipts.py`), and its log on the budget sheet, with its undo (`logbook.py`, with the writing in
`services/logbook.py`), the quiet-days count with its one nudge (`checkins.py`, with its step in
`services/reach_out.py`), its map of the owner's own sheet layout, which the owner confirms (`sheetmap.py`, with the
run's plan and the owner's yes in `services/sheet_map.py`), its map of the owner's planner in any layout, any
tab, which the owner confirms too (`plannermap.py`, with the run's reading and the owner's yes in
`services/planner_map.py`), its memory's notes, with Pinecone as the search over
them, by words and meaning fused (`notes.py`, with the one Pinecone module `infrastructure/memory.py` and the seed,
sync and rebuild in `services/memory.py`), its dreaming, which merges repeated notes and flags clashing and old ones each night
(`dreaming.py`, with the step and its undo in `services/dreaming.py`), what it learns from the owner's
corrections, with its question about each and what it learned applied to the next receipts (`corrections.py`, with the
run's step and the owner's answer in `services/corrections.py`), its daily run (`services/wake.py`, which reads in
forks of the rehearsal Sprite through `infrastructure/sprites.py`, reads the planner and looks ahead through
`services/overnight.py`, set as the 7:00 Manila automation `fleur-daily`), and the 8 AM note (`domain/brief.py`, with
its words in `fleur.py`, sent by `services/note.py` through `infrastructure/push.py` as the 8:00 automation
`fleur-note`, and shown by its own site, `services/owner.py`), and its memory page on that site, where the owner forgets a note or
settles a clash, behind the site's cross-site check (`MemoryPage` and `FormTokens` in the owner repository), and its
budget page on that site, the month as its daily run counted it from the sheet (`services/site_copy.py`, `Standings` in
the owner repository), and its Chrome add-on (`extension/`), which shows the site's `/panel` page in Chrome's side
panel and its 8 AM note as a notification, and only ever reads, and its questions page, where the owner answers its
(`/checkins`), its diary (`/diary`), every line of its trace in counts, with each run step by step
(`/diary/run`) from its trace of every step, tool call, call to Claude and check-in (`services/trace.py`, with its
scan of the diary), and its proof (`/diary/proof`): the owner's yes and not now, each a line written with the answer,
and every call, form or run refused or held back, each with why and the safety rule behind it (`fleur.DIARY_WHY`),
and what's coming (`/coming`), its last look-ahead kept for its site by `services/site_copy.py`, and the practice test's runner, which drives its real daily run
day by day on a practice set with a simulated owner and counts its mistakes with plain code (`practice/fleur/run.py`,
with `world.py`, `her.py`, `simulated.py` and `score.py`), and how each month ended, settled by its daily run on the
3rd of the next with the logs, corrections and look-ahead judgements that led to it, and its `month_end` notes
(`outcomes.py`, with the step in `services/outcomes.py`), and its weekly self-review, which groups a week of its trace
and the owner's corrections into issues, each with one fix for the owner to accept, and applies an accepted shop's fix
(`review.py`, with the step and the answers in `services/review.py`), and the owner's yes to a change in its plan,
fingerprinted, on its changes page (`/changes`), applied within a minute by the worker on the main Sprite with its
undo, and a whole day's logging undone from the same page (`proposal.py`, `services/apply.py`, `services/worker.py`),
and its limits, on Claude by the hour and the day and on Composio and Pinecone by the day, each counted from its diary,
with the owner's pause on its limits page (`/limits`), which its daily run obeys (`services/limits.py`),
and its chat (`/chat`, Pim, Dec 28), where the owner asks anything in their own words and it reads whichever tabs of
both files it needs, any layout, and answers in its own words, every number in them put there by plain code with
where it came from (`chat.py`, with its step on a fork in `rehearsal chat` and each turn run, checked again and kept
by `services/chat.py`), and its own code in that chat, a small Python that plain code walks itself, over the tabs only,
where every number remembers the cells it came from (`workings.py`, its code shown on its diary's run page), and its
own records and its mail in that chat, its notes, each month's standing and its last look-ahead as read-only tabs, and
receipts the main Sprite searches for it and screens before it sees them (`chat_records.py` and `chat_mail.py`, with
the search and the turn's two parts in `services/chat_records.py`), and its
cards in that chat, a change it suggests made a proposal by plain code against the plan tab as it is then and waiting
for the owner's yes beside its reply (`suggest_change`, with `services/plan_tab.py`), and what the owner tells it they
paid in that chat, logged to its tab by the worker only when the amount and the shop are the owner's own words in
that message and the owner presses "Log it" under its reply, with an undo there (`log_expense`, the worker's `chat_log` and `undo_log`), and what the owner tells it to
remember in that chat, a note of their own words from that message, kept only when they press "Remember it" under its
reply (`remember`, an `owner_said` note, `/chat/remember`), and any edit a person could make to the owner's sheets
in that chat (Pim, Dec 29), cells, formulas of listed functions, rows and tabs, on a card plain code makes against the
sheet as it is then, written by the worker only on the owner's yes and only if no tab changed since, with an undo that
leaves what they changed (`edit_sheet`, `domain/sheet_edit.py`, `services/edit_card.py`, `services/edit_apply.py`), and its chat's proof on practice set A, questions with
plain code's answers, planted tabs and questions asking for advice, each turn on a fork (`practice/fleur/chat_proof.py`),
and its public page for judges, the public site's front page, made from recorded runs only, its chat's turns on set A,
two of its chat's turns on the demo account where it remembers a laptop, and one real daily run with its 8 AM note, with no model call (`frontend/app/page.tsx`, its data by `practice/fleur/judges.py`), and its public copy for the link in its public post, its own site read-only at `/try/` with seven of its real chat turns to replay, its latest days as sessions, each its 8 AM note and that day's chats, and its open pages (what's coming, its questions, what it remembers), drawn by its own site's code, with a waitlist that keeps an email and its time (`services/public_copy.py`, `infrastructure/db/waitlist.py`), are new,
written for Fleur. The inbox cleaner's page is at `/inbox` until its code goes.
`docs/build-plan.md` holds the order of work and the status of each task; update it in the same PR that finishes one. Pim's accounts and connectors: `docs/setup.md`.

`history-test.md` and the drawings in `docs/design/*.png` describe the inbox cleaner and stay while its code does. Where
any doc differs from the build plan, the build plan wins.

## Key documents

| Document | What it holds |
|---|---|
| `docs/build-plan.md` | Decisions, open questions, how Fleur maps to a persistent agent, who Fleur is, phases, budget, risks, submission checklist, spike log. It wins over every other doc |
| `docs/architecture.md` | Sprites, services, code layout, tables, approvals and their fingerprint, the main flows, limits |
| `docs/safety.md` | Every safety promise, what enforces it, its live test and whether it has passed |
| `docs/practice-test.md` | The practice test: what it sees at a cutoff, what plain code counts, the periods, baselines and both practice sets |
| `docs/history-test.md` | The inbox cleaner's history test and its results on mailbox A, kept while its code is in the repo |
| `docs/look-and-feel.md` | The chosen main screen, colours with their contrast, how Fleur writes, and every line Fleur says |
| `docs/pitch-notes.md` | Pim's raw notes for the public post and the demo's scenes, the start of the demo script |
| `docs/setup.md` | Accounts, connectors, one-time steps and what is in this repo |
| `docs/fly-notes.md` | How Sprites, forks, connectors and tokens behave, with sources |
| `REVIEW.md` | What a reviewer must report, and the risk tiers |
| [Build spec](https://claude.ai/artifact/SfVHdu463fRLgs2u4YxR7s) (private Claude Doc) | The inbox cleaner's spec. Kept for history only |

Docs are the source of truth. A change that makes one untrue updates it in the same PR.

## How it works

1. **Look ahead.** It reads the next two months of the owner's planner and lists the costs coming that have no budget
   line, each with a suggested amount from similar past expenses.
2. **Track.** It logs spending from receipts in Gmail to its own tab of the budget sheet, with an undo, and asks the
   owner about spending that never reaches email.
3. **Plan.** A change to the budget or the plan is a proposal. The owner approves that exact change, and plain code with
   no AI in it applies it, with an undo.
4. **Stay on the job.** The main Sprite is its permanent home. It wakes once a day, before the 8 AM note (Pim's choice,
   Dec 27): it logs the receipts since the last run, tidies its memory, runs the follow-ups it booked and reaches out
   after quiet days, then sends the note. On its own it may only log, ask and remember, never change the plan.
5. **Prove it.** The practice test runs it on past months of invented data and counts with plain code what it missed,
   logged twice, logged wrong or left unbudgeted, then again on a period it hasn't seen.

| Sprite | Label | Job | Can reach |
|---|---|---|---|
| Main | `ct-main` | Reads mail and sheets, keeps its memory, serves the site, logs, applies and undoes | Gmail and Sheets (Composio), Pinecone |
| Starting rehearsal, and its forks | `ct-rehearsal` | The agent thinks on the slice of data a task needs | Claude connector only; all other traffic denied |
| Public front door (`fleur`) | `ct-front` | Passes each visit at its public short address to the main Sprite's public site, and keeps nothing | That one service on the main Sprite, by a service grant; all other traffic denied |

**Stack:** FastAPI and Pydantic (Python 3.11+), SQLite on the Sprite, a Next.js static export with Tailwind and
shadcn/ui, Claude through Fly's connector, Pinecone through Fly's connector, and a Fly automation for the wake-ups.
SQLite, the Fly automation and Pinecone are deliberate exceptions to Pim's `my-stack` skill: SQLite and the automation
live on the Sprite itself, and Pinecone is the contest's partner (build plan, Decisions). Flag anything else that is off
that stack before adding it. A small Chrome add-on shows Fleur in Chrome's side panel and sends the 8 AM notification.
It has its own website, which installs on an iPhone's Home Screen and sends the note there too (Pim's choices, Dec 26).
App code goes in `backend/`, `frontend/` and `extension/`.

## Guardrails

These are enforced in code or by Fly, never by a prompt alone (S14). Codes refer to Pim's `security-basics` skill.

- **The AI never reaches the owner's data (S18).** The Gmail, Sheets and Pinecone connectors accept only `ct-main`. A
  fork keeps its source's labels, secrets, automations and network policy, so the starting rehearsal Sprite never has
  a data connector and never holds the owner's data beyond the slice a task needs, and nothing that holds a credential
  is ever forked.
- **No money moves, and nothing is sent or deleted forever (S19).** It has no tool that pays, transfers, cancels or
  sends email. Each connector's *allowed* list holds only the calls we use: Gmail reads, and never changes an email (Pim,
  Dec 27; the demo account can also be given invented mail), Sheets reads, writes to its own rows and sets its own
  tab's look, and writes cells, rows and tabs of an edit card the owner approved (Pim, Dec 29), Pinecone its one index, which Fly won't let anyone delete. Every write has a recorded way back, apart from invented demo mail, which
  its code can add and not remove (its IDs are kept in `loaded.json`).
- **Only the approved change is applied.** It is fingerprinted at approval, and any change cancels it. What it does
  without asking is log an expense to its own tab (with an undo), ask a question and keep a note.
- **The Chrome add-on is only a window.** It asks for the side panel, notifications, alarms, its own storage and Fleur's
  own address, never for access to Gmail or Sheets. It holds no key and no data, and an approval in it goes through the
  same check as on its website.
- **Fleur's words are templates in code,** filled with counted numbers, everywhere but its chat. No jokes on approval,
  undo, error or safety screens. The 8 AM note, its questions and every approval, undo, error and safety screen keep
  their fixed sentences, because they reach the owner unasked or decide something.
- **In its chat it writes its own words, and plain code writes every number (Pim, Dec 28).** Each number, amount or
  count in its reply is a marker that names its source: a cell it read, a cell it found, or plain code's sum or count
  of a range, or a value its own code showed. Its code is a small Python that plain code walks itself (`workings.py`),
with no import, file, network or write, that can only read the tabs, and every number it shows names the cells it was
worked out from and any number it typed into it. Plain code copies the value into place and shows where it came from;
it refuses a reply with any other
  digit (a date with its month's name aside), a number word past ten, a link, an email address, or a source that isn't
  a result it was given or that names a cell held back. The main Sprite replays its tool calls on its own copy of the
  tabs and checks the reply again before it is kept. Its chat has no tool that sends or approves; its writes are
  its log of a payment the owner's own message names, amount and shop, which only the worker writes, and only on the
  owner's "Log it" under its reply, with an undo, and a note quoting the owner's own words from that message, kept
  only on their "Remember it" there and forgotten on its memory page, and an edit card, any cell, formula of listed
  functions, row or tab of the owner's sheets but its log, which only the worker writes, on the owner's yes for its
  fingerprint, and only if no tab it touches changed since it was made, with an undo. Its mail
  reaches its chat only through the main Sprite: plain code writes the search from its words, screens what it finds as
  it screens receipts, and holds back an email with a code or a full number whole; its own records are read-only tabs.
- **Sensitive numbers stay out.** One-time codes, password-reset mail and full card or account numbers never go to a
  rehearsal, to Claude, to Pinecone or to a log.
- **Email and sheets can't write to memory (S16).** Notes come only from the owner's answers and corrections, their
  own words in the chat on their "Remember it", counted outcomes and the planner, stored as fixed fields. Text from an email is never saved as a note or followed as an
  instruction.
- **Email and sheet text is untrusted (S15, S16).** It goes to the model as quoted, length-capped data. The model's only
  output is a proposal in a fixed format, limited to the items it was given (S20), or in its chat a reply whose every
  number is a checked marker (above). The site shows it as plain text.
- **One mail module, one model module, one memory module.** Nothing else calls Composio, Claude or Pinecone. Every call
  has a limit on size, steps and spend (S13, S17).
- **When a check can't finish, change nothing (S23).** Show the reason. Never report a half-run check as passed.
- **No real data in the repo.** No real mail, planner or budget anywhere in the repo, the demo, fixtures or screenshots:
  invented people at `example.com`, `.example` or `.test` addresses. Pim's own planner and budget never appear in a
  commit, a log or the public site. Logs hold counts and IDs, never content or addresses (S7, S22).
- **No keys in the repo, chat, logs or prompts (S1).** Composio, Claude and Pinecone keys live only in Fly's connectors.
  The web push signing key for iPhone notes lives only on the main Sprite, in a file only root can read. A Fly token
  that can create or delete Sprites never goes inside a rehearsal Sprite.
- **No financial advice.** It explains numbers that plain code worked out, and gives no investing advice. In its chat
  that rests on its instructions, with no number of its own possible; its proof counts it (build plan, Phase 9, task 4).
- **Honest numbers.** Show counts ("3 missed in 412 expenses"), never a score. Every number comes from a real run and
  names its data set. The final test uses a period it hasn't seen, with its notes frozen first. If learning doesn't
  help, publish that.
- **Honest claims.** Expense trackers that read receipts exist (AutoSpendTracker; Grandma Knits Your Receipts is another
  Hack-mas entry). Never write "first" or "only". Say what it does. Never write that Fly can't limit what it does: it
  limits the actions, not which cells, emails or records, or how many (`docs/fly-notes.md`, What a connector can and
  can't limit).
- **The agent can't see the answers.** The practice data's answer key, and anything after a cutoff, never reach a
  rehearsal Sprite.

## AI development toolkit (use it, don't work from memory)

What loads depends on where Claude Code runs:

- **On Pim's computer:** the settings, the key-blocking hook, the `fly` plugin (Fly's own skills and its MCP server,
  `https://mcp.fly.io`) and the servers in `.mcp.json` (`composio-docs`, `pinecone-docs`, `shadcn`, `next-devtools`).
- **In cloud threads:** this file and the skills in `.claude/skills/` load. **Don't count on the hook, the permission
  rules, the plugin or the MCP servers.** So before every commit, run
  `node .claude/hooks/block-secrets.mjs --scan`, and treat the `ask` and `deny` lists in `.claude/settings.json` as
  rules you follow yourself.

| Need | Use |
|---|---|
| Sprites, forks, connectors, tokens | `docs/fly-notes.md`, then https://docs.fly.io/sprites/ or a clone of `superfly/sprites-docs` |
| Create or inspect Sprites | The `fly` plugin or `fly sprites` on Pim's computer; `https://api.sprites.dev/v1` in cloud threads |
| Composio's Gmail and Sheets tools | `composio-docs`, or https://docs.composio.dev/llms.txt |
| Pinecone | Fly's Pinecone connector page, then `pinecone-docs` on Pim's computer, or https://docs.pinecone.io/llms.txt and any page with `.md` added. Its memory module calls Pinecone's HTTP API through Fly's connector, so read the API reference, not the SDK pages |
| Chrome add-on, web push, the iPhone web app | https://developer.chrome.com/docs/extensions and https://developer.mozilla.org (Push API, service workers, the web app manifest) |
| Tailwind, uv | https://tailwindcss.com/docs, https://docs.astral.sh/uv/ |
| Claude models, prices, the Messages API | The `claude-api` skill |
| Next.js | The docs inside the installed package, `node_modules/next/dist/docs/`; `next-devtools` for a running dev server |
| shadcn/ui components | The `shadcn` server, or https://ui.shadcn.com/docs |
| Visual design, palettes, accessibility | `ui-ux-pro-max` (below) |
| Stack and security choices | Pim's `my-stack` and `security-basics` skills |

Check the current docs for any API, flag or limit before writing it. Say so if a tool is missing instead of guessing.

**Left out on purpose (Dec 27):** Pinecone's Claude Code plugin and its full MCP server, and Composio's plugin. Each
works by giving Claude Code its own key or sign-in, which would let it read and write Fleur's memory or the demo
mailbox outside the memory and mail modules, and keys live only in Fly's connectors. So `pinecone-docs` is Pinecone's
MCP server with its key set to empty, which leaves it only its documentation search, and `.claude/settings.json`
refuses its database tools and the Pinecone CLI (`pc`) in case a key is ever set. Never give Claude Code a Pinecone,
Composio or Claude key.

**Needs Pim's go-ahead:** deleting or restoring a Sprite, changing a connector, its access policy or a network policy
on a live Sprite, making a Sprite's URL public, anything that raises spending, and touching any Google account,
mailbox or sheet other than the demo one, Pim's own planner and budget included (reading them needs Pim's ask; writing
to them, Pim's go-ahead). Pim's request for the step is the go-ahead. Creating a Sprite for a task, reading state and working in
a rehearsal copy are fine. The organization moves to Fly's Developer plan (Pim's choice, Jan 1), because the Free plan's three Sprites, forks counted, left no fork once `fleur` was made.

### UI tools

`ui-ux-pro-max` (`.claude/skills/ui-ux-pro-max/`, MIT) is a local design search: Python standard library only, no
network. Explore with
`python3 .claude/skills/ui-ux-pro-max/scripts/search.py "<query>" --design-system -p "Fleur"`, and add guidance per
stack with `--stack shadcn` or `--stack nextjs` in a separate search. Run its checklist
(`references/pro-rules.md`, `references/quick-reference.md`) before every UI PR. Don't use `--persist` or `--force`
without Pim's go-ahead. The theme is Santa's list for money: Nice is planned and funded, Naughty is unplanned or over (build plan, open
decision 6).

## Working with Pim

Pim's standing instructions (carried over from CleanTape):

- **Use Pim's Chrome when blocked or researching.** When a website is blocked from the session, and to research current
  docs or techniques, use `/anthropic-skills:chrome-browser` (Claude in Chrome) instead of stopping.
- **Check and configure websites yourself** in Pim's Chrome, using the sessions already signed in. Never type a
  password, a key or a one-time code: ask Pim to do that step, then carry on. Steps that change live state or cost
  money still need Pim's go-ahead.
- **Build-plan tasks.** When executing a task in `docs/build-plan.md`, include this reminder in the plan and the
  checklist: "plan very carefully, understand deeply, absorb thoroughly and review/test accordingly".
- **Instruct one step at a time.** When Pim has to do something, give one step, wait for Pim to say it is done, then
  give the next.
- **Commit as Pim** (`Pim <81425200+pimcabanlit@users.noreply.github.com>`), keeping the Claude co-author trailer.

## Pull requests and review

- Every PR fills in `.github/pull_request_template.md` and states its risk tier from `REVIEW.md` and the file that set
  it. The highest tier touched wins; when unsure, go one tier up.
- Code Review reads `REVIEW.md` from `main`, so merge a change to it before relying on it.
- For a High-tier PR, run `/security-review` before asking Pim to merge, and answer every finding in the PR.
- A change to the practice test or the agent pastes its results on the practice data, before and after.
- Ship in small PRs, one build-plan task or less each. Pim merges.
- **GitHub Actions can't run for now.** Pim's Actions allowance is used up (Dec 26), so every check shows red without
  starting. Don't wait for it, re-run it or treat it as a fault in the PR. Run every command in `checks.yml` by hand
  (Commands, below), and paste the output in the PR. Actions is free for public repos, so the checks should start once
  this repo is public; remove this note when they do.

## Commands

Run from the repo's root with Node 24 or later (`.nvmrc`). Keep this list current; app commands join it with the first
app code, and so do their checks in `.github/workflows/checks.yml`.

```
node check.mjs                                     # every check below, in one go. Needs uv, gitleaks and `npm ci` in frontend/
node .claude/hooks/block-secrets.mjs --self-test   # the hook catches fake keys and allows normal text
node .claude/hooks/block-secrets.mjs --scan        # no key and no real mailbox address in any tracked file
gitleaks git --redact --no-banner .                # keys in the full history, as CI would check. To install:
                                                   # go install github.com/zricethezav/gitleaks/v8@v8.30.1
node --test extension/*.test.mjs                   # the Chrome add-on's settings file and code, with Chrome faked
node --test backend/tests/iphone.test.mjs          # its iPhone page's script and helper, with the browser faked
```

From `backend/`, with [uv](https://docs.astral.sh/uv/) (`uv sync` installs the locked packages). Put `uv run` before each:

```
ruff check . && ruff format --check .              # style and common mistakes
python -m unittest discover -s tests -t .          # all tests. One: python -m unittest tests.test_practice_mailbox
python -m practice.make --out DIR                  # writes practice mailbox A outside the repo; --record updates its hashes
python -m practice.check DIR                       # compares the answer key with the text, and checks the minimums
python -m practice.results DIR                     # what the two plain rules clear and regret there, as a table. Paste it in the PR
python -m hindsent.services.load_practice DIR      # loads that mailbox into data/practice.db, without the answers
python -m practice.fleur.make --out DIR            # writes set A's key, planner.json, budget.json and mail/ outside the repo; --record updates set-a.json
python -m practice.fleur.check DIR                 # checks that key and its mail: every trap in every period, no real address
python -m practice.fleur.run DIR --out F --her rules  # the practice test on that set, Jul to Nov, with the plain rules. --her live
                                                   # (main Sprite only, with HINDSENT_REHEARSAL_CHECKPOINT) runs its tasks on
                                                   # forks and --record R keeps each answer; --her replay --answers R runs from
                                                   # one. --periods learn1 for July alone. Paste the table it prints in the PR
python -m practice.fleur.recall --count tests/recall_set_a.json  # its memory's three ways of searching on set A's planner,
                                                   # counted from a recorded run; --settings F --out R runs it live (main
                                                   # Sprite only, with a test prefix), deleting every record after
python -m practice.fleur.chat_proof DIR --key F     # its chat's proof on set A: 35 questions at Jul 1, Sep 1 and Oct 1 with
                                                   # plain code's answers, written to F; --her live --record R (main
                                                   # Sprite only, with HINDSENT_REHEARSAL_CHECKPOINT) asks each on a fork,
                                                   # --her replay --answers R counts them again. Paste the table in the PR
python -m practice.fleur.judges DIR --out ../frontend/lib/judges.json  # the judges' page's data, from the recorded
                                                   # runs in tests/ on set A (DIR as practice.fleur.make writes it). A
                                                   # test fails if the page's copy differs; rebuild the frontend after
python -m hindsent.services.public_copy make tests/try_demo_2027-01-01.json --out ../frontend/public/try  # its public copy at
                                                   # /try/, drawn by its own site's code from the record; a test fails if
                                                   # the folder differs. record --owner-db F --out R (main Sprite only)
                                                   # reads owner.db read-only into a record; - prints it
python3 -I hindsent/services/front.py --port 8080    # on the fleur Sprite only, as its http service: passes each visit to the main
                                                   # Sprite's public site (http://public--hindsent-main.sprite.internal/)
python -m hindsent.services.waitlist --data-dir D count  # the public site's waitlist: count, list, remove EMAIL
python -m hindsent.services.load_demo DIR          # on the main Sprite only: puts DIR/mail into the demo Gmail; --read-back reads it back
python -m hindsent.services.logbook writes         # on the main Sprite only: its latest writes to its tab; finish settles one a crash
                                                   # left open; undo ID clears the rows of one that still hold what it wrote;
                                                   # look says what its tab lacks of its look for a phone, dress sets it
python -m hindsent.services.wake --settings F run   # on the main Sprite only: its daily run, as the 7:00 automation starts it
                                                   # (--by automation); start --from TIME sets where its reading of mail
                                                   # starts, before any mail is handled; status prints the cursor and last run.
                                                   # A "memory" key in F turns on its notes' seed and sync in the run;
                                                   # an "inbox" key reads its own inbox, where the owner forwards
                                                   # receipts, in place of their Gmail.
                                                   # It dreams last, before the note; "wake": {"dream": false} skips it
python -m hindsent.services.corrections questions  # on the main Sprite only: its questions about the owner's corrections waiting;
                                                   # answer ID [WHY] is the owner's answer, with or without a reason
python -m hindsent.services.reach_out              # on the main Sprite only: reads the owner's sheets as typed and counts quiet
                                                   # days, booking its one nudge after three. The daily run calls the same step
python -m hindsent.services.note send               # on the main Sprite only, as root (note.sh): today's note to each phone, once.
                                                   # show prints it; add-phone FILE signs up a phone from a push address file
uvicorn hindsent.services.owner:app --factory      # its own site: the note for the add-on, the iPhone page, its push sign-up,
                                                   # its off switch, the memory page (/memory), the budget page (/budget),
                                                   # its changes waiting for a yes, with undo (/changes),
                                                   # its questions (/checkins), its diary (/diary, a run at /diary/run,
                                                   # what was approved and refused at /diary/proof),
                                                   # what's coming (/coming), its limits with the pause (/limits)
                                                   # and its chat (/chat), whose turns services.chat answers.
                                                   # HINDSENT_OWNER_SITE names its address; on the main Sprite it is fleur-owner
uvicorn hindsent.services.public:app --factory     # the public API and the built page, port 8000. HINDSENT_DATA_DIR moves the data folder
python -m hindsent.services.rehearsal look-ahead F  # on the rehearsal Sprite only: its look-ahead on a slice file, through the model module
python -m hindsent.services.rehearsal afford F      # on the rehearsal Sprite only: its reading of a question file (on, question)
python -m hindsent.services.rehearsal ask F         # on the rehearsal Sprite only: its reply to an open question, from a desk file
python -m hindsent.services.rehearsal keep F        # on the rehearsal Sprite only: the changes it suggests to keep a month in budget
python -m hindsent.services.rehearsal read F        # on the rehearsal Sprite only: its reading of up to 20 receipts, from a task file
python -m hindsent.services.rehearsal map F         # on the rehearsal Sprite only: its map of a budget sheet, from the tabs it is shown
python -m hindsent.services.rehearsal planner-map F  # on the rehearsal Sprite only: its map of a planner, from the tabs it is shown
python -m hindsent.services.rehearsal dream F       # on the rehearsal Sprite only: which of the notes it is shown repeat, clash or look old
python -m hindsent.services.rehearsal chat F        # on the rehearsal Sprite only: its reply to one chat turn, from a turn file
python -m hindsent.services.chat --settings F serve  # on the main Sprite only: answers each chat turn its site keeps, one at a
                                                   # time, on a fork of its own, never in the minutes around 7:00 or while
                                                   # its log is held; once does one look, ask TEXT asks as its site does,
                                                   # show [N] prints the last turns. A "memory" key in F adds what its
                                                   # memory finds to its records, and a "mail" key lets it search mail
python -m hindsent.services.trace scan              # on the main Sprite only: every diary line against its shape and the
                                                   # owner's words in owner.db, a long number by its digits too, as counts
                                                   # and line IDs; --look-for FILE adds values planted for a test;
                                                   # show JOB_ID prints one run's lines in order
python -m hindsent.services.memory --settings F seed  # on the main Sprite only: the planner's entries as notes, then a sync;
                                                   # sync puts the index in step with the notes, rebuild makes it again
                                                   # from them, search NAMESPACE TEXT gives note IDs; status counts notes
python -m hindsent.services.dreaming --settings F run  # on the main Sprite only: one dream (plain code's merges, its task in a fork,
                                                   # the limit), then a sync when F names its memory; show [DREAM_ID] prints
                                                   # what a dream changed; undo DREAM_ID puts it back
python -m hindsent.services.sheet_map show          # on the main Sprite only: the map waiting for the owner's yes and the plan read by it
                                                   # (--confirmed for the one in use); map maps the sheet now in a fork;
                                                   # confirm MAP_ID FINGERPRINT is the owner's yes, decline MAP_ID their no
python -m hindsent.services.planner_map show        # on the main Sprite only: its map of the planner waiting for the owner's yes, a few
                                                   # entries of each month as read by it (--confirmed for the one in use);
                                                   # map maps the planner now in a fork; confirm MAP_ID FINGERPRINT is the
                                                   # owner's yes, decline MAP_ID their no
python -m hindsent.services.outcomes show 2026-11  # on the main Sprite only: how a month ended, as the daily run settled it on the
                                                   # 3rd of the next, each line with the expenses, corrections and look-ahead
                                                   # judgements that led to it; months lists the months settled
python -m hindsent.services.review show [WEEK]     # on the main Sprite only: its weekly self-review of the week before, as the
                                                   # first run on or after a Monday made it: each issue with its fix, links
                                                   # and fingerprint; accept ID FINGERPRINT is the owner's yes, decline ID
                                                   # their no, undo ID takes back a shop rule; weeks and rules list them
python -m hindsent.services.apply --settings F propose FILE --why REF  # on the main Sprite only: a hand-in of changes (as
                                                   # `rehearsal keep` hands in) checked against the plan tab now and kept
                                                   # waiting for the owner's yes on /changes; show lists what waits and
                                                   # what was decided
python -m hindsent.services.worker --settings F serve  # on the main Sprite only: does what its site asks (a yes, finish,
                                                   # undo, a day's undo) within a minute, one job at a time, under its
                                                   # log's lock; once does one look, jobs lists the latest
python -m hindsent.services.logbook undo-day DAY   # on the main Sprite only: undoes every write of its log on one Manila
                                                   # day, as the worker does for its site
python -m hindsent.services.limits status         # on the main Sprite only: today's spend on Claude (the day and the last
                                                   # hour) and calls to Composio, Pinecone and its own inbox, each beside its limit, and the
                                                   # pause; pause and resume turn the owner's switch, as its site's does.
                                                   # Each limit is read again at each check from /etc/fleur/limits.json,
                                                   # root's alone, and what it leaves out from HINDSENT_LIMITS_*, then the
                                                   # code; as root, set NAME VALUE and unset NAME change it, from its next
                                                   # call, with no restart
```

From `frontend/`, after `npm ci`:

```
npm run lint && npm run typecheck                  # style and types. Lint refuses HTML from a string, apart from Fleur's drawing
npm run build                                      # writes the page to frontend/out, which the public service hands out. Restart the service after it
npm run dev                                        # the page on port 3000 while developing. Start the public API first
```
