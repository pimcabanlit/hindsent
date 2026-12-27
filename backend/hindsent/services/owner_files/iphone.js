// Fleur's iPhone page. It shows what this phone can do, and on a tap asks for permission to send her
// morning note and saves this phone's push address on her Sprite. It keeps nothing in the page.
"use strict";

const $ = (id) => document.getElementById(id);
const KEY = document.documentElement.dataset.key || "";
let helper = null;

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

async function show() {
  const ios = iosVersion();
  const newEnough = ios && (ios[0] > 16 || (ios[0] === 16 && ios[1] >= 4));
  $("ios").textContent = ios ? `${ios[0]}.${ios[1]}${newEnough ? "" : ", too old: notes need 16.4 or later"}` : "Not an iPhone";
  $("mode").textContent = fromHomeScreen() ? "From the Home Screen" : "In the browser. Add it to the Home Screen first";
  const canPush = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  const permission = "Notification" in window ? Notification.permission : "unavailable";
  $("perm").textContent = { granted: "Allowed", denied: "Not allowed", default: "Not asked yet" }[permission] || "Not available here";
  let saved = false;
  if (helper && helper.pushManager) saved = Boolean(await helper.pushManager.getSubscription().catch(() => null));
  $("sub").textContent = saved ? "This phone is set up" : "Not set up yet";
  $("allow").disabled = !(canPush && helper && KEY && fromHomeScreen() && permission !== "denied");
  if (permission === "denied") say("Notes are turned off for Fleur. You can turn them on in Settings, Notifications.");
}

$("allow").addEventListener("click", () => {
  // Apple asks for the subscription to start straight from the tap, so nothing waits before it.
  say("Asking…");
  helper.pushManager
    .subscribe({ userVisibleOnly: true, applicationServerKey: bytes(KEY) })
    .then((subscription) =>
      fetch("/push/subscribe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify(subscription),
      }),
    )
    .then((answer) => say(answer.ok ? "Done. My next morning note comes to this phone." : `Fleur didn't save it (${answer.status}).`))
    .catch((error) => say(`Not set up: ${error.name}.`))
    .finally(show);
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
