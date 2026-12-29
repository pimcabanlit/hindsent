// Her chat's own script. It talks to her own site alone, as the page's policy allows (connect-src 'self'), with the
// form's own token, through the same checks as a form the browser sends. With no script the page still works: the
// arrow sends the form and the page loads again by itself while she answers.

// Enter sends, Shift+Enter starts a new line, as in Claude Duet (Pim, Dec 28).
function enterSends(box) {
  box.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.shiftKey || e.isComposing || e.keyCode === 229) return;  // 229: a word still being typed
    e.preventDefault();
    if (box.value.trim()) box.form.requestSubmit();
  });
}

// Copy under each of her replies (Pim, Dec 29, as in Gemini and ChatGPT): it puts that reply's words, as shown, on the
// clipboard, and nothing else; the tick and "Copied" show for a moment. Shown only where the browser can copy.
const TICK_FOR = 1500;  // milliseconds
function copies(root) {
  if (!navigator.clipboard || !navigator.clipboard.writeText) return;
  for (const button of root.querySelectorAll(".chat button.copy")) {
    const reply = button.closest("li") && button.closest("li").querySelector(":scope > .text");
    const label = button.querySelector("span");
    if (!reply || !label) continue;
    const said = label.textContent;
    button.hidden = false;
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(reply.innerText);
      } catch {
        return;  // the browser said no: nothing was copied, and nothing says it was
      }
      button.classList.add("done");
      label.textContent = button.dataset.done;
      setTimeout(() => {
        button.classList.remove("done");
        label.textContent = said;
      }, TICK_FOR);
    });
  }
}

// While she answers, the page looks at /chat again every second and swaps in only the chat and its box, so the tab
// never loads again and her drawing keeps moving (Pim, Dec 29: "it's not user friendly at all"), and each line of
// hers shows within a second of her step. Without this script the page loads again every two seconds instead.
const LOOK_AGAIN = 1000;  // milliseconds
const talk = document.getElementById("talk");
let shown = talk && blank(talk.cloneNode(true));  // the chat as the site last sent it, before this script touched it
let looking = 0;
let sentHere = false;

// A copy with its one-time tokens left out, so a look that brings only a new token changes nothing on the page.
function blank(node) {
  for (const t of node.querySelectorAll('input[name="token"]')) t.setAttribute("value", "");
  return node;
}

function waiting() {
  const box = document.getElementById("message");
  return !!box && box.disabled;
}

function atFoot() {
  return window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 160;
}

function toLatest() {
  const latest = document.getElementById("latest");
  if (latest) latest.scrollIntoView({ block: "start" });
}

// The site's answer, a whole page, read as a document and never run: its chat goes in place of this one.
function swapIn(text) {
  const page = new DOMParser().parseFromString(text, "text/html");
  const next = page.getElementById("talk");
  if (!talk || !next) return false;
  const fresh = blank(next.cloneNode(true));
  if (shown && fresh.isEqualNode(shown)) return true;
  const follow = atFoot();
  talk.replaceChildren(...Array.from(next.childNodes, (n) => document.importNode(n, true)));
  shown = fresh;
  ready();
  if (follow) toLatest();
  return true;
}

// A page that isn't the chat, as when the site refuses a message: its words go in place of the chat's.
function showInstead(text) {
  const page = new DOMParser().parseFromString(text, "text/html");
  const main = page.getElementById("page");
  const here = document.getElementById("page");
  if (!main || !here) return;
  here.replaceChildren(...Array.from(main.childNodes, (n) => document.importNode(n, true)));
  document.title = page.title;
  window.scrollTo(0, 0);
}

function lookLater() {
  clearTimeout(looking);
  if (waiting()) looking = setTimeout(look, LOOK_AGAIN);
}

async function look() {
  try {
    const answer = await fetch("/chat", { cache: "no-store", credentials: "same-origin" });
    if (answer.ok) swapIn(await answer.text());
  } catch {
    // no answer this time: look again as before
  }
  lookLater();
}

// Your message shows the moment you send it, with her first line under it, as the page then shows them; the form
// goes to the site as the browser would send it, and the page that comes back takes their place.
function line(kind, who) {
  const li = document.createElement("li");
  li.className = kind;
  const name = document.createElement("p");
  name.className = "who";
  name.textContent = who;
  li.append(name);
  return li;
}

function yourLine(who, words) {
  const li = line("you", who);
  const text = document.createElement("p");
  text.className = "text";
  text.textContent = words;
  li.append(text);
  return li;
}

// Her first line, as the page shows it until the main Sprite takes your message: words from the start, never a dot
// alone (Pim, Dec 29: "the dot was showing for more than 5 seconds without saying anything").
function herNow(who, words) {
  const li = line("her", who);
  const live = document.createElement("div");
  live.className = "live";
  live.setAttribute("role", "status");
  const now = document.createElement("p");
  now.className = "now";
  now.textContent = words;
  live.append(now);
  li.append(live);
  return li;
}

function sends(form, box) {
  const button = form.querySelector("button.send");
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (box.disabled || !box.value.trim()) return;
    const body = new URLSearchParams(new FormData(form));
    const said = box.value;
    const list = document.querySelector("#talk ol.chat");
    const before = document.getElementById("latest");
    const yours = yourLine(form.dataset.you, said);
    const hers = herNow(form.dataset.me, form.dataset.working);
    if (list) {
      if (before) before.removeAttribute("id");
      yours.id = "latest";
      list.append(yours, hers);
    }
    box.value = "";
    box.placeholder = form.dataset.busy;
    box.disabled = true;
    if (button) button.disabled = true;
    toLatest();
    sentHere = true;
    let answer;
    try {
      answer = await fetch(form.action, { method: "POST", body, credentials: "same-origin" });
    } catch {
      // It may not have reached the site: put the message back as it was, then look whether the site kept it
      yours.remove();
      hers.remove();
      if (before) before.id = "latest";
      box.value = said;
      box.disabled = false;
      if (button) button.disabled = false;
      look();
      return;
    }
    const text = await answer.text();
    if (!swapIn(text)) showInstead(text);
    lookLater();
  });
}

// Each time the chat is new: its box, its Copy buttons, and once she has answered, the box ready for your next message.
function ready() {
  const box = document.getElementById("message");
  if (box && box.form && !box.disabled) {
    enterSends(box);
    sends(box.form, box);
    if (sentHere) {
      sentHere = false;
      box.focus({ preventScroll: true });
    }
  }
  if (talk) copies(talk);
}

ready();
lookLater();
