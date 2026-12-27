// Fleur's iPhone page. It shows what this phone can do, and on a tap asks for permission to send her
// morning note and saves this phone's push address on her Sprite, or turns the notes off and deletes it there.
// It keeps nothing in the page: no storage, no cookies, no caches.
"use strict";

const $ = (id) => document.getElementById(id);
const KEY = document.documentElement.dataset.key || "";
let helper = null;
let triedSettings = false; // a phone turned off in Settings is taken off her list once a visit, never in a loop

function say(text) {
  $("said").textContent = text;
}

function bytes(base64url) {
  const plain = atob(base64url.replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(plain, (c) => c.charCodeAt(0));
}

function iosVersion() {
  const m = /OS (\d+)_(\d+)/.exec(navigator.userAgent);
  return m && /iPhone|iPad/.test(navigator.userAgent) ? [Number(m[1]), Number(m[2])] : null;
}

function fromHomeScreen() {
  return window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
}

function permission() {
  return "Notification" in window ? Notification.permission : "unavailable";
}

async function subscription() {
  if (!helper || !helper.pushManager) return null;
  return helper.pushManager.getSubscription().catch(() => null);
}

function post(path, body) {
  return fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    body: JSON.stringify(body),
  });
}

// The off switch. Her Sprite deletes this phone's push address first, so the 8:00 sender has nowhere to send;
// only then does the phone drop its own. If the Sprite didn't answer, nothing changed and the button stays.
async function turnOff(why) {
  const saved = await subscription();
  if (!saved) return show();
  const answer = await post("/push/unsubscribe", { endpoint: saved.endpoint }).catch(() => null);
  if (!answer || !answer.ok) {
    say(`Fleur didn't turn them off${answer ? ` (${answer.status})` : ""}. Nothing changed, so please try again.`);
    return show();
  }
  await saved.unsubscribe().catch(() => false);
  say(why);
  return show();
}

async function show() {
  const ios = iosVersion();
  const newEnough = ios && (ios[0] > 16 || (ios[0] === 16 && ios[1] >= 4));
  $("ios").textContent = ios ? `${ios[0]}.${ios[1]}${newEnough ? "" : ", too old: notes need 16.4 or later"}` : "Not an iPhone";
  $("mode").textContent = fromHomeScreen() ? "From the Home Screen" : "In the browser. Add it to the Home Screen first";
  const canPush = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  const allowed = permission();
  $("perm").textContent = { granted: "Allowed", denied: "Not allowed", default: "Not asked yet" }[allowed] || "Not available here";
  const saved = await subscription();
  $("sub").textContent = saved ? "This phone is set up" : "Not set up yet";
  $("allow").hidden = Boolean(saved);
  $("off").hidden = !saved;
  $("off").disabled = false;
  $("allow").disabled = !(canPush && helper && KEY && fromHomeScreen() && allowed !== "denied");
  if (allowed === "denied" && saved && !triedSettings) {
    // Turned off in Settings: take the phone off her list too, so nothing is sent that iOS would only drop.
    triedSettings = true;
    return turnOff("Notifications are off for Fleur in Settings, so I deleted this phone's push address.");
  }
  if (allowed === "denied" && !triedSettings) say("Notes are turned off for Fleur. You can turn them on in Settings, Notifications.");
}

$("allow").addEventListener("click", () => {
  // Apple asks for the subscription to start straight from the tap, so nothing waits before it.
  say("Asking…");
  helper.pushManager
    .subscribe({ userVisibleOnly: true, applicationServerKey: bytes(KEY) })
    .then((saved) => post("/push/subscribe", saved))
    .then((answer) => say(answer.ok ? "Done. My next morning note comes to this phone." : `Fleur didn't save it (${answer.status}).`))
    .catch((error) => say(`Not set up: ${error.name}.`))
    .finally(show);
});

$("off").addEventListener("click", () => {
  $("off").disabled = true;
  say("Turning off…");
  turnOff("Done. No more notes come to this phone. You can turn them on again here.");
});

(async () => {
  if (new URLSearchParams(location.search).get("from") === "note") say("You opened this from a note.");
  if ("serviceWorker" in navigator) {
    try {
      await navigator.serviceWorker.register("/sw.js");
      helper = await navigator.serviceWorker.ready;
    } catch (error) {
      say(`Fleur's helper didn't start: ${error.name}.`);
    }
  }
  await show();
})();
