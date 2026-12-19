// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

/**
 * God Mode sign-in and setup never show text taken from the URL.
 *
 * The API redirects back to these forms with a numeric error_code, which the
 * sign-in form maps to a fixed message (authErrorHandler). Whatever else is in
 * the query, error_message included, is never rendered, so a crafted link
 * cannot put its own words on the instance-admin login page.
 */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const ROOT = new URL("../../../", import.meta.url);
const read = (path) => readFileSync(new URL(path, ROOT), "utf8");

const FORMS = {
  "sign-in": read("apps/admin/app/(all)/(home)/sign-in-form.tsx"),
  setup: read("apps/admin/components/instance/setup-form.tsx"),
};

for (const [name, source] of Object.entries(FORMS)) {
  test(`the ${name} form never reads error_message from the URL`, () => {
    assert.doesNotMatch(source, /searchParams\??\.get\(\s*["']error_message["']\s*\)/);
  });

  test(`the ${name} form renders no banner from URL text`, () => {
    assert.doesNotMatch(source, /<Banner\b/, "only AuthBanner with a fixed message may appear");
  });
}

test("the sign-in form still maps error_code to a fixed message", () => {
  assert.match(FORMS["sign-in"], /authErrorHandler\(errorCode/);
  assert.match(FORMS["sign-in"], /<AuthBanner bannerData=\{errorInfo\}/);
});
