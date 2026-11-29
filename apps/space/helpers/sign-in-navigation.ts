/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// The sign-in page may be framed by this instance only (its frame-ancestors
// is 'self' whatever HANGAR_SPACE_FRAME_ANCESTORS allows for a board), so a
// board embedded by another site must not navigate its own frame there: the
// browser would refuse to render it. When the board is framed, sign-in opens
// in a new top-level browsing context instead, with no opener and no referrer,
// so the new page and the embedding page cannot reach each other.

export const SIGN_IN_WINDOW_TARGET = "_blank";
export const SIGN_IN_WINDOW_FEATURES = "noopener,noreferrer";

type SignInNavigation = {
  /** The router path of the sign-in page, for navigation inside the app. */
  path: string;
  /** The same page as a URL the browser resolves (base path included). */
  href: string;
  framed: boolean;
  push: (path: string) => void;
  open: (url: string, target: string, features: string) => unknown;
};

export const navigateToSignIn = ({ path, href, framed, push, open }: SignInNavigation) => {
  if (framed) open(href, SIGN_IN_WINDOW_TARGET, SIGN_IN_WINDOW_FEATURES);
  else push(path);
};
