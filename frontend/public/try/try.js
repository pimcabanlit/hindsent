// Its public copy's own script (services/public_copy.py). It replays answers kept in the page: nothing a visitor types
// reaches Fleur or leaves the page, apart from an email given to the waitlist, which goes to the public site alone
// (connect-src 'self'). It keeps one word in this browser's storage, "joined", once the waitlist took an email.
// One block, so its names never meet those of its site's own script on the same page.
{
  const KEY = "fleur.waitlist";
  const STEP = 700; // milliseconds each of its step lines shows while it "works"
  const LEAST = 2; // lines shown at least, so a quick answer still shows it working
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const chat = document.getElementById("chat");
  const tries = document.getElementById("tries");
  const form = document.getElementById("ask");
  const box = document.getElementById("message");
  const dialog = document.getElementById("waitlist");
  const words = dialog ? dialog.dataset : {};
  let busy = false;

  function line(kind, who) {
    const li = document.createElement("li");
    li.className = kind;
    const name = document.createElement("p");
    name.className = "who";
    name.textContent = who;
    li.append(name);
    return li;
  }

  function said(kind, who, text) {
    const li = line(kind, who);
    const p = document.createElement("p");
    p.className = "text";
    p.textContent = text;
    li.append(p);
    return li;
  }

  function toLatest(li) {
    li.scrollIntoView({ block: "start", behavior: reduced ? "auto" : "smooth" });
  }

  // Copy under each reply, as on its site: that reply's words, as shown, and nothing else.
  function copies(root) {
    if (!navigator.clipboard || !navigator.clipboard.writeText) return;
    for (const button of root.querySelectorAll("button.copy")) {
      const reply = button.closest("li") && button.closest("li").querySelector(":scope > .text");
      const label = button.querySelector("span");
      if (!reply || !label) continue;
      const before = label.textContent;
      button.hidden = false;
      button.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(reply.innerText);
        } catch {
          return;
        }
        button.classList.add("done");
        label.textContent = button.dataset.done;
        setTimeout(() => {
          button.classList.remove("done");
          label.textContent = before;
        }, 1500);
      });
    }
  }

  // A card's buttons show the line its site showed then: what happened, replayed. Nothing is written anywhere.
  function cards(root) {
    for (const card of root.querySelectorAll(".card")) {
      const status = card.querySelector('[role="status"]');
      for (const form of card.querySelectorAll(".form[data-then]")) {
        const button = form.querySelector("button");
        if (!button || !status) continue;
        button.addEventListener("click", () => {
          status.textContent = form.dataset.then;
          for (const b of card.querySelectorAll(".form")) b.remove();
          const row = card.querySelector(".row");
          if (row && !row.children.length) row.remove();
          const note = document.createElement("p");
          note.className = "meta";
          note.textContent = words.card;
          status.after(note);
        });
      }
    }
  }

  function offer() {
    if (!tries) return;
    const left = tries.querySelectorAll("li:not([hidden])").length;
    tries.hidden = left === 0;
  }

  // A question it answered: yours at once, its working lines one after another, then its reply as its chat showed it.
  function play(button) {
    const template = document.getElementById(`a-${button.dataset.turn}`);
    if (busy || !template || !chat) return;
    busy = true;
    const next = button.dataset.then && tries.querySelector(`[data-turn="${button.dataset.then}"]`);
    button.closest("li").remove();
    if (tries) tries.hidden = true;
    const yours = said("you", words.you, button.textContent);
    const hers = line("her", words.me);
    const live = document.createElement("div");
    live.className = "live";
    live.setAttribute("role", "status");
    const now = document.createElement("p");
    now.className = "now";
    live.append(now);
    hers.append(live);
    chat.append(yours, hers);
    toLatest(yours);
    let lines = [];
    try {
      lines = JSON.parse(template.dataset.now);
    } catch {
      lines = [];
    }
    if (reduced) lines = lines.slice(0, 1);
    while (lines.length < LEAST) lines.push(lines[lines.length - 1] || "");
    let i = 0;
    const step = () => {
      if (i < lines.length) {
        now.textContent = lines[i];
        i += 1;
        setTimeout(step, STEP);
        return;
      }
      hers.replaceChildren(template.content.cloneNode(true));
      copies(hers);
      cards(hers);
      if (next) next.closest("li").hidden = false;
      busy = false;
      offer();
    };
    step();
  }

  // The waitlist: its dialog, and what the public site said to the email.
  function joined() {
    try {
      return localStorage.getItem(KEY) === "joined";
    } catch {
      return false;
    }
  }

  function openWait(why) {
    if (!dialog) return;
    const reason = document.getElementById("wait-why");
    const done = document.getElementById("wait-done");
    const waitForm = document.getElementById("wait-form");
    reason.textContent = why || "";
    reason.hidden = !why;
    if (joined()) {
      waitForm.hidden = true;
      done.hidden = false;
      document.getElementById("wait-thanks").textContent = words.already;
    }
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    const first = joined() ? done.querySelector("button") : document.getElementById("wait-email");
    if (first) first.focus();
  }

  function closeWait() {
    if (typeof dialog.close === "function") dialog.close();
    else dialog.removeAttribute("open");
  }

  const EMAIL = /^[^\s@]{1,64}@[^\s@]+\.[^\s@]{2,}$/;

  async function join(e) {
    e.preventDefault();
    const email = document.getElementById("wait-email");
    const trap = document.getElementById("wait-site");
    const out = document.getElementById("wait-said");
    const button = e.target.querySelector('button[type="submit"]');
    const value = email.value.trim();
    if (!EMAIL.test(value) || value.length > 254) {
      out.textContent = words.bad;
      email.setAttribute("aria-invalid", "true");
      email.focus();
      return;
    }
    email.removeAttribute("aria-invalid");
    out.textContent = "";
    button.disabled = true;
    let answer;
    try {
      answer = await fetch("/api/v1/waitlist", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: value, website: trap.value }),
        credentials: "omit",
        cache: "no-store",
      });
    } catch {
      answer = null;
    }
    button.disabled = false;
    if (answer && answer.ok) {
      try {
        localStorage.setItem(KEY, "joined");
      } catch {
        // storage refused: the list has the email all the same
      }
      e.target.hidden = true;
      const done = document.getElementById("wait-done");
      done.hidden = false;
      document.getElementById("wait-thanks").textContent = words.thanks;
      done.querySelector("button").focus();
      return;
    }
    out.textContent =
      answer && (answer.status === 400 || answer.status === 422) ? words.bad : answer && answer.status === 507 ? words.full : words.failed;
  }

  // A question of your own: it can't answer it here, and says so in fixed words, then the waitlist opens.
  function own(e) {
    e.preventDefault();
    const text = box.value.trim();
    if (!text || busy || !chat) return;
    const yours = said("you", words.you, text);
    chat.append(yours, said("her", words.me, words.own));
    box.value = "";
    toLatest(yours);
    setTimeout(() => openWait(null), reduced ? 0 : 900);
  }

  if (form && box) {
    form.addEventListener("submit", own);
    box.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || e.shiftKey || e.isComposing || e.keyCode === 229) return;
      e.preventDefault();
      if (box.value.trim()) form.requestSubmit();
    });
  }
  if (tries) {
    for (const b of tries.querySelectorAll("button.try")) b.addEventListener("click", () => play(b));
  }
  for (const a of document.querySelectorAll("a[data-yours]")) {
    a.addEventListener("click", (e) => {
      e.preventDefault();
      const menu = a.closest("details");
      if (menu) menu.open = false;
      openWait(words.yours);
    });
  }
  for (const b of document.querySelectorAll("[data-join]")) b.addEventListener("click", () => openWait(null));
  // A button on an open page that would change something (Nothing to add, Forget): yours to press on your own sheets
  for (const b of document.querySelectorAll("[data-door]")) b.addEventListener("click", () => openWait(words.act));
  if (dialog) {
    for (const b of dialog.querySelectorAll("[data-close]")) b.addEventListener("click", closeWait);
    dialog.addEventListener("click", (e) => {
      if (e.target === dialog) closeWait(); // a click on the shade outside it
    });
    document.getElementById("wait-form").addEventListener("submit", join);
  }
  // On a phone its pages are a row that scrolls sideways: the open one is brought into view
  const here = document.querySelector('nav.site [aria-current="page"]');
  const row = here && here.closest("ul");
  if (row && row.scrollWidth > row.clientWidth) {
    row.scrollLeft += here.closest("li").getBoundingClientRect().left - row.getBoundingClientRect().left - 16;
  }
  copies(document);
  cards(chat || document.createElement("div")); // a card in a day's chats replays what happened, as a replay's does
  // It opens at its latest message, and the questions under it, as a chat does
  if (chat && !location.hash) window.scrollTo(0, document.documentElement.scrollHeight);
}
