// Fleur's helper on the iPhone. It only shows notes: it has no fetch handler, so it never stores or answers for her
// pages, and it reads nothing but the note it is sent.
"use strict";

const PAGE = "/iphone?from=note";

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  // Apple takes the permission away if a push arrives and nothing is shown, so always show one.
  const note = { title: "Fleur", body: "A note from Fleur." };
  try {
    const data = event.data ? event.data.json() : {};
    if (typeof data.title === "string" && data.title) note.title = data.title.slice(0, 60);
    if (typeof data.body === "string" && data.body) note.body = data.body.slice(0, 300);
  } catch {
    // Not JSON: keep the plain note.
  }
  event.waitUntil(
    self.registration.showNotification(note.title, { body: note.body, icon: "/icon-192.png", tag: "fleur-note" }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(
    (async () => {
      const open = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
      for (const win of open) {
        if (new URL(win.url).origin !== self.location.origin) continue;
        try {
          await win.focus();
          await win.navigate(PAGE);
          return;
        } catch {
          // Not ours to steer: open a fresh window below.
        }
      }
      await self.clients.openWindow(PAGE);
    })(),
  );
});
