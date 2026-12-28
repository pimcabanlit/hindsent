# Setup

The accounts, connectors and files Fleur needs. No key, password or email address belongs in this file.

## Status on Dec 26, 2026

| Item | State |
|---|---|
| GitHub repo | Done: `pimcabanlit/hindsent`, private. It must be public before submitting |
| Repo configuration | Done with the PR that adds this file |
| GitHub Actions | Allowance used up, so the checks can't start while the repo is private. They are run by hand (`CLAUDE.md`, Pull requests and review) |
| Fly.io account | Done: Sprites 2, on the $1 welcome credit that lasts seven days |
| Network access to `api.sprites.dev` from cloud threads | Done |
| Demo Google account | Done: made by Pim, used for nothing else. Its Gmail holds the invented receipts and its Sheets the invented planner and budget |
| Composio | Account and project made, and the demo Gmail connected and **Active** (`hindsent-gmail`). The access lapses on June 24, 2027. One key is left, `fly-hindsent-gmail`, used only by Fly's connector |
| Google Sheets in Composio | Done on Dec 26: a second auth config, `hindsent-sheets`, asking Google for spreadsheets and the email address only, and the demo account connected. It covers every spreadsheet in the demo account. An unfinished second connection was deleted on Dec 26, with Pim's approval |
| Mail connector in Fly | Done: a **Custom API** connector named `hindsent-gmail`, limited to `ct-main` and to seven Gmail and six Sheets actions (un-trash left the list on Dec 26; the layout read joined it the same day). It passed the lock test ([safety.md](safety.md), What each connector allows) |
| Pinecone | Done on Dec 26: the free Starter plan, signed up with the demo account, with the index `fleur-memory` (Pinecone's own embedding model, deletion protection on). **Since Dec 28 her memory is `fleur-notes`**, a document index for hybrid search made from `backend/hindsent/infrastructure/memory.py`'s `INDEX` through Fly, with Pim's yes: AWS us-east-1, deletion protection on. `fleur-memory` stays as it was; nothing reads it after the deploy below |
| Pinecone connector in Fly | Done on Dec 26: Fly's own Pinecone connector, limited to `ct-main`. Its list is `/indexes/fleur-notes`, `/indexes/fleur-notes/*`, `/indexes/fleur-memory` and `/indexes/fleur-memory/*` since Dec 28 (set through `PUT /v1/oauth/connections/<id>`, read back). It passed the lock test again ([safety.md](safety.md), Pinecone) |
| Her memory in the daily run | On since Dec 28, 6:42 Manila, with Pim's yes: `settings.json` on `hindsent-main` has a `memory` key (the connector, the index), kept before as `settings.before-memory.json`, and `memory seed` made 27 notes from the demo planner and saved them. Since Dec 28, 7:20 Manila, with Pim's yes, the key names `fleur-notes` (kept before as `settings.before-fleur-notes.json`), with the code at `f9ab47a`, and a `memory sync` saved the 27 kept notes there (`in the index 27 waiting 0`); a search for "wedding gift" answered with note IDs. The first `rebuild` was refused, since Pinecone answers a delete in a namespace that holds nothing yet with 404; the next branch's code takes that as nothing to delete. Run the memory commands with `HINDSENT_DATA_DIR=/home/sprite/fleur-app/data`, as `run.sh` does: without it they open an empty `owner.db` in `/home/sprite/data` (one was made and removed on Dec 28). `fleur-memory` still holds the 27 older records, unused |
| Fly token | Done: a network secret for `api.sprites.dev`. It expires 30 days after Dec 26, so after the contest |
| Main Sprite | Done: `hindsent-main`, label `ct-main`, private URL. Suspended when not in use, to save credit |
| Her daily run | Set on Dec 27, with Pim's yes: the automation `fleur-daily` on `hindsent-main`, at 7:00 Asia/Manila, runs `~/fleur-app/run.sh run --by automation`, which lets the Sprite sleep again after. `~/fleur-app` (open to its owner only) holds the backend, its packages and `settings.json`, which names the demo accounts, the budget sheet, the demo planner ("Planner shape test (invented)", since Dec 27) and the rehearsal's checkpoint. It holds no key. Since Dec 28, 8:34 Manila, that copy is `main` at `0458996` (its `VERSION` file), with `owner.db` at migration 0017 and the code before kept as `hindsent.2de113a` (and `hindsent.f9ab47a`, `hindsent.da9ab7c` and `hindsent.67e9816` before it). On Dec 28, 7:08 Manila, `f9ab47a` was deployed with `owner.db` at 0015, backed up first as `owner.before-f9ab47a.db`, and her own site was restarted on it, with Pim's yes, and each owner page answered 200 on the Sprite. No package changed, so the venv is as it was. Since Dec 28, 8:41 Manila, its settings name the rehearsal checkpoint `fleur-0458996`, made that morning from `main`'s rehearsal code (kept before as `settings.before-0458996-checkpoint.json`), so a task's calls to Claude each get their own `model_call` line (build plan, Phase 7, task 1, and Phase 8, task 2). The leftover hourly test automation, `hourly-check`, was paused the same day, since there is no hourly wake-up |
| Her 8 AM note | Set on Dec 27, with Pim's yes: the automation `fleur-note` on `hindsent-main`, at 8:00 Asia/Manila, runs `sudo -n ~/fleur-app/note.sh send` and lets the Sprite sleep again after. `note.sh` belongs to root. Her own site, `fleur-owner.socket` and `.service`, took port 8080 from the spike's `fleur-note` service, which is stopped and disabled, and Pim's iPhone was signed up again from the spike's push address, so the Home Screen app keeps working |
| Her worker and the changes page | Live since Dec 28, 9:10 Manila, with Pim's yes: `~/fleur-app` is `main` at `7a495f1` (the code before kept as `hindsent.0458996`), `owner.db` at migration 0018 (`proposals`, `approvals`, `changes`, `jobs`), backed up first as `owner.before-7a495f1.db`, and her site restarted on it (every owner page, `/changes` included, answered 200 on the Sprite). The worker is `fleur-worker.service`, as `sprite`, running `python -m hindsent.services.worker --settings settings.json serve` in `~/fleur-app` with `HINDSENT_DATA_DIR` as `run.sh` sets it and `/.sprite/bin` on its path for its keep-awake lease; it may write only `data/owner`, and restarts 10 s after a stop. It uses `GOOGLESHEETS_VALUES_UPDATE`, already on Fly's Sheets list, so no connector changed |
| Her limits and pause | Live since Dec 28, 10:04 Manila, with Pim's yes: `~/fleur-app` is `main` at `71277eb` (the limits, PR 92, and the masking of card and account numbers, PR 91; the code before kept as `hindsent.7a495f1-live`), `owner.db` at migration 0019 (`pauses`), backed up first as `owner.before-71277eb.db`, and her site and the worker restarted on it (every owner page, `/limits` included, answered 200 on the Sprite). The limits are the code's own ($5 a day and $4 an hour on Claude, 300 calls a day each to Composio and Pinecone): no `HINDSENT_LIMITS_*` is set. No package changed, and the rehearsal checkpoint stays `fleur-0458996`, as neither PR changed what a fork runs. Pim's spend limit in the Claude Console: $40 a month (Dec 28) |
| The proof of what happened | Live since Dec 28, 10:53 Manila, with Pim's yes: `~/fleur-app` is `main` at `49d0c90` (PR 94: the owner's yes and not now in her diary, each refusal with its reason and its rule, and `/diary/proof`; the code before kept as `hindsent.71277eb`), `owner.db` backed up first as `owner.before-49d0c90.db` and still at migration 0019, and her site and the worker restarted on it (every owner page, `/diary/proof` included, answered 200 on the Sprite). No package changed, and the rehearsal checkpoint stays `fleur-0458996`, as the PR changed nothing a fork runs |
| Her map of the planner | Live since Dec 28, 12:44 Manila, with Pim's yes: `~/fleur-app` is `main` at `3628888` (PR 98: her map of the planner in any layout, and the owner's yes to it; the code before kept as `hindsent.49d0c90`), `owner.db` backed up first as `owner.before-3628888.db` and moved to migration 0020 (`planner_maps`), and her site and the worker restarted on it (every owner page answered 200 on the Sprite). Her forks start from **`fleur-3628888`**, made that day on the starting rehearsal from `main`'s rehearsal code at `3628888` (38 files, the same packages), as `planner-map` is a new task; `settings.json` names it (kept before as `settings.before-3628888-checkpoint.json`). `fleur-pm-fix` is a test checkpoint of the fix to shared weeks and streaming, used once for the private run on a copy of Pim's planner; the starting rehearsal holds `3628888`'s code again. **Since Dec 28, 13:30 Manila, `main` at `369c767`** (PR 99: her tasks stream, as Fly's bridge gives up on an answer that isn't streamed after 40 seconds, and a calendar whose weeks run on is read; the code before kept as `hindsent.3628888`, `owner.db` backed up as `owner.before-369c767.db` and still at 0020), and her forks start from **`fleur-369c767`**, made from `main`'s rehearsal code at `369c767` on a starting rehearsal holding only `/home/sprite/fleur` (`settings.before-369c767-checkpoint.json` kept). Every owner page answered 200, and her map of the demo planner on a copy of `owner.db`, from the new checkpoint, passed at her first hand-in (2 months and a list, $0.03) |
| Her chat | Live since Dec 28, 14:38 Manila, with Pim's yes: `~/fleur-app` is `main` at `687713e` (PR 101: her chat on `/chat`; the code before kept as `hindsent.369c767`), `owner.db` backed up first as `owner.before-687713e.db` and moved to migration 0021 (`chat_turns`), and her forks start from **`fleur-687713e`**, made from `main`'s rehearsal code at `687713e` on a starting rehearsal holding only `/home/sprite/fleur`, which keeps that code (`settings.before-687713e-checkpoint.json` kept). A new service, `fleur-chat.service`, runs `python -m hindsent.services.chat --settings settings.json serve` as `sprite`, sandboxed like the worker (strict system, home read-only apart from `data/owner/`, no push key) with its own fork ledger, `data/owner/forks-chat`. Her site and the worker were restarted on the new code, and every owner page, `/chat` included, answered 200 on the Sprite. One turn through the real path on the demo sheets, asked with `chat ask`, was answered 41 seconds later, every number plain code's ($0.07), and the ledger was empty after. Before that, two test checkpoints, `fleur-chat-test` and `fleur-chat-test2`, were made for its first live run (practice-test.md), from a folder of its own deleted after Her code in the chat (Phase 9, task 4, part 2) was tested on Dec 28 in two more test checkpoints, `fleur-code-test` and `fleur-code-test2`, from a folder of its own on the main Sprite, deleted after, with the starting rehearsal put back to `687713e`. **Her code is live since Dec 28, 16:12 Manila**, with Pim's yes: `~/fleur-app` is `main` at `dcd4c00` (PR 103; the code before kept as `hindsent.687713e`, `owner.db` backed up first as `owner.before-dcd4c00.db`, no new migration), and her forks start from **`fleur-dcd4c00`**, made from `main`'s rehearsal code at `dcd4c00` on the starting rehearsal, which keeps that code (`settings.before-dcd4c00-checkpoint.json` kept). Her site, the worker and the chat were restarted, every owner page answered 200, and one turn asked with `chat ask` was answered with her code ($0.08), the ledger empty after. Her links and step lines were tested in one more test checkpoint, `fleur-steps-test`, from a folder deleted after. Her cards (part 4) were tested in `fleur-cards-test`, her log from the chat in `fleur-log-test`, and what she remembers from it in `fleur-remember-test`, each from a folder deleted after, with the starting rehearsal put back to `dcd4c00`. Her mail and records in the chat (part 3) were tested in four more, `fleur-mail-test` to `fleur-mail-test4`, from `~/fleur-app/mail-test` with its own data folder and fork ledger, deleted after, with the starting rehearsal put back to the live files each time (`687713e`, then `dcd4c00`). **Her mail and records in the chat are live since Dec 28, 17:08 Manila**, with Pim's yes: `~/fleur-app` is `main` at `f00f28e` (PRs 104 and 105; the code before kept as `hindsent.dcd4c00`), `owner.db` backed up first as `owner.before-f00f28e.db` and moved to migration 0022 (`chat_steps`), and her forks start from **`fleur-f00f28e`**, made from `main`'s rehearsal code at `f00f28e` on the starting rehearsal, which keeps that code (`settings.before-f00f28e-checkpoint.json` kept). Her mail search and her memory's search are on, from the `mail` and `memory` keys `settings.json` already had. Her site, the worker and the chat were restarted, and every owner page answered 200. The first live turn that searched mail stopped the chat service: run with `python -m`, `services/chat.py` is a second copy of itself, whose `WantsMail` `chat_records` never catches. The one-line fix (the script runs the module by its name) was put in place by hand at 17:12 (`VERSION` reads `f00f28e+main-fix`, the file before kept as `chat.py.f00f28e`) and is in the PR that fixes it on `main`; after it, "How much have I spent at Kalapati Cafe this month?" was answered through the real service with ₱185 from the demo mail, in two parts ($0.06), and the fork ledger was empty after. **Her cards, her log from the chat and what she remembers from it are live since Dec 28, 18:04 Manila**, with Pim's yes: `~/fleur-app` is `main` at `4783754` (PRs 106 and 108; the code before, with its hand fix, kept as `hindsent.f00f28e`), `owner.db` backed up first as `owner.before-4783754.db` and moved to migration 0024 (0023 remakes `jobs` for the chat's log, 0024 `notes` for the owner's own words), with every note and job kept, and her forks start from **`fleur-4783754`**, made from `main`'s rehearsal code at `4783754` on the starting rehearsal, which keeps that code (`settings.before-4783754-checkpoint.json` kept). Her site, the worker and the chat were restarted, every owner page answered 200, and one turn asked with `chat ask` (with `HINDSENT_DATA_DIR` set, as the service has it) was answered through the real service ($0.08), the ledger empty after. Her chat's proof on practice set A (practice-test.md, Her chat on set A) ran the same evening from `~/fleur-proof` on the main Sprite, which keeps set A, the code that ran it and her recorded answers, invented data only, with a fork ledger of its own (`answers.forks`, empty after), on forks of `fleur-4783754`. Test checkpoints to delete with Pim's ok: `fleur-pm-fix`, `fleur-chat-test`, `fleur-chat-test2`, `fleur-code-test`, `fleur-code-test2`, `fleur-steps-test`, `fleur-mail-test`, `fleur-mail-test2`, `fleur-mail-test3`, `fleur-mail-test4`, `fleur-cards-test`, `fleur-log-test`, `fleur-remember-test` |
| Grants for her forks | Made on Dec 27, Pim's choice: `sprite.fork`, `sprite.exec` and `sprite.destroy`, from `ct-main` to `ct-rehearsal`. Her code deletes only names with `-fork-` |
| iPhone notifications | Tested on Dec 27 (build plan, Spike log 19). Fleur's test page is on Pim's iPhone's Home Screen with notifications allowed; since Dec 27 the same address is her own site, and her first real note reached it that day. The web push signing key was made on the main Sprite and only root can read it; it is not in the repo or in a Fly connector. No Apple account was needed |
| Claude connector in Fly | Done: limited to `ct-rehearsal`, and to messages and token counts. It uses $86.85 of promotional credit that expires on Jan 15, 2027 |
| Starting rehearsal Sprite | Done: `hindsent-rehearsal`, label `ct-rehearsal`, all traffic denied. Since Dec 27 it holds her reading's code in `/home/sprite/fleur` (`core`, `domain`, `model.py`, `rehearsal.py`, their packages and the Claude connector's ID, no key), saved first as the checkpoint `fleur-read-2f80d28`. Since Dec 27, 20:31 Manila, her forks start from `fleur-106ad77`, `main`'s rehearsal code at `106ad77` (35 files, the same packages), so it can run her reading with the owner's notes, the look-ahead, the map and her dreaming. A live dream on 21 invented notes from it passed the same day, with no code laid over it. The earlier `fleur-ff81a1e` (the 8 AM note's branch with the sheet map) stays as a way back; `fleur-note-wip` was a test copy. **Since Dec 28, 8:41 Manila, her forks start from `fleur-0458996`**, the same 35 files from `main` at `0458996` with the same packages, made after the lock tests found five set A slices left in `/home/sprite/fleur-fu` by a test on Dec 27 and in every checkpoint since (safety.md, The rehearsal's lock). With Pim's yes they were copied to the main Sprite's `~/fleur-locks` and deleted, and the system log was cleared. `fleur-106ad77`, `fleur-ff81a1e` and `fleur-note-wip` hold the slices, and are deleted once the daily run of Dec 29 has finished on the new checkpoint. Run live tests on a fork, never on the starting rehearsal. The inbox cleaner's leftover fork was deleted on Dec 26, with Pim's approval, so two of the three Sprites are in use |
| Box | Dropped on Dec 26: Pinecone is the partner |
| Billing | The step below |

