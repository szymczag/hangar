// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

/**
 * A `t("key")` whose key is in no locale shows the key itself, and one that
 * leaves out a variable its message needs shows the raw `{count, plural, ...}`
 * source. Neither fails a type check, and sync-check only compares the locales
 * with each other. This reads the literal keys in the apps and packages and
 * holds them to the English files.
 */

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = new URL("../../../", import.meta.url);
const read = (relative) => readFileSync(new URL(relative, root), "utf8");

const messages = new Map();
const collect = (node, prefix) => {
  for (const [name, value] of Object.entries(node)) {
    if (typeof value === "string") messages.set(prefix + name, value);
    else collect(value, `${prefix}${name}.`);
  }
};
const LOCALE = "packages/i18n/src/locales/en/";
for (const file of readdirSync(new URL(LOCALE, root))) collect(JSON.parse(read(LOCALE + file)), "");

const sources = execFileSync("git", ["ls-files", "apps/web", "apps/space", "packages"], {
  cwd: fileURLToPath(root),
  encoding: "utf8",
  maxBuffer: 64 * 1024 * 1024,
})
  .split("\n")
  .filter((file) => /\.tsx?$/.test(file) && !/\.test\.tsx?$/.test(file));

/** Every `t("key")` and `t("key", ...)`, with whether it passes anything after the key. */
const calls = sources.flatMap((file) =>
  [...read(file).matchAll(/\bt\(\s*"([^"\n]+)"\s*(,?)/g)].map(([, key, comma]) => ({ file, key, bare: !comma }))
);

test("the scan finds the static translation calls", () => {
  assert.ok(calls.length > 1000, `found only ${calls.length}`);
});

test("every static translation key exists in English", () => {
  const missing = calls.filter(({ key }) => !messages.has(key)).map(({ file, key }) => `${file}: ${key}`);
  assert.deepEqual(missing, []);
});

test("no message with variables is rendered without them", () => {
  const bare = calls
    .filter(({ key, bare: isBare }) => isBare && /\{\s*\w+\s*[,}]/.test(messages.get(key) ?? ""))
    .map(({ file, key }) => `${file}: ${key}`);
  assert.deepEqual(bare, []);
});
