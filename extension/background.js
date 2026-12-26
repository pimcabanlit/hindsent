// Fleur's add-on, test version for spike 5. It holds no key and keeps no note: it asks Fleur's private site for
// today's note, signed in through Fly, and shows it as a notification at 8:00 in Manila.

const NOTE_ALARM = "note-8am";
const TEST_ALARM = "note-test";
const MANILA = 8 * 60 * 60 * 1000; // Manila is UTC+8 all year, with no daylight saving
const DAY = 24 * 60 * 60 * 1000;
const ADDRESS = /^https:\/\/[a-z0-9-]+\.sprites\.app$/;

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
async function address() {
  const { address } = await chrome.storage.local.get("address");
  if (typeof address !== "string" || !ADDRESS.test(address)) return null;
  return (await chrome.permissions.contains({ origins: [`${address}/*`] })) ? address : null;
}

// Today's note, or why there is none. Signed out, Fly answers 401 for JSON and sends a page to its sign-in.
export async function readNote(signedIn = true) {
  const base = await address();
  if (!base) return { ok: false, why: "no address yet" };
  let answer;
  try {
    answer = await fetch(`${base}/note.json`, {
      credentials: signedIn ? "include" : "omit",
      headers: { Accept: "application/json" },
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return { ok: false, why: "no answer" };
  }
  if (answer.type === "opaqueredirect") return { ok: false, status: 302, why: "sent to sign in" };
  if (answer.status !== 200) {
    return { ok: false, status: answer.status, why: answer.status === 401 ? "not signed in" : "error" };
  }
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

// One check. Only its time and outcome are kept, never the note
async function check(how) {
  const started = Date.now();
  const signedIn = how !== "signed out";
  const result = await readNote(signedIn);
  let shown = false;
  if (result.ok && signedIn) {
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
  return { ...entry, note: result.note ?? null };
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
  if (alarm.name === TEST_ALARM) check("test alarm");
});

chrome.notifications.onClicked.addListener(async (id) => {
  const base = await address();
  if (base && id.startsWith("fleur-")) chrome.tabs.create({ url: `${base}/panel` });
  chrome.notifications.clear(id);
});

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (sender.id !== chrome.runtime.id || sender.tab) return false; // only the add-on's own panel
  const work = {
    check: () => check(message.how === "signed out" ? "signed out" : "now"),
    "test alarm": async () => {
      await chrome.alarms.create(TEST_ALARM, { delayInMinutes: 2 });
      return { at: Date.now() + 2 * 60 * 1000 };
    },
    status: async () => {
      await schedule();
      const alarm = await chrome.alarms.get(NOTE_ALARM);
      const test = await chrome.alarms.get(TEST_ALARM);
      const { checks = [] } = await chrome.storage.local.get("checks");
      return { next: alarm?.scheduledTime ?? null, test: test?.scheduledTime ?? null, checks };
    },
  }[message?.kind];
  if (!work) return false;
  work().then(reply, () => reply({ why: "error" }));
  return true;
});
