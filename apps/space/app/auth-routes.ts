/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// The password-reset pages space serves. The API mails space users a link to
// RESET_PASSWORD under the space base path (reset_link and space_reset_page in
// apps/api/plane/authentication/utils/password_reset.py) and sends every
// refused reset back to it, so routes.ts declares them with these paths and
// entry.server.tsx compares the matched route against them.
export const AUTH_ROUTE_PATHS = {
  forgotPassword: "accounts/forgot-password",
  resetPassword: "accounts/reset-password",
} as const;

// The Referrer-Policy of every space document, and of the reset page. The reset
// page's address carried the link's uid and token, so no request it makes, to
// this origin or another, names its path or query: strict-origin sends only
// the origin. It must not be no-referrer: that makes the form's POST carry
// `Origin: null`, which the API's CSRF check refuses.
export const DEFAULT_REFERRER_POLICY = "strict-origin-when-cross-origin";
export const RESET_PAGE_REFERRER_POLICY = "strict-origin";

export const referrerPolicyFor = (path: string | undefined) =>
  path === AUTH_ROUTE_PATHS.resetPassword ? RESET_PAGE_REFERRER_POLICY : DEFAULT_REFERRER_POLICY;
