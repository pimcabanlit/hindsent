# Fleur's Chrome add-on (test version)

A test for spike 5 in `docs/build-plan.md`: can a small add-on show Fleur in Chrome's side panel, and show her 8 AM note
as a notification, signed in through Fly's own sign-in, without holding a key or any data?

## What it can reach

- **Chrome's side panel, alarms, notifications and its own storage.** Those are its only fixed permissions.
- **One `*.sprites.app` address, after you allow it.** The manifest lists `https://*.sprites.app/*` as an *optional*
  host, so Chrome grants nothing at install. When you save Fleur's address, Chrome asks once for that one site. Saving
  another address gives the old one back.
- **No Gmail, no Sheets, no other site.** It has no content scripts and can't read any page you open.

It stores Fleur's address and the last 20 checks (time, outcome, how long it took). It never stores the note.

## Load it

1. Open Fleur's page in a tab once and sign in through Fly, so Chrome holds Fly's sign-in for that address.
2. Go to `chrome://extensions`, turn on **Developer mode**, press **Load unpacked** and pick this folder.
3. Press the add-on's icon. The side panel opens.
4. Paste Fleur's address, press **Save**, and allow it when Chrome asks.

## What each button tests

| Button | It asks Fleur's `/note.json` | Expect |
|---|---|---|
| **Check now** | With Chrome's sign-in for that address | The note in the panel and as a notification |
| **Check as signed out** | Without any sign-in | "not signed in (401)": Fly refuses before Fleur sees it |
| **Test the alarm in 2 minutes** | With the sign-in, from an alarm | A notification two minutes later, with the panel closed |
| **Try her page here** | Her `/panel` page in a frame | Either her page, or Fly's sign-in if Chrome keeps the frame's sign-in apart |
| **Open her page in a tab** | Her `/panel` page in a tab | Her page |

The real alarm is set for 8:00 Manila time each day. Chrome doesn't promise to keep an alarm through a restart, or to
fire it on time after the computer sleeps (its alarms page), so each time Chrome starts the add-on checks the alarm is
there and shows a note missed since 8:00. The day's note shows at most once, and a manual check doesn't count. How late
Chrome fires it after sleep is one of the things this test finds out.

## How it is kept small

- Everything from Fleur's site is shown with `textContent`, never as HTML, and cut to size (title 60, body 300).
- Requests don't follow redirects, so a sign-in page never reads as a note.
- The panel's messages are accepted only from the add-on's own pages.
- The add-on's pages may load scripts only from the add-on itself and frames only from `*.sprites.app`.
- The `key` in the manifest fixes the add-on's ID, so Fleur's page can allow framing by this add-on and no other site.
  The private key that goes with it is not in the repo.

## Tests

From the repo's root: `node --test extension/*.test.mjs`. Chrome's API is faked; nothing is installed.
