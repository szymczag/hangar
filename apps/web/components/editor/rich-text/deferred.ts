/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { deferModule } from "@plane/blocks/deferred-module";

/** The rich text editor for a page that shows it only after a dialog opens (FORK.md row 328). */
export const deferredRichTextEditor = deferModule(() => import("./editor"));
