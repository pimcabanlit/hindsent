# Fleur's Chrome add-on

Fleur in Chrome's side panel, beside your sheet or any page, and its 8 AM note as a notification (build plan, Phase 6,
task 2). It grew from spike 5's test add-on. It is only a window: it holds no key and no data, it only reads, and any
yes or answer is given on its own pages, which check it as they check every form (safety promise 17).

## What it can reach

- **Chrome's side panel, alarms, notifications and its own storage.** Those are its only fixed permissions.
- **One `*.sprites.app` address, after you allow it.** The manifest lists `https://*.sprites.app/*` as an *optional*
  host, so Chrome grants nothing at install. When you save Fleur's address, Chrome asks once for that one site. Saving
  another address gives the old one back.
- **No Gmail, no Sheets, no other site.** It has no content scripts and can't read any page you open.

It stores Fleur's address and the last 20 checks for the note (time, outcome, how long it took). It never stores the
note.

## What it does

| Part | What happens |
|---|---|
| **The side panel** | Press the add-on's icon. If its site answers, the panel shows its `/panel` page in a frame: this morning's note and links to its pages, which open in a tab. Signed out of Fly, it says "Sign in on Fleur's page to see your list." with a button that opens its page in a tab. Before an address is saved, it asks for one |
| **The 8 AM note** | An alarm at 8:00 Manila time reads its `/note.json` and shows it as a notification. A click opens the side panel, or its page in a tab if Chrome won't open the panel from there |
| **A yes or an answer** | Never in the add-on. It is given on its own page, in the panel's frame or a tab, where the site checks its own `Origin`, `Sec-Fetch-Site` and a one-time form token, as for every form |

Chrome doesn't promise to keep an alarm through a restart, or to fire it on time after the computer sleeps (its alarms
page), so each time Chrome starts the add-on checks the alarm is there and shows a note missed since 8:00. The day's
note shows at most once.

## Load it

1. Open Fleur's page in a tab once and sign in through Fly, so Chrome holds Fly's sign-in for that address.
2. Go to `chrome://extensions`, turn on **Developer mode**, press **Load unpacked** and pick this folder. If the test
   version is loaded, press **Reload** on it instead: it has the same ID.
3. Press the add-on's icon. The side panel opens.
4. Paste Fleur's address, press **Save**, and allow it when Chrome asks.

## How it is kept small

- It sends only `GET`, to two paths: `/note.json` and `/panel`. Requests don't follow redirects, so Fly's sign-in page
  never reads as its own, and of `/panel` only the status is read, to know whether to show the frame.
- Everything it writes itself is `textContent`, never HTML; the note is cut to size (title 60, body 300).
- It never talks to its page in the frame, and its page can't talk to it: no `postMessage`, no outside connection.
- The frame gets no referrer and no browser features. Its site lets only this add-on frame `/panel` (its
  `frame-ancestors`), and every other page of its own refuses any frame.
- Its messages are accepted only from its own panel page.
- Its pages may load scripts only from the add-on itself and frames only from `*.sprites.app`.
- The `key` in the manifest fixes the add-on's ID, so its page can allow framing by this add-on and no other site.
  The private key that goes with it is not in the repo.

## Tests

From the repo's root: `node --test extension/*.test.mjs`. Chrome's API is faked; nothing is installed.
`manifest.test.mjs` fails if the settings file asks for anything more, `window.test.mjs` if the code learns to send
anything but a `GET` or to talk to its page, and `background.test.mjs` covers the note, the panel's check and a click
on the note. The icons are drawn by `docs/design/icon/draw.py`.
