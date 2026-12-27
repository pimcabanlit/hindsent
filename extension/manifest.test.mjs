// Safety promise 18: the add-on's settings file asks for nothing beyond the side panel, notifications and Fleur's address.
// Anything added to it fails here first, so a wider ask is a choice someone makes on purpose.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const manifest = JSON.parse(readFileSync(new URL("./manifest.json", import.meta.url), "utf8"));

test("it asks for the side panel, notifications, alarms and its own storage, and nothing else", () => {
  assert.deepEqual([...manifest.permissions].sort(), ["alarms", "notifications", "sidePanel", "storage"]);
});

test("it can reach no site until the owner allows one, and only a Fly Sprite", () => {
  assert.equal(manifest.host_permissions, undefined);
  assert.deepEqual(manifest.optional_host_permissions, ["https://*.sprites.app/*"]);
  assert.equal(manifest.optional_permissions, undefined);
});

test("it can't read or change any page, and no page or other add-on can talk to it", () => {
  for (const key of ["content_scripts", "externally_connectable", "web_accessible_resources", "chrome_url_overrides"]) {
    assert.equal(manifest[key], undefined, key);
  }
});

test("its pages run only its own scripts and frame only a Fly Sprite", () => {
  assert.deepEqual(Object.keys(manifest.content_security_policy), ["extension_pages"]);
  assert.equal(
    manifest.content_security_policy.extension_pages,
    "script-src 'self'; object-src 'none'; frame-src https://*.sprites.app",
  );
});

test("it is Manifest V3, with a fixed ID and no private key beside it", () => {
  assert.equal(manifest.manifest_version, 3);
  assert.match(manifest.key, /^MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA[A-Za-z0-9+/]+=*$/);
  for (const name of ["key.pem", "ext.pem", "extension.pem"]) {
    assert.throws(() => readFileSync(new URL(`./${name}`, import.meta.url)), name);
  }
});