## One-time steps (Pim)

These need Pim's own sign-ins. Never paste a key or a password in chat.

1. **Demo Google account.** Done on Dec 26. A new Google account used only for this project.
2. **Composio.** Sign up at [dashboard.composio.dev](https://dashboard.composio.dev), open **Platform**, then the project.
   - Under **Auth Configs**, create one for Gmail with Composio's own sign-in. Its default permissions include contacts, birthday,
     addresses and phone numbers: cut them to `userinfo.profile`, `userinfo.email` and `https://mail.google.com/`. Google blocks
     Composio's app from asking for the narrower `gmail.modify`.
   - Don't rely on the **Execution Allowlist** on the same page. It doesn't block anything ([safety.md](safety.md)).
   - Choose **Connect Account**, sign in with the demo Gmail, and check that it shows **Active**.
   - Under **Settings**, then **API Keys**, create a key with only two permissions: **Tools** set to read only, and
     **Tool execution (Legacy)** set to write only.
3. **Composio in Fly.** Done on Dec 26. Don't use the ready-made **Composio Tools** connector: it refuses the user ID that Composio asks for
   ([fly-notes.md](fly-notes.md), Connectors). In the Fly dashboard under **Sprites**, then **Connectors**, add a **Custom API** connector:
   - Base URL `https://backend.composio.dev/api/v3.1/tools/execute`, so it can reach nothing else at Composio
   - A custom header named `x-api-key`, with the key pasted as its value
   - Test URL `https://backend.composio.dev/api/v3.1/tools/GMAIL_GET_PROFILE`
4. **Claude in Fly.** Done on Dec 26. Add the **Claude** connector with the label `ct-rehearsal`. It needs a Claude API account with
   credit.
5. **Fly token.** Done on Dec 26. Create one on the Sprites tokens page in the Fly dashboard. In the Claude project's settings, under
   the environment, save it as a network secret for `api.sprites.dev`.
6. **Google Sheets in Composio.** Done on Dec 26. Under **Auth Configs**, a Google Sheets config with Composio's own sign-in,
   cut to `https://www.googleapis.com/auth/spreadsheets` and `userinfo.email` (no Drive). Then **Connect Account** with the
   demo account. Claude added the five Sheets actions to the Fly connector's allowed list through the Connectors API, and later
   a sixth, the layout read `GOOGLESHEETS_GET_SPREADSHEET_INFO`, with Pim's approval (build plan, Spike log 14). On Dec 27, with
   Pim's yes, three more for her own tab's look on a phone: `GOOGLESHEETS_UPDATE_SHEET_PROPERTIES`,
   `GOOGLESHEETS_UPDATE_DIMENSION_PROPERTIES` and `GOOGLESHEETS_FORMAT_CELL` (build plan, Phase 6, task 4).
7. **Pinecone.** Done on Dec 26. Sign up for the free Starter plan with the demo account. Pinecone makes a key named `default`:
   copy it with the copy button, without revealing it, and paste it into Fly's **Pinecone** connector with the label `ct-main`.
   Claude then made the index and limited the connector to it.
8. **Fly billing.** Adding a card gives $5 of usage a month on the Free plan. If you add one, set a spend limit.

After each connector is saved, Claude sets its label and allowed list through the Connectors API, because the dashboard can't set the list
([fly-notes.md](fly-notes.md)), and runs the safety tests. Until then the connector refuses every Sprite.

## On your computer

1. Clone the repo and open it in Claude Code. Trust the folder when asked, and accept the `fly` plugin.
2. Run `/mcp`, choose the `fly` server and sign in. Pick your Fly organization and restricted access with
   a name prefix.
3. Run `/fly:status` to check it. An empty list still means it works.
4. In `/mcp`, check that `pinecone-docs` is connected. It needs no sign-in and no key: don't set `PINECONE_API_KEY` on
   your computer (`CLAUDE.md`, AI development toolkit).

The plugin is pinned to a commit, which needs Claude Code 2.1.324 or later (`claude --version`).

## What is in this repo

| File | What it does |
|---|---|
| `CLAUDE.md` | Project context, guardrails, tools and working rules, read at the start of each session |
| `docs/build-plan.md` | The order of work, open decisions, budget, risks and the submission checklist |
| `docs/practice-test.md`, `docs/architecture.md`, `docs/safety.md` | How the practice test counts, how the parts fit, and what each safety rule rests on |
| `docs/history-test.md` | The inbox cleaner's test and its results, kept while its code is in the repo |
| `docs/design/fleur/` | Fleur's moving drawings, one SVG for each mood and one with two example patches |
| `docs/design/*.png` | The inbox cleaner's drawings of an ordinary day and of Fleur beside Gmail |
| `REVIEW.md` | What an AI reviewer must report, and the risk tiers |
| `check.mjs` | Runs every check with one command |
| `backend/hindsent/` | The app ([architecture.md](architecture.md), Code layout) |
| `backend/uv.lock`, `frontend/package-lock.json` | The exact version of every package |
| `frontend/` | The pages: Next.js, built to plain files |
| `backend/practice/` | Writes the inbox cleaner's practice mailbox A and its answer key, and checks them. Never copied to a rehearsal Sprite |
| `backend/tests/` | Tests for everything in `backend/` |
| `.claude/settings.json` | Permissions, the hook, the MCP servers it approves and Fly's plugin |
| `.claude/hooks/block-secrets.mjs` | Blocks a write or command that holds a key, and a real mailbox address in the repo. Also scans the whole repo |
| `.claude/skills/ui-ux-pro-max/` | Design search, copied from a pinned commit (its README has the source) |
| `.mcp.json` | `composio-docs` (search Composio's docs), `pinecone-docs` (search Pinecone's docs; its key is set to empty, so it can't reach an index), `shadcn` (find and add components), `next-devtools` (errors and routes from the running site). No keys |
| `.github/workflows/checks.yml` | On every PR: gitleaks over the full history, the hook's self-test, the scan, the config files, and the backend's style and tests |
| `.github/pull_request_template.md` | Summary, testing, risk, how to revert, review findings |
| `.gitleaks.toml` | Gitleaks' default rules plus Composio and Pinecone keys |
| `env.example` | The names of the few local secrets |
| `.nvmrc`, `.python-version` | Node 24 and Python 3.13 |
| `.gitignore`, `.gitattributes` | Keeps secrets, data files and databases out; LF line endings |

What loads in a cloud thread and what doesn't is in `CLAUDE.md`, under AI development toolkit.

## Before the repo goes public

- Every check passes when run by hand, with gitleaks reading the full history. Right after the switch, every job in
  `checks.yml` pass on `main` too: they have never run yet.
- Pim has chosen a license. There is none yet, so nobody else may reuse the code.
- `README.md` describes the app that exists.
