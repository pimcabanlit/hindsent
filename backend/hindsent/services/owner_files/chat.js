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
