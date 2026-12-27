// Runs every check: `node check.mjs` from anywhere in the repo, after `npm ci` in frontend/. It stops at nothing, then lists what failed.
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = dirname(fileURLToPath(import.meta.url));
const hook = ["node", ".claude/hooks/block-secrets.mjs"];
const uv = ["uv", "run", "--locked"];

const checks = [
  ["The key-blocking hook works", ".", [...hook, "--self-test"]],
  ["No key and no real mailbox address", ".", [...hook, "--scan"]],
  ["No key in the history", ".", ["gitleaks", "git", "--redact", "--no-banner", "."]],
  ["Add-on tests", ".", ["node", "--test", "extension/*.test.mjs"]],
  ["iPhone app tests", ".", ["node", "--test", "backend/tests/iphone.test.mjs"]],
  ["Backend style", "backend", [...uv, "ruff", "check", "."]],
  ["Backend format", "backend", [...uv, "ruff", "format", "--check", "."]],
  ["Backend tests", "backend", [...uv, "python", "-m", "unittest", "discover", "-s", "tests", "-t", "."]],
  ["Page style", "frontend", ["npm", "run", "-s", "lint"]],
  ["Page types", "frontend", ["npm", "run", "-s", "typecheck"]],
  ["Page builds", "frontend", ["npm", "run", "-s", "build"]],
];

const results = checks.map(([name, folder, [command, ...args]]) => {
  console.log(`\n== ${name}`);
  const { status, error } = spawnSync(command, args, {
    cwd: join(root, folder),
    stdio: "inherit",
    env: { ...process.env, NEXT_TELEMETRY_DISABLED: "1" },
    shell: process.platform === "win32" && command === "npm", // npm is a script there, not a program
  });
  if (error?.code === "ENOENT") return [name, `NOT RUN: ${command} isn't installed`];
  return [name, status === 0 ? "ok" : "FAILED"];
});

for (const file of [".claude/settings.json", ".mcp.json"]) {
  try {
    JSON.parse(readFileSync(join(root, file), "utf8"));
    results.push([`${file} is valid`, "ok"]);
  } catch (error) {
    results.push([`${file} is valid`, `FAILED: ${error.message}`]);
  }
}

console.log("");
for (const [name, result] of results) console.log(`${result === "ok" ? "ok    " : "      "} ${name}${result === "ok" ? "" : `: ${result}`}`);
process.exit(results.every(([, result]) => result === "ok") ? 0 : 1);
