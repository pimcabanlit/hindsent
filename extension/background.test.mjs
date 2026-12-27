// `node --test extension/` runs these. No packages: Chrome's API is faked here.
import assert from "node:assert/strict";
import { test } from "node:test";

const store = {};
let granted = true;
let panelOpens = true;
const notes = [];
const opened = [];
const on = { addListener() {} };
globalThis.chrome = {
  runtime: { id: "x", onInstalled: on, onStartup: on, onMessage: on },
  alarms: { onAlarm: on },
  notifications: { onClicked: on, create: async (id, options) => notes.push(options), clear() {} },
  storage: { local: { get: async (key) => ({ [key]: store[key] }), set: async (values) => Object.assign(store, values) } },
  permissions: { contains: async () => granted },
  sidePanel: {
    open: (options) => {
      opened.push(["panel", options]);
      if (panelOpens === "throws") throw new TypeError("bad window");
      return panelOpens ? Promise.resolve() : Promise.reject(new Error("no user gesture"));
    },
  },
  windows: { WINDOW_ID_CURRENT: -2 },
  tabs: { create: async (options) => opened.push(["tab", options]) },
};
const { dailyNote, next8amManila, openFromNote, reachPanel, readNote } = await import("./background.js");

function answer(status, body, type = "application/json", kind = "basic") {
  return { status, type: kind, headers: new Map([["content-type", type]]), json: async () => JSON.parse(body) };
}

test("the next note is at 8:00 in Manila, which is 00:00 UTC", () => {
  const next = (at) => new Date(next8amManila(Date.parse(at))).toISOString();
  assert.equal(next("2026-12-26T15:20:00Z"), "2026-12-27T00:00:00.000Z");
  assert.equal(next("2026-12-27T00:00:00Z"), "2026-12-28T00:00:00.000Z");
  assert.equal(next("2026-12-31T16:30:00Z"), "2027-01-01T00:00:00.000Z");
});

test("no address, a strange address or no permission means no request", async () => {
  let asked = 0;
  globalThis.fetch = async () => {
    asked += 1;
    return answer(200, "{}");
  };
  assert.equal((await readNote()).why, "no address yet");
  store.address = "https://evil.example";
  assert.equal((await readNote()).why, "no address yet");
  store.address = "https://fleur-test.sprites.app";
  granted = false;
  assert.equal((await readNote()).why, "no address yet");
  granted = true;
  assert.equal(asked, 0);
});

test("a note comes back cut to size, asked for with GET, the sign-in and without following redirects", async () => {
  let request;
  globalThis.fetch = async (url, options) => {
    request = { url, options };
    return answer(200, JSON.stringify({ title: "T".repeat(99), body: "B".repeat(999), prepared_at: "2026-12-27T07:55" }));
  };
  const read = await readNote();
  assert.equal(request.url, "https://fleur-test.sprites.app/note.json");
  assert.equal(request.options.method, "GET");
  assert.equal(request.options.credentials, "include");
  assert.equal(request.options.redirect, "manual");
  assert.equal(request.options.body, undefined);
  assert.equal(read.ok, true);
  assert.equal(read.note.title.length, 60);
  assert.equal(read.note.body.length, 300);
});

test("signed out, a sign-in page, a web page or a wrong shape gives no note", async () => {
  const cases = [
    [answer(401, '{"error":"unauthorized"}'), "not signed in"],
    [answer(0, "", "", "opaqueredirect"), "sent to sign in"],
    [answer(200, "<html>", "text/html"), "not a note"],
    [answer(200, '{"title": 1}'), "not a note"],
    [answer(200, "not json"), "not a note"],
    [answer(403, "{}"), "not signed in"],
    [answer(404, '{"detail":"no note yet today"}'), "no note yet"],
    [answer(500, "{}"), "error"],
  ];
  for (const [reply, why] of cases) {
    globalThis.fetch = async () => reply;
    const read = await readNote();
    assert.equal(read.ok, false);
    assert.equal(read.why, why);
  }
  globalThis.fetch = async () => {
    throw new TypeError("offline");
  };
  assert.equal((await readNote()).why, "no answer");
  assert.equal(notes.length, 0);
});

test("the day's note shows once after 8:00, and again only after the next 8:00", async () => {
  store.address = "https://fleur-test.sprites.app";
  globalThis.fetch = async () => answer(200, JSON.stringify({ title: "Good morning", body: "Test." }));
  const before = notes.length;
  const at = (iso) => Date.parse(iso);
  // 07:59 Manila on Dec 27 still counts as Dec 26's note
  assert.equal((await dailyNote("catch-up", at("2026-12-26T23:59:00Z")))?.shown, true);
  // The real Date.now() is when it was shown, so pin it to look back from there
  store.lastNote = at("2026-12-26T23:59:00Z");
  assert.equal(await dailyNote("catch-up", at("2026-12-26T23:59:30Z")), null);
  assert.equal((await dailyNote("8 AM", at("2026-12-27T00:00:05Z")))?.shown, true);
  store.lastNote = at("2026-12-27T00:00:05Z");
  assert.equal(await dailyNote("catch-up", at("2026-12-27T09:00:00Z")), null);
  assert.equal(notes.length, before + 2);
});

test("a day's note that couldn't show is tried again at the next start", async () => {
  store.lastNote = 0;
  globalThis.fetch = async () => answer(401, '{"error":"unauthorized"}');
  assert.equal((await dailyNote("8 AM", Date.parse("2026-12-28T00:00:05Z")))?.shown, false);
  assert.equal(store.lastNote, 0);
});

test("her panel shows only when her site answers with her page; signed out, the panel says so", async () => {
  store.address = "https://fleur-test.sprites.app";
  granted = true;
  let request;
  globalThis.fetch = async (url, options) => {
    request = { url, options };
    return answer(200, "", "text/html; charset=utf-8");
  };
  assert.deepEqual(await reachPanel(), { state: "ok", url: "https://fleur-test.sprites.app/panel" });
  assert.equal(request.url, "https://fleur-test.sprites.app/panel");
  assert.equal(request.options.method, "GET");
  assert.equal(request.options.redirect, "manual");
  const cases = [
    [answer(401, "{}"), "signed out"],
    [answer(0, "", "", "opaqueredirect"), "signed out"],
    [answer(200, "{}", "application/json"), "no answer"],
    [answer(500, "", "text/html"), "no answer"],
  ];
  for (const [reply, state] of cases) {
    globalThis.fetch = async () => reply;
    assert.equal((await reachPanel()).state, state);
  }
  globalThis.fetch = async () => {
    throw new TypeError("offline");
  };
  assert.equal((await reachPanel()).state, "no answer");
  granted = false;
  assert.equal((await reachPanel()).state, "no address");
  granted = true;
});

test("a click on her note opens the side panel at once, or her page in a tab if Chrome says no", async () => {
  store.address = "https://fleur-test.sprites.app";
  opened.length = 0;
  assert.equal(await openFromNote("fleur-1"), "panel");
  assert.deepEqual(opened, [["panel", { windowId: -2 }]]);
  panelOpens = false;
  opened.length = 0;
  assert.equal(await openFromNote("fleur-2"), "tab");
  assert.deepEqual(opened[1], ["tab", { url: "https://fleur-test.sprites.app/" }]);
  panelOpens = "throws";
  assert.equal(await openFromNote("fleur-3"), "tab");
  panelOpens = true;
  opened.length = 0;
  assert.equal(await openFromNote("someone-else"), null);
  assert.equal(opened.length, 0);
});
