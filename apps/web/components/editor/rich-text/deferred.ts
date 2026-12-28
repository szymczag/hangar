/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { deferModule } from "@plane/blocks/deferred-module";

/** The rich text editor for a page that shows it only after a dialog opens (FORK.md row 328). */
export const deferredRichTextEditor = deferModule(() => import("./editor"));

/**
 * Loads the editor before anything shows it. Not without a connection: the browser remembers a failed
 * import until a reload, so the editor would stay away after the connection is back.
 */
export const loadEditorAhead = () => {
  if (navigator.onLine) void deferredRichTextEditor.load().catch(() => {});
};
