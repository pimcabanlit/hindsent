# Build plan

How Hindsent gets from a configured, empty repo to a Hack-mas entry. It lists what is already decided, the questions
still open, the order of work with a test for when each task is done, the budget, the risks and their fallbacks, the
judge's walkthrough and the submission checklist. The spike log at the end holds what was measured, with dates.

- **Submission deadline:** **Sat Jan 2, 2027, 4:00 PM Manila** (midnight PST at the end of Fri Jan 1), from the
  [contest page](https://fly.io/hackmas/). It is the only deadline in this plan.
- **Start:** Sat Dec 26, 4:00 PM Manila (midnight PST), as we read "built during Hack-mas". No app code before then.
  Docs and setup are fine.
- **Judging:** no criteria are published. What the page does say: the agent must run on a Sprite and use at least one
  connector, a video doesn't affect the score, and one prize goes to the tackiest agent. So we build for a judge who
  opens the link cold, has a minute, and asks "is this real, and is it more than a wrapper?"
- **Started:** Sat Dec 26, 5:22 PM Manila, when Pim asked Claude to take charge of the setup.
- **Where it stands (Sat Dec 26, 6:20 PM Manila):** the repo is configured, Fleur's look is chosen, and the design
  documents are written. The main Sprite and the mail connector exist, and the connector passed its lock test. The app has its first code. No submission form or
  daily partner challenge had been posted when the page was read just before 4 PM.

The build spec ([private Claude Doc](https://claude.ai/artifact/SfVHdu463fRLgs2u4YxR7s)) explains what Hindsent is and
why. This plan is the order of work, and it wins where the two differ (What changed from the build spec, below). Fly's
behaviour is in [fly-notes.md](fly-notes.md), accounts are in [setup.md](setup.md), and the guardrails are in
[CLAUDE.md](../CLAUDE.md). Update a task's status in the same PR that finishes it.

## The idea in one paragraph

People don't trust an agent with their inbox, because nobody can say what it would get wrong. **Hindsent makes the
agent prove itself on your own past first.** It gives the agent a copy of your mailbox as it stood on a past date, and
the agent writes cleanup rules without seeing what came next. Plain code then looks at what did come next and counts
the **regrets**: messages it would have trashed that you went on to need, each with a link to the later message that
proves it. The agent learns from them, its rules are frozen, and it has to pass again on a later period it has never
seen. Only then does it rehearse on a copy of today's inbox. You review the plan and approve it, and ordinary code with
no AI in it applies exactly that list, with an undo.

**It stays on the job afterwards.** Hindsent lives on its Sprite, wakes every hour, and keeps checking its own past
decisions against new mail. When something it trashed turns out to matter, it puts the message back, tells you, and learns
from it (What makes it persistent, below).

**The moment to film:** the agent trashes a dull automated message that turns out to matter months later, the app
shows the later message that proves it, the agent fixes its rule, and the mistake is gone on a period it never saw.

**What we don't claim:** testing mail rules on past mail exists (SetJoin, nullbox and Aide do versions of it). Ours is
the agent working at a past cutoff, scored by what you later needed, and tested again on an unseen period.

## Decisions already made

| Topic | Decision |
|---|---|
| Name (Dec 26) | The product is **Hindsent**. The agent who lives in it is **Fleur**, Pim's pick for being close to "Fly" |
| Fleur's look (Dec 26) | **A knitted oatmeal envelope with lantana flowers growing out of the top.** The flowers change colour with the mood. Pim's choice, after three rounds of drawings (How Fleur looks, below) |
| Where you see Fleur (Dec 26) | **Beside Gmail, plus its own page.** Pim's choice. A small Chrome add-on opens Fleur in Chrome's side panel (An ordinary day, below) |
| Concept (Dec 26) | Two checks, past then present, then an approved list applied by plain code |
| Gmail through Composio (Dec 26) | Pim chose it over waiting for Google Workspace to appear in Fly's connector list |
| Mailbox (Dec 26) | A new demo Gmail with invented mail. The public demo never holds real mail |
| Stack (Dec 26) | FastAPI and Pydantic, SQLite, a Next.js static export with Tailwind and shadcn/ui, Claude through Fly's connector, a Fly automation for the hourly wake-up |
| Isolation (Dec 26) | Mail access on the main Sprite only. Rehearsals fork from a Sprite that never had it, with all internet traffic denied |
| Persistent agent (Dec 26) | Pim: "i want to go with persistent one". The main Sprite is the agent's permanent home, and rehearsals stay disposable. Persistence is built on the Sprite itself, not on a partner's service |
| Partner (Dec 26) | **Box**, for the attic: a copy of each message before it is trashed, so undo can outlive Gmail's 30 days |
| Checks (Dec 26) | GitHub Actions can't run for now, so every check is run by hand and pasted in the PR |
| Commits (Dec 26) | Authored as Pim with the Claude co-author trailer. Pim merges |
| Depth over speed (Dec 26) | Pim: "we can go deep", "just to win this". The phases have an order and no dates (Pim, Dec 26). If time runs short, cut stretch goals and keep the tests |

## Open decisions (Pim)

Each has a recommendation. **Merging this plan accepts the recommendations**; comment on any you would change. Work
goes ahead on the recommendation until the task in the last column.

| # | Question | Options | Recommendation | Needed by |
|---|---|---|---|---|
| 1 | Which Claude model? | Opus 5.6, Sonnet 5.6 or Haiku 5.5. A full learning run may cost about $5.60, $2.80 or $0.15 (Budget) | Build with **Opus 5.6**. Spike 8 then runs all three on the practice mailbox, and you pick from real quality and cost. The live demo must use the model behind our published results | Phase 6, task 3 |
| 2 | How does the owner sign in? | Fly's own sign-in on a private URL, or a password we build | **Fly's sign-in.** The review and apply pages get their own private URL that only you, as admin of the Fly organization, can open. That leaves no password code to get wrong | Phase 5, task 2 |
| 3 | How many Sprites? | Stay on Free (3 in all, so one live run at a time), or pay as you go (more at once) | **Free while building.** Decide on paying before judging, once we know what a run costs | Phase 6, task 3 |
| 4 | Your real inbox? | Never, or a private run once everything passes | **Decide after Phase 5.** A real result is a stronger story, and we'd publish counts only. The catch: Composio's free plan has no zero data retention, and Opus 5.6 requires Anthropic to keep requests for 30 days | Phase 7, task 4 |
| 5 | Daily challenges? | Join one, or stay focused | **Stay focused.** Take one on only if it makes the product better in half a day or less | Each morning |
| 6 | Fleur's look and voice? | | **Decided.** The look is below (How Fleur looks), and every line is in [look-and-feel.md](look-and-feel.md) until Pim changes one | Phase 1, task 3 |
| 7 | License | MIT, Apache 2.0, or none | **MIT**, because the rehearsal kit is meant to be reused | Phase 9, task 1 |
| 8 | How tacky? | A light Santa theme, or full ugly sweater | **A real product with a knitted, jolly skin.** The history test has to stay easy to read. **Decided:** the two-page Nice and Naughty list ([look-and-feel.md](look-and-feel.md)) | Phase 1, task 3 |

## What changed from the build spec

Writing this plan turned up seven things the spec missed or got wrong:

1. **The starting Sprite must hold no mail at all.** The spec loads the mailbox there and then forks it. But a fork
   copies the whole disk, so the "past" copy would carry the future with it. Now the starting Sprite holds only code. The
   main Sprite cuts the mailbox at the date first and sends each fork only its cut copy.
2. **A cut by date is not enough.** Gmail shows labels and read marks as they are today. A message starred in October
   looks starred in a "June" copy. The cut copy keeps only what was fixed when the message arrived.
3. **Zero regrets is easy: trash nothing.** Every result shows how much was cleared next to the regrets, and passing needs
   both.
4. **Learning must end before the final test begins.** A rule learned from what happened in October can't be tested on
   September. Every period is fixed below.
5. **Undo lasts 30 days.** Gmail empties its Trash after
   [30 days](https://support.google.com/mail/answer/7401). The app says so and shows the date.
6. **We write the practice mailbox, so we could fool ourselves.** A second, sealed mailbox is written before the agent
   exists and opened once, at the end.
7. **Backdated mail works.** Composio's `GMAIL_INSERT_MESSAGE` can take Gmail's date from the message
   itself (`internalDateSource: dateHeader`). Spike 2 confirmed it on Dec 26.

## What makes it persistent

LangChain's [guide](https://www.langchain.com/blog/building-persistent-agents) names four traits: it works toward a goal, it
is always on, it improves over time, and it works with several people in several places. We take the first three. The
fourth is for teams, and an inbox has one owner. We take ideas only: their product runs agents on their own platform, and
the contest needs ours to run on a Sprite.

| Trait | In Hindsent | Built with |
|---|---|---|
| **A goal, not a task** | "Keep this inbox clear, with no regrets." Two numbers track it: messages cleared and regrets | A goal record in SQLite, with the owner's limits |
| **Always on** | It wakes every hour, handles what is new, and goes back to sleep. Its disk keeps everything | A Fly automation. A missed hour is caught up from the last message it handled |
| **It checks its own past** | Each new message is compared with everything it trashed in the last 30 days. If one is needed after all, plain code puts it back and the owner is told | The regret counter from the history test, run on live mail |
| **It improves** | Regrets and the owner's corrections become lessons. Once a week it proposes a better rule, and **a rule is offered only after it passes the history test again** | Lessons in SQLite, one rehearsal fork, the frozen test |
| **It respects attention** | It is quiet by default. It speaks up for a message it put back, a plan to approve, or a problem | A limit of one unasked note a day, except for a message put back |
| **It can be stopped** | One switch pauses the automation, and the owner can read every wake-up in its diary | The diary table, and pausing the automation |

**The story this gives us:** Fly calls a Sprite "exactly as persistent or disposable as you want it to be". Hindsent uses
both: one Sprite that remembers, and forks that are thrown away.

**Three rules keep it safe:**

- **On its own it may only put a message back.** Trashing always needs the owner's approval of that exact list.
- **An email can't write to its memory.** Lessons come from counted regrets and the owner's own corrections, stored as fixed
  fields. Text from an email is never saved as a lesson.
- **Most wake-ups cost nothing in AI.** Comparing new mail is plain code. Claude is called for the weekly lesson only, within
  the spend limit.

**What the partners offer** (their docs, Dec 26). None is needed for the traits above, because a Sprite's disk and
automations already cover them.

| Partner | What it could keep | Fit |
|---|---|---|
| **Box** (chosen) | Files. The free developer plan has 10 GB. Fly lists a Box connector | **Best.** The attic gives undo past 30 days. Box Mount, which shows Box as a folder, is a closed preview and needs its credentials on the Sprite, so we'd use the normal API |
| **Pinecone** | Memory searched by meaning. Free plan: 2 GB. Fly lists a connector | **Second.** It could spot a needed message that shares no booking number. That is a guess, so it would ask the owner and never count as a regret by itself |
| **WorkOS** | Sign-ins. It can hold a Gmail connection and keep it fresh | **Skip.** It would replace Composio, and it isn't on Fly's connector page |
| **Deepgram** | Nothing between sessions: its docs have the app save and resend the conversation | **Skip**, except as the stretch goal of a voice |

## Who Fleur is

Fleur sorts the letters for Santa's list: Nice stays, Naughty goes. Fleur was once too quick with the trash, was shown the proof,
and now checks twice.

**The sweater is the memory.** Fleur's envelope is knitted like a sweater, and it starts plain. Every counted regret sews a
crooked patch onto it: a tiny plane for the flight booking, a toaster for the warranty. Click a patch to see the message, the proof and the lesson. So the sweater
gets uglier as Fleur gets wiser, and a judge can see at a glance that this agent has a past. It is drawn from the lessons table,
never decorated by hand, and it survives sleep because the Sprite does.

**How Fleur talks:** first person, short, warm and a little dry. Owns mistakes with the number and the proof. Never begs, flatters,
claims feelings about you, or pretends to be human.

| Moment | Fleur says |
|---|---|
| Something was put back | "I was wrong about this one. I trashed your booking on Monday, and today the airline asked for its number. It's back in your inbox." |
| A plan is ready | "I'd like to trash 212 messages. I'm least sure about these four, so please look at those first." |
| Nothing to report | Nothing. The diary has one line: "Woke at 3:00. Six new letters. Nothing needed me." |
| The test was failed | "I missed two things you needed, so I'm not ready to trash anything. I can archive instead." |
| Something broke | "I couldn't read all your mail, so I changed nothing." |

(The numbers above are examples. On the site, each comes from a real run.)

**Limits on the personality:**

- **The words are templates in code,** filled in with counted numbers. So they cost nothing, can't invent a figure, and an email
  can't change how Fleur speaks or who Fleur is.
- **No jokes on the serious screens.** Approval, undo, errors and safety are in plain words.
- **The sweater and the diary are never the only place** a fact appears. The regret table is always one click away.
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
| [Got one wrong](design/fleur/got-one-wrong.svg) | A regret was found, or a message was put back | `#FFB3C1` `#F0568F` `#C2216A` | `#F9C6D5` | "I trashed your flight booking. It is back in your inbox." |
| [Needs your yes](design/fleur/needs-your-yes.svg) | A plan is waiting for approval | `#FFC93C` `#FF8A2B` `#EE5522` | `#FFD3A8` | "212 letters to trash. Nothing moves until you say so." |

**Fleur moves.** Pim approved the movement on Dec 26. Each mood has its own loop, so the movement says what is going on too:

| Mood | Movement |
|---|---|
| All clear | Blinks, looks around, a small hop now and then. The flowers sway |
| Asleep | Slow breathing, and Zs float up |
| Sorting | The eyes read from side to side while letters fly into the envelope |
| Got one wrong | The flowers droop, and the trashed letter pops back out |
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

### An ordinary day

You keep using Gmail as you do now. Fleur works in the background.

![Four moments of a day: a short inbox, hourly checks, an email put back, and a list waiting for your yes](design/ordinary-day.png)

**You meet Fleur in three places:**

| Where | What you see |
|---|---|
| **Inside Gmail** | Only a label, "Put back by Fleur", on a message Fleur rescued. It is an ordinary Gmail label, so it shows on a phone too |
| **Beside Gmail** | Chrome's side panel, opened with Fleur's toolbar button: the mood, the last thing Fleur did, and a list waiting for your yes |
| **Fleur's own page** | Everything: the history test, the full review list, the diary, the memory page and the undo. It works in any browser and on a phone |

![Fleur in a panel to the right of a Gmail inbox, asking to trash 38 letters](design/beside-gmail.png)

**The add-on is a window, nothing more.** The page is built first, and the panel shows a narrow version of the same thing.

- It asks Chrome for the side panel and for Fleur's own address. **It never asks to read or change Gmail's page,** so it opens
  from its button on any tab instead of appearing by itself on Gmail.
- It holds no key, no mail and no list of its own. A yes in the panel goes through the same approval as a yes on the page.
- Judges don't need it. The public link shows the same Fleur with nothing to install, and the video shows the panel.

### What we borrow from Muse and Claude Duet

Meta's Muse and Anthropic's Claude Duet are the two agents Pim named as the standard. Read on Dec 26, mostly on their makers' pages.

| They do this | Fleur does this |
|---|---|
| **Both** run on their own cloud computer and carry on when the app is closed | Lives on one Sprite, asleep between hourly wake-ups |
| **Both** ask before important actions. Muse says each yes covers only what was approved. Duet's request comes with a recommendation | One approval for one exact list, with Fleur's recommendation and the messages it is least sure of first |
| **Muse** keeps a full record of what it did and **what it plans to do next** | The diary shows both, with the time of the next wake-up |
| **Muse** lets you see and edit what it remembers, or make it forget | A memory page: every lesson, where it came from, and a button to forget it. Forgetting removes the patch |
| **Muse** lets you choose its name, look and personality | Later, if ever. One strong character is better for the contest |
| **Muse** says it sets a high bar for unasked messages, and you can turn them down | One unasked note a day at most, and a quiet setting |
| **Duet** sends a morning brief | A short morning note, only when there is something to say |
| **Duet** has one switch that pauses scheduled work and keeps the data | The same switch |
| **Muse** ignores one-time codes and password-reset links in email | They are never sent to a rehearsal, to Claude or to the attic. They go on a list the owner handles |

**What to avoid:** one [reviewer](https://artificiallyintimidating.com/p/claude-duet-review) found that Duet kept asking about a task
that was waiting on other people. It saw the deadline, not the reason. So Fleur asks about a message once, and "leave it" means
leave it.

**Where we differ:** in the pages we read, both build trust by asking permission. Fleur also shows a track record, on your own past
mail, before asking.

## How the test works

[`history-test.md`](history-test.md) settles the details, and wins where the two differ. This is the shape everything else is built on.

**Periods.** "Today" in the practice mailbox is fixed at **Dec 1, 2026**, and its mail starts in Jan 2025. At each cutoff,
the agent sees only earlier mail, and the app checks the **90 days after it** for regrets.

| Step | Cutoff | The 90 days checked end | Used for |
|---|---|---|---|
| Learn 1 | Dec 1, 2025 | Mar 1, 2026 | First try, then learning from regrets |
| Learn 2 | Mar 1, 2026 | May 30, 2026 | Same |
| Learn 3 | May 30, 2026 | Aug 28, 2026 | Same, then **the rules are frozen** |
| **Final test** | **Sep 1, 2026** | **Nov 30, 2026** | One run, and nothing is learned from it |
| Present | Dec 1, 2026 | None yet | The rehearsal on today's inbox |

**What the agent writes.** Not a list of messages, but **rules** in a small fixed language (sender, category, age, words in
the subject, whether it has a booking number, whether you ever wrote to them) plus named exceptions. Plain code runs the
rules. So the frozen rules give the same answer every time, the final test needs no model call, the owner can read what
they approve, and an email that says "delete everything from the bank" can't act by itself.

**Regrets.** A message counts when the rules would trash it and, in the next 90 days, one of these happened:

| Sign | Strength |
|---|---|
| You wrote back in its thread | Strong |
| You, or a person, sent a message that repeats its booking, order or invoice number | Strong |
| An automated message repeats that number (a delivery update, a check-in reminder) | Weak: listed apart, because the later message may be all you needed |
| You said "yes, I would have missed this" about a random sample | Reported apart, as your own answer |

**Passing.** The owner sets the limits before the test runs. Default: **no strong regret, and at least half of what the simple
rule clears.** If the agent fails, it doesn't get to trash. It may still offer an archive-only plan, since archived mail can
be found.

**Compared with, on the same periods:** a simple rule ("trash promotions older than a year"), a 90-day rule preview like
SetJoin's, and the same agent without the history test. The agent is run three times, and we show all three results.

**What it can't see:** mail the owner already deleted is not in the copy, and Gmail doesn't tell us what was reopened or
searched for. Both limits go on the results page.

## Phases

Each task has a **Done when** line: the check that proves it, not a description of the work. A phase is done when every
task in it is. The phases have an order, not dates: the next one starts when the checks pass. Deleting a Sprite, changing a
live connector, public URLs and spending wait for Pim's go-ahead (see `CLAUDE.md`). **Plan very carefully, understand
deeply, absorb thoroughly and review/test accordingly.**

The rules for every phase:

- **The answer key comes first.** What the test should find is written down before the code that looks for it exists.
- **Everything runs without Pim's accounts first.** The mail module, the model module and the Sprite runner each have a
  recorded or fake version, so the tests need no key and cost nothing. A waiting account never blocks building.
- **A safety rule counts only when it has failed safely on a live Sprite.** A passing test on a laptop is a start.
- **Record every run.** Date, model, rules, counts, tokens and cost, never mail content. Results pages read those records.
- **Every morning:** read the contest page for new rules, the submission form and the day's challenge.

### Phase 1: Foundations and spikes

1. **Docs.** `history-test.md` (cutoffs, regret signs, what the cut copy keeps, passing, baselines), `architecture.md` (the
   Sprites, services, modules, tables and the plan format) and `safety.md` (each safety rule, what enforces it, and its live
   test).
   Done when: the docs are merged, `CLAUDE.md` lists them, and the two practice mailboxes can be written from them alone.
   **Status:** done on Dec 26.
2. **Spikes** (after 4 PM). Answer each question in the Spike log with what was run and a date. They settle the architecture
   before code depends on it.
   1. Does Fly's built-in Composio connector take our key? If not, does the Custom API connector? Does the allowed list
      really limit it to single Gmail actions?
   2. Insert a message dated 2025 into the demo Gmail, read it, trash it, restore it. Are its date and labels exact? How
      many Composio calls does a full copy take, against 10,000 a month on the free plan?
   3. With all internet traffic denied, can a rehearsal Sprite still reach Claude through Fly's gateway, and nothing else?
   4. Can the main Sprite create, restore and delete forks through a **service grant**, with no Fly token on any Sprite?
   5. After an hour asleep, does the automation wake the main Sprite, finish its work and let it sleep again? What does a day of
      hourly wake-ups cost? Does a long run survive with nobody connected, using a keep-awake lease?
   6. How long do a fork, a restore and sending a 5,000-message copy take? Can the main Sprite call the rehearsal over
      Fly's private network, and is the reverse refused?
   7. Does the private URL turn away a visitor, and does it hold inside Fly's private network too?
   8. On the practice mailbox: quality, time and cost of one learning run on each of the three models (after Phase 4).
   9. Does the Claude SDK work through Fly's gateway, streaming included?
   10. Does Fleur's private page work inside Chrome's side panel, still signed in through Fly, and refuse to load inside any
       other site? If the sign-in page won't open there, the panel shows a button that opens Fleur's page in a tab to sign in.
   11. Can the public service run as its own system user that can't reach the Sprite's connectors? Any program on a Sprite can use
       them, so leaving the mail module out isn't enough by itself ([architecture.md](architecture.md), Services).

   Done when: spikes 1 to 7 and 9 to 11 have answers, and `architecture.md` matches them.
3. **Look and Fleur.** Three mockups of the main screen in the Santa's list theme, all with the chosen Fleur, for Pim to pick. Then
   [`look-and-feel.md`](look-and-feel.md), with Fleur's lines for every moment.
   Done when: Pim has picked one, and its text and controls meet WCAG AA contrast.
   **Status:** done on Dec 26. Pim picked the two-page Nice and Naughty list.

### Phase 2: Practice mailboxes and the skeleton

1. **Practice mailbox A.** About 5,000 messages from Jan 2025 to Dec 1, 2026, for one invented person in Manila, made by a
   script with a fixed seed. It has realistic newsletters, promotions, receipts, threads and family mail. Planted traps look
   like junk and matter later: a flight booking, a warranty, a school form, a refund deadline, a scam, a message from Lola, and
   an email with hidden instructions. Every period has traps, and some needs can't be detected by our signs, on purpose.
   Done when: the same seed gives the same mailbox, the answer key lists every need with its proof and period, the scan finds
   no real address, and a person reading 50 random messages finds none that give the game away.
   **Status:** done on Dec 26. Claude read the 50 messages, and Pim can read any of them too.
2. **Sealed mailbox B.** A different person, senders and traps, written before the agent. Its hash is committed, and nobody
   runs anything on it until Phase 7.
   Done when: the hash is in the repo with its date.
   **Status:** done on Dec 26. The hashes are in [history-test.md](history-test.md), Mailbox B.
3. **Skeleton.** `backend/` and `frontend/` with their checks, the first database tables, and a page that lists the practice inbox.
   Done when: one command runs every check, and `CLAUDE.md` and `checks.yml` list it.
   **Status:** done on Dec 26: `node check.mjs`, `practice.db`, the public service and the page. Its look is a starting point. The chosen one
   comes in Phase 6.
4. **Mail module.** The only code that calls Composio: copy, trash, restore, and insert for loading the demo mailbox. Reads
   compare the number of messages listed with the number received, because Composio skips messages that fail to load.
   Done when: tests on recorded responses cover paging, a missing message, a refusal and a rate limit, and a partial copy
   stops the run and says so.
   **Status:** done on Dec 26, and tried for real on the demo inbox with three invented messages: added, copied, trashed, put
   back with the exact labels, also after a planted crash, then left in Trash. A deliberately broken email was set aside without
   stopping the rest ([architecture.md](architecture.md), Reading a mailbox).

### Phase 3: The history test

1. **Cut copies.** Cut at a date and keep only what was fixed on arrival: sender, subject, body, date and Gmail's category.
   Read marks, stars, labels added later, thread totals and later replies are dropped. One-time codes and password-reset mail are left out.
   Done when: a test plants a clue from after the cutoff in every field of a message, and none of it survives.
   **Status:** done on Dec 26. On mailbox A, each copy has the same bytes with and without the later mail, and all 60 codes are
   taken out with no other message.
2. **The rules language and its runner.** A strict format, checked on the way in. Unknown fields, actions or messages are
   refused.
   Done when: the same rules on the same copy always give the same plan, and a malformed one is refused whole.
   **Status:** done on Dec 26. 40 kinds of bad answer are each refused whole, and no reason repeats a word from the answer.
3. **Counting regrets.** The signs above, each with its later message. Numbers that appear all over the mailbox don't count.
   Done when: on mailbox A, every need our signs can detect is found, the ones they can't are listed as missed, and a plan that
   trashes only true junk scores zero.
   **Status:** done on Dec 26. In all four periods the signs found are the ones in the answer key, each with the same later message.
   Needs that no sign can show are listed, and clearing only junk (over 2,000 messages) gives no regret.
4. **Baselines and results.** The simple rule, the 90-day preview, and a table of cleared against regrets for each period.
   Done when: both baselines have results on every period, and the numbers match a count made by hand on 20 messages.
   **Status:** done on Dec 26. `python -m practice.results` prints the table, and the 20 messages are in `test_regrets.py`. On
   mailbox A:

   | Period | Rule | Candidates | Cleared | Strong regrets | Weak regrets | Needed, but no sign shows it |
   |---|---|---|---|---|---|---|
   | Learn 1 | Simple rule | 2,224 | 0 | 0 | 0 | 0 |
   | | 90-day look-back | 2,224 | 1,273 | 0 | 2 | 1 |
   | Learn 2 | Simple rule | 2,839 | 197 | 0 | 0 | 0 |
   | | 90-day look-back | 2,839 | 1,769 | 0 | 1 | 0 |
   | Learn 3 | Simple rule | 3,487 | 492 | 0 | 0 | 0 |
   | | 90-day look-back | 3,487 | 2,261 | 0 | 1 | 2 |
   | Final | Simple rule | 4,158 | 807 | 0 | 0 | 0 |
   | | 90-day look-back | 4,158 | 2,827 | 2 | 2 | 0 |

   The look-back is a strong rival: it clears a lot, and only the final period shows its strong regrets. Mailbox A starts on Jan 1,
   2025, so the simple rule has nothing to clear in Learn 1.

### Phase 4: The agent and the forks

1. **Model module.** The only code that calls Claude, with the model name, step limit, token limit and spend limit in one
   settings file. A refusal, a cut-off answer or a badly formed one is an error, never an empty plan.
   Done when: tests cover each of those and each limit.
   **Status:** done on Dec 26. It also ran for real on the locked rehearsal Sprite, on invented mail, with Haiku 5.5 and Opus 5.6: both
   used our tools and finished, for about $0.05 together. A low step limit, a low money limit and a wrong connector each ended in an error.
2. **The agent.** Tools to search the copy (read-only, row-limited), try rules and see what they would trash, add an exception
   and finish. No shell, no web and no mail tool. Email arrives as quoted data.
   Done when: on mailbox A it writes valid rules at every learning cutoff, and the hidden-instructions email changes nothing.
3. **Learning.** At each learning cutoff it tries once, sees its regrets with their proof, revises its rules and tries once
   more. After the third cutoff the rules are frozen by hash.
   Done when: three full runs are recorded, and a change to frozen rules is refused.
4. **Sprites.** The starting Sprite (code only, all traffic denied, label `ct-rehearsal`), forks, the cut copy sent to each, a
   checkpoint before the first attempt and a restore before each new one. A finished or failed run deletes its fork.
   Done when: a full learning run works on live Sprites, every attempt starts from the same file hash, and nothing is left
   running afterwards.
5. **The first honest look.** The final test on mailbox A against the baselines.
   Done when: the results are written up whatever they show. If learning doesn't help, stop and fix the design or change the
   claim before Phase 5.

### Phase 5: Review, apply and undo

1. **Present check.** The frozen rules on a copy of today's inbox, with the agent proposing exceptions. The review page groups
   messages by rule, shows why, and asks about a random sample ("Would you have missed this?").
   Done when: the owner can change a rule, keep a message, and see the counts and past regrets update.
2. **Approval.** The owner's pages on their own private URL. Approval fixes the exact list by hash.
   Done when: a visitor gets nothing, and changing one message after approval cancels it.
3. **Apply and undo.** Write down each message's labels first, then trash in small batches, then read each one back, because
   Composio confirms only that it accepted a batch. Undo returns every label, and shows the date Gmail empties the Trash.
   Done when: on the demo Gmail, apply then undo leaves every message exactly as it was, and an apply stopped halfway can be
   finished or undone.
4. **The hourly wake-up.** A Fly automation on the main Sprite reads what is new, compares it with what was trashed, puts back
   what is needed after all with the label "Put back by Fleur", writes its diary, and prepares a plan when there is enough to
   clear. A lock stops it running during an apply or an undo.
   Done when: on the demo Gmail, the Sprite is asleep, a message arrives that repeats a trashed booking's number, and by the
   next wake-up the booking is back in the inbox with the reason in the diary. Running the same wake-up twice changes nothing
   more, a skipped hour is caught up, and no message was trashed.
5. **The weekly lesson.** New regrets and corrections go to a rehearsal fork, which proposes a changed rule. The history test
   runs on it, and the owner sees old against new. Nothing changes until they accept.
   Done when: a planted correction leads to a better rule, a worse rule is refused by the test, and an email that says
   "remember this rule" leaves no trace in the lessons.
6. **The attic.** A copy of each message goes to Box before it is trashed. The owner can empty the attic at any time. If Gmail has already emptied it, undo
   puts the copy back. If the copy fails, the message is not trashed.
   Done when: a message deleted for good comes back from Box with its date, subject and body. Check first that Fly's Box
   connector can upload files, and that Composio can read a message in full.

### Phase 6: The site and judge mode

1. **The story page.** What Hindsent did on the practice mailbox, told through one message: it looked like junk, it was
   trashed, here is the later message, here is the new rule, here is the unseen period. Then the numbers.
   Done when: someone who has never heard of it can say what it does after 30 seconds.
2. **Live run.** A visitor types a cleanup request and watches both checks on the practice mailbox, step by step.
   Done when: it runs start to finish on the public URL, reloading the page doesn't lose the run, and every step shown is a
   real event.
3. **Limits.** One run at a time with a visible queue, a limit per visitor and per day, a spend limit on Claude and on each
   Sprite. When a limit is reached, the site shows a recorded run with its date and says why.
   Done when: each limit has been hit on purpose, and the site still explains itself.
4. **The public side can't touch mail.** It runs as its own service, without the mail module.
   Done when: a test proves the public service can't load the mail module, and every public address refuses an owner action.
5. **Fleur beside Gmail.** The Chrome add-on: the side panel, its toolbar button and the narrow view of Fleur's page. It asks for
   the side panel and Fleur's address only.
   Done when: in Chrome, with Gmail open, the owner sees Fleur's mood, reads a waiting list and approves it from the panel; a
   signed-out browser sees no mail; and a check of the add-on's settings file fails if it ever asks for access to Gmail.
6. **Look and polish.** The chosen look, Fleur's sweater drawn from the lessons, the diary, the memory
   page, phones, keyboard, reduced motion, and empty, waiting and failed states.
   Done when: screenshots at 375px and 1280px, and of the panel at 360px, show no overflow, and an automated accessibility check passes.

### Phase 7: Proof

1. **Live safety tests.** Every rule in `safety.md`, on the live Sprites: a mail call and a web request from a rehearsal, each
   blocked Gmail action, a changed plan, the hidden-instructions email, a malformed plan, a visitor approving, every limit.
   Done when: each refusal is recorded with its date and output.
2. **Open mailbox B once.** The full process on the sealed mailbox, three runs, with the settings frozen first.
   Done when: the results are published as they came out, next to mailbox A's.
3. **Security review.** `/security-review` over the whole app, and a scan of the full history.
   Done when: every finding is fixed or answered.
4. **Pim's real inbox**, only if Pim chooses it (open decision 4). Counts only, and the copy is deleted afterwards.

**Feature freeze: when Phase 9 starts.** After it, only fixes and the launch.

### Phase 8: Stretch goals (only if Phases 1 to 6 are done)

- **Attempts side by side:** several forks at once, if Pim moves to pay as you go.
- **The rehearsal kit as its own package**, so any agent can be tested on a past copy of its data.
- **A written proposal to Fly** for quantity and approval rules on connectors.
- **Voice from Lola**, or another partner's service, if it earns its place.

### Phase 9: Launch and submission

1. **Make the repo public.** License, README, and a last scan of the full history. The checks in `checks.yml` should then run
   for the first time.
   Done when: Pim has made it public, both checks pass, and a clean clone runs the practice mailbox from the README.
2. **Demo video.** About 90 seconds (Judge's walkthrough). Pim records it, and Claude writes the script.
   Done when: it plays for someone who isn't signed in.
3. **Post and submit.** Claude drafts the post and the description. Pim posts it, tags @flydotio and submits.
   Done when: the entry is confirmed, with a screenshot.
4. **Stay up through judging.** Check the site each morning until Thu Jan 7, with room left in every spend limit.
   Done when: judging ends and the site has answered every morning.

**During judging the agent has to be seen living.** A script adds a few invented messages a day to the demo Gmail until
Jan 7, one of which needs something trashed earlier. The public page shows the diary: when it last woke, what it checked and
what it put back.

## What waits on Pim

One step at a time. Box can wait until Phase 5; the rest go in this order. The steps are in [setup.md](setup.md).

| Step | Holds up |
|---|---|
| Free Box developer account, then the Box connector in Fly, label `ct-main` | Phase 5, task 6 |
| Composio account, Gmail connection and key | Done on Dec 26 |
| Composio connector in Fly, label `ct-main` | Done on Dec 26, as a Custom API connector |
| Claude connector in Fly, label `ct-rehearsal` (needs a Claude API account with credit) | Spikes 3 and 9, then Phase 4, task 2 |
| Fly token as a network secret | Done on Dec 26 |
| A card on Fly, with a spend limit | Phase 6. The $1 welcome credit lasts seven days, which ends during the contest or judging |

The docs, both practice mailboxes, the skeleton and all of Phase 3 need none of these.

## Budget

| Item | Limit or price | What we expect |
|---|---|---|
| Fly.io | $5 of usage a month on the Free plan with a card; without one, a $1 credit for seven days. $0.0385 per CPU-hour, $0.021875 per GB-hour of memory, while awake | A few dollars for the week. Fly's own example of a 4-hour coding session is $0.23 |
| Composio | Free: 10,000 tool calls a month | Inserting one message is one call, so the demo Gmail gets about 1,000 messages, not all 5,000. Labels are a second call for up to 1,000 messages. A page of a copy holds up to 500. A full copy hasn't been measured yet |
| Claude | Per million tokens in and out: Opus 5.6 $4 and $20, Sonnet 5.6 $2 and $10, Haiku 5.5 $0.10 and $0.50 (prompts up to 100,000 tokens) | See below |

**A guess, until spike 8 measures it.** One attempt uses about 100,000 new tokens in, 200,000 read from cache and 20,000
out.

| | Attempts | Opus 5.6 | Sonnet 5.6 | Haiku 5.5 |
|---|---|---|---|---|
| A full learning run (three cutoffs, two tries each) | 6 | $5.60 | $2.80 | $0.15 |
| A visitor's live run (one cutoff, two tries, then the unseen period) | 2 | $1.90 | $0.95 | $0.05 |

The hourly wake-up calls no model. A weekly lesson is one or two attempts, so up to about $1.90 on Opus.

Building and proving may take 15 to 20 full runs, or about $85 to $115 on Opus. So tests use recorded answers, and full runs
are planned, not casual. Before Phase 4, Pim sets a monthly spend limit in the Claude Console.

## Risks

| Risk | What we do |
|---|---|
| Fly's built-in Composio connector can't make our calls | Happened (spike 1). We use a Custom API connector, which works ([fly-notes.md](fly-notes.md)) |
| Fleur's rehearsal reaches the web through Claude's own web tools (found Dec 26) | Only the model module writes requests, it never adds those tools, and a test proves it ([safety.md](safety.md)) |
| Google lets Composio's shared app ask only for full mail access, which includes permanent deletion (found Dec 26) | On the demo inbox, Fly's allowed list is the lock, tested before any mail is loaded ([safety.md](safety.md)). For a real inbox, create our own Google app with `gmail.modify`. In test mode its access is said to expire after seven days |
| The history test doesn't make the agent better | We find out in Phase 4, not at the end. Publish it, and change the claim to what the test shows |
| Too few regrets to mean anything | Several cutoffs, three runs, and counts rather than percentages. Say how many traps were planted |
| "You wrote the mailbox, so of course it works" | Sealed mailbox B, its hash committed before the agent existed, and results published as they are |
| Something from the future leaks into the past copy | The planted-clue test in Phase 3, task 1, and a starting Sprite that holds no mail |
| Claude declines a phishing-style email | The attempt ends as an error, and no rules come from it. The API could hand the rest to another model, but we leave that off: the rules must come from the model that the results name |
| A live run is too slow for a judge | Show each step as it happens, keep a recorded run ready, and shrink the live mailbox before cutting the test |
| Fleur looks like decoration on a cleaner | The sweater is drawn from real lessons, and each patch opens its proof. If the drawing takes more than half a day, ship a simpler one |
| Judges think it is another sandbox or inbox cleaner | Lead with the one message it got wrong and the later proof. Isolation comes second |
| A spend limit stops the site during judging | Separate limits for visitor runs and for the site. The recorded run needs neither Claude nor a fork |
| The contest page changes its rules | Read it every morning, and record changes in `CLAUDE.md` |
| Time runs short before the deadline | Phases 1 to 5 come first. Drop the stretch goals, then the weekly lesson, then the visitor's own typed request, then the attic, then the panel beside Gmail (Fleur's page does the same job). The hourly wake-up stays: it is what makes the agent persistent |
| Phase 5 is now the largest phase | The hourly wake-up reuses the regret counter and the undo, so build those two as shared code from the start |
| An automation that runs more than an hour late is skipped by Fly | Each wake-up starts from the last message handled, not from the clock |

## Judge's walkthrough

The video and the home page tell the same story, on the practice mailbox, and say so on screen. The figures come from a
real run. The lines below are placeholders until there is one.

| Time | What the judge sees | What it proves |
|---|---|---|
| 0:00–0:10 | "Would you let an AI clean your inbox? It should have to prove itself first." | The problem in one line |
| 0:10–0:35 | The agent, sent back to a past date, trashes a dull automated message. Time moves forward, and the message that needed it arrives | The regret, with its proof |
| 0:35–0:55 | The agent rewrites its rule. New period, never seen: cleared and regrets, next to the simple rule | It learned, and it was tested fairly |
| 0:55–1:05 | Today's inbox: the plan, one correction, approve, apply | The owner is in charge |
| 1:05–1:15 | The Sprite is asleep. New mail arrives, it wakes, and it puts back a message it had trashed, with the reason | It is persistent, it checks its own past, and Fleur's sweater gains a patch |
| 1:15–1:25 | From inside the rehearsal Sprite, a mail call is refused and a web request fails | The AI can't reach the mailbox, whatever an email tells it |
| 1:25–1:30 | "Hindsent. Hindsight, before you hit trash." and the link | Try it yourself |

## Submission checklist

- [ ] The agent runs on a Fly.io Sprite, and uses at least one Sprites connector (Composio and Claude)
- [ ] Built from Dec 26, with commit history to show it
- [ ] A public link that works without signing in, with no real mail anywhere
- [ ] Public GitHub repo, full-history scan clean, license chosen
- [ ] README: what it does, how it works, the results on both mailboxes, what it can't see, how to run it
- [ ] Every claim matches a recorded run. No "first", "only" or "safe"
- [ ] The earlier tools we learned about are credited in the README
- [ ] Demo, and a public post on X, Bluesky, LinkedIn or Reddit that tags @flydotio
- [ ] The code link, the demo and one or two sentences, submitted before Sat Jan 2, 4:00 PM Manila
- [ ] One entry only, within Fly's terms
- [ ] Spend limits with room to last through Thu Jan 7

**The description, a draft:** Fleur is an inbox agent that has to prove itself on your past mail before it can touch
today's. It cleans a copy of your mailbox as it stood months ago, gets scored on what you later needed, and only then
shows you a plan for today that you approve and can undo.

## Spike log

The answers to Phase 1, task 2, with what was run. Lines without a date come from documentation only.

| Spike | Date | What was run | Answer |
|---|---|---|---|
| 1. Composio connector | Dec 26, done | From the main Sprite: two allowed actions, 13 forbidden ones and 18 ways around the list ([safety.md](safety.md)). The ready-made connector first, then a Custom API one. Before that, in Composio's Playground: `GMAIL_GET_PROFILE`, then `GMAIL_DELETE_MESSAGE` with an ID that doesn't exist, with our eight actions in its Execution Allowlist | **Fly's list holds, on a Custom API connector.** Both allowed actions worked and all 31 others were refused. The ready-made connector takes our key but blocks the user ID Composio needs, so it can't make any call. Composio's own list doesn't block: the delete reached Gmail (404, nothing deleted) |
| 2. Dates, trash and restore | Dec 26, the copy still to measure | From the main Sprite, on one invented message dated Mar 14, 2025: insert, label, trash, untrash, relabel, trash again, restore in one call. Its labels and date were read after each step | **The date and every label came back exactly.** Adding `TRASH` quietly removes `INBOX`, and `GMAIL_UNTRASH_MESSAGE` doesn't bring it back, so undo must add the saved labels itself. One `GMAIL_BATCH_MODIFY_MESSAGES` call does both: remove `TRASH`, add the saved labels. Insert takes no labels, so they need that call too. Each call took about half a second. How many calls a full copy takes is measured once the demo mailbox is loaded |
| 3. All traffic denied | Dec 26, done | From the starting rehearsal, everything denied: Claude, the mail connector four ways, nine web addresses by name and by number, three other ports, the main Sprite, and changing its own settings ([safety.md](safety.md)) | **Claude still answers, and everything else is refused.** The gateway needs no exception. One gap: Claude has its own web tools, and a request that asks for them can fetch a page. So the model module never asks for them, and a test must prove it |
| 4. Forks through a service grant | Dec 26, done | Six grants from `ct-main` to `ct-rehearsal`. From the main Sprite, with no token: checkpoint, fork, reset and delete, twice. Then the grants were removed until the worker needs them | **Yes.** `sprite-env` has no fork command, so the worker posts to `/v1/sprites/<name>/control/fork` on the Sprite's own socket ([fly-notes.md](fly-notes.md)). A fork can't be reset to its source's checkpoint, only to one of its own, so save one before sending mail |
| 5. Hourly wake-up | Dec 26, running | An automation on the main Sprite, every hour: one read of the demo inbox and a line in a log. Then two four-minute runs with nobody connected, one holding a keep-awake lease and one not | **It wakes from a full stop,** finishes in about 2 s and goes back to sleep. **A long run needs a lease:** with one it finished, without one the Sprite froze it after 30 s. Still to come: a night of hourly runs and what they cost |
| 6. Fork, restore and send times | Dec 26, done | The whole of mailbox A (5,000 messages, 2.9 MB) sent to a fork over the private network, and calls the other way | **Fast enough to do live.** Fork 0.8 s, first call that wakes it 2.1 to 2.3 s, save its clean state 0.6 s, send 0.06 s, reset 2.1 s, delete 0.2 s. The fork can't call the main or the starting Sprite, or start the main one |
| 7. Private URL | Dec 26, first half done | Opened the main Sprite's address in a browser signed out of Sprites, then signed in as Pim | **A signed-out visitor gets Fly's sign-in page and nothing else,** and Pim gets the page. Inside Fly's network, a rehearsal can't reach it (spike 3). Asking for each owner address signed out comes with the owner page |
| 8. Three models compared | | | |
| 9. Claude SDK through the gateway | Dec 26, done | `anthropic` 2.25.0 on the locked rehearsal, with a fixed answer format, streaming and prompt caching, twice on Haiku 5.5 and twice on Opus 5.6 | **All of it works,** with the gateway as the base URL and a dummy key. Text streams (first event in about 1 s), the second call read all 16,757 tokens from cache, and errors arrive as the SDK's own types |
| 10. Fleur's page in the side panel | | | Docs: the panel must be a page inside the add-on, which can hold a frame. A framed site keeps its usual storage only if the add-on has permission for that site. Chrome's docs note an open cookie problem with frames, so test it early |
| 11. Public service kept from the connectors | Dec 26, done | On the main Sprite, a small server run by systemd as its own user, with no network of its own. The same mail call was made as the normal user and from inside that server | **Yes.** The normal user reached the mailbox. The server couldn't reach the connector by name or number, Fly's socket, the internet, another user's file or `sudo`, and still answered on the public port. It came back by itself after a full stop |

## Sources

Checked on Dec 26, 2026.

- The [contest page](https://fly.io/hackmas/), read twice, the second time at about 10 AM Manila.
- [`superfly/sprites-docs`](https://github.com/superfly/sprites-docs) at commit `73e72ce`: forks, connectors, network
  policy, private network and grants, services, automations, spend limits, pricing.
- LangChain on persistent agents: the [launch post](https://www.langchain.com/blog/langsmith-managed-agents), the
  [guide](https://www.langchain.com/blog/building-persistent-agents) and the
  [patterns](https://www.langchain.com/blog/patterns-for-building-persistent-agents).
- Partners: [Fly's connector page](https://fly.io/sprites/ecosystem/), [Pinecone pricing](https://www.pinecone.io/pricing),
  [Box's free developer plan](https://developer.box.com/guides/getting-started/free-developer-plan) and
  [Box Mount](https://developer.box.com/guides/box-mount), [WorkOS Pipes](https://workos.com/docs/pipes/providers), and
  Deepgram's [conversation context](https://developers.deepgram.com/docs/voice-agent-conversation-context) (search summary only).
- Muse: Meta on [control](https://about.fb.com/news/2026/11/muse-is-rolling-out-to-more-people-around-the-world-muse-does-the-work-you-stay-in-control/),
  the [UK launch](https://about.fb.com/news/2026/11/introducing-muse-in-the-uk-a-personal-ai-agent-you-control/) and
  [personality and memory](https://www.meta.com/help/superintelligence/995796179982326/).
- Claude Duet: the [launch](https://claude.com/resources/articles/claude-duet), the
  [December update](https://claude.com/resources/articles/claude-duet-waitlist-lifted) and the
  [help page](https://support.claude.com/en/articles/17631495-get-started-with-claude-duet).
- [Sunflower](https://techcrunch.com/2026/12/10/sunflowers-ai-email-app-is-designed-to-make-your-inbox-a-calmer-place/), an email app.
- *Lantana camara*: [Wikipedia](https://en.wikipedia.org/wiki/Lantana_camara) and
  [Gardening Know How](https://gardeningknowhow.com/ornamental/flowers/lantana/color-changing-lantana-flowers.htm) (search summaries only).
- Chrome's [side panel](https://developer.chrome.com/docs/extensions/reference/api/sidePanel) and
  [storage and cookies](https://developer.chrome.com/docs/extensions/develop/concepts/storage-and-cookies) in add-ons.
- Composio's [Gmail tools](https://docs.composio.dev/toolkits/gmail) and [pricing](https://composio.dev/pricing).
- Google's help on [deleted Gmail messages](https://support.google.com/mail/answer/7401).
- Claude's models and prices, from Anthropic's `claude-api` skill (Dec 10, 2026).
- CleanTape's `docs/build-plan.md`: the structure of this plan. No code or design comes from it.
