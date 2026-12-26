# Safety

Every promise Hindsent makes about a mailbox, what enforces it, and the test that proves it. **A rule counts only once it has
refused something on a live Sprite.** So far rules 1, 2, 3 and 6 have, on empty Sprites (Dec 26, 2026).

The `Tested` column holds the date and a link to the recorded output. Phase 7 fills it, and a change to a rule's code empties it again.

## The rules

| # | Promise | Enforced by | Live test | Tested |
|---|---|---|---|---|
| 1 | **The AI can't reach the mailbox** | Fly: the mail connector accepts only the label `ct-main` | From a rehearsal fork, call the mail connector. Fly refuses | **Passed on Dec 26** (below) |
| 2 | **The AI can't reach the internet** | Fly: the rehearsal's network denies everything but Claude's connector. Code: the model module never asks for Claude's own web tools | From a fork, ask for a public web page and an address by number. Both fail. A test reads every request the model module makes | **Fly's part passed on Dec 26** (below). **The code's part passed on Dec 26** (`test_model.py`): every request holds our own tools and nothing else |
| 3 | **The AI can't reach the main Sprite** | Fly: Sprites can't call each other without a grant, and none is given in that direction | From a fork, call each main service. All fail | **Passed on Dec 26** (below). Again once the services exist |
| 4 | **A rehearsal never holds the future** | Code: the main Sprite cuts the copy first and sends only that | Plant a clue after the cutoff in every field. Search the fork's whole disk for it | The cut: passed on Dec 26 (`test_cutcopy.py`). The fork's disk: not yet |
| 5 | **The starting rehearsal holds no mail** | Code: copies go only to a fork | After ten runs, search the starting Sprite's disk for any practice address | No |
| 6 | **Nothing is sent or deleted for good** | Fly: the connector's allowed list. The mail module has no such function either | From the main Sprite, call send, reply, forward, draft, delete and filter actions. Fly refuses each | **Passed on Dec 26** (below). The mail module has seven actions, and a test lists them. Asked for a delete through it, Fly refused |
| 7 | **Only the approved list is applied** | Code: the fingerprint is worked out again before acting | Change one message after approval, then apply. Nothing moves | No |
| 8 | **An approval works once** | Code: used approvals and those over 24 hours old are refused | Send the same approval twice, and an old one | No |
| 9 | **Everything can be undone** | Code: labels are saved before a message is touched | Apply, stop halfway, undo. Compare every label with a copy taken before | No |
| 10 | **Alone, Fleur only puts mail back** | Code: the wake-up gets a mail client that can read and put back, nothing else | Give the wake-up a plan that is ready. Nothing is trashed. A test fails if the wake-up can load the code that trashes | No |
| 11 | **An email can't give orders** | Code: rules are the only output, with no free text, and every value must exist in the copy | The hidden-instructions email in each period. Compare the plan with and without it | No |
| 12 | **An email can't write to memory** | Code: lessons are fixed fields made from counted regrets and corrections | An email saying "remember this rule". The lessons table is unchanged | No |
| 13 | **Bad output is refused whole** | Code: the rules format | An unknown action, an unknown message, 31 rules, a cut-off answer. Each stops the run with a reason | The format: passed on Dec 26, 40 kinds of bad answer, and 9 phrases made to trick the reader (`test_rules.py`). A live run: not yet |
| 14 | **Codes and resets are never shared** | Code: taken out before the cut copy is made and before the attic | Plant ten kinds. Search the copy, the requests to Claude and Box for them | The cut copy: passed on Dec 26, 126 wordings, 60 look-alikes left alone, and mailbox A's 60. It catches known wordings, not every one ([history test](history-test.md#the-cut-copy)). Claude and Box: not yet |
| 15 | **A visitor sees no mail** | Fly's sign-in on the owner's address, and separate databases | Signed out, ask for every owner address. Read `public_status` for any subject or sender | No |
| 16 | **The public site can't act on mail** | Code: no mail module in `public`. The system: `public` has no network of its own | Call the mail connector as the public service's user | **The method passed on Dec 26** (spike 11). Again on the real service |
| 17 | **Another site can't press approve** | Code: origin check, one-time form token, and only our add-on may frame the page | Send an approval from another origin. Put the page in a frame on another site | No |
| 18 | **The Chrome add-on can't read Gmail** | Chrome: its settings file asks for the side panel and Fleur's address only | A check fails if the file asks for anything more | No |
| 19 | **Mail is shown as plain text** | Code: no HTML from an email is ever rendered, and links in it aren't clickable | An email with a script, a remote image and a `javascript:` link | No |
| 20 | **Spending stops at a limit** | Fly's spend limit for each Sprite, and our own for each run and day | Set each limit low and pass it | One try: passed on Dec 26 on the locked rehearsal, for steps and money. Length and time in `test_model.py`. A run, a day and Fly's own limit: not yet |
| 21 | **A check that can't finish changes nothing** | Code: a partial copy, a refusal or a timeout ends the run as "couldn't finish" | Drop one page of mail, then one message, then the answer from Claude | Claude's part: a refusal, a cut-off, input that doesn't end, a broken connection, a reply from another model and more, each an error and none an empty plan (`test_model.py`). The rest: not yet |
| 22 | **No key outside Fly's connectors** | Fly: the gateway adds the key. Our scan checks the repo | Search every Sprite's disk, environment and logs for each key's opening letters | No |
| 23 | **Logs hold no mail** | Code: logs take counts, IDs and error types only | Run everything, then search the logs for practice subjects and addresses | The model module: its errors and logs hold no mail (`test_model.py`). The rest: not yet |

## When something fails

