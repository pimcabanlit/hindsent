// `node --test backend/tests/iphone.test.mjs` runs these: her iPhone page's script and its helper (service worker),
// each in a fresh context with the browser faked. No packages, no network. The site's side is test_iphone.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const files = new URL("../hindsent/services/owner_files/", import.meta.url);
const PAGE_JS = readFileSync(new URL("iphone.js", files), "utf8");
const SW_JS = readFileSync(new URL("sw.js", files), "utf8");
const PHONE = "https://web.push.apple.com/QGvbVdqRUkDMXJmxIcX0AbS4zqrM-xdlnvo5_Nf1X4qBCc";
const KEY = "B".repeat(87);
const STORES = ["localStorage", "sessionStorage", "indexedDB", "caches", "cookieStore"];

const settle = async () => {
  for (let i = 0; i < 20; i += 1) await new Promise((done) => setImmediate(done));
};

function element() {
  const heard = {};
  return {
    textContent: "",
    hidden: false,
    disabled: false,
    addEventListener: (type, fn) => (heard[type] = fn),
    click() {
      if (!this.disabled && !this.hidden) heard.click();
    },
  };
}

// A phone: iOS 18.7 from the Home Screen, with Fleur's helper, its push manager and her Sprite behind fetch.
function phone({ permission = "granted", signedUp = false, sprite = () => ({ ok: true, status: 204 }) } = {}) {
  const ids = ["ios", "mode", "perm", "sub", "allow", "off", "said"];
  const el = Object.fromEntries(ids.map((id) => [id, element()]));
  const touched = [];
  const posts = [];
  const state = { current: null, unsubscribed: 0 };
  const subscription = () => ({
    endpoint: PHONE,
    toJSON: () => ({ endpoint: PHONE, expirationTime: null, keys: { p256dh: "p", auth: "a" } }),
    unsubscribe: async () => {
      state.unsubscribed += 1;
      state.current = null;
      return true;
    },
  });
  if (signedUp) state.current = subscription();
  const helper = {
    pushManager: {
      getSubscription: async () => state.current,
      subscribe: async () => (state.current = subscription()),
    },
  };
  const context = {
    console,
    URL,
    URLSearchParams,
    Uint8Array,
    atob,
    setTimeout,
    location: { search: "" },
    document: { documentElement: { dataset: { key: KEY } }, getElementById: (id) => el[id] },
    navigator: {
      userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X)",
      standalone: true,
      serviceWorker: { register: async () => helper, ready: Promise.resolve(helper) },
    },
    Notification: { permission },
    PushManager: function PushManager() {},
    matchMedia: () => ({ matches: true }),
    fetch: async (path, options) => {
      posts.push({ path, method: options.method, body: JSON.parse(options.body) });
      const answer = sprite(path);
      if (answer instanceof Error) throw answer;
      return answer;
    },
  };
  for (const name of STORES) {
    Object.defineProperty(context, name, { get: () => touched.push(name) && undefined });
  }
  Object.defineProperty(context.document, "cookie", { get: () => touched.push("cookie") && "", set: () => touched.push("cookie") });
  context.window = context;
  vm.createContext(context);
  vm.runInContext(PAGE_JS, context);
  return { el, posts, state, touched };
}

test("a phone signs up on a tap, and then shows the off switch", async () => {
  const p = phone({ permission: "default" });
  await settle();
  assert.equal(p.el.allow.hidden, false);
  assert.equal(p.el.off.hidden, true);
  p.el.allow.click();
  await settle();
  assert.deepEqual(p.posts.map((x) => x.path), ["/push/subscribe"]);
  assert.equal(p.posts[0].body.endpoint, PHONE);
  assert.equal(p.el.said.textContent, "Done. My next morning note comes to this phone.");
  assert.equal(p.el.sub.textContent, "This phone is set up");
  assert.deepEqual([p.el.allow.hidden, p.el.off.hidden], [true, false]);
});

test("turning notifications off deletes the address on her Sprite first, then on the phone", async () => {
  const p = phone({ signedUp: true });
  await settle();
  assert.deepEqual([p.el.allow.hidden, p.el.off.hidden], [true, false]);
  p.el.off.click();
  await settle();
  assert.deepEqual(p.posts, [{ path: "/push/unsubscribe", method: "POST", body: { endpoint: PHONE } }]);
  assert.equal(p.state.unsubscribed, 1);
  assert.equal(p.state.current, null);
  assert.equal(p.el.said.textContent, "Done. No more notes come to this phone. You can turn them on again here.");
  assert.equal(p.el.sub.textContent, "Not set up yet");
  assert.deepEqual([p.el.allow.hidden, p.el.allow.disabled, p.el.off.hidden], [false, false, true]);
});

