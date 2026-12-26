# CLAUDE.md

Guidance for Claude Code when working in this repo.

**Hindsent** (hindsight + sent) is an inbox agent that has to prove itself on your past mail before it can touch
today's. The agent is a character called **Fleur** (build plan, Who Fleur is). It is Pim's entry in [Fly.io Hack-mas 2026](https://fly.io/hackmas/), and it is separate from Pim's
other projects (CleanTape, Overnight): copy no code, design or data from them. Setup files adapted from
CleanTape are fine, and say so.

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

**Change of direction (Dec 26):** Fleur is now a personal finance agent: budgeting, tracking, and context from the
owner's planner. `docs/build-plan.md` describes it. The rest of this file and the other docs still describe the inbox
cleaner until Phase 0, task 2 of the plan rewrites them. Where they differ, the build plan wins.

Documents, the code that writes practice mailbox A (`backend/practice/`), and the start of the app: a page that lists the practice inbox (`frontend/`) and the public service behind it (`backend/hindsent/`), and the mail module, the one part that can reach the demo inbox (`backend/hindsent/infrastructure/mail.py`), and the history test: the cut copy, the rules and the count of regrets (`backend/hindsent/domain/`). `docs/build-plan.md` holds the order of work and the status of each task;
update it in the same PR that finishes one. Pim's accounts and connectors: `docs/setup.md`.

## Key documents

| Document | What it holds |
|---|---|
| `docs/build-plan.md` | The finance agent: decisions, open questions, how it maps to a persistent agent, who Fleur is, phases, budget, risks, submission checklist, spike log. It wins over the build spec and the other docs |
| [Build spec](https://claude.ai/artifact/SfVHdu463fRLgs2u4YxR7s) (private Claude Doc) | What Hindsent is and why |
| `docs/history-test.md` | The history test in full: periods, the cut copy, the rules format, regrets, passing, baselines, both practice mailboxes |
| `docs/architecture.md` | Sprites, services, code layout, tables, the plan and its fingerprint, the main flows, limits |
| `docs/look-and-feel.md` | The chosen main screen, colours with their contrast, how Fleur writes, and every line Fleur says |
| `docs/safety.md` | Every safety promise, what enforces it, its live test and whether it has passed |
| `docs/setup.md` | Accounts, connectors, one-time steps and what is in this repo |
| `docs/fly-notes.md` | How Sprites, forks, connectors and tokens behave, with sources |
| `REVIEW.md` | What a reviewer must report, and the risk tiers |

Docs are the source of truth. A change that makes one untrue updates it in the same PR.

## How it works

1. **Check the past.** The agent cleans a copy of the mailbox as it stood on a past date and can't see later mail.
   Plain code then counts **regrets**: messages it would have trashed that the owner went on to need.
2. **Check the present.** With the lessons from the first check, it cleans a copy of today's inbox. The owner
   reviews, corrects and approves the plan.
3. **Apply.** Ordinary code with no AI in it applies the approved list, and can undo all of it for 30 days, until
   Gmail empties its Trash.

4. **Stay on the job.** The main Sprite is the agent's permanent home. It wakes every hour, compares new mail with what was
   trashed, puts back what is needed after all, and learns. On its own it may only put mail back, never trash it.

| Sprite | Label | Job | Can reach |
|---|---|---|---|
| Main | `ct-main` | Copies mail, serves the site, counts regrets, applies and undoes | Mail and Box connectors |
| Starting rehearsal, and its forks | `ct-rehearsal` | The agent works on a mailbox copy | Claude connector only; all other traffic denied |

**Stack:** FastAPI and Pydantic (Python 3.11+), SQLite on the Sprite, a Next.js static export with Tailwind and
shadcn/ui, Claude through Fly's connector, and a Fly automation for the hourly wake-up. SQLite and the Fly automation
are deliberate exceptions to Pim's `my-stack` skill; the build spec gives the reasons. Flag anything else that is
off that stack before adding it. A small Chrome add-on shows Fleur beside Gmail (Pim's choice, Dec 26). App code goes in
`backend/`, `frontend/` and `extension/`.

## Guardrails

These are enforced in code or by Fly, never by a prompt alone (S14). Codes refer to Pim's `security-basics` skill.

- **The AI never reaches the mailbox (S18).** The mail connector accepts only `ct-main`. A fork keeps its source's
  labels, secrets, automations and network policy, so the starting rehearsal Sprite never has mail access and never
  holds any mail, and nothing that holds a mail credential is ever forked.
- **Nothing is sent or deleted forever (S19).** The mail connector's *allowed* list holds only the calls we use.
  Trash and labels only, each with a recorded way back.
- **Only the approved plan is applied.** It is fingerprinted at approval, and any change cancels it. The one thing the
  agent does without asking is put a trashed message back.
- **The Chrome add-on is only a window.** It asks for the side panel and Fleur's own address, never for access to Gmail. It holds
  no key and no mail, and an approval in it goes through the same check as on Fleur's page.
- **Fleur's words are templates in code,** filled with counted numbers. No jokes on approval, undo, error or safety screens.
- **One-time codes and password-reset mail** never go to a rehearsal, to Claude or to Box.
- **Email can't write to memory (S16).** Lessons come only from counted regrets and the owner's corrections, as fixed fields.
- **Email is untrusted text (S15, S16).** It goes to the model as quoted, length-capped data. The model's only output
  is a plan in a fixed format, limited to the messages it was given (S20). The site shows mail as plain text.
- **One mail module and one model module.** Nothing else calls Composio or Claude. Every call has a limit on size,
  steps and spend (S13, S17).
- **When a check can't finish, apply nothing (S23).** Show the reason. Never report a half-run check as passed.
- **No real mail in the repo.** Fixtures and screenshots use invented people at `example.com`, `.example` or `.test`
  addresses. Logs hold counts and IDs, never content or addresses (S7, S22).
- **No keys in the repo, chat, logs or prompts (S1).** Composio and Claude keys live only in Fly's connectors. A Fly
  token that can create or delete Sprites never goes inside a rehearsal Sprite.
- **Honest numbers.** Show counts ("2 regrets in 1,140 trashed"), never a safety score. Every number comes from a real
  run and names its mailbox. The final test uses a period the agent hasn't seen, with its rules frozen first. If
  learning doesn't help, publish that.
- **Honest claims.** Testing on past mail is not new: SetJoin, nullbox and Aide replay rules on it. Never write "first"
  or "only". Say what the agent does.
- **The agent can't see the answers.** The practice mailbox's answer key, and any mail after the cutoff, never reach a
  rehearsal Sprite.

## AI development toolkit (use it, don't work from memory)

What loads depends on where Claude Code runs:

- **On Pim's computer:** the settings, the key-blocking hook, the `fly` plugin (Fly's own skills and its MCP server,
  `https://mcp.fly.io`) and the servers in `.mcp.json` (`composio-docs`, `shadcn`, `next-devtools`).
- **In cloud threads:** this file and the skills in `.claude/skills/` load. **Don't count on the hook, the permission
  rules, the plugin or the MCP servers.** So before every commit, run
  `node .claude/hooks/block-secrets.mjs --scan`, and treat the `ask` and `deny` lists in `.claude/settings.json` as
  rules you follow yourself.

| Need | Use |
|---|---|
| Sprites, forks, connectors, tokens | `docs/fly-notes.md`, then https://docs.fly.io/sprites/ or a clone of `superfly/sprites-docs` |
| Create or inspect Sprites | The `fly` plugin or `fly sprites` on Pim's computer; `https://api.sprites.dev/v1` in cloud threads |
| Composio's Gmail tools | `composio-docs`, or https://docs.composio.dev/llms.txt |
| Claude models, prices, the Messages API | The `claude-api` skill |
| Next.js | The docs inside the installed package, `node_modules/next/dist/docs/`; `next-devtools` for a running dev server |
| shadcn/ui components | The `shadcn` server, or https://ui.shadcn.com/docs |
| Visual design, palettes, accessibility | `ui-ux-pro-max` (below) |
| Stack and security choices | Pim's `my-stack` and `security-basics` skills |

Check the current docs for any API, flag or limit before writing it. Say so if a tool is missing instead of guessing.

**Needs Pim's go-ahead:** deleting or restoring a Sprite, changing a connector, its access policy or a network policy
on a live Sprite, making a Sprite's URL public, anything that raises spending, and touching any mailbox other than
the demo one. Pim's request for the step is the go-ahead. Creating a Sprite for a task, reading state and working in
a rehearsal copy are fine, within the plan's three Sprites.

### UI tools

`ui-ux-pro-max` (`.claude/skills/ui-ux-pro-max/`, MIT) is a local design search: Python standard library only, no
network. Explore with
`python3 .claude/skills/ui-ux-pro-max/scripts/search.py "<query>" --design-system -p "Hindsent"`, and add guidance per
stack with `--stack shadcn` or `--stack nextjs` in a separate search. Run its checklist
(`references/pro-rules.md`, `references/quick-reference.md`) before every UI PR. Don't use `--persist` or `--force`
without Pim's go-ahead. The theme is Santa's list: Nice stays, Naughty goes, and each check gets a stamp.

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
- A change to the history test, the regret rules or the agent pastes its results on the practice mailbox, before and
  after.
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
```

From `backend/`, with [uv](https://docs.astral.sh/uv/) (`uv sync` installs the locked packages). Put `uv run` before each:

```
ruff check . && ruff format --check .              # style and common mistakes
python -m unittest discover -s tests -t .          # all tests. One: python -m unittest tests.test_practice_mailbox
python -m practice.make --out DIR                  # writes practice mailbox A outside the repo; --record updates its hashes
python -m practice.check DIR                       # compares the answer key with the text, and checks the minimums
python -m practice.results DIR                     # what the two plain rules clear and regret there, as a table. Paste it in the PR
python -m hindsent.services.load_practice DIR      # loads that mailbox into data/practice.db, without the answers
uvicorn hindsent.services.public:app --factory     # the public API and the built page, port 8000. HINDSENT_DATA_DIR moves the data folder
```

From `frontend/`, after `npm ci`:

```
npm run lint && npm run typecheck                  # style and types. Lint refuses HTML from a string, apart from Fleur's drawing
npm run build                                      # writes the page to frontend/out, which the public service hands out. Restart the service after it
npm run dev                                        # the page on port 3000 while developing. Start the public API first
```
