// The side panel. Everything from Fleur's site is shown as plain text.

const ADDRESS = /^https:\/\/[a-z0-9-]+\.sprites\.app$/;
const $ = (id) => document.getElementById(id);

const manila = new Intl.DateTimeFormat("en-PH", {
  timeZone: "Asia/Manila",
  weekday: "short",
  hour: "numeric",
  minute: "2-digit",
});

const send = (message) => chrome.runtime.sendMessage(message);

function say(id, text) {
  $(id).textContent = text;
}

function cleanAddress(typed) {
  try {
    const url = new URL(typed.trim());
    return ADDRESS.test(url.origin) ? url.origin : null;
  } catch {
    return null;
  }
}

async function savedAddress() {
  const { address } = await chrome.storage.local.get("address");
  if (typeof address !== "string" || !ADDRESS.test(address)) return null;
  return (await chrome.permissions.contains({ origins: [`${address}/*`] })) ? address : null;
}

function showNote(note) {
  const box = $("note");
  box.replaceChildren();
  const title = document.createElement("strong");
  title.textContent = note.title;
  const body = document.createElement("p");
  body.textContent = note.body;
  box.append(title, body);
  if (note.prepared_at) {
    const when = document.createElement("small");
    when.textContent = `Prepared ${note.prepared_at}`;
    box.append(when);
  }
}

function describe(entry) {
  const at = manila.format(new Date(entry.at));
  if (entry.shown) return `${at}, ${entry.how}: note shown (${entry.ms} ms)`;
  const status = entry.status ? ` (${entry.status})` : "";
  return `${at}, ${entry.how}: no note, ${entry.why ?? "unknown"}${status}`;
}

async function refresh() {
  const status = await send({ kind: "status" });
  const next = status?.next ? manila.format(new Date(status.next)) : "not set";
  say("next", status?.test ? `${next}. Test alarm ${manila.format(new Date(status.test))}` : next);
  const list = $("checks");
  list.replaceChildren(
    ...(status?.checks ?? []).map((entry) => {
      const item = document.createElement("li");
      item.textContent = describe(entry);
      return item;
    }),
  );
}

$("address-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const address = cleanAddress($("address").value);
  if (!address) {
    say("address-state", "That isn't a Fly Sprite address. It looks like https://name.sprites.app");
    return;
  }
  // Asked from the button press, as Chrome requires. Only this one site.
  const granted = await chrome.permissions.request({ origins: [`${address}/*`] });
  if (!granted) {
    say("address-state", "Chrome didn't allow it, so the add-on can't reach Fleur.");
    return;
  }
  // A new address: give back the old one's permission, so the add-on reaches one site at most
  const { address: old } = await chrome.storage.local.get("address");
  if (typeof old === "string" && old !== address) await chrome.permissions.remove({ origins: [`${old}/*`] });
  await chrome.storage.local.set({ address });
  say("address-state", `Saved. The add-on can reach ${address} and no other site.`);
});

async function runCheck(button, how) {
  button.disabled = true;
  say("result", "Asking Fleur…");
  const entry = await send({ kind: "check", how });
  button.disabled = false;
  if (entry?.note) showNote(entry.note);
  say("result", entry ? describe(entry) : "The check didn't finish.");
  refresh();
}

$("check-now").addEventListener("click", (event) => runCheck(event.currentTarget, "now"));
$("check-signed-out").addEventListener("click", (event) => runCheck(event.currentTarget, "signed out"));
$("test-alarm").addEventListener("click", async () => {
  const set = await send({ kind: "test alarm" });
  say("result", set?.at ? `Test alarm set for ${manila.format(new Date(set.at))}. Leave Chrome open.` : "Not set.");
  refresh();
});

$("try-frame").addEventListener("click", async () => {
  const address = await savedAddress();
  if (!address) return say("result", "Save Fleur's address first.");
  const frame = document.createElement("iframe");
  frame.title = "Fleur's page";
  frame.src = `${address}/panel`;
  frame.referrerPolicy = "no-referrer";
  $("frame-box").replaceChildren(frame);
});

$("open-tab").addEventListener("click", async () => {
  const address = await savedAddress();
  if (!address) return say("result", "Save Fleur's address first.");
  chrome.tabs.create({ url: `${address}/panel` });
});

say("add-on-id", chrome.runtime.id);
savedAddress().then((address) => {
  if (address) {
    $("address").value = address;
    say("address-state", `Saved: ${address}`);
  }
});
refresh();
