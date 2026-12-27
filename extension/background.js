// Fleur's Chrome add-on. It is only a window (CLAUDE.md, Guardrails): it holds no key and keeps no note. It asks
// Fleur's private site for today's note, signed in through Fly, shows it as a notification at 8:00 in Manila, and
// shows her /panel page in Chrome's side panel. It only ever reads, with GET: any yes or answer is made on her own
// pages, which check it as they check every form (safety promise 17).

const NOTE_ALARM = "note-8am";
const MANILA = 8 * 60 * 60 * 1000; // Manila is UTC+8 all year, with no daylight saving
const DAY = 24 * 60 * 60 * 1000;
export const ADDRESS = /^https:\/\/[a-z0-9-]+\.sprites\.app$/;

export function next8amManila(now = Date.now()) {
  const wall = new Date(now + MANILA);
  let at = Date.UTC(wall.getUTCFullYear(), wall.getUTCMonth(), wall.getUTCDate(), 8) - MANILA;
  if (at <= now) at += DAY;
  return at;
}

async function schedule() {
  if (!(await chrome.alarms.get(NOTE_ALARM))) {
    await chrome.alarms.create(NOTE_ALARM, { when: next8amManila(), periodInMinutes: 24 * 60 });
  }
}

// Chrome doesn't promise to keep an alarm through a restart, or to fire it on time after the computer sleeps
// (its alarms page). So each start checks that the alarm is there, and shows a note missed since 8:00.
async function start() {
  await schedule();
  await dailyNote("catch-up");
}

chrome.runtime.onInstalled.addListener(() => {
  schedule();
  chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });
});
chrome.runtime.onStartup.addListener(start);

// Fleur's address, only once the owner has typed it and Chrome has granted that one site
export async function address() {
  const { address } = await chrome.storage.local.get("address");
  if (typeof address !== "string" || !ADDRESS.test(address)) return null;
  return (await chrome.permissions.contains({ origins: [`${address}/*`] })) ? address : null;
}

// One GET to her site, signed in through Fly. Redirects aren't followed, so Fly's sign-in page never reads as hers.
async function ask(base, path, accept) {
  return fetch(`${base}${path}`, {
    method: "GET",
    credentials: "include",
    headers: { Accept: accept },
    redirect: "manual",
    cache: "no-store",
  });
}

function refused(answer) {
  if (answer.type === "opaqueredirect") return { status: 302, why: "sent to sign in" };
  if (answer.status === 401 || answer.status === 403) return { status: answer.status, why: "not signed in" };
  return null;
}

// Today's note, or why there is none. Signed out, Fly answers 401 for JSON and sends a page to its sign-in.
export async function readNote() {
  const base = await address();
  if (!base) return { ok: false, why: "no address yet" };
  let answer;
  try {
    answer = await ask(base, "/note.json", "application/json");
  } catch {
    return { ok: false, why: "no answer" };
  }
  const out = refused(answer);
  if (out) return { ok: false, ...out };
  if (answer.status === 404) return { ok: false, status: 404, why: "no note yet" };
  if (answer.status !== 200) return { ok: false, status: answer.status, why: "error" };
  if (!(answer.headers.get("content-type") || "").startsWith("application/json")) {
    return { ok: false, status: 200, why: "not a note" };
  }
  let note;
  try {
    note = await answer.json();
  } catch {
    return { ok: false, status: 200, why: "not a note" };
  }
  if (typeof note?.title !== "string" || typeof note?.body !== "string") {
    return { ok: false, status: 200, why: "not a note" };
  }
  return {
    ok: true,
    status: 200,
    note: {
      title: note.title.slice(0, 60),
      body: note.body.slice(0, 300),
      prepared_at: String(note.prepared_at ?? "").slice(0, 40),
    },
  };
}

// Whether her panel page can show in the side panel: Fly's sign-in page refuses frames, so the panel asks first and
// says "sign in" instead of showing a broken frame. Only the answer's status is read, never its page.
export async function reachPanel() {
  const base = await address();
  if (!base) return { state: "no address" };
  let answer;
  try {
    answer = await ask(base, "/panel", "text/html");
  } catch {
    return { state: "no answer" };
  }
  if (refused(answer)) return { state: "signed out" };
  if (answer.status !== 200 || !(answer.headers.get("content-type") || "").startsWith("text/html")) {
    return { state: "no answer" };
  }
  return { state: "ok", url: `${base}/panel` };
}

// One check. Only its time and outcome are kept, never the note
async function check(how) {
  const started = Date.now();
  const result = await readNote();
  let shown = false;
  if (result.ok) {
    await chrome.notifications.create(`fleur-${started}`, {
      type: "basic",
      iconUrl: "icon128.png",
      title: result.note.title,
      message: result.note.body,
      priority: 0,
    });
    shown = true;
  }
  const entry = {
    at: new Date(started).toISOString(),
    how,
    status: result.status ?? null,
    why: result.why ?? null,
    shown,
    ms: Date.now() - started,
  };
  const { checks = [] } = await chrome.storage.local.get("checks");
  await chrome.storage.local.set({ checks: [entry, ...checks].slice(0, 20) });
  return entry;
}

// The day's note, at most once since the last 8:00 in Manila, however many times this is asked
export async function dailyNote(how, now = Date.now()) {
  const { lastNote = 0 } = await chrome.storage.local.get("lastNote");
  if (lastNote >= next8amManila(now) - DAY) return null;
  const entry = await check(how);
  if (entry.shown) await chrome.storage.local.set({ lastNote: Date.parse(entry.at) });
  return entry;
}

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === NOTE_ALARM) dailyNote("8 AM");
});

// A click on the note opens her panel. Chrome lets the side panel open only in answer to a click, so it is asked at
// once, before anything else is awaited; if Chrome says no, her page opens in a tab instead.
export function openFromNote(id) {
  if (!id.startsWith("fleur-")) return Promise.resolve(null);
  let opening;
  try {
    opening = chrome.sidePanel.open({ windowId: chrome.windows.WINDOW_ID_CURRENT });
  } catch (error) {
    opening = Promise.reject(error);
  }
  chrome.notifications.clear(id);
  return opening
    .then(() => "panel")
    .catch(async () => {
      const base = await address();
      if (!base) return null;
      await chrome.tabs.create({ url: `${base}/` });
      return "tab";
    });
}

chrome.notifications.onClicked.addListener(openFromNote);

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  // Only the add-on's own panel page, in the side panel or a tab. It has no content scripts, and no site or other
  // add-on may send it messages (no externally_connectable), so this is belt and braces.
  if (sender.id !== chrome.runtime.id || sender.url?.split("#")[0] !== chrome.runtime.getURL("panel.html")) return false;
  const work = {
    reach: reachPanel,
    status: async () => {
      await schedule();
      const alarm = await chrome.alarms.get(NOTE_ALARM);
      const { checks = [] } = await chrome.storage.local.get("checks");
      return { next: alarm?.scheduledTime ?? null, checks };
    },
  }[message?.kind];
  if (!work) return false;
  work().then(reply, () => reply({ state: "no answer" }));
  return true;
});
