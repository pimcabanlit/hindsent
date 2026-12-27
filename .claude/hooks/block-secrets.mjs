#!/usr/bin/env node
// Keeps keys and real people's email addresses out of the repo. Three ways to run it:
//
//   As a PreToolUse hook (.claude/settings.json): refuses a file write or a shell command that holds
//     what looks like a key, and a write inside this repo that holds a real mailbox address. Exit
//     code 2 blocks the call and shows the message to Claude. Input it can't read is allowed, so the
//     hook never blocks work it can't check; the scan below and gitleaks in CI are the second line.
//   node .claude/hooks/block-secrets.mjs --scan        every tracked or staged file (CI, and before a
//     commit in a cloud thread, where the hook doesn't run)
//   node .claude/hooks/block-secrets.mjs --self-test   the patterns catch fake keys and allow normal text

import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { relative, isAbsolute } from "node:path";

const SECRETS = [
  { name: "a Fly.io or Sprites token (fm2_... or fo1_...)", re: /\b(?:fm2|fm1[ar]|fo1)_[A-Za-z0-9+/=_-]{20,}/ },
  { name: "an Anthropic key (sk-ant-...)", re: /\bsk-ant-[a-z0-9]+-[A-Za-z0-9_-]{20,}/ },
  { name: "a Composio key (ak_...)", re: /\bu?ak_[A-Za-z0-9_-]{16,}/ },
  { name: "a Pinecone key (pcsk_... or pckey_...)", re: /\bpc(?:sk|key)_[A-Za-z0-9_-]{20,}/ },
  { name: "a Google OAuth client secret", re: /\bGOCSPX-[A-Za-z0-9_-]{20,}/ },
  { name: "a Google access or refresh token", re: /\bya29\.[A-Za-z0-9_-]{20,}|\b1\/\/0[A-Za-z0-9_-]{30,}/ },
  { name: "a GitHub token", re: /\bgh[pousr]_[A-Za-z0-9]{36,}|\bgithub_pat_[A-Za-z0-9_]{40,}/ },
  { name: "a private key", re: /-----BEGIN [A-Z ]*PRIVATE KEY-----/ },
  {
    name: "a key or password assigned in a file",
    re: /\b(?:ANTHROPIC_API_KEY|COMPOSIO_API_KEY|PINECONE_API_KEY|SPRITES?_(?:API_)?TOKEN|FLY_(?:API|ACCESS)_TOKEN|OWNER_PASSWORD|SESSION_SECRET)["']?[ \t]*[:=][ \t]*["']?[A-Za-z0-9_+/=-]{12,}/,
  },
];

// Invented mail uses reserved domains (example.com, .test, .example), so an address at a real mailbox
// provider is either a real person's or looks like one.
const REAL_MAILBOX = {
  name: "an email address at a real mailbox provider",
  re: /[A-Za-z0-9._%+-]+@(?:gmail|googlemail|outlook|hotmail|live|yahoo|ymail|icloud|proton|protonmail)\.(?:com(?:\.ph)?|me|ph)\b/i,
};

const VENDORED = ".claude/skills/ui-ux-pro-max/";

function findIn(text, { mailboxes }) {
  const patterns = mailboxes ? [...SECRETS, REAL_MAILBOX] : SECRETS;
  return patterns.find((p) => p.re.test(text))?.name ?? null;
}

function written(input) {
  const edits = Array.isArray(input.edits) ? input.edits.map((e) => e?.new_string) : [];
  return [input.content, input.new_string, input.new_source, ...edits].filter((t) => typeof t === "string");
}

function insideRepo(path, root = process.env.CLAUDE_PROJECT_DIR) {
  if (!root || typeof path !== "string" || !isAbsolute(path)) return true;
  const rel = relative(root, path);
  return !rel.startsWith("..") && !isAbsolute(rel);
}

export function check(input, root) {
  if (!input || typeof input !== "object") return null;
  if (typeof input.command === "string") {
    const hit = findIn(input.command, { mailboxes: false });
    if (hit) return hit;
  }
  const mailboxes = insideRepo(input.file_path ?? input.notebook_path, root);
  for (const text of written(input)) {
    const hit = findIn(text, { mailboxes });
    if (hit) return hit;
  }
  return null;
}

function selfTest() {
  // Fake values are built from pieces so this file never holds anything shaped like a real one.
  const x = (n) => "aB3dE5gH".repeat(20).slice(0, n);
  const gmail = "someone@" + "gmail.com";
  const cases = [
    ["Fly token", { content: `t = "${"fm2" + "_" + x(60)}"` }, true],
    ["Fly token in a command", { command: `curl -H "Authorization: Bearer ${"fm2" + "_" + x(60)}"` }, true],
    ["Anthropic key", { new_string: "sk-" + "ant-api03-" + x(60) }, true],
    ["Composio key", { edits: [{ new_string: "ak" + "_" + x(20) }] }, true],
    ["Pinecone key", { content: "pc" + "sk_" + x(6) + "_" + x(60) }, true],
    ["Pinecone key, newer form", { command: `export X=${"pc" + "key_" + x(8) + "_" + x(40)}` }, true],
    ["Pinecone key assigned", { content: "PINECONE_" + "API_KEY=" + x(36) }, true],
    ["Google client secret", { content: "GOCSPX" + "-" + x(28) }, true],
    ["Google refresh token", { content: "1/" + "/0" + x(40) }, true],
    ["GitHub token", { content: "ghp" + "_" + x(36) }, true],
    ["private key", { content: "-----BEGIN " + "PRIVATE KEY-----" }, true],
    ["assigned value", { new_source: "SPRITES_" + "TOKEN=" + x(20) }, true],
    ["real mailbox in the repo", { file_path: "/repo/a.json", content: gmail }, true],
    ["real mailbox outside the repo", { file_path: "/other/a.md", content: gmail }, false],
    ["real mailbox in a command", { command: `git config user.email ${gmail}` }, false],
    ["invented mailbox", { file_path: "/repo/a.json", content: "lola@family.example, shop@example.com" }, false],
    ["empty names in env.example", { content: "SPRITES_TOKEN=\nOWNER_PASSWORD=\n" }, false],
    ["a key in a JSON file", { content: '"PINECONE_' + 'API_KEY": "' + "0b1c2d3e-4f50-6172-8394-a5b6c7d8e9f0" + '"' }, true],
    ["an empty Pinecone key in .mcp.json", { content: '"PINECONE_API_KEY": ""' }, false],
    ["a token read from the environment", { content: 'token = os.environ["SPRITES_TOKEN"]' }, false],
    ["a token variable in a command", { command: 'curl -H "Authorization: Bearer $SPRITES_TOKEN"' }, false],
    ["a documented prefix", { content: "Sprites tokens begin `fm2_`." }, false],
    ["no input", undefined, false],
  ];
  const failed = cases.filter(([, input, block]) => (check(input, "/repo") !== null) !== block);
  for (const [name, , block] of failed) console.error(`FAIL ${name}: expected ${block ? "blocked" : "allowed"}`);
  console.log(failed.length ? `${failed.length} of ${cases.length} failed` : `all ${cases.length} cases pass`);
  process.exit(failed.length ? 1 : 0);
}

function scan() {
  const files = execFileSync("git", ["ls-files", "-z"], { encoding: "utf8", maxBuffer: 1 << 26 })
    .split("\0")
    .filter((f) => f && !f.startsWith(VENDORED));
  let hits = 0;
  let read = 0;
  for (const file of files) {
    let text;
    try {
      text = readFileSync(file, "utf8");
    } catch (error) {
      if (error.code === "ENOENT") continue; // Deleted in the working tree.
      throw error;
    }
    if (text.includes("\0")) continue; // Binary.
    read++;
    text.split("\n").forEach((line, i) => {
      const hit = findIn(line, { mailboxes: true });
      if (!hit) return;
      hits++;
      console.error(`${file}:${i + 1}: ${hit}`); // The value itself is never printed.
    });
  }
  console.log(hits ? `${hits} found in ${read} files` : `clean: ${read} files`);
  process.exit(hits ? 1 : 0);
}

function hook() {
  let raw = "";
  process.stdin.setEncoding("utf8");
  process.stdin.on("data", (chunk) => (raw += chunk));
  process.stdin.on("end", () => {
    let event;
    try {
      event = JSON.parse(raw);
    } catch {
      process.exit(0); // Unreadable input: allow rather than block work the hook can't parse.
    }
    const hit = check(event?.tool_input);
    if (!hit) process.exit(0);
    console.error(
      `Blocked: this holds what looks like ${hit}. Keys live only in Fly's connectors, a git-ignored .env ` +
        "or the Sprite's own secrets, and invented mail uses example.com or .example addresses " +
        "(CLAUDE.md, Guardrails). Use an empty placeholder or an environment variable instead.",
    );
    process.exit(2);
  });
}

if (process.argv.includes("--self-test")) selfTest();
else if (process.argv.includes("--scan")) scan();
else hook();