for (const [why, answer] of [
  ["refuses", { ok: false, status: 403 }],
  ["can't be reached", new TypeError("Load failed")],
]) {
  test(`when her Sprite ${why}, the phone keeps its address and the switch stays`, async () => {
    const p = phone({ signedUp: true, sprite: () => answer });
    await settle();
    p.el.off.click();
    await settle();
    assert.equal(p.state.unsubscribed, 0);
    assert.notEqual(p.state.current, null);
    assert.match(p.el.said.textContent, /^Fleur didn't turn them off.*Nothing changed, so please try again\.$/);
    assert.deepEqual([p.el.off.hidden, p.el.off.disabled], [false, false]);
  });
}

test("turned off in Settings, the phone is taken off her list too, and tried once a visit", async () => {
  const p = phone({ permission: "denied", signedUp: true });
  await settle();
  assert.deepEqual(p.posts.map((x) => x.path), ["/push/unsubscribe"]);
  assert.equal(p.state.unsubscribed, 1);
  assert.equal(p.el.said.textContent, "Notifications are off for Fleur in Settings, so I deleted this phone's push address.");
  assert.equal(p.el.allow.disabled, true);

  const failing = phone({ permission: "denied", signedUp: true, sprite: () => ({ ok: false, status: 500 }) });
  await settle();
  assert.equal(failing.posts.length, 1); // no loop
  assert.equal(failing.state.unsubscribed, 0);
});

test("the page stores nothing on the phone", async () => {
  for (const p of [phone({ permission: "default" }), phone({ signedUp: true })]) {
    await settle();
    p.el.allow.click();
    p.el.off.click();
    await settle();
    assert.deepEqual(p.touched, []);
  }
});

// The helper, with the service worker's global faked
function helper() {
  const heard = {};
  const shown = [];
  const opened = [];
  const touched = [];
  const self = {
    location: { origin: "https://fleur-test.sprites.app" },
    addEventListener: (type, fn) => (heard[type] = fn),
    skipWaiting() {},
    clients: { claim: async () => {}, matchAll: async () => [], openWindow: async (url) => opened.push(url) },
    registration: { showNotification: async (title, options) => shown.push({ title, ...options }) },
  };
  const context = { self, URL, console };
  for (const name of [...STORES, "fetch", "importScripts"]) {
    Object.defineProperty(context, name, { get: () => touched.push(name) && undefined });
    Object.defineProperty(self, name, { get: () => touched.push(name) && undefined });
  }
  vm.createContext(context);
  vm.runInContext(SW_JS, context);
  const fire = async (type, event) => {
    let waited;
    heard[type]({ waitUntil: (promise) => (waited = promise), ...event });
    await waited;
  };
  return { heard, shown, opened, touched, fire };
}

test("the helper only shows notes and opens her page: no fetch handler, nothing stored", async () => {
  const h = helper();
  assert.deepEqual(Object.keys(h.heard).sort(), ["activate", "install", "notificationclick", "push"]);
  await h.fire("push", { data: { json: () => ({ title: "Fleur", body: "Good morning." }) } });
  assert.deepEqual(JSON.parse(JSON.stringify(h.shown)), [ // made in the helper's own realm
    { title: "Fleur", body: "Good morning.", icon: "/icon-192.png", tag: "fleur-note", data: { url: "/iphone?from=note" } },
  ]);
  await h.fire("notificationclick", { notification: { close() {}, data: h.shown[0].data } });
  assert.deepEqual(h.opened, ["/iphone?from=note"]);
  assert.deepEqual(h.touched, []);
});

test("a tap opens the page the note is about", async () => {
  const question = "/checkins#c_0123456789abcdef0123";
  for (const url of [question, "/budget", "/diary", "/iphone?from=note"]) {
    const h = helper();
    await h.fire("push", { data: { json: () => ({ title: "Fleur", body: "Good morning.", url }) } });
    assert.equal(h.shown[0].data.url, url);
    await h.fire("notificationclick", { notification: { close() {}, data: h.shown[0].data } });
    assert.deepEqual(h.opened, [url]);
  }
});

test("a tap opens her own site only: any other address opens the note", async () => {
  for (const url of [
    "https://evil.example/", "//evil.example", "javascript:alert(1)", "/checkins/../x", "/Budget", "/budget?x=1",
    "/checkins#c_1", "/checkins#c_0123456789abcdef0123\n", " /budget", 7, null, { toString: () => "/budget" },
  ]) {
    const h = helper();
    await h.fire("push", { data: { json: () => ({ title: "Fleur", body: "Hi", url }) } });
    assert.equal(h.shown[0].data.url, "/iphone?from=note", String(url));
    // and a notification whose data was changed after it was shown is checked again on the tap
    await h.fire("notificationclick", { notification: { close() {}, data: { url } } });
    assert.deepEqual(h.opened, ["/iphone?from=note"], String(url));
  }
});

test("a push that isn't her note still shows a plain one, cut to size", async () => {
  const h = helper();
  await h.fire("push", { data: { json: () => { throw new SyntaxError("not JSON"); } } });
  await h.fire("push", { data: { json: () => ({ title: "T".repeat(99), body: "B".repeat(999) }) } });
  assert.equal(h.shown[0].body, "A note from Fleur.");
  assert.deepEqual([h.shown[1].title.length, h.shown[1].body.length], [60, 300]);
});
