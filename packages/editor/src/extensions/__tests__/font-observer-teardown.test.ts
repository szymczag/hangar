/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Logo } from "@plane/blocks/emoji-icon-picker";
import type { TLogoProps } from "@plane/types";

// The callout's logo calls `use-font-face-observer`, whose fontfaceobserver load polls `document`
// on a timer for 3 s and cannot be cancelled. The DOM project swaps the hook for a stub (see
// vitest.config.ts) so no poll outlives a test file and throws once happy-dom is torn down. This
// guards that swap: if it stops applying, mounting a logo schedules the poll again.

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ICON_LOGO = { in_use: "icon", icon: { name: "lightbulb", color: "#000000" } } as TLogoProps;

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = "";
});

describe("callout logo font check", () => {
  it("leaves no timer running once the logo is unmounted", async () => {
    const container = document.createElement("div");
    document.body.append(container);
    const root = createRoot(container);

    await act(async () => root.render(createElement(Logo, { logo: ICON_LOGO, type: "material" })));
    await act(async () => root.unmount());

    const wait = globalThis.setTimeout;
    const setTimeoutSpy = vi.spyOn(globalThis, "setTimeout");
    // fontfaceobserver's fallback loop re-arms every 50 ms; wait out several of its ticks.
    await new Promise<void>((resolve) => wait(resolve, 200));

    expect(setTimeoutSpy).not.toHaveBeenCalled();
  });
});