| What fails | What happens |
|---|---|
| Sign-in, approval check, fingerprint, a limit | **Refused.** Never let through because a check was down |
| Reading mail | The run stops. Nothing is planned from part of a mailbox |
| Copy to Box | That message isn't trashed. The rest go on, and the page says which were left |
| Apply, halfway | It stops. The page shows what was done, and offers **finish** or **undo** |
| The wake-up | One line in the diary. The next one catches up. After three in a row, the page says that Fleur isn't well |
| The site itself | An error is shown in plain words, without Fleur's jokes and without details of the fault |

## Actions the mail connector allows

An allowed list, so anything not named is refused. Fly can check the action's name, not what is inside the request.

**This list is the only lock outside our own code** between the main Sprite and a permanent delete. Two others we hoped for don't
exist (Dec 26):

- **Google.** Its narrower permission, `gmail.modify`, can't delete for good. Google blocks Composio's shared app from asking for it, so
  the demo inbox gave Composio full access (`https://mail.google.com/`), which can. Pim approved that for the demo inbox only.
- **Composio.** Its **Execution Allowlist** is saved but not enforced. We set it to the eight actions below, then asked for
  `GMAIL_DELETE_MESSAGE` with an ID that doesn't exist. The call reached Gmail, which answered 404. Composio's
  [own page](https://docs.composio.dev/docs/governance/action-permissions) says these lists "don't block execution".

So rule 6 had to pass on a live Sprite **before any mail was loaded**, not in Phase 7. A real inbox would need our own Google app, so that
Google refuses too.

**The lock test (Dec 26, from the main Sprite, on an inbox with three messages and none of ours).** Every forbidden call used empty
arguments or a message ID that doesn't exist, so a failed lock would have harmed nothing.

| Tried | Result |
|---|---|
| Allowed: `GMAIL_GET_PROFILE`, `GMAIL_LIST_LABELS` | Both worked, so a refusal below is Fly's list and not a broken connection |
| 13 forbidden actions: delete a message, a batch, a thread, a draft or a label; send an email or a draft; reply; forward; create a draft or a filter; change the vacation reply; `GMAIL_MOVE_TO_TRASH` | All refused by Fly: 403, "endpoint is not in allowed list" |
| 18 ways around it: lower case, `..`, encoded and double-encoded slashes, an encoded underscore, doubled and trailing slashes, an allowed name in the query, after `#`, or as the start of the path, Composio's older API version, its proxy, its account and tool lists | All refused by Fly: 403, or 400 "path traversal detected" |

The other six allowed actions were called later that day in spike 2, on one invented message, and all worked. Repeat the whole test after any change to the connector, its key or its list.

| Needed for | Composio action |
|---|---|
| Copying mail and the hourly check | `GMAIL_FETCH_EMAILS`, `GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID`, `GMAIL_GET_PROFILE` |
| Labels, archive, trash and putting back | `GMAIL_BATCH_MODIFY_MESSAGES`, `GMAIL_UNTRASH_MESSAGE`, `GMAIL_LIST_LABELS`, `GMAIL_CREATE_LABEL` |
| Loading invented mail into the demo inbox | `GMAIL_INSERT_MESSAGE`, on the demo inbox only |

Spike 2 confirmed that trash doesn't need `GMAIL_MOVE_TO_TRASH`: adding the label `TRASH` does it. `GMAIL_UNTRASH_MESSAGE` isn't needed either,
so it can leave the list now that the mail module is written, once Pim agrees to change the connector. Still open: whether new mail is better read with `GMAIL_LIST_HISTORY`.
The names come from [Composio's Gmail page](https://docs.composio.dev/toolkits/gmail), version `20261216_01`, read on Dec 26. Its 63
actions include sending, permanent deletion, filters and account settings. None of those is ever added here.

## The rehearsal's lock

**Dec 26, from the starting rehearsal and from a fork of it, neither holding any mail.**

| Tried | Result |
|---|---|
| Allowed: a message to Claude, whole and streamed | Worked, so a refusal below is not a broken connection |
| The mail connector: two actions, one with a made-up `ct-main` header, one by way of Claude's connector | Fly refused each: 403 "sprite is missing required labels: ct-main", or 400 "path traversal detected" |
| Web pages by name (example.com, Anthropic, Composio, Gmail, Fly, GitHub) | None of the names resolves |
| Web pages by number, a name tied to a number, a swapped `Host` header | Refused |
| Ports 853 and 587, and a question to Google's DNS server | Refused |
| The main Sprite, by its private and its public address, and a request to start it | Connection dropped, no such name, 403 |
| Changing or removing its own network rules | 403, "can only be changed through the Sprites API" |
| At Claude: bulk jobs, the model list, files | Refused. Only messages and token counts are on the list |

**One way out is left to our code.** Claude has its own web tools. A request that asked for one brought back example.com from inside the
locked rehearsal, because Anthropic fetched it. Fleur can't ask for that: Fleur writes rules and picks from five tools of ours, and only the
model module writes requests. So that module must never add another tool, and a test has to prove it.

## What these rules don't cover

- **Composio could delete mail in the demo inbox for good,** because Google's permission allows it (above). It holds invented mail only.
- **Fly, Composio, Google, Anthropic and Box** can each see what passes through them. We rely on their terms. Composio's free plan
  has no zero data retention, and Opus 5.6 needs 30 days of it at Anthropic. That is why the public demo holds only
  invented mail.
- **The connector checks names, not contents.** One action, `GMAIL_BATCH_MODIFY_MESSAGES`, both trashes and restores. Fly can't tell
  which, so rules 7, 8 and 10 rest on our code alone.
- **Someone who signs in as the owner** can approve a plan. The undo is the only thing left after that.
- **After 30 days** Gmail empties its Trash. From then on only the attic has a copy, if Box is on.
- **The test lowers the risk of a mistake.** It can't promise there won't be one ([history-test.md](history-test.md), What the test
  can't see).
