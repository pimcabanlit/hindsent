// Fleur's helper on the iPhone. It only shows notes: it has no fetch handler, so it never stores or answers for her
// pages, and it reads nothing but the note it is sent. A tap opens the page the note is about, on her own site.
"use strict";

const HOME = "/iphone?from=note";
// A page of her own site and nothing else: a path, maybe the note's marker, maybe a question's anchor
// (domain/brief.py, tap; infrastructure/push.py checks the same before sending)
const PAGE = /^\/[a-z]{0,20}(\?from=note)?(#c_[0-9a-f]{20})?$/;

function page(url) {
  return typeof url === "string" && PAGE.test(url) ? url : HOME;
}

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  // Apple takes the permission away if a push arrives and nothing is shown, so always show one.
  const note = { title: "Fleur", body: "A note from Fleur.", url: HOME };
  try {
    const data = event.data ? event.data.json() : {};
    if (typeof data.title === "string" && data.title) note.title = data.title.slice(0, 60);
    if (typeof data.body === "string" && data.body) note.body = data.body.slice(0, 300);
    note.url = page(data.url);
  } catch {
    // Not JSON: keep the plain note.
  }
  event.waitUntil(
    self.registration.showNotification(note.title, {
      body: note.body,
      icon: "/icon-192.png",
      tag: "fleur-note",
      data: { url: note.url },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = page(event.notification.data && event.notification.data.url);
  event.waitUntil(
    (async () => {
      const open = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
      for (const win of open) {
        if (new URL(win.url).origin !== self.location.origin) continue;
        try {
          await win.focus();
          await win.navigate(url);
          return;
        } catch {
          // Not ours to steer: open a fresh window below.
        }
      }
      await self.clients.openWindow(url);
    })(),
  );
});
