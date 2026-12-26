# REVIEW.md: instructions for the AI reviewer

Hindsent is an entry in Fly.io Hack-mas 2026: an inbox agent that is tested on a copy of your past mail before it may
touch today's. Read `CLAUDE.md` first (the guardrails and how it works), then the docs in `docs/` that the diff
concerns. Review the diff against them. Be short and specific.

The app's whole promise is that an AI can't damage a mailbox, and that its test results are honest. A bug that breaks
either is worse than a crash. The repo becomes public for judging, and judges can open the live site without signing in.

## Report as Important

These are the failures that matter here. Any instance is **Important**, never a nit.

1. **Secrets.** A Fly or Sprites token (`fm2_...`), an Anthropic, Composio, Google or GitHub key, a password, or any
   other secret in code, config, fixtures, tests, docs, screenshots, workflow files or `env.example`; `.gitignore`
   loosened for `.env*`, databases or mail files. A secret that reaches the browser (a `NEXT_PUBLIC_` variable, a
   response body, an error message), a log or a prompt.
2. **The AI getting near the mailbox.** A mail call, credential or connector ID in code that runs on a rehearsal
   Sprite; a rehearsal Sprite with any label but `ct-rehearsal`; any mail stored on the
   starting rehearsal Sprite; a network policy that allows more than it needs; a
   fork of a Sprite that ever had mail access or holds a mail secret; a Fly token inside a rehearsal Sprite.
3. **Mail changed without approval.** A path that applies anything other than the exact plan the owner approved; the
   plan's fingerprint not checked, or checked against data that can change afterwards; model output that reaches the
   mail module without the format check and the "only messages it was given" check.
4. **Anything that can't be undone.** A permanent delete, send, reply, forward, or change to a filter or forwarding
   setting; an apply step that doesn't record how to reverse itself *before* it acts; an apply or undo that does the
   wrong thing when run twice or stopped halfway.
5. **A test that isn't fair.** Mail dated after the cutoff, or the answer key, readable by the agent in any form
   (labels, thread state, message counts, file names, error text); rules changed after they were frozen; the final
   test run on the period it learned from; a regret without a link to the later message that proves it.
6. **Dishonest numbers or claims.** A number, stamp, progress state or "live" result that comes from a timer, a random
   number or a fixed script; a sample or recorded run that doesn't say so; a check that couldn't finish shown as
   passed; "safe", "100%", "first" or "only"; found regrets and the "Would you have missed this?" answers mixed
   together.
7. **Untrusted text.** Subjects, senders, bodies, links and attachments' names are written by strangers. Report any
   that go into HTML with `innerHTML`, `dangerouslySetInnerHTML` or an unescaped template; into an `href` without
   checking the scheme; into SQL or a shell command by string building; or into a prompt as instructions rather than
   quoted, delimited, length-capped data. Loading a remote image from an email counts too.
8. **Someone else's mailbox.** An endpoint that returns or changes the owner's mail without checking the owner's
   session on the server; identity taken from the request body or URL; a visitor who can reach anything but the
   practice mailbox; request models that accept unknown fields.
9. **Personal data.** A real person's mail, name or address in fixtures, screenshots or docs; email content or
   addresses in a log, trace or error message; more of a message sent to the model than the task needs.
10. **Uncapped cost.** A call to Claude or Composio outside its one module; a loop, retry, page read or fork without a
    limit; a visitor run without a rate limit; Sprites left behind after a run; a limit raised or removed without the
    PR saying so.
11. **Swallowed errors.** A `401`, `403`, `429`, a timeout or a partial page read that the code drops, so a check runs
    on part of the mailbox and doesn't say so. A bare `except:` or an empty `catch {}`; a deliberate ignore needs a
    comment saying why.
12. **Contest rules and docs that lie.** App code from Pim's other projects or from another entry; the Sprite or the
    connector no longer doing real work; `CLAUDE.md`, `README.md`, this file or `docs/` stating commands, files,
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
| **High** | The mail module, apply and undo; the plan's format and approval; sign-in; the model module and its prompts; cutoff copies, regret counting and the answer key; creating or forking Sprites, labels, connector and network policies; the Chrome add-on's settings file and permissions; the database schema; dependencies and lockfiles; `.github/`; `.claude/`; `.mcp.json`; `.gitignore`; `.gitleaks.toml`; `env.example` | Read the summary, the pasted evidence and the `/security-review` result. A change to the test or the agent also needs its results before and after. |
| **Medium** | `CLAUDE.md`, `REVIEW.md`, `README.md`, `docs/`, pages and components, read-only routes, fixtures, tests | Read the summary, the evidence and the review findings. A screen change needs screenshots at 375px and 1280px. |
| **Low** | Wording-only doc fixes (typos, links), comments, new tests that touch no code under test | Merge once the checks pass. |

`CLAUDE.md` and `REVIEW.md` are never below Medium. Removing a limit, a safety check or the key-blocking hook is High,
wherever it lands.

## Summary

Start the summary with the risk tier, the file that set it and the count, for example
`High (backend/mail.py) · 2 Important, 1 nit`, then the findings. If there are none, write exactly `No issues found.`
after the tier. If the PR states a lower tier than the table gives, say so first, with the file that sets it.
