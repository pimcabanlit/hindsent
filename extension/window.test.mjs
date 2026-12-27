// The add-on is only a window (CLAUDE.md, Guardrails; build plan, Phase 6, task 2). It reads with GET and shows her
// page; it never sends a change itself, so any yes in it is made on her page and meets her page's own check
// (safety promise 17). These read its code and fail if it ever learns to send, post or talk to her page.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";

const here = new URL("./", import.meta.url);
const code = Object.fromEntries(
  readdirSync(here)
    .filter((name) => /\.(js|html)$/.test(name))
    .map((name) => [name, readFileSync(new URL(name, here), "utf8")]),
);

test("its code is the three files we know", () => {
  assert.deepEqual(Object.keys(code).sort(), ["background.js", "panel.html", "panel.js"]);
});

test("it asks her site with GET only, for the note and her panel, and never sends a body", () => {
  const all = Object.values(code).join("\n");
  assert.equal((all.match(/\bfetch\(/g) ?? []).length, 1, "one fetch, in background.js");
  assert.match(code["background.js"], /method: "GET"/);
  assert.doesNotMatch(all, /\b(POST|PUT|PATCH|DELETE)\b/);
  const options = code["background.js"].match(/fetch\(`\$\{base\}\$\{path\}`, \{([\s\S]*?)\n  \}\);/)[1];
  assert.deepEqual(
    [...options.matchAll(/(\w+):/g)].map((m) => m[1]),
    ["method", "credentials", "headers", "Accept", "redirect", "cache"],
  );
  assert.doesNotMatch(all, /XMLHttpRequest|sendBeacon|WebSocket|EventSource/);
  const paths = [...code["background.js"].matchAll(/ask\(base, "([^"]+)"/g)].map((m) => m[1]).sort();
  assert.deepEqual(paths, ["/note.json", "/panel"]);
});

test("it never talks to her page in the frame, and her page can't talk to it", () => {
  const all = Object.values(code).join("\n");
  assert.doesNotMatch(all, /postMessage|addEventListener\("message"|onmessage|contentWindow|contentDocument/);
  assert.doesNotMatch(all, /onMessageExternal|onConnectExternal|executeScript|scripting\./);
});

test("it writes no HTML from a string", () => {
  const scripts = code["background.js"] + code["panel.js"];
  assert.doesNotMatch(scripts, /innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|new Function/);
});

test("its frame shows only her /panel page, with no referrer and no features", () => {
  assert.match(code["panel.js"], /frame\.src = reached\.url;/);
  assert.match(code["background.js"], /url: `\$\{base\}\/panel`/);
  assert.match(code["panel.js"], /frame\.referrerPolicy = "no-referrer";/);
  assert.match(code["panel.js"], /frame\.allow = "";/);
  assert.doesNotMatch(code["panel.html"], /<iframe/);
});
