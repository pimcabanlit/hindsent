// The side panel. When Fleur's site answers, it shows her /panel page in a frame and nothing else of its own but a
// line at the foot. It never talks to that page and never sends anything to her site: a yes or an answer is made on
// her page, which checks it as it checks every form. Everything the add-on writes itself is plain text.

const ADDRESS = /^https:\/\/[a-z0-9-]+\.sprites\.app$/;
const $ = (id) => document.getElementById(id);

const manila = new Intl.DateTimeFormat("en-PH", {
  timeZone: "Asia/Manila",
  weekday: "short",
  hour: "numeric",
  minute: "2-digit",
});

// Her words when her page can't show (docs/look-and-feel.md, Every line Fleur says)
const AWAY = {
  "signed out": "Sign in on Fleur's page to see your list.",
  "no answer": "I couldn't reach my page just now. Try again in a minute.",
};

const send = (message) => chrome.runtime.sendMessage(message);

// One view at a time: her page with the foot line, the setup, or why her page can't show
function show(view) {
  $("her-page").hidden = view !== "her-page";
  $("foot").hidden = view !== "her-page";
  $("setup").hidden = view !== "setup";
  $("away").hidden = view !== "away";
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

async function footer() {
  const status = await send({ kind: "status" });
  $("next").textContent = status?.next ? `Next note ${manila.format(new Date(status.next))}` : "";
}

async function load() {
  const reached = await send({ kind: "reach" });
  if (reached?.state === "no address" || !reached) {
    const typed = await chrome.storage.local.get("address");
    if (typeof typed.address === "string") $("address").value = typed.address;
    return show("setup");
  }
  if (reached.state !== "ok") {
    $("away-line").textContent = AWAY[reached.state] ?? AWAY["no answer"];
    return show("away");
  }
  const frame = document.createElement("iframe");
  frame.title = "Fleur";
  frame.src = reached.url;
  frame.referrerPolicy = "no-referrer";
  frame.allow = "";
  $("her-page").replaceChildren(frame);
  show("her-page");
  footer();
}

$("address-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const address = cleanAddress($("address").value);
  if (!address) {
    $("address-state").textContent = "That isn't a Fly Sprite address. It looks like https://name.sprites.app";
    return;
  }
  // Asked from the button press, as Chrome requires. Only this one site.
  const granted = await chrome.permissions.request({ origins: [`${address}/*`] });
  if (!granted) {
    $("address-state").textContent = "Chrome didn't allow it, so this add-on can't reach me.";
    return;
  }
  // A new address: give back the old one's permission, so the add-on reaches one site at most
  const { address: old } = await chrome.storage.local.get("address");
  if (typeof old === "string" && old !== address) await chrome.permissions.remove({ origins: [`${old}/*`] });
  await chrome.storage.local.set({ address });
  $("address-state").textContent = "";
  load();
});

$("open-page").addEventListener("click", async () => {
  const address = await savedAddress();
  if (address) chrome.tabs.create({ url: `${address}/` });
});
$("try-again").addEventListener("click", load);
$("change").addEventListener("click", async () => {
  $("address").value = (await savedAddress()) ?? "";
  $("her-page").replaceChildren();
  show("setup");
  $("address").focus();
});

load();
