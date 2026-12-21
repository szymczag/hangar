/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * The project tab bar clips what does not fit, so the overflow button must
 * always keep its space inside the container. It used to force one tab onto a
 * phone-width bar, which pushed the overflow button out of view, and it did not
 * reserve the button's space when the only overflow was a user-hidden tab.
 */

import { describe, expect, it } from "vitest";
import { countFittingTabs } from "./use-responsive-tab-layout";

const base = { gap: 4, overflowButtonWidth: 40 };

describe("countFittingTabs", () => {
  it("shows every tab when all of them fit and none is hidden", () => {
    expect(
      countFittingTabs({
        ...base,
        itemWidths: [80, 80, 80],
        containerWidth: 248,
        visibleItemCount: 3,
        hiddenItemCount: 0,
      })
    ).toBe(3);
  });

  it("reserves the overflow button's space while tabs remain to overflow", () => {
    // 80 + 4 + 80 + overflow (40 + 4) = 208 fits; a third tab does not.
    expect(
      countFittingTabs({
        ...base,
        itemWidths: [80, 80, 80],
        containerWidth: 210,
        visibleItemCount: 3,
        hiddenItemCount: 0,
      })
    ).toBe(2);
  });

  it("reserves the overflow button's space when only user-hidden tabs overflow", () => {
    // All three tabs need 248; with the button for the hidden tab they need 292.
    expect(
      countFittingTabs({
        ...base,
        itemWidths: [80, 80, 80],
        containerWidth: 260,
        visibleItemCount: 3,
        hiddenItemCount: 1,
      })
    ).toBe(2);
  });

  it("shows no tab when not even one fits next to the overflow button", () => {
    expect(
      countFittingTabs({
        ...base,
        itemWidths: [80, 80, 80],
        containerWidth: 100,
        visibleItemCount: 3,
        hiddenItemCount: 0,
      })
    ).toBe(0);
  });

  it("skips tabs that are not measured", () => {
    expect(
      countFittingTabs({
        ...base,
        itemWidths: [80, null, 80],
        containerWidth: 300,
        visibleItemCount: 3,
        hiddenItemCount: 0,
      })
    ).toBe(2);
  });
});
