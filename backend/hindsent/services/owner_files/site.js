// Her side column folds away on a wide screen, and stays folded from page to page, as in ChatGPT and Gemini (Pim,
// Dec 28). This file runs before the page is drawn, so a folded column never shows for a moment. It keeps one word in
// this browser's storage, "folded", only while the column is folded, and nothing else; it reads, sends and fetches
// nothing. With no script the column simply stays, and its button stays hidden.
const KEY = "fleur.side";
const root = document.documentElement;
try {
  if (localStorage.getItem(KEY) === "folded") root.classList.add("folded");
} catch {
  // storage refused: the column stays open
}
document.addEventListener("DOMContentLoaded", () => {
  const button = document.getElementById("fold");
  if (!button) return;
  const say = () => button.setAttribute("aria-expanded", String(!root.classList.contains("folded")));
  say();
  button.hidden = false;
  button.addEventListener("click", () => {
    const folded = root.classList.toggle("folded");
    try {
      if (folded) localStorage.setItem(KEY, "folded");
      else localStorage.removeItem(KEY);
    } catch {
      // storage refused: folded on this page only
    }
    say();
  });
});
