// Her chat's message box (Pim, Dec 28): Enter sends, Shift+Enter starts a new line, as in Claude Duet. It reads and
// sends nothing itself: it only presses the form's own Send, with the form's own token, through the browser's own
// checks. With no script the box still sends with its button.
const box = document.getElementById("message");
if (box && box.form && !box.disabled) {
  box.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.shiftKey || e.isComposing || e.keyCode === 229) return;  // 229: a word still being typed
    e.preventDefault();
    if (box.value.trim()) box.form.requestSubmit();
  });
}

// Copy under each of her replies (Pim, Dec 29, as in Gemini and ChatGPT): it puts that reply's words, as shown, on the
// clipboard, and nothing else; the tick and "Copied" show for a moment. Shown only where the browser can copy.
const TICK_FOR = 1500;  // milliseconds
if (navigator.clipboard && navigator.clipboard.writeText) {
  for (const button of document.querySelectorAll(".chat button.copy")) {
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
