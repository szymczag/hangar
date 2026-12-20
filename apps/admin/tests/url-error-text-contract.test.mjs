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

// Every code the instance setup redirects with must reach the operator as its
// fixed message: the same number in the admin enum, a message, and a banner.
const API_ERRORS = read("apps/api/plane/authentication/adapter/error.py");
const ADMIN_VIEWS = read("apps/api/plane/license/api/views/admin.py");
const CONSTANTS = read("packages/constants/src/auth/index.ts");
const HELPERS = read("apps/admin/app/(all)/(home)/auth-helpers.tsx");

function setupErrorNames() {
  const start = ADMIN_VIEWS.indexOf("class InstanceAdminSignUpEndpoint");
  const body = ADMIN_VIEWS.slice(start, ADMIN_VIEWS.indexOf("\nclass ", start + 1));
  return [...new Set([...body.matchAll(/AUTHENTICATION_ERROR_CODES\["([A-Z_0-9]+)"\]/g)].map(([, name]) => name))];
}

function adminEnum() {
  const start = CONSTANTS.indexOf("export enum EAdminAuthErrorCodes");
  const body = CONSTANTS.slice(start, CONSTANTS.indexOf("}", start));
  return new Map([...body.matchAll(/([A-Z_0-9]+) = "(\d+)"/g)].map(([, name, code]) => [code, name]));
}

test("the setup form shows the fixed message for a numeric error_code", () => {
  assert.match(FORMS.setup, /searchParams\?\.get\("error_code"\)/);
  assert.match(FORMS.setup, /authErrorHandler\(errorCode/);
  assert.match(FORMS.setup, /<AuthBanner bannerData=\{errorInfo\}/);
});

test("every error the setup endpoint redirects with has a banner", () => {
  const names = setupErrorNames();
  assert.ok(names.includes("ADMIN_ALREADY_EXIST") && names.includes("PASSWORD_TOO_WEAK"));
  const enumByCode = adminEnum();
  const bannerStart = HELPERS.indexOf("const bannerAlertErrorCodes");
  const banners = HELPERS.slice(bannerStart, HELPERS.indexOf("];", bannerStart));
  for (const name of names) {
    const code = API_ERRORS.match(new RegExp(`"${name}": (\\d+),`))?.[1];
    assert.ok(code, `${name} is not an API error code`);
    const enumName = enumByCode.get(code);
    assert.ok(enumName, `${name} (${code}) is missing from EAdminAuthErrorCodes`);
    assert.match(HELPERS, new RegExp(`\\[EAdminAuthErrorCodes\\.${enumName}\\]: \\{`), `${enumName} needs a message`);
    assert.match(banners, new RegExp(`EAdminAuthErrorCodes\\.${enumName},`), `${enumName} must be a banner code`);
  }
});
