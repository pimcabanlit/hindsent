# Fly notes

What Hindsent relies on about Fly.io Sprites 2. Read on Dec 26, 2026 from
[`superfly/sprites-docs`](https://github.com/superfly/sprites-docs) at commit `73e72ce` (published at
https://docs.fly.io/sprites/). **Only the lines marked "tested" have been tried on our own Sprites.** When a spike confirms or
contradicts a line, write that next to it with the date.

## Forks

A fork is a new Sprite made from a saved checkpoint. It copies the disk, not running processes.

| Copied from the source | Not copied |
|---|---|
| Files and services | Memory and running processes |
| **Labels, secrets, network policy** and CPU, RAM and disk settings, as they are on the source when you fork | Public or private URL settings: services start private |
| **Automations**, and the enabled ones start running | Service grant records, but grants match by label, so they still apply |

What that means here:

- A fork of the main Sprite would carry the `ct-main` label, and so the mail connector. Rehearsals fork from their own
  starting Sprite, which never had mail access.
- Lock down the starting Sprite's network before the first fork.
- The daily automation belongs on the main Sprite only.

Source: `concepts/checkpoints.mdx`, `sprites-2/automations.mdx`, `sprites-2/internal-network.mdx`.

## Connectors

- A Sprite calls `http://sprite.internal/v1/gateway/<provider>/<connection_id>/<path>` with no `Authorization` header.
  The gateway knows the Sprite and adds the key.
- A connector with no policy refuses every Sprite (tested Dec 26). A policy matches a name prefix, labels (the Sprite must carry **all**
  of them), or everyone.
- Allowed and blocked endpoint lists can be set only through the Connectors API, not the dashboard. A pattern is an
  exact path or a prefix ending in `*`. Blocks are checked first. Once an allowed list exists, everything else is
  refused, so **we use an allowed list for mail**, not a list of things to block.
- `sprite-env connectors find <name>` inside a Sprite shows what it can use, and why not.
- **Its memory's first search after a quiet spell can hang** (its diary, Dec 28): twice in four chat turns the first
  call through the Pinecone connector came back `502` after 15.0 s, Fly's gateway giving up, and the next try answered
  in 0.5 s. So a chat turn waits 5 s a try (`chat.MEMORY_IN_A_TURN`).
- **The Pinecone connector serves Pinecone's Documents API** (read on the main Sprite, Dec 28): its description names
  documents and hybrid search, and its sample call is `POST <gateway>/indexes/<name>/namespaces/<ns>/documents/search`
  with `x-pinecone-api-version: 2026-10`. The gateway finds the index's own host from `/indexes/<name>/`, so one
  allowed-list prefix per index covers its data calls. Creating an index (`POST /indexes`) goes through when the list
  allows `/indexes`; deleting or reconfiguring one never does (build plan, Spike log 20).
- A request body can be at most 32 MB.
- **Composio's key is scoped** (seen Dec 28): `GET`, `PUT` and `DELETE` on an allowed address get past Fly's list and are
  refused by Composio, 403 "This scoped API key cannot be used for ...".
- **Setting a policy:** `PUT /v1/oauth/connections/<id>` with `{"access_policy": {"sprite_labels": [...], "allowed_endpoints": [...]}}`. It
  replaces the whole policy. The address for custom APIs, `/v1/oauth/connections/custom_api/<id>`, answers normally but **ignores the
  policy**, so always read it back (tested Dec 26).
- **We use a Custom API connector for Composio, not the ready-made one** (tested Dec 26). The ready-made **Composio Tools** connector takes our key
  but refuses any body that holds `user_id` (403, "request is not supported by this connector"). Composio refuses the call without it (error
  1811). On a Custom API connector, allowed paths are relative to its base URL, such as `/GMAIL_GET_PROFILE`, and match exactly.
- Another entrant's
  [README](https://github.com/Maheswar-Sah00/plus-one) (read Dec 26) says Fly's built-in Composio connector rejected
  valid keys. Theirs works as a **Custom API** connector with base URL `https://backend.composio.dev` and the key in the
  `x-api-key` header. The tool's name is in the path (`/api/v3.1/tools/execute/<TOOL>`), so an allowed list can permit
  single Gmail actions, and Fly answered 403 to the rest.

- **What the built-in form says** (**Composio Tools**, read in the dashboard on Dec 26): only v3.1 tool discovery and named-tool
  execution are allowed. Proxy execution, sessions, MCP, account setup and raw credentials are refused. Each call must
  carry the `connected_account_id`. Saving a key reads one tool's definition and doesn't run it.

### What a connector can and can't limit

Settled on Dec 26 from Fly's documents, its API reference (`AccessPolicy`) and calls from our main Sprite. **Never write that a connector can't
limit what an agent does.** It can limit the actions, not the choices made inside an allowed action.

| Question | Answer | How we know |
|---|---|---|
| Which Sprites may use it? | **Yes,** by name or label | Tested: a Sprite without the label got a 403 |
| Which actions, such as reading but not deleting? | **Yes, when each action has its own address.** Ours do, because Composio puts the action's name in it | Tested: 13 forbidden actions and 18 ways around the list were all refused, while the allowed ones worked. Rerun on Dec 26 after `GMAIL_UNTRASH_MESSAGE` left the list: it is refused too |
| Two actions that share one address? | **No.** With an API that uses one address and tells reading from deleting by the method (GET or DELETE), our own list can't separate them. Fly's ready-made connectors can also fix the methods, but Fly writes those, not us | Tested: GET, PUT and DELETE on one allowed address all got past Fly's list, and Composio refused them. The policy has paths and no methods |
| What is inside an allowed request? | **Not on our connector.** Some ready-made ones check a little: the built-in Composio one refused a body with `user_id` (spike 1) | Tested: one action, `GMAIL_BATCH_MODIFY_MESSAGES`, was let through both to trash and to put back. It left our list on Dec 27 |
| Which emails? | **No.** The IDs are inside the request | Tested the same way, with made-up IDs. The policy has no field for it |
| Delete one record but not all? | **No.** Pinecone's delete is one address, with the IDs or `deleteAll` in the body (`delete_all` or a `filter` on a document index) | Tested Dec 26 in a scratch area of our index: both were let through, while deleting the index or an area was refused. Again on Dec 28 on `fleur-notes`: `delete_all` let through |
| How many? | **No,** apart from 32 MB for one request | Tested: one request to trash 1,000 made-up IDs was let through |
| Did the owner approve? | **No** | Read: the policy has five fields (`allow_all`, `name_prefix`, `sprite_labels`, `allowed_endpoints`, `blocked_endpoints`) and none is about approval |

**The gap we may claim:** Fly decides which kinds of action an agent may take. It doesn't decide whether an allowed action is right for this cell
or this email. With "update cells" allowed, nothing in our connector's settings stops a bad step from writing over any cell in any spreadsheet in
the demo account. Gmail no longer has that gap for changes, because since Dec 27 its list holds no call that changes an
email; it still can't limit which emails it reads. Fleur covers the rest in code: it appends only to its own tab, a change to the plan needs the owner's
approval of those exact cells and their values before, every write keeps an undo, and the practice test counts its mistakes. This describes Fly's connectors on Dec 26, not every product: check it again before the
submission.

Source: `concepts/connectors.mdx`, `sprites-2/connectors.mdx`, `api/2026-12-01/openapi.json`, and
[`superfly/sprites-connectors`](https://github.com/superfly/sprites-connectors) at `3684bb2` for the ready-made ones.

## Network policy

- With no rules a Sprite can reach the whole internet. With rules, anything not allowed is refused, and nothing inside
  the Sprite can get around it. Deny everything with `{"rules":[{"domain":"*","action":"deny"}]}`.
- Adding the first rules, or removing them all, restarts the Sprite.
- `sprite.internal`, and so the connectors, still answers when everything is denied (tested Dec 26). It needs no exception.
- **What a denied request meets** (tested Dec 28 from a fork with everything denied): names don't resolve (the
  Sprite's resolver is `127.0.0.1`), and a DNS question sent to any address, even one that leads nowhere, is answered
  `REFUSED` with no answer by Fly's own filter. A TCP connection to port 80 or 443 opens to that filter, even at an
  address that leads nowhere: HTTP gets 403 `policy_denied` (or 400 `malformed_authority` for a bare address), and TLS
  is ended before the handshake. Other ports are refused, and IPv6 is unreachable.
- **Claude can fetch web pages for you.** A request to Claude that asks for its web fetch tool brings back a public page, even from a Sprite with
  everything denied (tested Dec 26). Fly's list checks the address, not the request, so only our code keeps those tools out.

Source: `sprites-2/egress-policies.mdx`.

## Reaching a Sprite

- Each service has its own URL, `SERVICE--SPRITE--default--ORG.sprites.app`, which names the organization; only a
  Sprite's short URL, `NAME-CODE.sprites.app` with the organization's short code, leaves it out, and it reaches only
  the `http` service. Sprites has no custom domains (docs, Jan 1). On the Free plan a fourth Sprite, a fork included,
  is refused with 402 `free_plan_limit` (seen Jan 1). It is private until made public, one service at a time. A private URL sends a browser to
  Fly's sign-in and admits only organization admins by default.
- Sprites can't reach each other by default. A **service grant** lets Sprites with one label use one named service on
  Sprites with another, at `http://SERVICE--SPRITE.sprite.internal/`. The call can wake a sleeping Sprite, and carries the caller's name in a
  `sprite-name` header (tested Dec 26).
- A Sprite runs systemd, and its units come back after a full stop (tested Dec 26).
- **From a Chrome add-on** that the owner has allowed to reach the Sprite's address, a request carries the owner's Fly
  sign-in: Chrome sends it from the add-on's service worker and inside a frame in the add-on's side panel. Signed out,
  a JSON request gets `401`. The request has no `Origin` header and says `Sec-Fetch-Site: none`. From an ordinary
  website, Chrome doesn't send the sign-in: a script can't read the answer, and a frame lands on Fly's sign-in page,
  which refuses to be framed (tested Dec 27 in Pim's Chrome, spike 5).
- **From an iPhone's Home Screen,** a website added from Safari kept the owner's Fly sign-in: opened from its icon, it
  wasn't sent to the sign-in page, and its helper (service worker) and its requests were signed in. The web app
  manifest's link said `crossorigin="use-credentials"`, and Safari sent the sign-in with it; when iOS fetched the icon
  for the Home Screen, that carried the sign-in too (tested Dec 27 on Pim's iPhone, spike 8). Without that attribute, the
  HTML standard has a browser leave the sign-in off the manifest, and Fly would send it to its sign-in page (read, not
  tried). How long the sign-in lasts inside the Home Screen app is still to see.
- **A web push needs no sign-in on the phone's side:** the Sprite sends it to Apple, and Apple wakes the phone. A
  Sprite with no network policy reaches `web.push.apple.com` (spike 8); one with a policy would need it on the list.

Source: `concepts/services.mdx`, `sprites-2/internal-network.mdx`.

## Sleeping, waking and memory

- A Sprite sleeps after 30 seconds with nothing connected, even if a background job is running. Take a keep-awake lease (up to
  an hour, renewable) for a long run. Its files survive every kind of stop.
- An **automation** wakes it on a schedule, at most once a minute, and can put it back to sleep after. There are 10 per Sprite
  by default. A run more than an hour late is skipped, so catch up from the last thing handled.
- Each automation has its own time zone, such as `Asia/Manila`, which can't be changed later. Times in answers are UTC.
  Tested Dec 26: one set for 22:59 Manila was listed as 14:59 UTC and fired on the minute, from sleep.
- Making an automation needs a token, and no Sprite holds one: from the main Sprite the API answered 401 (tested Dec 26).
  So Fleur books its follow-ups in its own table, and the daily run runs the ones that are due.
- **An automation's command keeps the Sprite awake while it runs,** and only one automation runs at a time on a Sprite.
  Tested Dec 27 with the daily run, `fleur-daily`: run by hand while the main Sprite was cold, it woke it, ran for 25 s
  with a fork, exited 0 and let it sleep. From inside the main Sprite, `sprite-env automation list` reads its
  automations; making one from there wasn't tried.

Source: `concepts/lifecycle.mdx`, `sprites-2/automations.mdx`.

## Is a Sprite's disk encrypted at rest?

**Unknown** (checked Dec 29). A Sprite's disk is a read-through cache on local NVMe over a blob in S3-compatible object
storage, with 100 GB each ([The Design & Implementation of Sprites](https://fly.io/blog/design-and-implementation/);
the storage under it was replaced in January 2026,
[SBD: We Have a Filesystem at Home](https://fly.io/blog/sprites-block-device/)). Neither post, nor any page of
`superfly/sprites-docs`, says whether that storage, a checkpoint or the local cache is encrypted. The only encryption
the Sprites docs name is the connectors': each credential is "stored encrypted in your organization's database" and
never returned by the API (`concepts/connectors.mdx`). So Fleur doesn't count on it: its records are to be encrypted by
its own code, with the key kept off the disk (build plan, Phase 8, task 8, part 6).

## Tokens and the API

- Base URL `https://api.sprites.dev/v1`, with the header `Sprites-Api-Version: 2026-12-01` on every request.
- Tokens begin with `fm2_`. A dashboard token has full access. From it, `POST /tokens` makes child tokens limited by
  Sprite name, action, label, count and lifetime. A child can be cancelled by itself.
- A Sprite can fork, reset and delete others without holding a token if a **service grant** allows it (tested Dec 26). Grants are made with
  `POST /service-grants`, one for each of `sprite.checkpoint`, `sprite.fork`, `sprite.restore`, `sprite.start` and `sprite.destroy`, from
  `ct-main` to `ct-rehearsal`. `http` lets the main Sprite call the rehearsal's service.
- `sprite-env` has commands for all of these but the fork. Inside a Sprite, `sprite-env checkpoint create ID --comment
  TEXT` saves a checkpoint of that Sprite (used Dec 28 for `fleur-0458996`), and the checkpoint holds every file on its
  disk then, so a test run on the starting rehearsal stays in every checkpoint made after it. For that, post `{"id": "<checkpoint>"}` to
  `http://sprite-env/v1/sprites/<name>/control/fork` over `/.sprite/api.sock`. The fork's name is chosen by Fly.
- `sprite.destroy` also covers the starting rehearsal, because labels match both. Our code deletes only names that contain `-fork-`.
- With three Sprites, a new fork is refused until the last one has finished deleting, a few seconds later.
- **Running a command in a fork** needs a grant for `sprite.exec` as well. From the main Sprite,
  `sprite-env sprite exec <fork> --no-stream --timeout-ms N --max-output-bytes M -- <argv>` answers one JSON object
  with `exit_status`, `stdout`, `stderr` and `truncated` (tested Dec 27). What we learned there:
  - **stdin isn't passed on:** a command that reads it waits until the time limit. So a task's file goes in the
    arguments, gzipped and in base64.
  - **Each argument is at most 8,192 bytes** (8,193 was refused as `invalid_argv`). 64 arguments of 8,000 went
    through and 120 didn't, so `sprites.py` sends at most 60.
  - **`--timeout-ms` is at most 600,000,** 10 minutes, as for a command over the API (`timeout_ms_too_large` above it).
  - **With `--no-stream`, Fly's bridge gives up after about 40 seconds** (measured Dec 28: `sleep 30` came back, `sleep
    50` gave `bridge request failed status=502` with `bridge round trip timed out` at 40 s, and `sprite-env` exited 1
    with nothing on stdout). Streamed, the same command came back after 50 and 130 seconds: each piece of output
    on a line of its own, then the same one object on the last line. So its tasks stream (`sprites.exec_answer`); its
    map of a planner of 1,254 cells thinks for longer than 40 seconds.
  - **Streamed pieces come as they are printed** (measured Dec 28 on a fork, from the main Sprite): an `exec_status`
    line first, then one JSON line a piece, `{"data": ..., "name": ..., "type": "stdout"}` or `"type": "stderr"`, each
    within a few milliseconds of the command printing it (3 s and 6 s apart with `sleep 3`). A piece is what was
    printed at once, so a line can be split across pieces or several lines can share one. The last line is the whole
    answer as before. Its chat's step lines use this (`sprites.StepLines`).
  - **Twice, a chat turn's streamed exec came back cut short** (Dec 28, step 3's live runs, before the step lines):
    about 17 KB, no `exit_status`, after 33 and 40 seconds of exec, on the same question both times; the fork's delete
    then failed once and went through on the next turn. With the step lines printing as each tool starts, the same
    question came back whole after 41 seconds. Cause not known: a streamed `sleep 50` that prints nothing comes back
    whole (above), so it isn't simply silence. Watch for `sprite_error` in its diary.
  - **A fresh fork reads its disk slowly, a file at a time** (measured Dec 28 on test forks of `fleur-4783754`, from
    the main Sprite, each deleted after): the fork took 0.9 s, its first command 1.8 s (`/bin/true`; 17 ms the second
    time), and importing its task's code 5.3 to 6.3 s, against 1.7 s once read. The Anthropic SDK alone brings in
    about 4,000 modules. Compiled bytecode didn't help (7.0 s with it, caches dropped), and the time was the same
    with the page cache dropped, so it is the disk. Reading the venv's 8,315 files ahead, 64 at a time, took 0.8 s,
    and the import then 2.6 s: so its task's script reads them ahead first (`sprites.Rehearsals._task`).
  - A fork took about 1.3 s and its delete 0.2 s, and the daily run's grants (`sprite.fork`, `sprite.exec`,
    `sprite.destroy`, `ct-main` to `ct-rehearsal`) were made on Dec 27.

Source: `sprites-2/scoped-tokens.mdx`, `sprites-2/internal-network.mdx`.

## Limits and cost

| | |
|---|---|
| Sprites on the Free plan | 3 in all, running or not: main, starting rehearsal, one fork |
| Creates | 10 a minute on Free |
| Checkpoint, restore and fork | 30 a minute |
| A command over the API | 30 seconds by default, 10 minutes at most. Longer work runs as a service |
| First byte from a Sprite's URL | Within 100 seconds, so a live check reports progress instead of holding one request |
| Region | Virginia (`iad`) only |
| Price | $0.0385 per CPU-hour and $0.021875 per GB-hour of memory, while awake |
| Spend limit | Per Sprite, per month (UTC). At the limit the Sprite **stops**, and its URL answers `503`, so set the main one with room to spare for judging |

**Spend limits, read again on Dec 29** (`sprites-2/spend-limits.mdx` at `73e72ce`, Dec 23):

- In dollars at list price before credits, for the month in UTC: CPU, memory, hot storage and storage requests count;
  cold storage doesn't, so a sleeping Sprite uses up almost none of it. Fly checks about every 5 minutes, so a Sprite
  can go a few cents past it.
- Only an organization admin, or a token with full access to the organization, can set one: on the Sprite's page in
  the dashboard (the **Spend limit** card), `fly sprites spend-limit set NAME DOLLARS`, or a `PUT` to the Sprite with
  `{"spend_limit": {"amount_cents": N}}` alone. No Sprite holds such a token, so none of ours can raise its own.
- At the limit the Sprite cold-stops: its processes end and its disk stays. Exec, start and **fork** answer 403
  `sprite_spend_limit_reached`, and its URLs 503. It starts again only when an admin raises the limit above the month's
  spend, removes it, or a new month begins, and then on its next request.
- `GET /v1/sprites/NAME` shows `spend_limit`, with `month_spend_cents` once a limit is set and Fly has estimated it.
- **Ours, set Dec 29 at 11:05 Manila** (Pim's ask, in Pim's dashboard): `hindsent-main` $20 a month, `hindsent-rehearsal`
  $5. The main Sprite had used about 0.27 CPU-hours since Dec 26 and held about 2.5 GB, so at most about $1.40 a day
  if it never slept: about $10 for Jan 1 to 7, half its limit. The starting rehearsal sleeps between forks. Fly's
  first estimate, at 11:05 Manila: $0.57 spent this month on the main Sprite and $0.11 on the starting rehearsal.
- The page says nothing of forks. Each fork is a Sprite of its own, made and deleted within a task, so a limit on the
  starting rehearsal may not cover them; a stopped starting rehearsal would refuse every fork, and its tasks with it.
- There is no limit for a whole organization on that page.

Source: `sprites-2/overview.mdx`, `sprites-2/spend-limits.mdx`, https://fly.io/pricing/.

## Fly's Claude Code plugins

- Fly's marketplace, [`superfly/sprites-claude-plugin`](https://github.com/superfly/sprites-claude-plugin), has two
  plugins. We use **`fly`** (`https://mcp.fly.io`). The older `sprites` plugin points to `https://sprites.dev/mcp`,
  which Fly's docs now call deprecated.
- `.claude/settings.json` pins the marketplace to commit `23a5e83` (Dec 11, 2026). It holds skills and one MCP address,
  with no hooks and no scripts. To update, read the diff, then change the commit there and here.
- At sign-in, choose the restricted access with a name prefix. The plugin then can't touch any other Sprite.
