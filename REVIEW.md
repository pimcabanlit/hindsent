# REVIEW.md: instructions for the AI reviewer

Fleur is an entry in Fly.io Hack-mas 2026: a personal finance agent who reads the owner's planner, budget sheet and
receipts, logs spending, asks about what she can't see, and proposes changes the owner approves. Read `CLAUDE.md`
first (the guardrails and how it works), then `docs/build-plan.md` and the docs in `docs/` that the diff concerns.
Review the diff against them. Be short and specific.

The app's whole promise is that an AI can't move money, can't change the owner's plan without approval, can't leak the
owner's data, and that its numbers are honest. A bug that breaks any of these is worse than a crash. The repo becomes
public for judging, and judges can open the live site without signing in.

The repo still holds the inbox cleaner's code (practice mailbox A, the history test) until it is replaced. Review
changes to it by the same rules.

## Report as Important

These are the failures that matter here. Any instance is **Important**, never a nit.

1. **Secrets.** A Fly or Sprites token (`fm2_...`), an Anthropic, Composio, Pinecone, Google or GitHub key, a password,
   or any other secret in code, config, fixtures, tests, docs, screenshots, workflow files or `env.example`;
   `.gitignore` loosened for `.env*`, databases or data files. A secret that reaches the browser (a `NEXT_PUBLIC_`
   variable, a response body, an error message), a log or a prompt.
2. **The AI getting near the owner's data.** A Gmail, Sheets or Pinecone call, credential or connector ID in code that
   runs on a rehearsal Sprite; a rehearsal Sprite with any label but `ct-rehearsal`; the owner's data stored on the
   starting rehearsal Sprite; a network policy that allows more than it needs; a fork of a Sprite that ever had data
   access or holds a secret; a Fly token inside a rehearsal Sprite.
3. **A change without approval.** A path that changes the owner's budget, plan or goals other than by the exact change
   they approved; the fingerprint not checked, or checked against data that can change afterwards; model output that
   reaches the mail, sheets or memory module without the format check and the "only items it was given" check.
4. **Money, or anything that can't be undone.** Any tool or call that pays, transfers, cancels a subscription, sends,
   replies or forwards email, or deletes for good (mail, a sheet, a tab, rows outside her own log, a Pinecone index);
   a write that doesn't record how to reverse itself *before* it acts; logging, applying or undoing that does the wrong
   thing when run twice or stopped halfway, such as an expense logged twice.
5. **A test that isn't fair.** Data dated after the cutoff, or the answer key, readable by the agent in any form
   (labels, sheet history, counts, file names, error text); notes or rules changed after they were frozen; the final
   test run on the period it learned from; a counted mistake without the answer-key entry that proves it.
6. **Dishonest numbers or claims.** An amount, a goal's progress, a mood, a stamp or a "live" result that comes from a
   timer, a random number, a fixed script or the model's own arithmetic instead of plain code; a sample or recorded run
   that doesn't say so; a check that couldn't finish shown as passed; "safe", "100%", "first" or "only".
7. **Untrusted text.** Email subjects, senders, bodies and attachments' names, sheet cells, planner entries and memory
   search results are written by strangers or copied from them. Report any that go into HTML with `innerHTML`,
   `dangerouslySetInnerHTML` or an unescaped template; into an `href` without checking the scheme; into SQL or a shell
   command by string building; into a sheet in a way that runs as a formula; or into a prompt as instructions rather
   than quoted, delimited, length-capped data. Loading a remote image from an email counts too.
8. **Someone else's data.** An endpoint that returns or changes the owner's budget, plan, notes or mail without checking
   the owner's session on the server; identity taken from the request body or URL; a visitor who can reach anything but
   the practice data; one person reaching another's notes or lines, if a second person is added; request models that
   accept unknown fields.
9. **Personal data.** A real person's mail, planner, budget, name or address in fixtures, screenshots or docs; content
   or addresses in a log, trace or error message; more of a message or sheet sent to the model or to Pinecone than the
   task needs; a one-time code, password-reset link, or full card or account number sent to Claude, Pinecone or a log.
10. **Uncapped cost or noise.** A call to Claude, Composio or Pinecone outside its one module; a loop, retry, page read,
    fork or self-booked follow-up without a limit; a visitor run without a rate limit; Sprites left behind after a run;
    an unasked notification beyond the daily note and the quiet-days nudge; a limit raised or removed without the PR
    saying so.
11. **Swallowed errors.** A `401`, `403`, `429`, a timeout or a partial page read that the code drops, so a step runs on
    part of the mail or a sheet and doesn't say so. A bare `except:` or an empty `catch {}`; a deliberate ignore needs a
    comment saying why.
12. **Financial advice.** A template, prompt or answer that recommends an investment, a product to buy into, or a trade.
    Fleur explains numbers that plain code worked out.
13. **Contest rules and docs that lie.** App code from Pim's other projects or from another entry; the Sprite or the
    connectors no longer doing real work; `CLAUDE.md`, `README.md`, this file or `docs/` stating commands, files,
    limits or statuses that the diff makes untrue; a new dependency, service or paid plan the PR doesn't mention; a
    vendored skill changed without its `README.md` naming the new commit; a license added or changed.

## How to report

- Every finding gives `file:line` evidence and one sentence on the input or sequence that makes it fail. Don't infer a
  bug from a name.
- At most **3 nits** per review. Skip formatting and style that a linter or formatter already enforces.
- Never repeat a finding already posted on this PR. A mistake made in several places is **one** finding listing every
  location.
- A bug that exists on the base branch and is not made worse by the diff is labelled **Pre-existing**. Report it, but
  it does not block the PR.
- Don't restate what the diff does; the author knows.

## Skip

Lock and generated files (`package-lock.json`, `uv.lock`, `node_modules/`, `.next/`, `out/`). Read fixtures only to
check them for secrets and real people's data (rules 1 and 9), and the vendored skills in `.claude/skills/` only when
the diff changes them.

## Risk tiers

The tier is set by what the change touches, not by who wrote it. The **highest tier touched wins**. When unsure, go
**one tier up**. Every PR states its tier and the file that set it.

| Tier | What the change touches | Pim before merging |
|---|---|---|
| **High** | The mail module (Gmail and Sheets), the memory module (Pinecone), logging, apply and undo; the format of a proposal and its approval; sign-in; the model module, its prompts and Fleur's templates; cutoff copies, the practice test's counting and every answer key; creating or forking Sprites, labels, connector and network policies; the Chrome add-on's settings file and permissions; the database schema; dependencies and lockfiles; `.github/`; `.claude/`; `.mcp.json`; `.gitignore`; `.gitleaks.toml`; `env.example` | Read the summary, the pasted evidence and the `/security-review` result. A change to the test or the agent also needs its results before and after. |
| **Medium** | `CLAUDE.md`, `REVIEW.md`, `README.md`, `docs/`, pages and components, read-only routes, fixtures, tests | Read the summary, the evidence and the review findings. A screen change needs screenshots at 375px and 1280px. |
| **Low** | Wording-only doc fixes (typos, links), comments, new tests that touch no code under test | Merge once the checks pass. |

`CLAUDE.md` and `REVIEW.md` are never below Medium. Removing a limit, a safety check or the key-blocking hook is High,
wherever it lands.

## Summary

Start the summary with the risk tier, the file that set it and the count, for example
`High (backend/hindsent/infrastructure/mail.py) · 2 Important, 1 nit`, then the findings. If there are none, write exactly `No issues found.`
after the tier. If the PR states a lower tier than the table gives, say so first, with the file that sets it.
