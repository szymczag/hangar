// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { afterEach, expect, it, vi } from "vitest";
import { deferredRichTextEditor, loadEditorAhead } from "./deferred";

afterEach(() => {
  vi.restoreAllMocks();
});

it("does not load the editor ahead without a connection, which the browser would remember as a failure", () => {
  const load = vi.spyOn(deferredRichTextEditor, "load").mockRejectedValue(new Error("offline"));
  const onLine = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
  loadEditorAhead();
  expect(load).not.toHaveBeenCalled();

  onLine.mockReturnValue(true);
  loadEditorAhead();
  expect(load).toHaveBeenCalledTimes(1);
});
