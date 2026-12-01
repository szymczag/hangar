/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// The reset link the API mails to app users: <web>/accounts/reset-password/
// ?uidb64=…&token=…&email=…. The page reads the uid and token once and uses
// them only as the path of the form's POST to the app reset endpoint. The same
// rules hold for space's reset page (apps/space/helpers/password-reset.ts).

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
