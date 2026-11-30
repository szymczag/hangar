// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

// Source-shape contract for the page duplicate and attachment upload-limit
// messages.
//
// The API refuses a page duplicate whose images exceed the whole upload budget
// with a 429 and no Retry-After, and one that only has to wait with a 429 and
// Retry-After. The services used to reject with the response body only, which
// drops both the status and the header, so the client showed one generic
// error for either case. These assertions keep the header on its way to the
// toast.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const repoRoot = fileURLToPath(new URL("../../../", import.meta.url));

function read(relativePath) {
  return readFileSync(path.join(repoRoot, relativePath), "utf8");
}

function method(source, name) {
  const match = source.match(new RegExp(`async ${name}\\([\\s\\S]*?\\n {2}}`));
  assert.ok(match, `${name} is missing`);
  return match[0];
}

const pageService = read("apps/web/services/page/project-page.service.ts");
const pageOperations = read("apps/web/hooks/use-page-operations.ts");
const attachmentService = read("apps/web/services/issue/issue_attachment.service.ts");
const attachmentHelper = read("apps/web/components/issues/issue-detail-widgets/attachments/helper.tsx");
const apiSettings = read("apps/api/plane/settings/common.py");
const apiErrorCodes = read("apps/api/plane/authentication/adapter/error.py");
const apiExceptionHandler = read("apps/api/plane/authentication/adapter/exception.py");
const apiThrottles = read("apps/api/plane/throttles/asset.py");
const helper = read("apps/web/helpers/upload-rate-limit.ts");
const attachmentCallers = [
  "apps/web/components/issues/issue-detail-widgets/attachments/quick-action-button.tsx",
  "apps/web/components/issues/attachment/attachment-item-list.tsx",
  "apps/web/components/issues/attachment/attachment-upload.tsx",
];

test("page duplicate rejects with the 429's Retry-After intact", () => {
  const call = method(pageService, "duplicate");
  assert.match(call, /\/pages\/\$\{pageId\}\/duplicate\//);
  assert.match(call, /throw toUploadServiceError\(error\);/, "duplicate must keep the 429 status and header");
  assert.doesNotMatch(call, /throw error\?\.response\?\.data;/);
});

test("the duplicate toast maps the refusal through the shared helper", () => {
  const duplicate = pageOperations.match(/duplicate: async \(\) => \{[\s\S]*?\n {6}},/);
  assert.ok(duplicate, "the duplicate page operation is missing");
  assert.match(duplicate[0], /getUploadRateLimitMessage\(error,/);
  assert.match(duplicate[0], /overBudgetKey: PAGE_DUPLICATE_TOO_MANY_IMAGES_KEY/);
  assert.match(duplicate[0], /fallback: "Page could not be duplicated\. Please try again later\."/);
});

test("work item attachment uploads keep Retry-After and say how long to wait", () => {
  const upload = method(attachmentService, "uploadIssueAttachment");
  assert.match(upload, /throw toUploadServiceError\(error\);/);
  assert.match(attachmentHelper, /message: \(error\) =>\s*getUploadRateLimitMessage\(error,/);
});

test("Retry-After is readable by a cross-origin web app", () => {
  assert.match(apiSettings, /^CORS_EXPOSE_HEADERS = \[[^\]]*"Retry-After"[^\]]*\]/m);
});

test("every message exists in every locale", () => {
  const localesDir = path.join(repoRoot, "packages/i18n/src/locales");
  const locales = readFileSync(path.join(repoRoot, "packages/i18n/src/constants/language.ts"), "utf8");
  const dirs = [
    "cs",
    "de",
    "en",
    "es",
    "fr",
    "id",
    "it",
    "ja",
    "ko",
    "pl",
    "pt-BR",
    "ro",
    "ru",
    "sk",
    "tr-TR",
    "ua",
    "vi-VN",
    "zh-CN",
    "zh-TW",
  ];
  for (const locale of dirs) {
    assert.match(locales, new RegExp(`"${locale}"`), `${locale} is not a supported language`);
    const common = JSON.parse(readFileSync(path.join(localesDir, locale, "common.json"), "utf8"));
    const page = JSON.parse(readFileSync(path.join(localesDir, locale, "page.json"), "utf8"));
    assert.match(common.upload_rate_limited ?? "", /\{seconds, plural, /, `${locale} upload_rate_limited`);
    assert.match(common.upload_rate_limited, / other \{/, `${locale} upload_rate_limited needs an other form`);
    assert.match(common.upload_rate_limited_hours ?? "", /\{hours, plural, [\s\S]* other \{/, `${locale} hours`);
    assert.ok(common.upload_rate_limited_later, `${locale} upload_rate_limited_later`);
    assert.ok(page.page_actions?.duplicate?.too_many_images, `${locale} page_actions.duplicate.too_many_images`);
  }
});

test("over-budget is the API's explicit code, not a missing Retry-After", () => {
  assert.match(
    apiThrottles,
    /UPLOAD_EXCEEDS_BUDGET_ERROR = \{"error_code": 5901, "error_message": "UPLOAD_EXCEEDS_BUDGET"\}/
  );
  // Not a sign-in error: every code there must have a sign-in message.
  assert.doesNotMatch(apiErrorCodes, /UPLOAD_EXCEEDS_BUDGET/);
  assert.match(apiExceptionHandler, /isinstance\(exc, UploadExceedsBudget\)/);
  assert.match(helper, /export const UPLOAD_EXCEEDS_BUDGET_ERROR_CODE = 5901;/);
  assert.match(helper, /if \(exceedsBudget\(error\.data\)\) return \{ kind: "over_budget" \};/);
});

test("an attachment upload failure is toasted once, by create()", () => {
  const create = attachmentHelper.match(/create: async \(file\) => \{[\s\S]*?\n {6}},/);
  assert.ok(create, "create is missing from the attachment operations");
  assert.match(create[0], /setPromiseToast\(attachmentUploadPromise,/);
  for (const file of attachmentCallers) {
    const source = read(file);
    const call = source.match(/(?:\.create|createAttachment)\(currentFile\)[\s\S]*?\.finally\(/);
    assert.ok(call, `${file} no longer calls create`);
    assert.doesNotMatch(call[0], /setToast/, `${file} adds a second toast to create()'s`);
    assert.match(call[0], /\.catch\(\(\) => undefined\)/, `${file} must still handle the rejection`);
  }
});
