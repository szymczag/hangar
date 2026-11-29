// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

/**
 * Every clipboard copy in the apps reports its outcome.
 *
 * `copyTextToClipboard` and `copyUrlToClipboard` (@plane/utils) reject when the
 * copy failed: over plain http, where `navigator.clipboard` is undefined and the
 * execCommand fallback can be refused, or when a permission is denied. A caller
 * that ignores the promise leaves an unhandled rejection and no feedback; one
 * that toasts before the copy resolves claims a copy that never happened. That
 * matters most where the text is shown once, like a new API token.
 *
 * So every call goes through `copyWithToast` (`useCopyWithToast` from
 * @plane/blocks/toast), as its callback: `copyWithToast(() => copyUrlToClipboard(...), ...)`.
 * It shows the success toast only after the copy resolved and an error toast
 * when it rejected, and never rejects.
 */

import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const APPS = path.dirname(path.dirname(path.dirname(fileURLToPath(new URL("../tests/x", import.meta.url)))));
const ROOTS = ["web", "space", "admin"].map((app) => path.join(APPS, app));

function* sources(directory) {
  for (const entry of readdirSync(directory)) {
    if (["node_modules", "build", "dist", ".turbo", "tests", ".react-router", "public"].includes(entry)) continue;
    const full = path.join(directory, entry);
    if (statSync(full).isDirectory()) yield* sources(full);
    else if (/\.(ts|tsx)$/.test(entry) && !/\.(test|spec)\.tsx?$/.test(entry)) yield full;
  }
}

const CALL = /\bcopy(?:Text|Url)ToClipboard\(/g;
// The call is the body of the arrow function passed as copyWithToast's first argument.
const WRAPPED = /copyWithToast\(\s*\(\)\s*=>\s*$/;

const calls = () => {
  const found = [];
  for (const root of ROOTS) {
    for (const file of sources(root)) {
      const text = readFileSync(file, "utf8");
      for (const match of text.matchAll(CALL)) {
        const line = text.slice(0, match.index).split("\n").length;
        found.push({
          file: path.relative(APPS, file),
          line,
          before: text.slice(Math.max(0, match.index - 200), match.index),
        });
      }
    }
  }
  return found;
};

test("the apps copy through copyTextToClipboard or copyUrlToClipboard somewhere", () => {
  // Guards the scan itself: if the paths or names drift, the next test would pass on nothing.
  assert.ok(calls().length >= 30, `expected at least 30 copy calls, found ${calls().length}`);
});

test("every copy is the callback of copyWithToast, so it reports success and failure", () => {
  const offenders = calls()
    .filter((call) => !WRAPPED.test(call.before))
    .map((call) => `${call.file}:${call.line}`);
  assert.deepEqual(offenders, [], "wrap these in copyWithToast(() => copy...ToClipboard(...), success)");
});

test("the copy helpers themselves are not re-implemented in an app", () => {
  const offenders = [];
  for (const root of ROOTS) {
    for (const file of sources(root)) {
      const text = readFileSync(file, "utf8");
      if (/navigator\.clipboard\b|execCommand\(\s*["']copy["']/.test(text)) offenders.push(path.relative(APPS, file));
    }
  }
  assert.deepEqual(offenders, [], "use copyTextToClipboard from @plane/utils through copyWithToast");
});
