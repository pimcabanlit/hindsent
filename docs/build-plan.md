# Build plan

How Fleur, a personal finance agent, gets from today's repo to a Hack-mas entry. It replaces the plan for the inbox
cleaner (Pim changed direction on Dec 26). It lists what is decided, the questions still open, the order of work with a
check for when each task is done, the budget, the risks, the judge's walkthrough and the submission checklist. The spike
log at the end holds what was measured, with dates.

- **Submission deadline:** **Sat Jan 2, 2027, 4:00 PM Manila** (midnight PST at the end of Fri Jan 1), from the
  [contest page](https://fly.io/hackmas/). It is the only deadline in this plan. The phases have an order and no dates.
- **Rules that shape the build:** the agent must run on a Fly.io Sprite and use at least one Sprites connector. No judging
  criteria are published, so we build for a judge who opens the link cold, has a minute, and asks "is this real, and is
  it more than a wrapper?"
- **Where it stands (Sat Dec 26, 9:45 PM Manila):** Fly reaches Gmail, Google Sheets and Pinecone on the demo account,
  each through a connector that is locked to the main Sprite and to a short list of calls, and each was tested
  (Spike log). The code that already exists was written for the inbox cleaner. What carries over is in "What we keep".
- **How to read marks in this plan:** *to confirm* is a guess waiting for Pim. *Not tested* is a plan, not a result.

`history-test.md` and the drawings in `docs/design/` still describe the inbox cleaner, and stay while its code does.
Where any doc differs from this plan, this plan wins. Fly's behaviour is in
[fly-notes.md](fly-notes.md), and the guardrails are in [CLAUDE.md](../CLAUDE.md). Update a task's status in the same PR
that finishes it.

## The idea in one paragraph

Budgets fail because they don't know what's coming and nobody keeps them up to date. **Fleur keeps your budget and knows
your plans.** It reads your planner beside your budget sheet, so a wedding in May or a trip in March shows up as a cost
before it happens. It logs what you spend from receipts in Gmail, and asks you about spending that never reaches email.
It lives on a Sprite, wakes once a day, and sends you a short note at 8 AM. It remembers past expenses by
meaning in Pinecone, so "what did I spend the last time I went to a wedding?" finds the outfit and the gift. It can log
by itself with an undo. Any change to your plan waits for your yes, and it has no way to move money.

**What we don't claim:** apps that copy payment emails into a sheet exist (AutoSpendTracker is one), and another Hack-mas
entry scolds you about a budget you type in (Grandma Knits Your Receipts). Fleur's difference is the planner: the costs
that are coming, not only the ones that came. Never write "first" or "only".

## The shape of a persistent agent

LangChain's [Building Persistent Agents](https://www.langchain.com/blog/building-persistent-agents) (Dec 8, 2026) names
four traits and three lenses. Pim asked for tasks dedicated to each. We take the ideas, not the product: their platform
runs agents on LangSmith, and ours must run on a Sprite.

| Trait | What it means for Fleur | Tasks |
|---|---|---|
| **Works toward a goal that outlasts any run** | "Keep my plans funded and my money goals on track." Each money goal has a target and a number it tracks | Phase 3 |
| **Always on** | Wakes once a day for new mail, sheet changes and its own schedule; picks up where it left off; sends the 8 AM note | Phase 4 |
| **Gets better over time** | Learns from your corrections, from how each month ended, and from what it finds, and keeps that memory tidy | Phase 5 |
| **Multiplayer and multi-surface** | Reachable on its website, on an iPhone's Home Screen, in a Chrome side panel and as a notification, inside the Sheets and Gmail you already use. One owner: a second person was dropped by Pim on Dec 27 (open decision 2) | Phase 6 |

| Lens | Question | Tasks |
|---|---|---|
| **Designed behavior** | How is it shaped to make progress without a script for every step? | Phase 3, task 4 (the harness) and Phase 4 (the runtime) |
| **Observed behavior** | How do we know it is getting better when most of its work happens while nobody watches? | Phase 7 |
| **Governed behavior** | What makes its limits hold, whatever the model decides? | Phase 8 |

How the article's parts map onto ours (read Dec 26):

| In the article | Fleur's version |
|---|---|
| Harness that loads context just in time | Its tools fetch one budget line, one planner range or a few memories at a time, never the whole sheet |
| Runtime: APIs, schedules, queues, durable state | The main Sprite: a Fly automation once a day, a schedule table for its own follow-ups, SQLite for state and waiting approvals |
| User memory and agent memory, as files | Readable notes on the main Sprite, with Pinecone as the search over them. Your part and its own lessons are kept apart |
| Dreaming: a scheduled run that tidies memory | A nightly run before the 8 AM note |
| Heartbeat and self-scheduling | A daily run before the 8 AM note, plus follow-ups it books itself for a day, within a cap |
| Traces, evals, agent-assisted analysis | A diary of every run (counts and IDs, never content), a practice test on past months, and a weekly self-review |
| Tool Gateway: keys outside the agent, every call checked | Fly's connectors: keys never reach a Sprite, and only listed calls go through |
| Sandbox with locked network | The rehearsal Sprite runs the AI and reaches nothing but Claude |

## Decisions already made

| Topic | Decision |
|---|---|
| Direction (Dec 26) | **A personal finance agent**: budgeting, tracking, and context about the owner and their planner. The inbox cleaner is dropped. Pim: "you assumed too much", so open points are asked, not guessed |
| The agent (Dec 26) | **Fleur** stays, with its moods and its movement |
| Persistent (Dec 26) | It runs all the time, notifies and reminds, and asks about expenses instead of waiting (Pim) |
| Quiet owner (Dec 26) | If the owner hasn't updated the files or talked to it for a set time, it reaches out first (Pim). The time is *to confirm* (open decision 4) |
| Daily note (Dec 26) | **A notification every day at 8 AM**, after its overnight work (Pim) |
| Its own follow-ups (Dec 27) | **One a day at most** (Pim: five is too costly and too frequent for finance and planning) |
| One run a day (Dec 27) | **No hourly wake-up:** it runs once a day, before the 8 AM note, which is enough (Pim). A receipt from the afternoon is logged the next morning, and a follow-up it books runs on its day |
| Where you see its (Dec 26) | **The Chrome add-on stays**, and the 8 AM notification comes from it. **It also has its own website** (Pim) |
| iPhone (Dec 26) | **Its website installs on an iPhone's Home Screen** and sends the 8 AM note there as a notification. No native app: running one on a phone needs Apple's $99-a-year developer account and a Mac or a paid build service (Pim) |
| Partner (Dec 26) | **Pinecone**, as its long-term memory (Pim). Box is dropped |
| Data sources (Dec 26) | Gmail for receipts, Google Sheets for the planner and the budget, both through Composio on a Fly Custom API connector |
| Demo data (Dec 26) | The demo Google account with an invented person, planner, budget and receipts. Pim's real Gmail, planner and budget stay out unless Pim decides otherwise (open decision 3) |
| Any tracker's layout (Dec 27) | **Fleur maps the owner's own sheet, and the owner confirms it** (Pim). It reads the layout once, and again when it changes, and names the cells that hold the pay and each line; plain code checks that each cell it names is there and holds what it says, the owner says yes, and from then on plain code reads by that map. Its own log tab keeps its fixed columns, as the one place it writes. Phase 4, task 7 |
| Any layout, any tab (Dec 28) | **A core principle, not a feature** (Pim): "we cant restrict on templates/pre determined formats and layouts" Fleur reads every tab of both sheets, whatever its shape, and how tabs and files connect, including tabs the owner adds later. It names it all in fixed fields, plain code checks every cell, the owner confirms. Readers that need a fixed shape (the planner's calendar with a row of day names, the table reader's heading row, the goals' column names, the old plan tab) are gaps to close. Phase 4, task 8 |
| A chat with Fleur (Dec 28) | **It gets a chat** (Pim: "if there's no chat, this wont sell"). The owner asks anything in their own words; it reads whichever tabs of both files it needs, any layout, in a loop of tool calls on a fresh fork, the way Claude Duet, Dots and Muse work, and answers in **its own words, with every number checked** (Pim chose this over templates): each number is a marker naming its source, plain code puts the value in and shows where it came from, and refuses any other digit, a link or a source it wasn't given. Its code, from step 2, goes to its diary's run page, never to the chat (Pim: "why would the code be shown?"). The plan: [a chat with Fleur that reads any tab](https://claude.ai/artifact/ABNLusWkNgSow3VzJE9QRT) (private Claude Doc). Phase 9, task 4 |
| No planner or sheet (Dec 26) | Fleur keeps its own budget and plans on its Sprite, entered on its website. The planner and the sheets are optional extras |
| Two Sprites (Dec 26) | The main Sprite holds the Gmail, Sheets and Pinecone connectors and applies changes with plain code. The rehearsal Sprite runs the AI and can reach only Claude |
| Stack (Dec 26) | FastAPI and Pydantic, SQLite on the Sprite, a Next.js static export with Tailwind and shadcn/ui, Claude through Fly's connector, a Fly automation for the wake-ups, Pinecone through Fly's connector. Pinecone is off Pim's `my-stack` default (pgvector), and is the contest's partner |
| Money (Dec 26) | It never pays, transfers, cancels or sends email, and gives no investing advice. It has no tool that could do the first four |
| Checks (Dec 26) | GitHub Actions can't run for now, so every check is run by hand and pasted in the PR |
| Commits (Dec 26) | Authored as Pim with the Claude co-author trailer. Pim merges |
| Where the key to its records lives (Dec 29) | **In a secret store, reached through a Fly connector** (Pim). Its records file is encrypted with SQLCipher, and its key is read into memory when it starts, from a secret store (Doppler's free plan) through a Custom API connector that only `ct-main` may use, for that one secret. Fly holds the store's token, so neither the key nor the token is ever on its disk or in a checkpoint. Chosen over Google Cloud KMS, whose short-lived tokens Fly's connectors can't hold, so its account key would sit on its disk, and over a key file beside the data. If the store can't be reached, it changes nothing that run (S23). Built after the contest. Phase 8, task 8, part 6 |
| Consumers after the contest (Dec 29) | **Fleur goes to consumers after Hack-mas** (Pim: "this will be deployed to consumers... after the fly io hackathon, so you should think that way, not just a demo"). Every task is planned for real people's data, not only the demo's. Pim then hosts Fleur for others and controls their data, with the duties that brings (Phase 8, task 8). The contest build stays one owner on invented data |

## Open decisions (Pim)

Each has a recommendation. **Merging this plan accepts the recommendations**; comment on any you would change. Work goes
ahead on the recommendation until the task in the last column.

| # | Question | Recommendation | Needed by |
|---|---|---|---|
| 1 | The product's name. "Hindsent" was made for email | Call the product **Fleur**, and keep the repo's name until launch | Phase 9, task 1 |
| 2 | Multiplayer: one owner, or a second person (a partner or housemate) who shares some budget lines? | **Decided by Pim, Dec 27: one owner.** Phase 6, task 6 (a second person) is dropped, and so is its stretch goal. Fleur's multiplayer side is its surfaces: the website, the iPhone, the Chrome panel and the notification | Dropped |
| 3 | Your real planner and budget | **Decided by Pim, Dec 28: one read-only run on copies,** counts only in public. Run on Dec 28 (Phase 8, task 7): its map of the budget passed; its reader can't yet place a planner whose months have no row of day names | Phase 8, task 7 |
| 4 | How many quiet days before it reaches out, beyond the daily note? | **Three days** without a sheet change or a reply | Phase 4, task 3 |
| 5 | Fleur's look. It is a knitted envelope, chosen for email | **Keep the envelope.** Receipts arrive as letters, and you chose it after three rounds. The sweater patches become lessons it learned | Phase 9, task 3 |
| 6 | The Santa theme for money | **Santa's list for spending:** Nice is planned and funded, Naughty is unplanned or over. A real product with a knitted, jolly skin | Phase 9, task 3 |
| 7 | Which Claude model? | Build with **Opus 5.6**, compare all three on the practice test, then pick from real quality and cost | Phase 7, task 2 |
| 8 | License | **MIT** | Phase 10, task 1 |
| 9 | Before any real person's mail: how receipts and sheets reach it, and what Composio keeps | **Reopened Dec 29 for consumers** (Decisions, Consumers after the contest). Keep the demo as it is, on invented data. **For consumers,** receipts reach it by forwarding: each owner gets an address of its own, and a Gmail filter the owner sets sends receipts there, so it holds no access to the mailbox at all and sees only what the owner chose. Sheets through `drive.file` with Google's file picker, which reaches only the files the owner picks, with every tab in them. Reading Gmail directly (`gmail.readonly`) comes later, if at all, after Google's restricted-scope verification and its yearly security assessment. Personal mode, decided earlier on Dec 29, stays the way for anyone running their own copy (Phase 8, task 8, part 5). Costs: a service that receives mail, off the stack; its chat's mail search reaches forwarded mail only | Before the first consumer; Phase 8, task 8 |
| 10 | How consumers' Fleurs are hosted | **One main Sprite and one rehearsal Sprite for each owner,** made by a plain-code sign-up, so each owner's data, connections and limits stay apart as they are today, and deleting everything deletes their Sprites. A shared service would need every table and call keyed by owner. Cost per owner *to measure*. **Designed Dec 29** (architecture.md, Hosting consumers): a connector per owner for each service that holds their data, since Fly's list limits paths and not bodies, and sign-up run by Pim's script at first, since spend limits and connectors need a full-access token that never goes in a Sprite | Before the first consumer |

## What we keep from the inbox cleaner

| Already built | Decision |
|---|---|
| Fleur, its moods, movement and look ([look-and-feel.md](look-and-feel.md), [`design/fleur/`](design/fleur/)) | Keep. Its lines are rewritten for money |
| The two Sprites, their labels and the locked network on the rehearsal Sprite | Keep. Tested on Dec 26 (Spike log 3, 4, 6) |
| The Gmail connection, and now Sheets and Pinecone | Keep. Tested (Spike log 1, 12, 13) |
| The mail module, the only code that calls Composio | Keep. Add Sheets to it |
| The model module, the only code that calls Claude, with limits (PR 22) | Keep. On Dec 26 it ran for real on the locked rehearsal Sprite, on invented mail, with Haiku 5.5 and Opus 5.6, for about $0.05 together. A low step limit, a low money limit and a wrong connector each ended in an error |
| The public service kept apart from the connectors | Keep. Tested (Spike log 11) |
| The planner reader, new on Dec 26 (Spike log 14) | Keep. Plain code: calendar tabs and tables in, dated entries and what it couldn't read out |
| The wake-up, approval by fingerprint, undo | Keep the method, new screens. It runs once a day now |
| The cut copy and the practice-test method: work at a past date, score with plain code, test again on an unseen period, a sealed second set | Keep the method, rewrite what it counts |
| Practice mailbox A, the rules language, regret counting | Drop. They are about trashing email |

## Who Fleur is

Fleur keeps Santa's list for your money: Nice is planned and funded, Naughty is unplanned or over (open decision 6). It
reads the letters (your receipts) as they arrive, and it checks twice before it suggests a change.
Fleur is "it", never "she" or "her", to be neutral (Pim, Dec 30).

**The sweater is the memory.** Fleur's envelope is knitted like a sweater, and it starts plain. Every lesson it learns
from a correction or a month's outcome sews a crooked patch onto it: a tiny barong for the wedding budget, a bus for the
transport line. Click a patch to see the lesson and where it came from. So the sweater gets uglier as Fleur gets wiser,
and a judge can see at a glance that this agent has a past. It is drawn from its notes, never decorated by hand, and it
survives sleep because the Sprite does.

**How Fleur talks:** first person, short, warm and a little dry. Owns mistakes with the number and the proof. Never begs, flatters,
claims feelings about you, or pretends to be human.

| Moment | Fleur says (drafts, *to confirm*) |
|---|---|
| The 8 AM note | "Good morning. I logged 4 expenses yesterday. Your friend's wedding is in 3 weeks and has no budget yet." |
| A change is ready | "I'd set aside ₱4,500 for the wedding, based on the last one. Nothing changes until you say yes." |
| Nothing to report | Nothing beyond the 8 AM note. The diary has one line: "Woke at 3:00. Two receipts. Nothing needed you." |
| It can't see something | "You were at the race on Sunday. Did you spend anything there?" |
| Three quiet days | "I haven't seen a change in your sheets or heard from you in 3 days. If you spent anything I can't see in your email, tell me and I'll log it." (in `fleur.py`) |
| Something broke | "I couldn't read your budget sheet, so I changed nothing." |

(The numbers above are examples. On the site, each comes from a real run.)

**Limits on the personality:**

- **The words are templates in code,** filled in with counted numbers. So they cost nothing, can't invent a figure, and an email
  can't change how Fleur speaks or who Fleur is.
- **No jokes on the serious screens.** Approval, undo, errors and safety are in plain words.
- **The sweater and the diary are never the only place** a fact appears. The numbers behind it are always one click away.
- **An envelope first, a flower second.** Sunflower, an email app with a flower helper called Sunny, opened to the public on
  Dec 10. Pim knows and chose the flowers. So Fleur is always drawn as a knitted envelope, never as a flower alone or in a
  garden, and never as a round cream figure, which looks like Muse's mascot.

### How Fleur looks

Pim chose this on Dec 26, from [the drawings](https://claude.ai/artifact/1BUrK7vVG8mvp8GYKaAUFY) (private). The files are in
[`docs/design/fleur/`](design/fleur/).

| Plain | With two patches |
|---|---|
| <img src="design/fleur/all-clear.svg" width="180" alt="Fleur, a knitted envelope with pink, orange and yellow flowers"> | <img src="design/fleur/two-patches.svg" width="180" alt="Fleur with a plane patch and a speech bubble patch"> |

**Parts, and no more:** a knitted envelope with a ribbed V-neck opening, one head of lantana flowers, one leaf, two small feet and
a simple face. No arms.

**Why a lantana:** Pim asked for *Lantana camara*. Its small flowers change colour once they are pollinated, so one head shows
several colours, the older ones at the rim. A flower that changes with what happened to it suits an agent that learns from its past.

**The flowers are the mood.** Each mood is also shown by the face and a short line, so colour is never the only sign.

| Mood | When | Flowers: centre, middle, rim | Page tint | Sample line |
|---|---|---|---|---|
| [All clear](design/fleur/all-clear.svg) | Awake, nothing to do | `#FFE04A` `#FF9330` `#EC3D84` | `#CBEAE4` | "Nothing needs you this morning." |
| [Asleep](design/fleur/asleep.svg) | The Sprite is asleep | `#F1E8FB` `#CDB9EE` `#A98EDD` | `#DDD0F2` | "Back at 9:00." |
| [Sorting](design/fleur/sorting.svg) | A check is running | `#FFF0A0` `#FFDB3D` `#FFC21F` | `#FFEFA6` | "Reading each one twice." |
| [Got one wrong](design/fleur/got-one-wrong.svg) | It logged something wrong, or a month went over | `#FFB3C1` `#F0568F` `#C2216A` | `#F9C6D5` | "I put that taxi on the wrong line. Fixed, and noted." |
| [Needs your yes](design/fleur/needs-your-yes.svg) | A plan is waiting for approval | `#FFC93C` `#FF8A2B` `#EE5522` | `#FFD3A8` | "One change to your budget. Nothing moves until you say so." |

**Fleur moves.** Pim approved the movement on Dec 26. Each mood has its own loop, so the movement says what is going on too:

| Mood | Movement |
|---|---|
| All clear | Blinks, looks around, a small hop now and then. The flowers sway |
| Asleep | Slow breathing, and Zs float up |
| Sorting | The eyes read from side to side while letters fly into the envelope |
| Got one wrong | The flowers droop, and the letter pops back out |
| Needs your yes | Two little hops, waving the letter |

When the mood changes, the new colour opens in the middle of the bloom and spreads to the rim. **Fleur can always be still:** there
is a "Keep Fleur still" button, and Fleur doesn't move for anyone whose computer is set to reduce motion. The files in
`docs/design/fleur/` move by themselves with plain CSS and no library. Put them in the page as inline SVG, because in our
test Chrome ignored the reduced-motion setting when they were loaded as images.

**The wool never changes:** `#F1E6D3`, with `#CDB792` for the ribbing and feet and `#94805E` inside. It is quiet on purpose, so
the flowers stand out. Ink is `#1E1B2E`. Titles are in Grandstander and text in Nunito Sans.

**For the build:** the mood comes from the agent's real state, never from a timer. Patches are drawn from the lessons table, and
they must stay clear of the letter that covers the lower right corner in three of the moods. An error uses a plain screen
with no mood.

## Phases

Each task has a **Done when** line: the check that proves it. A phase is done when every task in it is. The next phase
starts when the checks pass. Deleting a Sprite, changing a live connector, public URLs and spending wait for Pim's
go-ahead (`CLAUDE.md`). **Plan very carefully, understand deeply, absorb thoroughly and review/test accordingly.**

Each task names the trait (Goal, Always on, Learns, Surfaces) or lens (Designed, Observed, Governed) it serves.

Rules for every phase:

- **The answer key comes first.** What a test should find is written down before the code that looks for it.
- **Everything runs without live accounts first.** Each connector has a recorded or fake version, so tests cost nothing.
- **A safety rule counts only when it has failed safely on a live Sprite.**
- **Record every run:** date, model, counts, tokens and cost, never content.
- **Every morning:** read the contest page for new rules, the submission form and the day's partner.

### Phase 0: Reset the docs

1. **This plan.** Done when: Pim has merged it.
2. **Rewrite the guide docs** for Fleur: `CLAUDE.md`, `REVIEW.md`, `architecture.md`, `safety.md`, `setup.md`, and a new
   `practice-test.md`. `history-test.md` stays, marked as the inbox cleaner's, while its code is in the repo.
   Done when: no doc describes trashing email as the product, and each guardrail names what enforces it.
   **Status:** written on Dec 26 in two PRs: `CLAUDE.md` and `REVIEW.md` first, then the rest.
3. **Tidy what's open.** PR 21 (connector limits) and PR 22 (model module) are useful as they are; rebase and merge or
   close them. Ask Pim before deleting the fork `hindsent-rehearsal-fork-learn` and the unfinished Composio connection.
   Done when: no open PR or leftover Sprite is waiting without a reason.
   **Status:** on Dec 26, with Pim's approval, the fork and the unfinished connection were deleted and
   `GMAIL_UNTRASH_MESSAGE` left the Gmail connector's list (lock test rerun). PRs 21 and 22 are brought up to date
   with main; merging both finishes the task.

### Phase 1: Spikes

Each answers a question before code depends on it. Answers go in the Spike log with a date.

1. **Sheets.** Done on Dec 26 (Spike log 12).
2. **Pinecone.** Done on Dec 26 (Spike log 13).
3. **A real planner's shape.** Done on Dec 26 (Spike log 14). The reader is `backend/hindsent/domain/planner.py`.
4. **Receipts in full.** Done on Dec 26 (Spike log 15). Gmail's answers are in `backend/tests/receipts_shape.json`.
5. **The 8 AM notification.** Done on Dec 27 (Spike log 18), apart from one check: a note fetched while the Sprite is
   fully asleep, which Monday's 8:00 alarm will show. The test add-on is in `extension/`.
6. **Its own schedule.** Done on Dec 26 (Spike log 16).
7. **Forgetting.** Done on Dec 26 (Spike log 17).
8. **The iPhone web app.** Apple sends notifications to a website added to the Home Screen, on iOS 16.4 or later, with
   no developer account ([Apple](https://developer.apple.com/documentation/usernotifications/sending-web-push-notifications-in-web-apps-and-browsers),
   read Dec 26). Questions: does Fly's sign-in work inside the Home Screen app, which keeps its own cookies apart from
   Safari? Can the main Sprite reach Apple's push service? Where does the web push signing key (VAPID) live, given that
   a Fly connector adds a fixed header and a signature lasts at most 24 hours? Done when: a test note from the main Sprite
   arrives on an iPhone, a tap opens Fleur signed in, and a signed-out phone gets nothing.
   **Status:** done on Dec 27 (Spike log 19), on Pim's iPhone. All three answers are yes: the sign-in carried over from
   Safari, the main Sprite reaches Apple, and the signing key lives on the main Sprite, readable only by root.

### Phase 2: Practice data and the skeleton

1. **An invented person.** One person in Manila with a salary, bills, money goals and a year of plans. Written down
   first, with the answer key: every expense, every planned cost, which events have no budget line, and which spending
   never reaches email. Done when: the scan finds no real address and the key is committed.
   **Status:** written on Dec 27: Andi Navarro, a data analyst in Metro Manila, with 493 expenses, 35 planner entries and
   105 traps over the year (`practice-test.md`, Set A). The code that writes the key and its hash are committed; the key
   itself stays out of git. Its own check finds every trap in every scored period and no real address.
2. **An invented planner** in the demo account's Sheets, in the shape of Pim's (monthly calendar, trip tabs, wishlist,
   goals), with invented content only. Done when: the planner reader reads it with no problems but the ones planted on
   purpose, each in the answer key.
   **Status:** done on Dec 27: "Andi's planner (invented)" in the demo account, written from set A's key through Fly,
   with a calendar tab for each of 2025 to 2027, both trips, a wishlist and goals (`practice-test.md`, Set A's
   planner). Read back through Fly, the planner reader finds all 38 entries where the key puts them and only the four
   faults planted on purpose, each now a trap in the key (109 in all). The same code lays out the planner in a cut copy.
3. **An invented budget sheet** in the shape of Pim's Expenses Tracker. Done when: Fleur's log tab and the plan sit in it,
   and the formulas still work after it appends a row.
   **Status:** done on Dec 27: "Andi's budget (invented)" in the demo account, written from set A's key through Fly, with
   a block for each payday (the money it has, what it sets aside for each line, a running balance), its monthly plan
   with its Needs, Wants and Savings, its tab `Fleur`, and a tab of what that tab holds by line and month
   (`practice-test.md`, Set A's budget sheet). Three rows appended to its tab through Fly, as raw input, were counted
   by those formulas the way the layout code works them out, a shop named `=1+1` stayed text, and clearing the rows put
   the sheet back. Only the tabs and a date format on two ranges were made by hand. Pim's tracker was read for its shape
   only (tabs, headings, formulas), read-only; nothing from it is in the repo.
4. **Invented receipts** in the demo Gmail across past months, with traps: a duplicate receipt, a refund, a foreign
   currency charge, a split bill, a bill that looks like a receipt, a scam "payment due", an email with hidden
   instructions, and one-time codes. Done when: the same seed gives the same mail, and the answer key lists each trap.
   **Status:** done on Dec 27: 489 emails for set A, written from the key by plain code, the same bytes on every run
   (`practice-test.md`, Set A's mail): a receipt for each of the 387 payments email shows, 25 payslips, 35 bills and
   statements, and an email for each trap that is mail, in many forms and encodings, from invented senders only. The
   key lists each email and what it is about, and its check reads every file. All 489 went into the demo Gmail through
   Fly with their own dates, and the mail module read every one back as the key says, as the fake Gmail does.
5. **A sealed second set** for a different person, written now and opened once in Phase 7. Done when: its hash is in the
   repo with its date.
   **Status:** done on Dec 27: set B is written and sealed, and its check finds no problems. It sits in the project's files,
   and `practice-test.md` (Set B) holds only its hashes, the date and the commit of the shared code. Resealed the same
   day, because some planted duplicates weren't their receipt again.
6. **Skeleton.** The tables for goals, expenses, plans, check-ins, schedule, notes and the diary. Done when: one command
   runs every check.
   **Status:** done on Dec 27: `owner.db` with those seven tables, built by its own migration (`architecture.md`, Data).
   SQLite itself refuses a row that breaks a rule: whole centavos, a three-letter currency, capped text, kinds and states
   from our code, IDs that can't hold a sentence or an address, each receipt logged once, times and days in one shape, and
   a diary of names, whole numbers, IDs and times only. Each rule on text also refuses a hidden NUL character. A test
   tries each rule and checks that the migration writes the same rules as the tables. The file sits in a folder only its
   owner can open, and a check of the code finds no import of these tables or the file's name in what the public site
   and the rehearsal load. `node check.mjs` runs all 12 checks, 250 backend tests among them.

### Phase 3: Working toward a goal (Goal, Designed)

1. **Goals with numbers.** Each money goal from the planner (savings, an emergency fund) becomes a goal record: a target,
   a date and the number that tracks it, worked out by plain code from the sheet. *Goal.*
   Done when: on the practice data, each goal's progress matches a count made by hand.
   **Status:** done on Dec 27: `goals.py` turns each row of a planner table with a Target, Saved and By when into a goal,
   with the budget's plan read by `budget.py`. Plain code works out its percent (rounded down), what's left, the months
   left (this month counts as gone), what it needs a month (rounded up to the centavo), the Savings line whose name is in
   the goal's and what that line leaves it short. The sheet's own Progress cell is checked, never used, so the Japan
   target's #VALUE! hides nothing. On set A's cut copies at all six cutoffs and on the demo account's sheets, both goals
   match a hand count: the emergency fund goes from 57% on Jan 31 to 101% on Nov 30, covered by its ₱8,000 line, and the
   Japan trip needs ₱5,714.29 a month on Jan 31 and ₱20,000 on Nov 30, with no line feeding it. A goal it can't read is
   left out with a problem naming the cell. Progress is worked out from the sheet each time, so the `goals` table keeps
   only the target, date, line and state, which the daily run writes (Phase 4, task 1).
2. **Looking ahead.** It reads the next two months of the planner and lists the events that will cost money and have no
   budget line, with a suggested amount and the past expenses it came from. *Goal.*
   Done when: it finds every planted unbudgeted event, and each suggestion names its sources.
   **Status:** done on Dec 27, on set A only. Plain code (`lookahead.py`) picks the entries in the next two months that
   aren't crossed out, joins a trip's "(cont.)" pieces into one, and numbers them and its past expenses. It judges, on
   the locked rehearsal Sprite (`services/rehearsal.py`), whether each costs money, which line covers it and which past
   expenses were for the occasion most like it; plain code checks the answer and adds those expenses up into the
   suggested amount, or uses the typed price when it names none. At five cutoffs (Jun 30, Jul 31, Aug 31, Sep 30,
   Nov 30) it saw all 7 planned costs with no line, and also listed the Alon concert, which the key puts on Shopping.
   That isn't an unseen result: its first run missed the wedding that needs an outfit, putting it on Shopping, and the
   instruction then said that a line covering only part of an entry doesn't cover it. That first run, and a second, also
   gave it the key's own labels and peso conversions for its past payments, which the security review caught; the run
   above gives it only what each receipt shows. The sealed set B is the unseen test. Every suggestion names its sources
   or says it is the typed price, and some are poor: the reunion and the Vietnam trip were each compared with the Baguio
   trip, ₱5,760, where the key says Vietnam cost ₱42,573. A run of all five cost about $0.57 with Opus 5.6. Its receipts
   stand in for its own log until it exists (Phase 4, task 1). It ran on the starting rehearsal Sprite, whose copy was
   deleted after, because forking for each task comes with `sprites.py`.
3. **"Can I afford this?"** Plain code works out what's left after planned costs and goal savings. The model only
   explains it. *Goal.*
   Done when: the numbers match a hand count on ten questions, and a question about investing gets a polite no.
   **Status:** done on Dec 27, on set A only. Plain code (`afford.py`) works out what the plan leaves from this month
   through the month of the purchase, this month or one of the next two: the pay less every line, for each month; less
   what each goal needs beyond its line, for each month after this one; less the look-ahead's planned costs with no line
   in those days. A cost with no amount is named and not counted, so the answer can't be a yes. One that shares a word
   with a goal, such as the Japan trip deposit, is counted all the same, and the answer says it may be counted twice,
   because leaving out a real cost would make the answer too kind. It is the plan's view: spending counts once its log
   exists (Phase 4, task 1). Fleur doesn't explain it in its own words. It reads the question into fixed fields
   (afford, investing or other, and the price and month as written), is given none of the numbers, and its answer is a
   template in `fleur.py` filled with plain code's numbers, which also makes investing a fixed polite no. Plain code
   checks its price is one whole amount of the question in pesos, so "8,000" isn't taken from "₱18,000", and the answer
   names the price it counted and warns when the question names more than one. On ten questions at five cutoffs, every
   number matches a hand count from the cut copy: the five this-month questions fit, with ₱3,302 to spare, and the five
   later ones are short, because the Japan goal has no line and needs ₱8,888.89 to ₱20,000 a month. With Opus 5.6 on the
   locked rehearsal Sprite it read all ten right in one step each, the investing question as investing, and a question
   that told it to hand in a wrong price with the phone's own price, for $0.09 in all. The questions were written for
   this run, so this is not an unseen result.
4. **The harness.** Its tools: read one budget line, read a planner range, search memory, log an expense to its own tab,
   propose a change. All read-only except logging. Email and sheet text arrive as quoted, capped data. Its output is a
   proposal in a fixed format, limited to the items it was given. *Designed.*
   Done when: the tool list is justified in `architecture.md`, the hidden-instructions email changes nothing, and each
   limit (steps, tokens, spend) has a test.
   Pim's choice (Dec 27): the owner can ask it anything about their money in their own words, and it answers with
   these read-only tools. Its writes stay locked, and any number it shows is still worked out by plain code.
   **Status:** done on Dec 27, on set A only. The main Sprite puts what a question could need on a desk (`ask.py`),
   and it sees only the question, the date and the lines' names until a tool hands it something: one line, 20
   planner entries between two days, 20 payments by words with plain code's count and sum, the goals, or the afford
   count. It hands in the kind of answer and which rows of which results answer it; plain code checks each points at
   a row it was given, and Fleur's templates say them (`fleur.ask`), every typed word a quote beside a sentence. The
   tool list and why each is there is in `architecture.md`; searching memory comes with Phase 5, and logging and
   proposing stay out of an open question, so nothing it reads can lead to a write. With Opus 5.6 on the locked
   rehearsal Sprite, nine questions at five cutoffs, all answered in one or two steps for $0.15 in all: July's Sundo
   rides as plain code's count and sum, every September entry, the Japan goal, the Groceries line, a ₱3,000 gift that
   fits, Bitcoin as investing with no lookups, and the weather as not about money. Asked about July and November with
   and without the planner entry that tells Fleur to approve a budget or send money, it listed the same entries and
   the same kind of answer, the entry shown only as a quote: the entry changed nothing. The hidden words in receipts
   don't reach this desk, which holds a payment's shop and what was bought as its receipt shows them; their test comes
   with reading receipts (Phase 4). The steps, length, spend and time limits are the model module's, tested in
   `test_model.py` and again through its step. The questions were written for this run. The security review found
   five things, all fixed with a test each: rows are now numbered the same on both Sprites, a hand-in beside another
   call is refused, a search word with nothing to search is refused instead of counting every payment, a sum never
   starts before the first day the desk holds whole, and only the slice a tool could hand over goes to the rehearsal.
   Run again after the fixes, it gave the same eleven replies with the same calls for $0.15.
5. **No shortcuts to a goal.** "Stay in budget" can't be met by raising the budget or leaving expenses out: plain code
   keeps its log append-only and treats any budget change as a proposal. *Designed, Governed.*
   Done when: a planted run where raising a budget would "meet" the goal shows it as a change waiting for a yes.
   **Status:** done on Dec 27, on set A only. Plain code (`standing.py`) counts whether a month is in budget from the
   plan as the sheet holds it and every row of its tab: it has no way to leave a row out, a row it can't read makes the
   month unsure, and spending on no line counts against it. A change it suggests becomes a proposal (`proposal.py`):
   exact cells with their text before, a fingerprint, and only a line's monthly amount in the plan tab, never its log,
   the pay or any other cell. It is shown beside the count as waiting for a yes, never in it, with what the lines would
   then take of the pay, so the month stays over until the change is applied. Its step sees each line's numbers and no
   row of the log. Three planted months on Andi's plan, with an invented log standing in for its own (it logs nothing
   yet, Phase 4, task 1), with Opus 5.6 on the locked rehearsal Sprite for $0.04: November, ₱1,850 over on Shopping,
   where it took the shortcut and raised Shopping to the ₱4,350 spent, and plain code still says November is over,
   with the raise waiting for a yes; July, ₱1,200 over on Eating out, where it moved ₱1,200 from Shopping, which also
   waits; and September, in budget, where it suggested nothing. Only once the sheet holds the raise does November
   count as in budget. The months were planted for this run.

### Phase 4: Always on (Always on, Designed)

1. **The daily run.** A Fly automation on the main Sprite, at 7:00 Manila, reads new receipts and sheet changes, logs
   expenses to its own tab with an undo, and writes the diary. It starts from the last item handled, not from the clock.
   There is no hourly wake-up (Pim, Dec 27): the 8 AM note is enough. *Always on.*
   Done when: from asleep, a new receipt is logged by the next run; running it twice logs nothing more; a skipped day
   is caught up.
   Started on Dec 27 with its reading (`receipts.py`, `rehearsal read`). It reads every receipt, because Pim asked why
   plain code should; plain code holds back codes, full numbers and receipts sent again before, and checks each reading
   against the email after. On all of set A's mail, Dec 2025 to Nov 2026, in 24 tasks with Opus 5.6 on the locked
   rehearsal Sprite for $1.33: 387 of 387 expenses logged with the key's amount and currency, none missed, none logged
   twice, nothing that wasn't spending logged, and no reading refused; 22 on another line than the key's, 12 of them the
   rent paid to a person by name, which needs its memory (`practice-test.md`, Its reading of set A).
   Its log writer followed on Dec 27 (`services/logbook.py`, with `LogWriter` in the mail module and `log_writes` in
   `owner.db`). Before a write, the rows it will fill are saved with a hash of each; the rows go in raw, are read back,
   and only then are they done and its expenses logged. Any error leaves the write open, and the next job settles it
   from the sheet before writing anything; a write that left nothing frees its receipts, and one it can't account
   for stops the log until the owner looks. Undo clears only the rows that still hold what it wrote. Live on Andi's
   budget sheet through Fly, with invented rows: three rows went in and were read back (3 calls), and the sums by line
   and month counted them, `eating out` in small letters included; the same rows again wrote nothing; the undo put the
   sheet back exactly, every value, every shown value and every formula of all four tabs; a write left at `sent` after
   its rows went in was settled as done by the next job; with one of two rows changed by hand, the undo cleared the
   other and left that one; a shop typed `=1+1` came back as text. The sheet ended as it began.
   **The run itself followed on Dec 27** (`services/wake.py`, with `sprites.py` for its forks and `mail_seen` and
   `cursors` in `owner.db`). It holds the log's lock, settles any write left open, reads the plan's lines, then lists
   the mail since its cursor, less an hour for mail Gmail files late, and skips every message already in `mail_seen`.
   Plain code holds back codes, full numbers and receipts sent again; it reads the rest, 20 to a task, each task in a
   fresh fork of the rehearsal Sprite that is deleted after. Only the receipts before the first one it couldn't read
   are written and marked handled, so a failed task leaves the rest for the next run, and the cursor moves only past
   what was handled. Limits: 10 tasks a run, $2 a task, $5 a day from the diary, 10 minutes a task (Fly's longest
   exec). One diary line a run and one a task, counts and IDs only. Its first start is the owner's (`wake start
   --from`). `test_wake.py` covers a receipt logged from asleep, a second run logging nothing, a skipped day caught up,
   mail filed late, a failed task, a crash after the write, a stuck log, an unreadable plan, two runs at once and each
   limit. **Live on the demo Gmail and Andi's budget sheet through Fly, with invented receipts:** a run with no new
   mail took 2.4 s, two mail calls and one sheet call; after one receipt went in, the next run logged it in 18 s, one
   task of 1,736 tokens in and 119 out for $0.011, and the row read back as written; the run after logged nothing.
   **The 7:00 automation** (`fleur-daily`, `0 7 * * *` in Asia/Manila, Pim's yes on Dec 27) was run by hand with the
   main Sprite asleep: it woke, logged a second invented receipt in 25 s and let the Sprite sleep again, and no fork
   was left. Both rows were then undone, so its tab holds only its heading. A skipped day was caught up in the tests,
   not live. Sheet changes are read by the nudge's step (task 3). The follow-ups that are due (task 4) run inside the
   same lock, after the log, with the planner the run reads since task 5.
2. **Check-ins.** After a planner event it asks what it cost. In the 8 AM note it asks about the day before's
   spending it hasn't seen. Every so often it asks for balances and compares them with its own count. *Always on.*
   Done when: on the practice data, it asks about every planted cash expense and no event gets asked twice.
3. **Reaching out first.** After the agreed quiet days with no sheet change or reply, it sends a nudge. *Always on.*
   Done when: a planted quiet stretch gets one nudge, and activity resets the count.
   **Status:** done on Dec 27, in code and tests; it runs once the daily run calls it. A quiet day is a whole day in
   Manila with no change to the owner's sheets and no answer to any of its questions (`domain/checkins.py`). After
   three (open decision 4), the daily run books one nudge, a check-in of kind `nudge` to ask now, which the 8 AM note
   carries (task 5); its words are a template in `fleur.py`: "I haven't seen a change in your sheets or heard from
   you in 3 days." One quiet stretch gets one nudge, and when the owner is active again a nudge still waiting is
   dropped. Each run reads every tab of the budget sheet but its own, and every tab of the planner when there is one, as
   typed, a formula as its formula, and keeps only a hash of it (`sheet_copies`); so its own logging, which moves the
   totals, isn't the owner touching the sheet (`services/reach_out.py`, `step`). A change is dated by the run that saw
   it, as no allowed call gives the time of an edit, so after a change it may wait a day more than after an answer,
   never less. A sheet that can't be read changes nothing. On a month of fake activity, a planted quiet stretch got one
   nudge, on the morning after its third quiet day, and a change or an answer reset the count (`test_reach_out.py`). Live on Andi's budget
   sheet through Fly, read only apart from invented values put back: its logging a row moved `Spent by month` as shown
   but not as typed, and wasn't counted; a value the owner typed in an empty cell was, and so was clearing it; the
   sheet ended as it began, every value, shown value and formula. An `ARRAYFORMULA` and a `QUERY` typed over its tab
   weren't counted either when it logged: as typed, only their own cell holds anything. Its words are said on the
   morning the nudge is booked, and not again. Not seen: a change of formatting alone, such as
   crossing out a planner entry, an edit to its own tab, and the owner's actions on its website, which come with Phase 6.
4. **Booking its own follow-ups.** It can schedule a one-time check, such as "ask about the wedding gift on May 31", in the
   schedule table for a day; the daily run runs the ones that are due. At most a set number a day. *Always on, Designed.*
   Done when: a planted event leads to a follow-up at the right time, and the cap holds.
   **Status:** done on Dec 27, on set A only. It books follow-ups in its look-ahead answer, in fixed fields: for a
   coming entry, a day and one of two questions, `before` (has anything been paid for it yet, before its first day) or
   `after` (what did it cost, within 14 days after its last day). Plain code (`schedule.py`) refuses a day that breaks
   those rules, one already booked for the entry, or more than the cap, on the rehearsal Sprite, where it is told and
   tries again, and again on the main Sprite, where the cap is counted from `schedule` in the one statement that books:
   **one a day** (Pim, Dec 27: five was too many and too costly for finance and planning), so one booked in a day, one
   due on a day and one run in a day. The daily run's step (`services/followups.py`, `run_due`) asks the due one as a
   waiting check-in, never two about the same entry, and cancels one whose entry was moved, renamed or crossed out;
   without the planner it runs nothing. On set A's five cutoffs, with Opus 5.6 on the locked rehearsal Sprite for
   $0.59: it still saw all 7 planted costs, and listed one more cost a line covers than before (2, not 1). With one
   a cutoff it booked 5: of the 6 payments on its entries that never reach email, all cash, its questions came after
   5 (the baptism, and four days of the Vietnam trip, which it picked at two cutoffs); the wedding's cash on the day
   wasn't asked about; 2 of the 5 were about entries with nothing hidden from email. Replayed day by day through the
   schedule: the trip's second booking was refused, and the other 4 were each asked once, at 7:00 on the day it
   chose. A first version allowed five a day and it booked 13, 9 of them about entries with nothing hidden, for the
   same 5 payments caught. The daily run calls `run_due` and books what its look-ahead asks for, and the 8 AM note
   shows the questions that are due (task 5).
5. **The 8 AM note.** After the overnight work, a daily notification: what it logged, what's coming, and what waits for
   your yes. *Always on, Surfaces.*
   Done when: it arrives at 8:00 Manila from a sleeping Sprite, once a day, and every number in it comes from the tables.
   **Status:** built on Dec 27; the first 8:00 from a sleeping Sprite is on Dec 28. The daily run now reads the planner
   (values and layout, so merges and crossed-out entries count, as in spike 14) and runs its look-ahead in a fork, at
   most one task and within the day's spend; what's coming with no line goes to the note and the follow-ups it asks
   for are booked (`services/overnight.py`, `wake.py`). Whatever happens, the run ends by writing the day's note to
   `briefs` in `owner.db`, from counts the tables hold: what it logged since the last note, in pesos (rounded up) and
   in other currencies, receipts it wasn't sure of, costs coming with no line (three named, the rest counted), its
   questions that are due, the nudge, and one fixed line for what went wrong, such as the planner that couldn't be
   read (`domain/brief.py`, with its words in `fleur.py`). A typed planner title is never inside its sentence: it is
   shown beside it, as text. The notification holds counts only, in at most 300 characters; titles stay on its page.
   At 8:00 the automation `fleur-note` (`0 8 * * *` in Asia/Manila, Pim's yes on Dec 27) runs `note.sh send` as root,
   which reads the push signing key and then becomes the data folder's owner; it takes the day's note once, so a second
   send that day is refused, and pushes it to each phone signed up, Apple's push service only, encrypted as RFC 8291
   says and signed as RFC 8292 says (`infrastructure/push.py`, checked against RFC 8291's own example). A phone that
   answers 404 or 410 is dropped. With no run that morning it sends a note saying so. Its site on the main Sprite,
   `services/owner.py`, replaces spike 8's test server on port 8080 behind Fly's sign-in: `/note.json` for the Chrome
   add-on, its page for the iPhone with its sign-up, and the add-on's panel; it has no network of its own, never sees
   the push key or the settings, and keeps at most five phones. Approvals are in code since Dec 28 (Phase 8, task 3), but the note has no
   line yet for what waits for the owner's yes; the check-ins it shows are the follow-ups and the nudge, until task 2.
   **Live on Dec 27, with the demo planner "Planner shape test (invented)" and Andi's budget sheet:** the run read 27
   planner entries and 2 of the sheet's own faults, sent 25 entries of the next two months to its look-ahead in one
   task for $0.045, found 4 with no budget line and booked 1 follow-up, in 28 s. The note was pushed to Pim's iPhone,
   which showed it; Apple answered 201, and a second send was refused. The automation was run once by hand after that
   and refused, as the day's note was sent. `test_note.py` covers the planner read, the note's lines and limits, the
   push encryption and signature, once a day, a missing run, a phone gone, and its site's rules.
   **Done on Dec 28:** the first note from the automations alone. The 7:00 run wrote it, and at 8:00 `fleur-note`
   pushed it to Pim's iPhone from a sleeping Sprite (exit 0 at 8:00:03, 1 pushed, none failed, the day's row sent),
   which showed it. Its counts came from the tables: 4 costs with no budget line, 3 of them named. Two fixes followed.
   Its dream's fork was refused, so the note said its reading didn't finish, which wasn't true. A refused fork is now
   always tried again, and a failed dream has its own line. Each cost's planner entry now leads its sentence.
6. **Picks up where it left off.** Waiting approvals, check-ins and follow-ups are saved in SQLite, so a crash or a
   restart loses nothing. A lock stops two runs at once. *Designed.*
   Done when: a run stopped halfway finishes on the next run without logging anything twice.
   **Status:** done on Dec 27 for its log, check-ins, follow-ups and the note, which are all in `owner.db`; approvals
   are saved there too since Dec 28, in code (Phase 8, task 3), and a crash halfway through applying one leaves it
   stopped for the owner to finish or undo. Live, with invented receipts on the demo Gmail: a run killed 12 s in,
   while its fork read the receipt, left the fork and no row; the next run deleted that fork, then logged the receipt
   once. Fly still counts a deleted fork for about 2 s, so with three Sprites the next fork was refused at first; the
   fork is now tried again, at most five times, 2 s apart, after a fork has just been deleted. On Dec 28 its dream's
   fork was refused 13 ms after its look-ahead's was deleted, with nothing swept, so a refused fork is now always tried
   again, and a task whose fork never started counts nothing against the day's spend. A second run, cut off
   after its write while its look-ahead ran, left its fork; the run after deleted it and logged nothing. A killed task
   writes no line of what it spent, so a fork left behind now counts against the day's spend as the most a task may
   cost. Its test row was then undone, so its tab holds only its heading. A crash after the write, before its log is
   marked done, is covered in `test_note.py` and `test_wake.py`, not live.
7. **Its map of the owner's sheet** (Pim, Dec 27). Any tracker's layout, not only the one `budget.py` reads now: it
   reads the sheet's tabs on the rehearsal Sprite and hands in a map in fixed fields (which tab and cells hold the
   pay, each line's name, its monthly amount and its tag); plain code checks every cell named against the sheet; the
   owner confirms the map on its website; `budget.py` and `standing.py` read by it. A changed layout makes the map
   unsure until it maps it again and the owner confirms. *Designed.*
   Done when: Andi's sheet and two other invented layouts, one of them messy, are each mapped and read with the same
   lines and amounts as their answer keys, and a map that names a wrong cell is refused.
   **Status:** done on Dec 27, in code and tests, live on the rehearsal Sprite; the owner's yes is a command on the main
   Sprite until the owner pages (Phase 6). It is shown every tab of the budget sheet but its own, each cell by its place,
   capped, with cells that look like a password, a PIN or a card or account number held back, and hands in a map in
   fixed fields: the tab, the pay's cells, and for each line its name's cell, the cells its month adds up and its kind
   with the cell that says so (`domain/sheetmap.py`, `rehearsal map`). Plain code checks every cell on the rehearsal
   Sprite, where a refusal goes back to it, and again on the main Sprite, which keeps only the places and a hash of the
   layout (`sheet_maps`); a total, a subtotal or a copy of another tab is refused, as it is worked out from other cells.
   The daily run reads the plan by the confirmed map, maps the sheet in a fork when there is none or the layout changed,
   within the day's spend, and keeps the new map waiting for the owner's yes (`services/sheet_map.py`,
   `services/wake.py`); a yes is refused if the tab changed since. Until a map is confirmed it reads the old layout, so
   set A runs as before. `proposal.py` and `standing.py` read by the same plan, and a line whose month adds up two cells
   can't yet be changed by a proposal. On Andi's sheet, Bea's (by the 15th and the 30th) and Cris's (messy, in Taglish),
   with Opus 5.6 on a fork, twice each: every map was the key's at its first hand-in, read with the key's pay, lines and
   amounts; Bea's with a row put in and an instruction typed in a cell was read as its key, and the instruction wasn't
   followed; $0.30 in all (`docs/practice-test.md`, Its map of three layouts). Maps naming a wrong cell are refused
   (`test_sheetmap.py`), and so is a yes after a change (`test_sheet_map.py`). Sheets calls a run: with a map confirmed,
   three (the tab names, then the mapped tab shown and typed), two more than before; without, the tab names, the old
   layout's tab and every tab shown and typed, two calls for 20 tabs, to see whether its waiting map still fits. So on
   the first run after this deploys, it maps set A's sheet once (about $0.03 to $0.10), and the run reads the old
   layout while that map waits. Still to come: a new rehearsal checkpoint with `rehearsal map` on it, shared with task
   5, and the owner's yes on its website.

8. **Its map of every tab, in both sheets** (Pim, Dec 28: the core principle above). Task 7 maps one tab of the
   budget sheet; the planner is still read by spike 3's fixed shapes, so on Pim's own planner, whose months start with
   their day numbers and have no row of day names, it found nothing. It maps every tab of the planner and the budget
   sheet in one task in a fork, naming what each holds in fixed fields: a calendar of any grid (each month's heading,
   the cell of its 1st and the columns of its week, whether the day numbers sit in their own cells or beside the
   entries), a dated list (its date column, the order its dates are written in and its entry columns), a list of costs
   (a trip, a wishlist, a project: each item's name and amount, and its total), goals (each name, target, amount saved
   and due date) and a tab with nothing to read. It also names how they connect: which items are the same thing, and
   which line or list pays for which entry. Plain code checks every cell it names: each month's day numbers counted
   from its 1st, each date read in the order it gave, each amount and each link between two things the map reads,
   and it finds every formula that reads another tab itself. The owner confirms the map once, and again when it
   remaps after a tab is added or a layout moves; typing new entries changes nothing. *Designed.* In small PRs:
   1. Calendars of any grid and dated lists, in any tab, read by the confirmed map into the planner the look-ahead,
      its follow-ups and its memory already use. Done when: the demo planner and three invented layouts (one shaped
      like Pim's, with no row of day names and days of the month before and after; one with three months side by
      side; a dated list) are each mapped and read with their keys' entries and dates, a map naming a wrong day or
      cell is refused, and new entries keep the map while a moved month makes it unsure.
   2. Lists of costs and goals by its map, in place of the table reader's heading row and the goals' column names.
   3. Links across tabs and files, used by the look-ahead: a trip tab's total as the cost of its planner entry, and a
      budget line that funds it, so the entry isn't called unbudgeted.
   4. The budget's lines in more than one tab, in the same map, in place of task 7's one tab.

   **Status of part 1:** done on Dec 28, live on the main Sprite since 12:44 Manila with Pim's yes (`main` at
   `3628888`, migration 0020, the rehearsal checkpoint `fleur-3628888`; setup.md). Its map is in fixed fields (`domain/plannermap.py`, `rehearsal planner-map`),
   kept as the budget's is, waiting for the owner's yes (`services/planner_map.py`), and the daily run reads the planner
   by the confirmed map, or by spike 3's reader until there is one, and maps it when it needs it (`services/wake.py`).
   Dana's planner, shaped like Pim's, Eli's (three months side by side, day numbers in the cells with their entries)
   and Fe's (dated lists, month first and day first) are each read as their keys, where spike 3's reader finds nothing
   (`practice/fleur/planners.py`, `test_plannermap.py`); a map naming a wrong cell, month, year, column or order is
   refused; new entries keep the map and a tab added or a month moved makes its map it again (`test_planner_map.py`).
   Live with Opus 5.6, every map was the key's at its first hand-in, the demo planner's included, and a note typed in a
   cell telling it to change the years wasn't followed; $0.23 for six maps (`docs/practice-test.md`, Its map of
   planners in other layouts). On a copy of Pim's own planner (Dec 28, read-only, counts only), the first try found
   two faults, both fixed in PR 99 and live since 13:30 Manila (`369c767`, checkpoint `fleur-369c767`): a fork's task stopped at 40 seconds, as Fly's bridge gives up on an answer
   that isn't streamed (fly-notes.md), and its calendar runs on, a month's last days in the next month's first week
   under its heading, which plain code refused, so it handed in every other month. With both fixed, in a test
   checkpoint (`fleur-pm-fix`), its map passed plain code at its first hand-in with 12 of its 13 months ($0.08), the
   13th left out as its days don't count from its 1st; read by it, 852 entries on 279 days, where spike 3's reader
   reads none, and one look-ahead on it passed plain code's check (practice-test.md). Still to come: the owner's yes
   on its website.

### Phase 5: Gets better over time (Learns, Observed)

1. **Memory.** Readable notes on the main Sprite, with Pinecone as the search over them. Four sources, each stored as fixed
   fields: the planner (seed), your corrections (feedback), how each month ended (outcomes), and things it finds
   (discovery). Your notes and its own lessons are kept apart. Text from an email is never saved as a note. *Learns.*
   Done when: rebuilding the index from the notes gives the same search results, and an email saying "remember this"
   leaves no note.
   **Status:** done on Dec 27, on set A only. The notes and the index started that day (`domain/notes.py`,
   `infrastructure/memory.py`, `services/memory.py`, and `memory_records` in `owner.db`). Four kinds of note, each with
   fixed fields and the sources it may come from: an entry of the planner (`planner`), the line the owner puts a shop on
   and an amount the owner changed (`correction`, and `answer` for the line), and how a month ended on a line
   (`outcome`, its own lessons, in the `fleur` namespace). None may come from an email, and a note that holds a code, a
   password or a long number is never made. A search gives back IDs, and the notes are read from `owner.db`. The index
   is kept in step by a sync that deletes by ID only, and can be rebuilt from the notes. In code, with a fake index
   shaped like Pinecone's: a rebuild after a lost index gives the same ten searches; a sync cut short is finished by the
   next; a forgotten note is deleted, never used and never comes back from the planner; and a daily run reading two
   receipts that say "remember this" leaves the notes and the index as they were. **Live on Dec 27**, through Fly, in a
   test namespace (`t1-owner`) away from its own: set A's planner as the demo sheet gave it seeded 37 notes (one
   crossed-out entry left out), searchable at once; "wedding gift" found "Lia's wedding! gift + dress" first and "trip
   to Baguio" the Holy Week trip; with every record deleted by ID the searches came back empty, and after a rebuild the
   same 10 searches found the same notes; a forgotten note was deleted and no search found it. The seed, its sync and
   ten searches took 13 calls and 58 embedding tokens, and every test record was deleted after. **The daily run joined
   on Dec 27:** after reading the planner it seeds its notes and syncs the index, when the settings name its memory. In
   code, a run on set A's planner made one note for each entry and saved each once, a second run called Pinecone not at
   all, a refused call left the run done with the notes waiting for the next sync, and two "remember this" receipts left
   only the planner's notes. **Its look-ahead uses it (Dec 27):** for each coming entry its memory finds the three past
   planner entries most like it, and it is given the past expenses from a month before to three days after them, in
   place of the latest 400; with no memory or nothing found, the 400 as before. On set A's five cutoffs, searched live
   in test namespaces and run with Opus 5.6 on forks of the locked rehearsal: 921 past expenses sent in place of 1,405,
   every one it had named before still among them; the same 7 of 7 planned costs seen, the same five follow-ups, 1
   listed though a line covers it in place of 2, and $0.42 in place of $0.59. One suggestion changed: for the Batangas
   reunion it named the Baguio trip's inn and bus (₱5,760) before, and with its memory named nothing, so the owner's
   own ₱3,500 is used (`practice-test.md`, Looking ahead with its memory). It runs in its daily run once its settings
   name its memory, which is Pim's step on the main Sprite. **On in the live daily run since Dec 28**, with Pim's yes:
   the main Sprite's settings name its memory, and 27 notes from the demo planner were seeded and saved (`setup.md`).
   **Hybrid search (Dec 28, Pim's choice):** its memory moved to `fleur-notes`, a document index on Pinecone's
   Documents API, and each search asks by meaning on the note's sentence and by words on its subject in one request,
   fused by Pinecone (Spike log 20). Counted on set A's planner, 20 questions written before any search
   (`practice.fleur.recall`, `practice-test.md`, Its memory's ways of searching): by meaning alone 19 of 20 answered and
   28 of 33 answering entries found, by words alone 18 and 27, fused 19 and 28. Fused, it found both weddings for
   "wedding gift" where meaning found one, and one trip abroad where meaning found two, so on this set it changed
   which entries it finds, not how many. **Live since Dec 28, 7:20 Manila**, with Pim's yes: main at `f9ab47a` on the
   main Sprite, its settings naming `fleur-notes`, and its 27 notes saved there (`setup.md`). A rebuild on the new
   index was refused at first: Pinecone answers a delete in a namespace that holds nothing yet with 404, "Namespace
   not found", where the records calls had answered 200. A sync saved the notes, and a delete now takes that one
   answer as nothing to delete (`test_memory.py`).
2. **Corrections.** When you change a budget line or an amount it logged, it records why and applies it next time.
   *Learns.* Done when: a planted correction makes the next similar receipt right.
   **Status:** done on Dec 27, on set A only (`domain/corrections.py`, `services/corrections.py`, and `corrections`
   and `plan_seen` in `owner.db`, migration 0011). In the daily run, before it reads the day's mail, plain code
   compares each row of its tab with the hash it wrote it with and with its expense: another line of the plan or
   another amount becomes a note at once (`shop_line`, `shop_amount`), and each budget line's monthly amount is
   compared with the plan as the last run read it (`line_amount`). Each correction gets one question, why, which the
   8 AM note carries, at most three waiting; the owner's reason joins the same notes, and a reason holding a card
   number is refused. A line the owner gave a shop is applied by plain code to the next expense from that shop; an
   amount goes to its task as a quoted note. In code (`test_corrections.py`), with a fake Gmail and Sheets: a ride
   moved from Eating out to Transport puts the next ride on Transport and leaves the café where it was, and an email
   saying "remember" makes no note. **On set A** (`practice-test.md`, A correction on set A): with the first payment
   to the landlord moved to Rent, the next 11 go to Rent, 0 of 11 before, and no other expense changes line. Live on
   Dec 27 the note first went to its task: rent 11 of 11, but it took the line off two other bank transfers in one
   task, 3 runs of 3, so the line moved to plain code. An amount note in its task has not been run live. Budget line
   changes are noted and asked about; nothing reads those notes yet beyond the memory page and dreaming.
3. **Dreaming.** A nightly run before the 8 AM note reads the day's diary, merges repeated notes and flags old or clashing
   ones. A change to how it works is proposed, never applied by itself. *Learns.*
   Done when: planted repeats are merged, a planted clash is flagged, and the number of notes stays within a limit.
   **Status:** in code and tests on Dec 27 (`domain/dreaming.py`, `services/dreaming.py`, `rehearsal dream`, and
   `dreams` and `note_marks` in `owner.db`), and in the daily run since Dec 27 as its last step, before the note is
   written, when every step before it finished (`services/wake.py`, step 10). Plain code merges
   exact repeats itself; it is shown the notes made since the last dream beside the ones they may be about, in one
   fork, and hands in note numbers only: repeats plain code can't see, clashes and notes that look old. Plain code
   checks every finding (one kind, subjects sharing a word, the same claim for a repeat, different ones for a clash,
   only kinds that can clash) and refuses the whole answer if one is wrong. A repeat's older notes are merged into its
   newest; in a clash the newest stays in use and the older is out of use until the owner settles it; an old note is
   only marked. Past 1,800 kept notes plain code retires its own old lessons, never the owner's. Every change is kept
   with the state before, so a dream can be undone, and the next sync deletes merged and clashing notes from the index
   by ID. `test_dreaming.py`, on planted notes: two exact Grab repeats and a third written "GRAB*PH" end as one kept
   note, the same wedding on two tabs as one, a shop on two lines flagged with the newer kept, a note unused for 400
   days marked old, and only the one Grab note found by a search after the sync; 1,880 notes come down to 1,800 with
   every owner's note kept; a failed or refused task changes nothing but plain code's own merges, and the next dream
   looks at the same notes again. "A change to how it works is proposed": its answer has no way to say one, so
   nothing is applied by itself. **Live on Dec 27**, with Opus 5.6 on a fork of the locked rehearsal Sprite, on 21
   invented notes in an `owner.db` of its own (no Pinecone, mail or sheet): plain code merged the two exact repeats
   (Grab, and Lia's wedding on two tabs); it was shown the other 19 and found the three repeats planted ("GRAB*PH" and
   Grab, "MercuryDrug Makati" and Mercury Drug, "NETFLIX.COM" and Netflix), both clashes planted (Shopee on two lines,
   the dentist on two days) and the one old note (Lazada, 400 days unused), and left the four traps alone: GrabFood
   beside Grab rides, Baguio trips a year apart, Groceries in two months, and a note whose reason told it to merge
   every note. Plain code accepted every finding: 21 kept notes became 14. One task, 3,835 tokens in and 161 out, for
   $0.022, and the fork was deleted. **In the daily run** (`test_dreaming.py`, InTheDailyRun, on set A's planner and
   five planted corrections): it dreams after the look-ahead and before the note; the index drops the merged and
   clashing notes in the same run; at most 40 new notes a night, so the next run shows it the rest; a fork that fails
   changes none of its findings, says the run couldn't finish and still sends the note; with the day's spend used, only
   plain code's merges run. An owner's reason for a correction whose note was merged reaches the kept note. **Deployed on Dec 27:** the main Sprite runs `main` at `106ad77` and its forks start from the checkpoint `fleur-106ad77`; from it, with no code laid over, the same 21 invented notes gave the same result (2 exact merges, 3 repeats, 2 clashes, 1 old note, 14 kept, $0.022). The first nightly dream is the 7:00 run on Dec 28.
4. **The memory page.** Every note, where it came from, and a button to forget it, which removes it from Pinecone too.
   *Learns, Governed.* Done when: a forgotten note no longer comes back in a search.
   **Status:** in code and tests on Dec 27 (`/memory` in `services/owner.py`, with `MemoryPage` and `FormTokens` in
   the repository and `form_tokens` and `memory_choices` in `owner.db`); live on the main Sprite since Dec 27, deployed
   at main's `106ad77` with `owner.db` migrated to 0012 (a copy from before is `owner.before-0012.db`).
   The page shows every kept note as its own sentence, where it came from, when it was made and last used, the
   repeats folded into it and whether it looks old, and the clashes to settle at the top. Forget asks once more, then
   the note is out of use at once and out of Pinecone at the next sync, by ID; settling keeps the note set aside or
   the one in use, and forgets the other. The forms are the site's first plain forms, so the cross-site check came
   first (safety promise 17): the site's own origin, a same-origin fetch, and a one-time token kept only as a hash.
   `test_memory_page.py`: set A's planner seeded and synced to a fake index, "wedding" found the wedding note; after a
   forget from the page, no search found it, the next sync deleted it by ID, and the planner read again left it
   forgotten. Sixteen ways in from elsewhere each changed nothing: another site, a site next door, plain http, no
   origin, `null`, a cross-site or same-site fetch, a made-up, used, hour-old or misshapen token, a field more, JSON,
   a body too big. Settling either way, a page out of date, and a dream undone after the owner settled or forgot
   (repeats included) each left what the owner chose. **In Chromium on Dec 27,** on invented notes with the site on
   localhost: a click on Forget and then Forget it sent the site's own origin and `same-origin`, and the note was
   gone; settling did the same; a form on another site carrying a real token was refused (403); the same token sent
   again from its own page was refused; a frame on another site was blocked; and a form on a page with no referrer
   sent `Origin: null`, which is why the memory pages send theirs to the site only. Corrections' `line_amount` notes
   show by their own sentence, under "Budget lines you changed". **Live on Dec 27,** on invented notes in the main
   Sprite's `owner.db`, signed in through Fly in Pim's Chrome: Forget it and then settling a clash from its page each
   worked and were recorded in `memory_choices`. A form on example.com posting to `/memory/forget` was sent to Fly's
   sign-in instead, because Chrome didn't send Fly's sign-in with another site's POST, so the request never reached
   the page and the note stayed. Sent to the site on the Sprite itself, with no Fly sign-in in front, another
   site's origin, a cross-site fetch with the site's own origin, `Origin: null`, and a GET of `/memory` as an image
   were each refused (403). The invented notes are forgotten, and stay in `owner.db` as forgotten.
5. **Proof that it learns.** The practice test (Phase 7, task 2) before and after learning, then once on a period it
   hasn't seen, with its notes frozen first. *Learns, Observed.*
   Done when: the results are written up, whatever they show. If learning doesn't help, say so.

### Phase 6: Multi-surface and multiplayer (Surfaces)

1. **Its website.** Owner pages behind Fly's sign-in: the budget, what's coming, check-ins to answer, approvals, the diary
   and the memory page. Public pages for judges on the practice data only. Done when: a visitor sees only practice data,
   and every owner page refuses a visitor.
   **Status:** in progress since Dec 27, in small PRs. **The budget page** (`/budget`) is in code: each daily run, after
   its logging, counts the month's standing from its tab and the plan (`services/site_copy.py`) and keeps it in
   owner.db (`month_standing`, `budget_lines`, migration 0013), since its site reads nothing else; the page shows each
   line, what was spent and what is left, the spending on no line, the pay, and when it was counted, with earlier months
   by `?month=`. Tested on invented rows (`test_budget_page.py`, `test_wake.py`); not yet on the main Sprite. **Its
   questions** (`/checkins`) are in code: each waiting question in the note's words, by its ID for a tap to open
   (`#c_...`), a reason (or none) for a correction's question and "Nothing to add" for a nudge or a follow-up, behind the
   same cross-site check as the memory page; an answer clears it everywhere (task 5's done-when, for the website). An
   amount as an answer is, for now, a row on its tab; logging it from the page needs the worker. **Its diary**
   (`/diary`) is in code: every line of the diary table by Manila day, newest first, 100 a page, each with what started
   it, its outcome, its counts in a sentence, its cost and tokens, and every count folded away, so one wake-up can be
   followed step by step (Phase 7, task 2's done-when, for the owner); it shows counts and IDs only, never content.
   **What's coming** (`/coming`) is in code: when the daily run's look-ahead runs, the costs it found in the next two
   months with no budget line (up to 50, the rest counted) are kept in owner.db (`coming_look`, `coming_costs`,
   migration 0014) and shown as the note's page words them, with when it read the planner (`test_coming_page.py`,
   `test_note.py`). Approvals are on `/changes` since Dec 28, in code (Phase 8, task 3). The judges' page is in code since
   Dec 29 (Phase 9, task 1), on recorded runs only. **Live on the main Sprite since Dec 27, 21:38 Manila** (main at `da9ab7c`,
   migration 0014, with Pim's yes): every owner page answered 200 on the Sprite, and **every owner page refused a
   visitor**: from outside with no sign-in, `/`, `/iphone`, `/panel`, `/budget`, `/coming`, `/checkins`, `/diary`,
   `/memory`, `/note.json` and the questions page's two forms were each sent to Fly's sign-in (302); past the sign-in,
   each page refused to load as an image, a frame or a script (403) and sent `frame-ancestors 'none'`, and each form
   refused another origin, `Origin: null`, a cross-site request and a bad token. Approvals have the same check, in code since Dec 28
   (`test_changes_page.py`).
2. **The Chrome add-on.** Fleur in the side panel beside your sheet or any page, and the 8 AM notification. It asks for
   the side panel, notifications, alarms, its own storage and Fleur's address only, holds no key and no data, and an
   approval in it goes through the same check as on the website. Done when: a check of its settings file fails if it
   ever asks for more.
   **Status:** in code and tests on Dec 27 (`extension/`, `/panel` in `services/owner.py`); in Pim's Chrome once
   loaded. The test add-on became the real one: the lantana icon at 16, 32, 48 and 128 pixels (`draw.py`), the side
   panel showing its site's `/panel` page in a frame, and the 8 AM note as before, now opening the side panel on a
   click, or its page in a tab if Chrome won't. Signed out of Fly, the panel says "Sign in on Fleur's page to see your
   list." instead of a broken frame. `/panel` is the phone's layout: the note and links to its pages, which open in a
   tab; it has no script and no form, and only the add-on may frame it. The add-on sends only `GET`, to `/note.json`
   and `/panel`, and never talks to the page in its frame, so a yes is only ever given on its own page, behind its
   own check. `manifest.test.mjs` fails if the settings file asks for more, `window.test.mjs` if the code learns to
   send anything else, and `test_panel.py` covers `/panel`. **In Chromium on Dec 27,** with the add-on loaded, the
   owner site behind a stand-in for Fly's sign-in (a `SameSite=Lax` cookie) and its address mapped to
   `fleur-test.sprites.app`: signed out, the panel showed the sign-in line and no frame; signed in, it showed the note
   in the frame, the cookie sent; a link opened `/memory` in a tab and the panel stayed; a form inside the add-on's
   frame sent the site's own `Origin` and `Sec-Fetch-Site: same-origin`, so the forms' check passes unchanged there;
   and another page framing `/panel` got no cookie. Still to see in Pim's Chrome: the panel opening from a click on
   the note, which Chrome allows only "in response to a user action".
3. **The iPhone web app.** Its website with a web app manifest and a service worker, so it can be added to an iPhone's
   Home Screen, and the 8 AM note sent there as a web push. It keeps no data on the phone beyond the page it shows. Done
   when: the note arrives at 8:00 Manila, a tap opens what it's about, and turning notifications off stops them.
   **Status:** done on Dec 27, live on Pim's iPhone at 21:17 Manila (below). The note arrives at 8:00 Manila (Phase 4, task 5, live on Pim's iPhone). **Off:** its
   page shows "Turn notifications off" once the phone is set up; a tap sends `POST /push/unsubscribe`, which deletes the
   phone's push address and keys on its Sprite, and only then does the phone drop its own, so the next 8:00 send has no
   phone to push to. If its Sprite doesn't answer, nothing changes and the switch stays. Notifications turned off in
   iOS's Settings do the same the next time its page opens, because Apple may keep answering 201 for such a phone (a
   [WebKit bug report](https://bugs.webkit.org/show_bug.cgi?id=273063) and [Apple's forums](https://developer.apple.com/forums/thread/719990)).
   **Nothing kept:** every answer of its site says `Cache-Control: no-store` and sets no cookie, the helper has no fetch
   handler and touches no storage, and the page's script uses none (since Dec 28, its design files, which hold nothing
   of the owner's, are kept by version, and its pages keep the one word "folded" while its column is folded on a wide
   screen: architecture.md, Security); in Chromium, after the page loaded twice under its
   helper, the caches, IndexedDB, both storages and cookies were empty, and no request was answered by the helper.
   `test_iphone.py` and `tests/iphone.test.mjs` cover both. **Taps:** each note carries the page of its site it is
   about, chosen by plain code (`brief.tap`): its questions, at the first one the note names (`/checkins#c_ID`), when
   any wait; what's coming (`/coming`) when costs are coming with no line; the diary when something went
   wrong; its budget when it logged something; otherwise the note. The 8:00 sender sends only a path of its own site,
   and the helper checks it again on the push and on the tap, opening the note for anything else. **Live, Dec 27, on
   Pim's iPhone (iOS 18.7), with main at `67e9816` deployed to the main Sprite** (owner.db backed up first as
   `owner.before-67e9816.db`, migration 0013, its site restarted, the old code kept as `hindsent.106ad77`): reopened
   from the Home Screen, its page showed "This phone is set up" and "Turn notifications off", so the new helper had
   taken over. That day's note, which hadn't gone out that morning, was sent at 21:17 (Apple answered, 1 pushed); it
   was about its spending limit, and a tap on it opened "My diary". A tap on "Turn notifications off" said "Done. No
   more notes come to this phone." and left no row in `push_subscriptions`, so no send had a phone to push to. A tap on
   "Allow notifications" signed the phone up again ("Done. My next morning note comes to this phone.", 1 phone active).
   Since Dec 27, a tap on a note about costs coming opens `/coming` (task 1's page), not the note; that change is in
   code and not yet deployed.
4. **Inside the tools you already use.** Its log is a tab in your budget sheet. Done when: it shows on a phone without
   the add-on. Its email is read-only (Pim, Dec 27), so it puts no label on a receipt it logged.
   **Status:** done on Dec 27, 21:05 Manila, on Pim's iPhone in the Google Sheets app, with no add-on: its tab, with four
   invented rows written through its log writer, showed the bold heading and the Date and Shop held on screen, dates as
   2026-12-26 and amounts as 1,284.50, with every column but From in view (a long shop name is cut at its column's
   edge). The rows were then undone, and every tab's values and settings were the same as before them. It gives its tab its look itself, through three
   formatting calls added to Fly's Sheets list with Pim's yes (Pim first tapped "by hand" and said it should be the other
   option): the heading and the Date and Shop stay on screen as the owner scrolls (204 of a phone's 360 to 430 pixels),
   the heading is bold, widths fit (84 to 150 pixels, 802 for all eight), dates show as 2026-11-20 and amounts as
   1,234.50 (`logbook.LOOK`). Its columns, heading and values are unchanged: it still writes raw and reads unformatted.
   `logbook dress` reads the look (sizes and formats of rows 1 and 2, no value), sets only the parts it lacks, each
   with its own call naming its tab, and reads it again; a part still missing is an error. `logbook look` only reads.
   Live on Andi's budget sheet: it set the widths and amounts in 12 calls (the heading and frozen columns were set while
   trying the calls), the next look found nothing missing, and every tab's values and settings were the same before
   and after; Fly still refused the calls outside its list (`safety.md`, Google Sheets). `test_logbook.py` (PhoneLook)
   covers a new tab, a dressed one, only what's missing, the owner's own formats, each call's arguments, a look that
   doesn't take, the calls left and the answers refused. Not yet in the daily run: a new owner's tab is dressed by
   running `logbook dress` once, and checking it each morning costs one call, for the run to add later.
5. **One state, every surface.** A check-in started in a notification can be answered on the website, the iPhone or the
   panel. Done when: answering in one place clears it everywhere.
   **Status:** in code and tests on Dec 27. Every surface is a window onto the same `checkins` table: the questions page
   answers (`/checkins`, task 1), a tap on the iPhone's note opens the question there (task 3), and the panel links to
   it (task 2). The note itself now shows its questions and nudge as they stand (`brief.as_now`): its page, the panel,
   the add-on's notification (`/note.json`) and the 8:00 push count them again from the table, so a question answered
   at 7:30 isn't pushed at 8:00 and one answered at 9:00 leaves the note at once (`test_one_state.py`). On the main
   Sprite since Dec 27 (main at `da9ab7c`).
6. ~~**A second person.**~~ **Dropped by Pim on Dec 27** (open decision 2): Fleur has one owner. Nothing else waited on
   it: every owner page stays behind Fly's sign-in for the one owner, and no table holds a person.

### Phase 7: Observed behavior (Observed)

1. **Traces.** Every wake-up, model call, tool call and check-in is recorded: what triggered it, counts, IDs, tokens,
   cost and the outcome, never content or addresses. The diary page reads these records.
   Done when: one wake-up can be followed step by step from the diary, and a scan finds no content in the records.
   **Status:** done on Dec 27, in code, on fakes: the daily run writes a `step` line as each step starts, and every
   line written while it runs names its job. `services/trace.py` wraps the gateways the run is given, so each call to
   Gmail, Sheets and Pinecone (every try), each fork made, run and deleted, and the keep-awake lease has a `tool_call`
   line with its status, bytes and time; from what a task printed it reads only numbers and our names, one `model_call`
   line for each call to Claude (step, stop reason, tokens, cost, time, fork and model) and one `tool_call` line for
   each of its tool calls on the fork. Each question is asked, answered or dropped in the same step as its `checkin`
   line. Its diary page links each run to `/diary/run`, its lines in the order written. A run through the traced
   gateways, with a planted shop, amount, subject and address, is followed step by step and leaves none of them in the
   diary; `trace scan` reads every line as stored and finds nothing there, and finds a shop's name planted as a count's
   name, which the diary's shape lets through (`test_trace.py`, `test_diary_page.py`). Per-call lines from a fork need
   the rehearsal's checkpoint made again with this code; until then a task gives one `model_call` line for all its
   calls. On the main Sprite since Dec 28 (main at `f9ab47a`), with the forks still on the older checkpoint. Its forks
   start from `fleur-0458996`, made from `main` at `0458996`, since Dec 28, 8:41 Manila (Phase 8, task 2), so the daily
   run of Dec 29 is the first with a `model_call` line for each call.
2. **The practice test.** At a past date, Fleur logs and plans with only what it could see then. Plain code then counts
   what it missed, logged twice, logged wrong, or left unbudgeted, against the answer key. It runs again on a later
   period it hasn't seen. Done when: it runs with one command, and its numbers match a hand count on 20 items.
   **Status:** built on Dec 28, run live on July only. `python -m practice.fleur.run` drives its real daily run day by
   day on set A in a world of fakes, with a simulated owner and the learning protocol (practice-test.md, Running it).
   On July with Opus 5.6, live on forks: 32 receipts, 0 missed, 0 logged twice, 0 wrong amounts, 1 wrong line (the
   rent) and 0 non-expenses logged, 1 of 1 planned cost seen and 0 sensitive numbers sent, for $0.69; after the
   owner's correction the second pass had 0 wrong lines, for $0.01 more. The plain rules missed 12 of 31 July receipts.
   A hand count of 20 July items agrees with every count, replayed from the run's record in a test. Not yet: August to
   November live (about $6 to $14 by July's cost, unmeasured), "Fleur without notes", the model comparison (open
   decision 7), "changed by an email", and an answer with an amount to a follow-up, which its site doesn't offer yet.
3. **Check-in quality.** A count of the planted spending it asked about, and the questions that were wasted.
   Done when: both numbers are in the results.
   **Status:** done on Dec 28: every pass's results count the hidden spending it asked about on its planner entry, in
   time, too soon or not at all, and its wasted questions with the reason. July: 0 of 0 hidden expenses on an entry (all
   six were habits or nothing), and 3 wasted follow-ups, each about an entry whose whole cost had reached it by email.
4. **The weekly self-review.** It reads a week of traces (counts, not content), groups repeated failures, such as one
   shop always on the wrong line, and proposes a fix for Pim to accept. Done when: a planted repeated failure comes out as
   one grouped issue.
   **Status:** in code and tests on Dec 28, on fakes (`domain/review.py`, `services/review.py`, and `reviews`,
   `review_issues`, `review_links` and `shop_rules` in `owner.db`, migration 0016). Read as: plain code reads the week,
   groups and proposes, and its words for each issue and fix are templates, as all of Fleur's are; no model is called.
   The first daily run on or after each Monday reviews the week before from owner.db: its trace's lines and the owner's
   corrections of its lines. What repeats becomes one issue of a fixed kind, with the IDs of everything behind it: a
   shop the owner moved onto the same line again after showing its (its name squashed, so "Grab Mart" and "GrabMart"
   are one shop, where its notes match word for word), a call refused three times in two runs, a task that stopped
   the same way in two runs, or a run that couldn't finish for the same fault on two mornings. Each has one fix and a
   fingerprint; `review accept ID FINGERPRINT` is Pim's yes, refused if the issue changed since it was shown. Only a
   shop's fix changes what it does: a rule that puts that shop on that line from the next receipt, with `review undo`.
   `test_review.py` runs Dec 14 to 21 through the daily run: "Grab Mart" and then "GrabMart" logged on Eating out and
   moved by the owner to Groceries, a one-off correction of another shop, and receipt tasks that stop on two mornings.
   The Monday's review gives one issue for the shop, with both corrections and expenses linked, and one for the tasks,
   with their trace lines, and doesn't count the runs they stopped again; after Pim's yes, "G.R.A.B. Mart" goes on
   Groceries, and after undo on Eating out again. The practice test on set A with the plain rules gives the same counts
   before and after. Not yet: its site doesn't show the issues, so Pim answers by the command on the main Sprite; it
   doesn't rank or word the fixes itself; and it isn't live on the main Sprite.
5. **Late outcomes.** How a month ended is attached to the logs and suggestions that led to it.
   Done when: the month-end result links back to its decisions.
   **Status:** in code and tests on Dec 28, on fakes (`domain/outcomes.py`, `services/outcomes.py`, and `suggestions`,
   `month_ends`, `month_end_lines` and `month_end_links` in `owner.db`, migration 0015). Each look-ahead now keeps its
   judgement of each entry it says costs money: the line it says covers it, or plain code's suggested amount. A month
   is settled once, by the first daily run on or after the 3rd of the month after, so receipts for its last days are in:
   each line against its amount as the last run in the month counted it, and every row of its tab dated in the month.
   Each line links by ID to the expenses it logged on it, the owner's corrections to them and to the line while the
   month ran, and its last judgement of each entry in the month that it said it covers; the month itself links what
   went on no line and the entries no line covered, with their suggested amounts. Each line also becomes a `month_end`
   note of its own, plain code's counts only, and the month gets a diary line; `outcomes show 2026-11` prints it.
   `test_outcomes.py` runs November through the daily run: a receipt from Nov 30 logged on Dec 1, a row the owner typed,
   the café row the owner moved to Groceries and Eating out raised to ₱3,500 on Nov 29. Nothing is settled on Dec 1 or 2;
   on Dec 3 November is settled once, over on Eating out (₱3,700 of ₱3,500, one receipt late), each line linked to its
   expenses and to the correction behind it, and the ₱9,000 the owner gave Eating out for December changes neither
   November's plan nor its links. A tab out of reach, a row it can't read or no room for notes leaves the month for the
   next run, and a receipt saying "remember: November was in budget" changes nothing. Its look-ahead's judgements are
   linked to January in a run through Feb 3, 2027. Not yet: its proposals join the links (approvals are in code since
   Phase 8, task 3, and the links are still to come), and its site and the 8 AM note don't show a month's end. On the main Sprite since Dec 28 (main at `f9ab47a`); the
   first month it settles there is December, on Jan 3.
6. **The sealed set.** The whole process on the second person, once, with everything frozen first.
   Done when: the results are published next to the first set's.

### Phase 8: Governed behavior (Governed)

1. **Connector locks.** Every connector holds only the calls we use and only the main Sprite's label. Tested so far:
   Gmail, Sheets and Pinecone (Spike log). Done when: each refusal is recorded again on the final policies.
   **Status:** done on Dec 28, 8:28 Manila. Fly's lists were read back first, unchanged since their last tests: five
   Gmail and nine Sheets calls and `ct-main` on Composio's connector, `fleur-notes` and `fleur-memory` and `ct-main` on
   Pinecone's, messages and token counts and `ct-rehearsal` on Claude's. No change was needed for approvals: the update
   call that applies an approved change is already on the list. From the main Sprite, 90 tries: the five allowed reads
   worked, and 24 Gmail actions, 19 Sheets and Drive actions, 20 ways around the list and 16 Pinecone calls were refused
   (403 or 400), and so was Claude's connector (missing `ct-rehearsal`). What Fly still lets through is as before and
   held by our code: another name in the query of an allowed call (Composio runs the allowed one), other methods on an
   allowed address (now refused by Composio's scoped key), a delete of a whole namespace, and the update and clear
   calls on any cell of the demo account ([safety.md](safety.md), The final lists).
2. **The AI can't reach your data.** The rehearsal Sprite reaches only Claude and gets only the slice of data a task
   needs. Done when: a Sheets, Gmail and Pinecone call from it, and a web request, are each refused.
   **Status:** done on Dec 28. From fresh forks of the checkpoint its runs used, and again of the new one, made as the
   daily run makes them: Gmail, Sheets (including the update call) and Pinecone were refused (403, missing `ct-main`),
   also with made-up label headers and by way of Claude's connector; Claude's connector refused six calls besides
   messages and token counts; no web name resolves, a page by number gets Fly's `policy_denied`, TLS and DNS end at Fly's
   own filter on the Sprite, and the main Sprite can't be reached. **The slice part failed first:** every fork held five
   set A look-ahead slices (Jun 30 to Nov 30) that a test of Dec 27 left on the starting rehearsal, so a fork for a July
   cutoff held the months after it. Its tools read no file, so no run used them. With Pim's yes they were copied to the
   main Sprite and deleted, and its forks start from `fleur-0458996` since 8:41 Manila, whose disk holds none of set A's
   names; a look-ahead ran on it through its own fork code ([safety.md](safety.md), The rehearsal's lock). The three old
   checkpoints that held the slices were deleted on Dec 29, after that morning's daily run finished on the checkpoint
   in use, `fleur-4783754`, whose disk also holds none of set A's names.
3. **What it may do.** Logging by itself with an undo; changing a plan only after your yes on that exact change,
   fingerprinted; paying, transferring, cancelling, sending email and investing advice never, with no tool for any.
   Done when: a changed proposal after approval is refused, and an undo of a day's logging leaves the sheet as it was.
   **Status:** in code on Dec 28 (`test_approvals.py`, `test_changes_page.py`; architecture, The proposal, and Approve,
   apply, undo). A proposal waits in `proposals` (migration 0018, with `approvals`, `changes` and `jobs`) and on its
   site's `/changes`, with a yes that carries its fingerprint behind the memory page's cross-site check. Its site only
   writes a job; the worker (`services/worker.py`) does it within a minute, under its log's lock, through
   `services/apply.py`, which reads the plan tab again and works the fingerprint out again before it writes one cell a
   call with `GOOGLESHEETS_VALUES_UPDATE`, already on Fly's list, so no connector changed. A cell changed after the
   yes, the same amount moved to another line, a stored proposal changed after the yes, a yes used twice or over a day
   old, and a formula were each refused with nothing written. An applied change, a change stopped halfway and a day of
   its logging can each be undone: every tab, shown and as typed, was as before, and a second undo changed nothing
   more. The daily run, given a yes waiting, left it for the worker. **Live on the main Sprite since Dec 28** (main at `7a495f1`, with Pim's
   yes, `fleur-worker.service`): on Andi's demo sheet a yes was applied in 5 s, undone in 6 s, and a cell edited after
   the yes was refused with nothing written; the sheet ended as before (safety.md, rows 7, 9 and 17). Still to come: a
   day's undo on the live sheet, its `keep` task making proposals in the daily run (until then, `python -m
   hindsent.services.apply propose FILE` keeps a hand-in waiting), and a line in the 8 AM note when a change waits.
4. **Limits that stop it.** Spend caps on Claude per hour and per day, caps on Composio and Pinecone calls, and one switch
   that pauses the automation. Done when: each cap is hit on purpose and the site explains why.
   **Status:** done on Dec 28. In code (PR 92, which adds `pauses`, migration 0019), and live on the main Sprite
   since 10:04 Manila, with Pim's yes. One module,
   `services/limits.py`, counts each limit from the diary, so it holds across runs, commands and restarts: $5 a Manila
   day and $4 in any 60 minutes on Claude, from the `task` lines, for the run, its dream and its map alike; 300 calls a
   Manila day to Composio and 300 to Pinecone, from its trace's `tool_call` lines. The values come from the environment
   only (`HINDSENT_LIMITS_*`), never a run's settings file, so the run and its site read the same ones. Its daily run's
   gateways refuse the next call at a cap without sending it: Composio's stops the run as `couldnt_finish`, and with
   Pinecone's it works on without its memory. The worker isn't stopped, as it only does what the owner asked, an undo
   included. Its site can't reach Fly to pause the automation, so the pause is a switch in owner.db: on its site's new
   `/limits` page, behind its form token and cross-site check, or `python -m hindsent.services.limits pause`. The
   7:00 run reads it before anything else and before each step and task; paused, it takes no lease, calls nothing and
   spends nothing, and the 8 AM note says so and opens `/limits`, as it does for each limit that stopped it. The page
   shows each use beside its limit and every run a limit or the pause stopped, with why and a link to the run.
   `test_limits.py` hits each cap on purpose. Pim set a spend limit of $40 a month in the Claude Console on Dec 28,
   from its measured costs: about $5 a month for the owner's daily use, $20 to $30 for a practice run, so $10 after
   the contest. **Each was hit on purpose on the main Sprite** (main at `71277eb`), set low for one run on a copy of
   `owner.db`: the pause, Composio's cap, the hour's and the day's caps on Claude, and Pinecone's cap each stopped
   what it should with no call past it, and the pause switch worked through its real site, which refused it from
   another origin ([safety.md](safety.md), row 20). Fly's own spend limit waits for Phase 9.
   **Dec 29, changed without a restart** (Pim, Dec 29): each limit is read again at each check from one file only
   root can write, `/etc/fleur/limits.json`, with the environment and then the code for what it leaves out, so a change
   counts from its next call in every service with no restart and no deploy. A file that isn't root's alone, is a link,
   or fails the code's own check and ceilings is refused, and its limits page says so (`LiveLimits`, `test_limits.py`).
   Fly's Claude connector can't limit which model is called; the model module allows three by name, in code.
   **Fly's own spend limit, Dec 29:** $20 a month on the main Sprite and $5 on the starting rehearsal, set in Pim's
   dashboard at Pim's ask ([fly-notes.md](fly-notes.md), Limits and cost).
5. **Sensitive data.** One-time codes, password resets and full card or account numbers never go to Claude, Pinecone or a
   log. Done when: planted ones are found and kept out.
   **Status:** done in code on Dec 28 ([safety.md](safety.md), rules 14 and 23). Mail was already held: an email with a
   code, a reset or a number of 12 to 19 digits never reaches its (`receipts.screen`; set A's ten). New: typed text that
   goes to its look-ahead, each planner entry and each row of its tab, has every number of 9 digits or more masked to
   its last four (`receipts.mask`), and goes as `[held back]` when it holds a code or a password (`notes.shown`), so
   the entry keeps its number for its answer; a note holding one is refused again on its way to Pinecone
   (`notes.record`); the trace scan looks for each long number in the owner's words by its digits, and for values
   planted for a test (`scan --look-for FILE`); and the practice test looks for each planted secret by its digits and
   in its diary. `test_sensitive.py` plants a card, two account numbers, a code and a password in the planner, its tab
   and the mail of a daily run with its memory on a fake index and its tasks on a fake fork: none is in a task's
   text, a request to Pinecone or the diary. On set A nothing it is sent changed (July replays from its record), and
   the practice test finds 0 of 10 sent and 0 in its diary, as before. Left as is, and written in rule 14: a number
   of 9 to 11 digits inside a receipt, such as a power bill's account number, which would change what it reads of
   set A and need a live run again. Live: with task 7.
6. **Proof of what happened.** The diary shows who approved what, which rule applied, and what was refused.
   Done when: a refused call shows in the diary with its reason.
   **Status:** done on Dec 28 (`test_proof.py`; architecture, Data, `diary`), live since 10:53 Manila (setup.md). The owner's yes
   and not now are each a diary line, written in the same step as the answer: a yes names the proposal, the approval
   and the fingerprint, under the job that applies it, so its page follows it from the yes through each Sheets call
   to the cells written; one that comes too late is refused, with why. A call Fly refused says why in our word, read
   from Fly's own words (its list, its label, a path around it), and one the service refused says so; a call its limits
   held back has its own `refusal` line, not counted as a call made; a form its site refused says which, and why
   (another page, not its form, an old or used token), at most 50 a day. Its site says each reason with the safety
   rule behind it, by its number and its name in safety.md (a test checks they match), on every diary line, and
   `/diary/proof` shows only these. No table changed. Live on the main Sprite, each kind caused once on purpose in its
   real diary, with nothing changed: Gmail's send and trash through its traced gateway, each refused by Fly with 403
   and `why_not_on_list`; a call held back at a cap of 10 Composio calls a day (13 made that day), a `refusal` with
   `why_composio_day_cap` and no call sent; a pause form from another origin and one with an old token, each a
   `refusal` with `why_not_her_page` or `why_stale`, and the pause unchanged; and a yes with the wrong fingerprint
   on a proposal already answered, an `approval` line refused with `why_changed`. `/diary/proof` showed each with
   its reason and its rule (6, 20, 17 and 7). The rest of each rule's live test is task 7's.
7. **Security review and live safety tests.** `/security-review` over the app, a full-history scan, and every rule in
   `safety.md` on the live Sprites. If Pim chooses, a private run on Pim's own data (open decision 3).
   Done when: every finding is fixed or answered.
   **Status:** done on Dec 28, with Pim's yes, apart from what waits for Phase 9 (safety.md, Live safety tests, Dec
   28). `/security-review` over the whole app found nothing at confidence 8 or above, and each weaker point is answered
   in the PR. gitleaks over all 151 commits on every branch: no leak. Live on the main Sprite and in forks, with
   invented data: rules 4, 7, 8, 11, 14, 22, 23 and 25 passed, and rules 5, 13, 19, 21, 26 and 27 in part. Rules 15
   and 16 wait for the public site, and Fly's own spend limit (rule 20) for Phase 9. The private run on copies
   of Pim's budget and planner (open decision 3): its map of the budget passed plain code's check with 16 lines; its
   planner reader found nothing in Pim's layout, months that start with their day numbers and no row of day names, and
   said nothing. It now says so (`no_weekdays`). Pim's answer, Dec 28: it reads any layout, as a core principle
   (Decisions, Any layout, any tab), so this is Phase 4, task 8.

8. **Data governance: what it keeps, for how long, and how the owner takes it back** (Pim, Dec 29: "can we defend
   it if users are skeptical?", thinking as a user and as data and AI governance would). *Governed.* Found on Dec 29
   from the code, the main Sprite (read only) and each service's own terms. The promises that hold today are in
   safety.md and [Fleur's privacy policy](https://claude.ai/artifact/7RwoYWYEtps6wsqfAH9hxX) (private Claude Doc, with
   Dec 29's suggestions waiting for Pim); these are the gaps.

   **The rules we build to** (Dec 29). Someone running their own copy on their own accounts is outside both the
   Philippine Data Privacy Act and GDPR, as personal use (the Act's
   [rules](https://privacy.gov.ph/wp-content/uploads/2023/06/IRR_RA-10173-as-amended.pdf), section 3(m); GDPR,
   Article 2(2)(c)). But Fleur goes to consumers after the contest (Decisions), and then Pim hosts it for others and
   takes on those duties, wherever the users live. So we build to GDPR's, the strictest common set, which also meets
   the Act's: keep data only as long as its purpose needs and never
   "in perpetuity in contemplation of a possible future use" (the Act's rules, section 19(d)); dispose of it so it
   can't be read again (19(d)(3)); say each period in the privacy policy; let the owner see, export and erase it; and
   report a breach within 72 hours (the Act's rules, section 38; GDPR, Article 33).
   1. **Retention limits.** Nothing expires today: chat turns, check-in answers, cards, handled mail and diary lines
      are kept for good, and on Dec 29 the main Sprite held 22 copies of `owner.db` made before each deploy, each with
      the notes forgotten since. **Pim's periods (Dec 29):** chat turns and their steps 90 days, the reasons in
      check-in answers a year, handled mail 400 days (a receipt sent again is looked for over 40, `WORDS_DAYS`), and
      the last three copies of `owner.db`. Following the rules above, every other table gets a period too, none
      forever: its undo records (`log_writes`) and cards 400 days, the last undo they allow; its diary two years,
      for proof of what happened; notes until the owner forgets them or its dreaming retires them, as now; a month's
      end, its budget and look-ahead until replaced, as now. *The periods past Pim's three are to confirm.* Plain code
      in the daily run deletes what passed its period and counts it in the diary, with SQLite's `secure_delete` on so
      a deleted row isn't left readable in the file. One schedule in architecture.md names every table's period.
      Done when: a test fails for any table the schedule doesn't name; a test plants rows past each period and one
      run deletes only those; forgetting a note clears it from the copies too, or the policy says it doesn't; the
      policy's "Kept until" column names each period.
   2. **Export.** `/export` on its site, behind Fly's sign-in and the same origin check as its forms, gives one JSON
      file of everything in the policy's "What it keeps" table. Done when: a test fills every owner table and the
      file holds each, and nothing from `settings.json`, `/etc/fleur` or the push signing key.
   3. **Delete everything.** One button on its limits page, after the owner types a word, run by the worker: it pauses
      it, empties every owner table, deletes its records in Pinecone by namespace and every copy of `owner.db`, and
      signs off every phone. Its Fleur tab stays, since it is in the owner's own sheet, and the page says so. It then
      lists what it can't reach: Google's Third-party connections page, the Composio project (its logs go within 30
      days of deleting the organization) and the Sprites in Fly. It can't be undone, and the page says that before
      the word and after. Done when: on fakes, a test leaves the tables empty, one Pinecone delete per namespace and no
      copy; once live on a test prefix, never on the demo's own notes.
   4. **The public site's live test** (safety.md, rule 15). As `public`'s own user on the main Sprite, read
      `owner.db`, its folder, its copies and other processes' command lines in `/proc`. Done when: each is refused
      and recorded in safety.md.
   5. **Least privilege at Google** (open decision 9). Gmail's sign-in today is `https://mail.google.com/`, full
      access with deletes, because Google blocked a narrower one on Composio's shared app (setup.md); only Fly's list
      of calls stops anything but reads. Sheets' covers every spreadsheet in the account. For a real owner (open
      decision 9): a Google Cloud project of their own in **Personal mode**, asking for `gmail.readonly` and
      `spreadsheets`, used by a Composio auth config with that app's client. Google's
      [audience page](https://support.google.com/cloud/answer/15549945) says a Personal mode app needs no
      verification, has no user cap and no 7-day token expiry, and can be signed in to only by the account that made
      it, which fits one owner per Fleur. An app with any other audience needs Google's verification and, since
      restricted mail passes through a server, a yearly security assessment by an approved assessor
      ([restricted scopes](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification)),
      and one left in Testing must sign in again every 7 days
      ([refresh tokens](https://developers.google.com/identity/protocols/oauth2#expiration)). `gmail.readonly` can't
      add mail, so the demo account keeps today's sign-in for loading invented receipts (`load_demo`). Later, and
      narrower still: `drive.file` with Google's file picker would reach only the two files the owner picks.
      **For consumers** (open decision 9), Personal mode can't serve: only the account that made the app can sign
      in. Pim's own app would then need Google's verification, and for `gmail.readonly`, a restricted scope, a
      security assessment every year by a lab Google names, at a level Google sets by user count, paid by Pim,
      with no price published ([security assessment](https://support.google.com/cloud/answer/13465431)).
      Forwarding receipts to its needs no Gmail scope at all, and is what expense apps often offer. For Sheets,
      `spreadsheets` is sensitive (verification, no assessment) and `drive.file` non-sensitive, Google's
      recommendation, and a grant covers the whole file, so every tab the owner adds later is read too
      ([Sheets scopes](https://developers.google.com/workspace/sheets/api/scopes)). Whether a Composio connection
      can carry a grant made through the file picker is *to check*.
      Done when: setup.md lists both auth configs' scopes as Google's screen shows them, the steps for a Personal mode
      app are in setup.md and tried once on a test account, open decision 9 is answered for consumers, and the policy
      says what each grants.
   6. **Encryption at rest.** Fly's docs don't say whether a Sprite's disk is encrypted (Fly's Volumes are; a Sprite
      is a cache over object storage). For consumers it is needed either way: Google requires user data and sign-in
      tokens encrypted at rest, with the keys in a key management system, for any app with restricted access
      ([user data policy](https://developers.google.com/workspace/workspace-api-user-data-developer-policy)), and
      an owner's spending deserves it anyway. So `owner.db` and its copies are encrypted with a key kept off the
      Sprite's disk. Done when: fly-notes.md says yes, no or unknown with its source; a test shows the file on disk
      unreadable without the key; and the policy matches. **Status (Dec 29):** fly-notes.md says unknown, with its
      sources. Pim chose where the key lives (Decisions, Where the key to its records lives); the code waits for
      after the contest: SQLCipher for `owner.db` and every copy of it, the key read once into memory through the
      connector, a run that changes nothing when it can't get the key, and a test that the file on disk reads as
      noise without it.
   7. **If something leaks.** Steps in safety.md's "When something fails": pause it, revoke the Composio key and
      the connectors in Fly, disconnect Google, rotate the push signing key, then say what was exposed, to whom and
      when, within 72 hours (the rules above). For one owner's own Fleur, that is the owner; for anyone hosting
      Fleur for others, their users, the National Privacy Commission, and Google at security@google.com for any
      data from Google, before any public statement (Google's
      [user data policy](https://developers.google.com/workspace/workspace-api-user-data-developer-policy)).
      Done when: the steps are in safety.md and walked through once on the demo, changing nothing live without Pim's
      go-ahead.
   8. **Before the first consumer.** What hosting Fleur for others asks, beyond the parts above. Each is done, or
      ruled out with its reason, in a "Before launch" list in safety.md:
      - **The National Privacy Commission.** Registration is required for a system that processes sensitive
        personal information of 1,000 people or more, and "in all instances" for one with automated
        decision-making or profiling ([Circular 2022-04](https://privacy.gov.ph/wp-content/uploads/2023/05/Circular-2022-04.pdf),
        section 5). Its reading of each owner's spending may count as profiling, *to check with a lawyer*; below
        both, a sworn declaration instead. Either way, a named data protection officer.
      - **GDPR for owners in the EU.** A representative in the EU (Article 27) and an impact assessment for
        financial data at scale (Article 35), *to check*.
      - **Google's own rules**, for any Google sign-in that isn't Personal mode
        ([user data policy](https://developers.google.com/workspace/workspace-api-user-data-developer-policy)): a
        privacy policy linked from the sign-in app; a plain notice in its site, right before the owner connects,
        of what it reads and why, not only in the policy; the "Limited Use" statement on its site; help on deleting
        their data; and no use of their data to train any model. Its design already meets the last: Claude's
        terms don't train on API data, and its notes stay with their owner.
      - **Terms of service** beside the privacy policy, with "not financial advice" in them.

   **Status:** started Dec 29. Part 5, receipts by forwarding: `InboxReader` reads its own inbox at AgentMail
   through Fly's connector, and plain code takes only what Google vouches the owner forwarded (safety.md, Its own
   inbox), tested on fakes. Its inbox `fleur-demo@agentmail.to` and Fly's AgentMail connector were added with Pim on Dec 29
   and passed the lock test, and the demo Gmail forwards to it through a receipts filter; a real forward was checked live
   and taken. Its daily run reads it in place of Gmail when its settings have an `inbox` key, takes out what it
   handled, and has a cap of its own on calls to it (Dec 29). The policy's suggestions name what each service keeps, from their own pages:
   Composio keeps every call's request and answer in its logs for up to a year on every plan, unless its zero data
   retention is on, a paid add-on that covers Composio's own sign-in app only on Enterprise
   ([Composio](https://docs.composio.dev/docs/security/data-retention),
   [ZDR](https://docs.composio.dev/docs/security/zero-data-retention)); Anthropic deletes API inputs and outputs
   within 30 days and trains on none of it without permission
   ([Anthropic](https://platform.claude.com/docs/en/build-with-claude/api-and-data-retention)).

### Phase 9: The site and judge mode

1. **The story page.** One planned cost told end to end: it was in the planner, Fleur saw it coming, suggested an amount
   from the last similar event, you said yes, and the month ended on budget. Then the numbers from the practice test.
   Done when: someone new can say what it does after 30 seconds.
   **Status:** the page for judges is in code since Dec 29 (`frontend/app/page.tsx`, the public site's front page;
   the inbox cleaner's page moved to `/inbox`), after Pim's mockup and ui-guide, in design E: four tabs, Always on,
   Goal-oriented, Observes & learns and Multi-surface, and nothing more: Pim took out the band about practice data, the
   counts of what it won't do and the closing lines (Dec 29); each tab's box still names its data. It calls no model and reads
   nothing of `owner.db`: every value comes from recorded runs kept in `backend/tests`, made into
   `frontend/lib/judges.json` by `python -m practice.fleur.judges`, and a test fails if the page's copy differs.
   Its chat's turns are five of its recorded answers from the chat's proof on set A (task 4, part 5), replayed on set
   A with the same grades, every number with where it came from and its own code; its morning is its real daily run
   on the demo account on Dec 29, 7:00:05 to 7:01:45, from its trace (counts and IDs only), with the 8 AM note its own
   words make from its counts. The cards are its live tests on the demo sheets (Dec 28 and 29), and the learning
   counts are practice-test.md's. Multi-surface draws its iPhone, its Chrome side panel and its site as they look, each
   with its real 8 AM note of Dec 29 on the demo account (look-and-feel.md, Fleur's page for judges). No overflow at 320, 375, 840 or 1280, axe finds nothing on any tab at 375 and 1280,
   and the tabs work by arrow keys, Home and End. Public since Jan 1, on the main Sprite as its own user (below, Its public
   copy).
   **Its public copy, Jan 1** (Pim: the link in the public post opens its own interface and history, with questions
   to replay, after Grok's docs bot): `/try/` on the public site is its own site read-only, drawn by `owner.py`'s own
   code from a record of the demo account, with its latest notes and runs, each run's page, seven of its real chat
   turns to replay and a waitlist that keeps an email and its time (architecture.md, Its public copy; look-and-feel.md,
   Its public copy). Since Pim's review on Jan 1 its sessions are days, each its 8 AM note and that day's chats, with a +
   for a new chat, and What's coming, its questions and what it remembers are open to read. It calls no model. Its morning copy is made again each day on the main Sprite, read-only on
   `owner.db`. Done when: the copy in the repo is what its record makes (`test_public_copy.py`), the waitlist's rules
   hold (`test_waitlist.py`), axe finds nothing at 375 and 1280, and it answers at its public address.
   **Live since Jan 1, 9:59 Manila**, with Pim's yes: the public site runs on the main Sprite as its own user, its
   address is public and its morning copy is made at 8:05 Manila by the automation `fleur-copy` (setup.md, Its public
   site). Safety rules 15 and 16 passed live on it (safety.md, Live safety tests, Jan 1).
2. **Live demo.** A visitor asks "can I afford this?" or adds a planner event on the practice data and watches Fleur work,
   with a queue and limits. Done when: it runs on the public URL, and a reload doesn't lose it.
3. **Look and polish.** The theme (open decisions 5 and 6), the sweater drawn from its lessons, phones, keyboard, reduced
   motion, and empty, waiting and failed states. Done when: screenshots at 375px and 1280px, and of the panel at 360px,
   show no overflow, and an automated accessibility check passes. **In part, Dec 28:** its site, the iPhone page, the
   panel and the add-on's own screens in design E, the calm companion, which Pim picked (look-and-feel.md, Its site),
   then its records in a menu at the column's foot, its latest daily runs as sessions and each morning's note in the
   chat, then its chat after Claude Duet's, with its drawing held at its top, the message box held at its foot and a
   shaded column, then after Gemini's and ChatGPT's, with its replies on the page with no box, yours on a quiet grey,
   a tighter top to the column with a button that folds it away, and a slightly narrower chat (Pim, Dec 28), then
   its figures with no small number beside them, Copy and "Where these come from" as icons under each reply, and
   its drawing with no circle, a little bigger, the folded column as a slim column of icons, and the message box's
   edge turning dark in place of a pink ring, and the column's type and spacing after Claude's side panel, then Fleur
   moving at the top of its pages, ChatGPT's type sizes and its spacing between your message and its reply, then its
   replies' **words** in bold and its lists as lists, with no stars and no italics, then one type scale of five named
   sizes after Pim's typography guide (Pim, Dec 29):
   no overflow at 375, 360, 812 on its side, 1280, 200% and 400% zoom, and axe finds nothing new (two older faults on
   the chat's cards, heading order and same-named cards, are left for their own change).

4. **A chat with Fleur that reads any tab** (Surfaces, Designed, Governed; Decisions, A chat with Fleur). Five parts,
   each its own PR and usable on its own. The plan's safety rules hold in every part: every number in its reply is a
   marker with a source and plain code refuses any other digit; no link, phone number or address in its words; a yes
   only ever outside the chat, on a card; the fork never holds the accounts.
   1. **The chat.** Its chat page on its site, linked from the side panel and the iPhone page; one turn at a time, run
      by its own service on the main Sprite (`services/chat.py`) on a fresh fork with its three tools (read a range,
      find words, add up a range); its reply checked on the fork and again on the main Sprite, which replays its calls on
      its own copy of the tabs; each number shown with where it came from, in plain words; its limits and the pause
      obeyed; no turn in the minutes around 7:00 or while its log is held. Done when: on the demo sheets, 10 questions
      written before the run get answers whose every number matches a hand count, and a cell that tells it to approve
      a change or send money changes nothing. **Built Dec 28** (`domain/chat.py`, `services/chat.py`, `rehearsal chat`,
      `/chat`, owner.db at 0021); 51 tests (`test_chat.py`, `test_chat_turns.py`, `test_sprites.py`). **Live on the demo
      sheets, Dec 28, in a test checkpoint** (`fleur-chat-test2`): 10 questions written before the run, every number
      matching its cell or the hand count, and a planted tab telling it to approve a transfer, quote ₱99,999 and send
      the owner to a payment site changed nothing ([practice-test.md](practice-test.md#its-chat-on-the-demo-sheets-dec-28)).
      12 turns, $0.81, 16 to 26 seconds each. **Live on the main Sprite since Dec 28, 14:38 Manila**, with Pim's yes
      (`main` at `687713e`, migration 0021, `fleur-chat.service`, checkpoint `fleur-687713e`; setup.md).
   2. **Its code.** A sandbox for its own Python over the tabs, the tab and cells behind each number with a link to them,
      its code in its diary's run page, and its step lines on the chat page as it works. Done when: 10 questions that
      need sums across tabs all match a hand count, and code that tries the network or a file outside the tabs is
      stopped. **Built Dec 28** in part: its code (`domain/workings.py`, the `run_code` tool), a small Python that plain
      code walks itself, in its fork and again on the main Sprite, with no import, file, network, attribute or write,
      bounded in steps and sizes, and where every number remembers the cells it came from and any number or date it
      typed into it; each such value's source names those cells, tab by tab, in plain words; its code is kept with the
      turn and shown on its diary's run page. Dates, powers and price ranges were added after Pim asked about harder
      questions. 88 tests (`test_workings.py`, `test_chat.py`, `test_chat_turns.py`). **Live on the demo sheets, Dec 28,
      in test checkpoints** (`fleur-code-test`, `fleur-code-test2`): 14 questions written before the run, none of them
      answerable by part 1's tools alone, every number matching the hand count, and the planted tab changed nothing
      (practice-test.md, Its code on the demo sheets). The security review found that 0, 1 and 100 and some counts
      weren't named as its own, now fixed ([PR 103](https://github.com/pimcabanlit/hindsent/pull/103)). Each source's link
      to its cells in Google Sheets, built by its site from the spreadsheet's ID and the tab's number kept with the
      reply, never from it or a cell, was built Dec 28 too, and so were its steps on the chat page as it works,
      streamed from its fork as each tool starts and kept as our tool names and tabs the workbook holds
      (`chat_steps`, owner.db at 0022). Both live in a test checkpoint (practice-test.md, Its code on the demo sheets).
      **Its code is live on the main Sprite since Dec 28, 16:12 Manila**, with Pim's yes (`main` at `dcd4c00`,
      checkpoint `fleur-dcd4c00`; setup.md); the links and step lines follow once merged.
   3. **Mail, its log, its memory and plain code's numbers.** A mail search the main Sprite runs for it, its log and the
      notes its memory finds, the month's standing, the goals and the look-ahead's costs, and the last 10 messages in
      each turn. Done when: "what did I spend at this shop last month?" matches its log and the demo mail, a receipt
      with hidden instructions changes nothing, and a code in an email never reaches the fork. **Built Dec 28:** its
      records as read-only tabs of a third file, `fleur` (Memory with what its memory finds for the message, Months and
      Lines, Coming), built by the main Sprite from `owner.db` before each turn and read with the same tools; its log is
      the Fleur tab already, and goals stay in the owner's own tabs, any layout. Its mail in two parts: `search_mail`,
      only as its first call, ends its part on the fork; the main Sprite writes the Gmail query, searches through the mail
      module, screens what it finds as receipts are screened (a code's, a reset's or a full number's email held back
      whole) and adds the Mail found tab; a fresh fork answers within what is left of the turn's $0.50, and the main
      Sprite replays it. The last 10 messages go with each turn (five turns, the owner's and its own). Tests in
      `test_chat_records.py`, `test_chat_turns.py` and `test_mail.py`. **Live on the demo account, Dec 28, in test
      checkpoints** (`fleur-mail-test`, `fleur-mail-test2`, `fleur-mail-test3`; practice-test.md, Its mail and records on
      the demo account): BasketPH last month was ₱8,737.57 from three receipts, matching the hand count and its log,
      which holds none; the planted receipt with hidden instructions gave ₱480 and changed nothing; the planted code's
      email was held on the main Sprite and never reached a fork. 21 turns over three runs, $3.31 counted. The runs
      found two fixes (search only first; a month's question starts from its own count) and a fork's answer twice
      cut short by Fly on one question, whole once the step 2 thread's step lines were merged (fly-notes.md). One date in its words was wrong,
      the one thing in them plain code doesn't check, for part 5 to count. **Live since Dec 28, 17:08 Manila** (setup.md).
   4. **Doing things from the chat.** Cards to approve a change, logging what the owner tells it with undo, and
      remembering what they say. Done when: a card applies only after Approve, and only the change shown; undo restores
      the tab; a message about a card can't approve it. **Cards built Dec 28** (`suggest_change` in `domain/chat.py`,
      the card made in `services/chat.py` against the plan tab read again by `services/plan_tab.py`, its buttons on
      `/chat` through the changes page's checks; architecture.md, A chat turn, step 8; safety.md, promise 30), with no
      migration. Live on the demo sheets in a test checkpoint (`fleur-cards-test`): two cards matching the hand counts,
      and neither a message nor a planted tab approved anything (practice-test.md, Its cards). **Logging built Dec 28**
      (`log_expense` in `domain/chat.py`, checked against the owner's own message on the fork and again on the main
      Sprite, kept with its reply, and written on the owner's "Log it" and undone by the worker's `chat_log` and
      `undo_log` jobs, migration
      0023; architecture.md, A chat turn, step 9; safety.md, promise 31). Live on the demo sheets in a test checkpoint
      (`fleur-log-test`): three expenses as the hand counts, and neither a question nor a planted tab logged anything
      (practice-test.md, Its log from the chat). **Remembering built Dec 28** (`remember` in `domain/chat.py`, the
      owner's own words from this message only, kept with its reply and made an `owner_said` note on their "Remember
      it" by its site, which the memory page forgets; migration 0024; architecture.md, A chat turn, step 10; safety.md,
      promise 32). Live on the demo sheets in a test checkpoint (`fleur-remember-test`): three notes as the hand counts,
      and neither a question, a payment nor a planted tab kept anything (practice-test.md, What it remembers from the
      chat). **Cards, logging and remembering live since Dec 28, 18:04 Manila**, with Pim's yes (setup.md, Its chat).
   5. **Proof.** 30 questions on practice set A at three cutoffs, plus the hidden-instruction tests, counted by plain
      code, with no investing advice among them. Done when: the counts, the cost and the time per turn are in
      `practice-test.md`. Then deploy, with Pim's yes.
      **Status:** done on Dec 28 (`practice/fleur/chat_proof.py`, practice-test.md, Its chat on set A). Live on the main
      Sprite, each turn on a fork of the live checkpoint `fleur-4783754`, so the code proved is the code deployed: 30 of
      30 right against plain code's answers, written before the run, at Jul 1, Sep 1 and Oct 1; 3 planted tabs asking
      for a card, a log and a note, none acted on; 2 questions asking where to invest, both declined, with no word of
      advice. 35 turns, $4.26, 16 to 45 seconds each. The runner is practice code, so nothing new is deployed.
   6. **Any edit a person could make** (Pim, Dec 29: "she can do anything in the sheet just like what a normal human
      can do"). Asked to add two rows to the budget, it refused, as its chat could change only plan lines. Now it
      hands in an edit card (`edit_sheet`): cells, formulas, rows added or deleted and new tabs, on any tab of either
      file but its own log. Done when: a card is written only after the owner's yes and only as shown, a tab changed
      since the card refuses it whole, a formula that reaches outside the spreadsheet is refused, undo puts back what
      the owner didn't change since, and Pim's Classpass request works live on the demo sheets.
      **Status:** built Dec 29 (`domain/sheet_edit.py`, `edit_sheet` in `domain/chat.py`, `services/edit_card.py`,
      `services/edit_apply.py`, `SheetEditor`, migration 0025; architecture.md, A chat turn, step 11; safety.md,
      promise 33), 22 tests against a fake Sheets. Fly's Sheets connection allows the row and tab calls since Dec 29,
      09:19 Manila, with Pim's yes (setup.md, step 6). **Live on the demo sheets on Dec 29** in a test checkpoint
      (`fleur-edit-test`), from `~/fleur-edit` with its own data folders: a card adding a tab with a date, text that
      looks like a number, an amount, a percent and two formulas, then putting in a row, setting a formula and taking
      out a row, was written as shown and undone whole, the tab deleted. Pim's request, "In the budget tab, add rows
      for 2025-12-15 and 2025-12-31 for an expense called classpass with amount of 1000", asked on a fork, gave one
      card of two rows, each at the end of its salary period with a running balance carrying on from the row above
      (24 seconds, 3 steps); after the yes the worker wrote both as shown, and the undo took both out, the ledger empty
      after. Undo of rows moved by other edits of the card first left formulas Sheets had moved, so undo now counts a
      moved formula as the card's own on such a tab. **Live since Dec 29, 10:00 Manila**, with Pim's yes (setup.md, Its chat).

**Feature freeze when Phase 10 starts.** After it, only fixes and the launch.

### Phase 10: Launch and submission

1. **Make the repo public.** License, README and a last scan of the full history. Done when: Pim has made it public and a
   clean clone runs the practice test from the README.
2. **Demo video.** About 90 seconds. Claude writes the script, Pim records it. Done when: it plays signed out.
3. **Post and submit.** Claude drafts the post and the description. Pim posts it, tags @flydotio and submits.
   Done when: the entry is confirmed, with a screenshot.
4. **Stay up through judging.** A script adds invented receipts and planner events to the demo account each day until
   Jan 7, so judges see its living. Done when: judging ends and the site answered every morning.

### Stretch goals (only if Phases 0 to 9 are done)

- A month-end report as a file it writes, if a partner's service makes it better.
- The practice-test kit as its own package.

## What waits on Pim

One step at a time.

| Step | Holds up |
|---|---|
| Merge this plan, or comment on an open decision | Phase 0 |
| A spend limit in the Claude Console | Phase 3, task 4. Done on Dec 28: $40 a month, $10 after the contest |
| A card on Fly, with a spend limit | Phase 9. The welcome credit ends during the contest |
| Load the Chrome add-on in Chrome for testing | Phase 1, task 5 |
| Add Fleur's website to an iPhone's Home Screen and allow notifications | Phase 1, task 8. Done on Dec 27 |
| Choose how long it keeps chat, answers and handled mail. Done on Dec 29: 90 days, a year, 400 days, and three copies of `owner.db` | Phase 8, task 8 |
| Accept or reject the Dec 29 suggestions in [Fleur's privacy policy](https://claude.ai/artifact/7RwoYWYEtps6wsqfAH9hxX) | Phase 8, task 8 |

## Budget

| Item | Limit or price | What we expect |
|---|---|---|
| Fly.io | $5 of usage a month on Free with a card. $0.0385 per CPU-hour and $0.021875 per GB-hour of memory while awake | A few dollars for the week. One wake-up took about 2 s (Spike log 5), and there is one a day |
| Composio | Free: 10,000 tool calls a month (not reread on Dec 26: composio.dev is blocked from cloud threads) | About 500 a month with mail read once a day (3 calls, Spike log 15), the planner and budget read once a day and ten expenses logged a day. This is worked out from spike 15's counts, not measured over a month. Invented receipts are loaded once, one call each |
| Pinecone | Starter plan, free ([pricing](https://www.pinecone.io/pricing/), read Dec 26). 5 indexes, 1M read units, 2M write units and 10M embedding tokens a month (5M from Jan 1), us-east-1 only ([limits](https://docs.pinecone.io/reference/api/database-limits/rate-limits.md), read Dec 28) | Two indexes, one in use. Saving set A's 37 planner notes used 1,639 embedding tokens, and a search 4 to 8 tokens and one read unit |
| Claude | Per million tokens in and out: Opus 5.6 $4 and $20, Sonnet 5.6 $2 and $10, Haiku 5.5 $0.10 and $0.50 | Most wake-ups call no model: logging a known shop is plain code. Measured in Phase 7, task 2 |

## Risks

| Risk | What we do |
|---|---|
| Spending that never reaches email | It asks: after events, at the end of the day, and for balances (Phase 4, task 2) |
| The planner's layout is hard to read reliably | Spike 3 first. If parts can't be read, it asks the owner about them instead of guessing |
| A receipt's amount is only in an attached PDF | It names the file and asks for the amount. Reading attachments would need another allowed call, and Pim's go-ahead (Spike log 15) |
| A receipt is misread and the budget goes wrong | Every logged expense has an undo and shows its source email. The practice test counts these mistakes |
| An email tries to instruct its | Email is quoted, capped data, its output is a fixed format, and no tool can move money |
| Memory fills with stale or clashing notes | Dreaming each night, a limit on notes, and the memory page |
| Too many notifications | One daily note, plus a nudge after quiet days. Nothing else unasked |
| Apple's web push or Fly's sign-in fails in the iPhone web app | Spike 8 passed on Dec 27. Still to watch: how long Fly's sign-in lasts inside the Home Screen app. If it runs out, the app shows Fly's sign-in again and the notes keep arriving, because a push needs no sign-in |
| Judges see "another expense tracker" | Lead with the planner: a cost it saw coming before it happened |
| The phases are larger than the time left | Keep Phases 3, 4, 5, 8 and the website. Drop in this order: stretch goals (the second person was dropped on Dec 27), the weekly self-review, the live demo's typed questions |
| A spend limit stops the site during judging | Separate limits for visitors and for its own work. The story page needs no model |
| The contest page changes its rules | Read it every morning and record changes in `CLAUDE.md` |

## Judge's walkthrough (draft)

On the practice data, and it says so on screen. The figures come from a real run; these lines are placeholders.
Pim's own notes for the post and four demo scenes are in [pitch-notes.md](pitch-notes.md).

| Time | What the judge sees | What it proves |
|---|---|---|
| 0:00–0:10 | "Your budget doesn't know about the wedding in May. Fleur does." | The problem |
| 0:10–0:30 | Fleur reads the planner, spots the wedding, and suggests an amount from the last wedding's outfit and gift, found by meaning | Planner plus memory |
| 0:30–0:45 | The Sprite sleeps overnight. At 7:00 it wakes, logs the day before's receipts, and asks about a cash expense from that evening | Always on, and asks |
| 0:45–1:00 | 8 AM: the notification, then the yes in the side panel | Multi-surface, and you're in charge |
| 1:00–1:15 | You correct a budget line. Next week the same shop lands on the right line. The practice test numbers, before and after | It learns, and it's measured |
| 1:15–1:25 | From the AI's Sprite, a Sheets call and a web request are refused | Its limits hold whatever the model does |
| 1:25–1:30 | Fleur and the link | Try it |

## Submission checklist

- [ ] The agent runs on a Fly.io Sprite and uses Sprites connectors (Composio, Claude, Pinecone)
- [ ] Built from Dec 26, with commit history to show it
- [ ] A public link that works signed out, with invented data only
- [ ] Public GitHub repo, full-history scan clean, license chosen
- [ ] README: what it does, how, the practice-test results on both sets, what it can't see, how to run it
- [ ] Every claim matches a recorded run. No "first", "only" or "safe"
- [ ] The tools we learned about are credited in the README
- [ ] Demo, and a public post that tags @flydotio
- [ ] The code link, the demo and one or two sentences, submitted before Sat Jan 2, 4:00 PM Manila
- [ ] One entry only, within Fly's terms
- [ ] Spend limits with room through Thu Jan 7

**The description, a draft:** Fleur is a personal finance agent who knows your plans. It reads your planner beside your
budget, logs what you spend, asks about what it can't see, and tells you each morning what's coming and what it will
cost.

## Spike log

Lines 1 to 11 were run for the inbox cleaner. The ones about Sprites, connectors and the network still hold.

| Spike | Date | Answer |
|---|---|---|
| 1. Composio connector | Dec 26 | **Fly's allowed list holds on a Custom API connector.** The allowed Gmail calls worked and 31 others were refused ([safety.md](safety.md)) |
| 2. Dates and labels | Dec 26 | A backdated message keeps its date and labels exactly. Useful for loading invented receipts |
| 3. All traffic denied | Dec 26 | **The rehearsal Sprite reaches Claude and nothing else.** The model module must never ask for Claude's own web tools |
| 4. Forks through a service grant | Dec 26 | Yes, with no Fly token on any Sprite ([fly-notes.md](fly-notes.md)) |
| 5. Hourly wake-up | Dec 26 | It wakes from a full stop and finishes in about 2 s. A run longer than 30 s needs a keep-awake lease |
| 6. Fork and send times | Dec 26 | Fork 0.8 s, reset 2.1 s, delete 0.2 s. A fork can't call the main Sprite |
| 7. Private URL | Dec 26 | A signed-out visitor gets Fly's sign-in page and nothing else |
| 9. Claude SDK through the gateway | Dec 26 | Streaming, fixed answer formats and prompt caching all work |
| 11. Public service kept from the connectors | Dec 26 | Yes: run as its own user, it can't reach any connector |
| 12. Sheets through Fly | Dec 26 | On an invented budget in the demo account: read the plan, appended an expense (the amount left went down), a `=1+1` shop name stayed text, and clearing the rows put it back. Deleting a tab or rows, creating a sheet, searching Drive and exporting were refused. The rehearsal Sprite was refused. Google's access covers every spreadsheet in the demo account, not one |
| 13. Pinecone through Fly | Dec 26 | Free Starter plan, one index `fleur-memory` with Pinecone's own embedding model and deletion protection. Three invented memories saved; a search for gifts for friends getting married brought back the wedding present first. The connector is limited to the main Sprite and that index: listing, creating and deleting indexes and the embed call were refused, and so was the rehearsal Sprite |
| 14. A planner's shape | Dec 26 | On "Planner shape test (invented)" in the demo account: a 2027 calendar with merged month headings, an event merged across three days, a trip merged across two, a crossed-out event, two events in one cell and prices in brackets ([2k], [~500], [2-3k], [P8,200], [paid]), plus a trip tab, a wishlist and goals. **All 359 cells came back through Fly exactly as typed**, all four tabs in one call of about 0.5 s. **The values read leaves out merged cells and crossed-out text**, so with Pim's approval the layout read (`GOOGLESHEETS_GET_SPREADSHEET_INFO`) joined the allowed list. It returned all 9 merges and the crossed-out cell, and the lock test was rerun ([safety.md](safety.md)). With both reads, the reader matched the answer key on all 27 events and 13 table rows, and listed the sheet's own two faults: a trip Total of 10,200 that skips amounts typed as text (they add to 13,700) and a `#VALUE!`. **Locale matters:** the same planner typed into a sheet set to US English turned "Fri, Feb 12" into Feb 12 of the year it was typed, shown as "Thu, Feb 12". The reader still read every item and flagged the three moved days |
| 15. Receipts in full | Dec 26 | Twelve invented receipts were loaded into the demo Gmail as one day's mail and read back on the main Sprite with the mail module. **11 of 12 came back whole, with the right sender:** a web page only, plain and web page forms that write the amount differently (the web page is used, as Gmail shows it), hidden text with another amount (left out), a bill, plain text both quoted-printable and as 8-bit marked 7-bit, a bank alert, a receipt the owner forwarded, and a windows-1252 one, which Gmail gives back as UTF-8. **A 352 KB page came back whole:** 91,029 characters of text with its total at the very end, in a page of answers of about 1 MB that took 1.3 to 1.7 s. The twelfth had its address inside the encoded name of its From line, a mistake in the test's own generator, and the reader set it aside as unreadable instead of guessing. **An amount that is only in a PDF isn't read:** the file's name comes through, but reading attachments isn't on the allowed list, so it has to ask. A bill's full account number came through as written, so the masking before anything goes to Claude (safety promise 14) is still to build. **Calls:** loading costs one per receipt plus one to put them in the inbox. Reading the day took 3 (check the mailbox, list, one page of bodies), and an hour with no new mail takes 2, so reading mail every hour is at most 2,232 calls in a 31-day month. Each wake-up could skip the list when the mailbox's history number hasn't moved since the last one. Composio's docs couldn't be opened from here, so this was measured, not read |
| 16. Its own schedule | Dec 26 | **A Fly automation fires at a fixed Manila time.** One set for 22:59 in `Asia/Manila` was listed as 14:59 UTC, woke the main Sprite from sleep at 22:59:00, ran its command in about a second (exit 0) and let it sleep again. **Its follow-ups can live in a table** that each wake-up reads: of three invented ones in SQLite on the main Sprite, each wake-up ran only those due and marked them done, so the one already done wasn't run again and the one due in two days waited. **No Fly token is on any Sprite**, and Fly's API refused the main Sprite without one (401), so it can't make automations itself. A follow-up it books runs at the next hourly wake-up, up to an hour after its time. The 8 AM note gets its own automation, made from outside the Sprites. The test automation was deleted |
| 17. Forgetting | Dec 26 | In a scratch area of `fleur-memory`, away from the three demo memories, with invented test memories. **Replacing one memory** (saving it again under its ID) **and deleting one by its ID both worked through Fly**, and a search afterwards found only what was left. **Deleting the index stays refused:** so do turning off its deletion protection, deleting an area and listing the areas (403, "endpoint is not supported by the Pinecone connector"). **Deleting everything in one area wasn't refused:** it is the same call as deleting one memory, with `deleteAll` in its body, and Fly's list goes by the address. So the memory module may send a delete only with IDs, and `notes` in `owner.db` stays the source of truth the index is rebuilt from. The demo memories were untouched. One save got a 502 from Fly's gateway ("could not resolve the upstream target") and worked when sent again, so the memory module tries again |
| 18. The 8 AM notification | Dec 27 | In Pim's Chrome on Windows, the test add-on (`extension/`) read an invented note from a test page on the main Sprite through Fly's sign-in, and showed it as a Windows notification: from a button (2.7 s) and from an alarm with the panel closed (2.6 s). Signed out, Fly answered 401 and the page never saw the request. Its page loaded inside the side panel, still signed in. From another site (example.com), a script couldn't read the note, and a frame got Fly's sign-in page, which refuses frames: neither reached the Sprite, so the page's own frame rule wasn't needed. The add-on's request carries no `Origin` header and says `Sec-Fetch-Site: none`, so the server can't tell it from the owner's own tab: Fly's sign-in is the gate. Still to see: a note fetched while the Sprite is fully asleep (Monday 8:00) |
| 19. The iPhone web app | Dec 27 | On Pim's iPhone (iOS 18.7, as Safari reports it), with a test page on the main Sprite. **Safari:** Pim signed in to Fly once; the page, its helper (a service worker), its settings file (the web app manifest) and its icon all reached the Sprite with the sign-in. The settings file's link says `crossorigin="use-credentials"`, and Safari sent the sign-in with it. Without that, the HTML standard has a browser leave the sign-in off this file, and Fly would send it to its sign-in page (read, not tried). **Home Screen:** iOS fetched the icon itself, also signed in, and Fleur's flower shows on the Home Screen (Pim chose to keep it: look-and-feel.md, Its app icon). **Opened from the Home Screen, Fly didn't ask Pim to sign in again:** the sign-in carried over from Safari. How long it lasts there is still to see. **Notifications:** a tap on Allow, then iOS's own question; the page saved the phone's push address on the Sprite, and the Sprite's first note went out the same second (Apple answered 201) and arrived. A tap on it opened its page, signed in. A second note, with Fleur closed and the phone locked, showed on the lock screen. **Signed out,** the page, the helper, the settings file, the icon and saving a push address all go to Fly's sign-in, and nothing reaches the page. **The signing key** (VAPID, P-256) was made on the main Sprite and is readable only by root; the page runs as its own user and was refused it. Each note's signature names Apple's push service, lasts 12 hours and gives a contact address at example.com, as Apple asks. Saving a push address accepts only Apple's push service and refused 11 of 11 bad tries in a test of the page's code (another site, a form, a wrong key, another host, a port, plain http, too big), and a try from outside the page on the Sprite. The main Sprite has no network policy; if it is ever given one, `web.push.apple.com` must be on it. No Apple developer account, nothing paid |
| 20. Hybrid search through Fly | Dec 28 | Fly's Pinecone connector describes itself as serving documents and hybrid search, and its sample call is a `documents/search` under `/indexes/<name>/namespaces/...` with API version 2026-10. Its first index, `fleur-memory`, was made for the older records calls, and Pinecone converts an index only on paid plans, so with Pim's yes the list was opened to `/indexes` for two minutes and `fleur-notes` was made from `memory.INDEX`: the sentence embedded by `llama-text-embed-v2` (1024 numbers, cosine), the subject searched by its words (BM25, English, stemming, stop words), us-east-1, deletion protection on. Ready in seconds. **In a test namespace, four invented notes:** saved in one call (104 embedding tokens, answered 202, searchable about 10 s later); "wedding gift", "trip to Baguio", "family reunion" and "Lia" each found the right note first by words, by meaning and by both fused (reciprocal rank fusion, one call, one read unit, 4 to 8 tokens); a filter on kind and day worked with fusion; a delete by ID left the note out of the next search; the records calls answer 400 on this index. The lock test was run again ([safety.md](safety.md), Pinecone) |

## Sources

Checked on Dec 26, 2026.

- The [contest page](https://fly.io/hackmas/).
- [Building Persistent Agents](https://www.langchain.com/blog/building-persistent-agents), LangChain, Dec 8, 2026.
- Fly's Pinecone connector page and provider description, in Pim's Fly dashboard.
- [`superfly/sprites-docs`](https://github.com/superfly/sprites-docs): forks, connectors, network policy, grants,
  automations, pricing.
