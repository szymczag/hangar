/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// The reset link the API mails to app users: <web>/accounts/reset-password/
// ?uidb64=…&token=…&email=…. The page reads the uid and token once and uses
// them only as the path of the form's POST to the app reset endpoint. The same
// rules hold for space's reset page (apps/space/helpers/password-reset.ts).

// Django's urlsafe_base64_encode of a UUID, and PasswordResetTokenGenerator's
// "<timestamp>-<hash>": both are unpadded base64url / base36 and hex. Anything
// else is not a link this API minted, and is never put in a URL.
const UIDB64 = /^[A-Za-z0-9_-]{1,64}$/;
const TOKEN = /^[0-9a-z]{1,16}-[0-9a-f]{1,64}$/;

/** The app reset endpoint for this link, or undefined when the link is missing or malformed. */
export const resetPasswordAction = (
  apiBaseUrl: string,
  uidb64: string | null | undefined,
  token: string | null | undefined
): string | undefined => {
  if (!uidb64 || !token || !UIDB64.test(uidb64) || !TOKEN.test(token)) return undefined;
  return `${apiBaseUrl}/auth/reset-password/${encodeURIComponent(uidb64)}/${encodeURIComponent(token)}/`;
};

/** The reset page's address without the link's uid and token; other parameters stay. */
export const addressWithoutResetLink = (href: string): string => {
  const url = new URL(href);
  url.searchParams.delete("uidb64");
  url.searchParams.delete("token");
  return `${url.pathname}${url.search}${url.hash}`;
};

/**
 * Removes the uid and token from the address bar and from this history entry,
 * so neither stays visible, nor reachable with Back or a history search, once
 * the page has read them. Other parameters (the email, an error code) and the
 * router's own state for the entry are kept; an address without them is left
 * alone.
 */
export const clearResetLinkFromAddressBar = (win: Pick<Window, "history" | "location"> = window) => {
  const address = addressWithoutResetLink(win.location.href);
  const url = new URL(win.location.href);
  if (address === `${url.pathname}${url.search}${url.hash}`) return;
  win.history.replaceState(win.history.state, "", address);
};

/** The email the sign-in form handed over in router state, else the `email` query parameter. */
export const emailFromNavigation = (state: unknown, queryEmail: string | null): string => {
  const fromState = (state as { email?: unknown } | null)?.email;
  if (typeof fromState === "string" && fromState) return fromState;
  return queryEmail ?? "";
};

/**
 * Removes the `email` parameter from the address bar and from this history
 * entry, so the address the forgot-password page was opened with does not keep
 * the email once the page has read it. Other parameters, the hash and the
 * router's own state for the entry are kept; an address without an email is
 * left alone.
 */
export const clearEmailFromAddressBar = (win: Pick<Window, "history" | "location"> = window) => {
  const url = new URL(win.location.href);
  if (!url.searchParams.has("email")) return;
  url.searchParams.delete("email");
  win.history.replaceState(win.history.state, "", `${url.pathname}${url.search}${url.hash}`);
};
