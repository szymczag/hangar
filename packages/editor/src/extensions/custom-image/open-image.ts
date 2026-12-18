/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// The schemes an image's download or full-screen source may open: the asset routes, a stored web image, and an image
// the browser holds before upload.
const OPENABLE_IMAGE_PROTOCOLS: ReadonlySet<string> = new Set(["http:", "https:", "blob:"]);

/**
 * Opens an image source in a new tab, without an opener or a referrer, and only when it resolves (against the page)
 * to an allowlisted scheme; anything else opens nothing.
 */
export const openImageInNewTab = (src: string): void => {
  if (!src) return;
  let url: URL;
  try {
    url = new URL(src, window.location.href);
  } catch {
    return;
  }
  if (!OPENABLE_IMAGE_PROTOCOLS.has(url.protocol)) return;
  window.open(url.href, "_blank", "noopener,noreferrer");
};
