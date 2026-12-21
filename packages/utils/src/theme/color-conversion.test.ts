/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { oklchToCSS, rgbToHex } from "./color-conversion";

describe("oklchToCSS", () => {
  const color = { l: 0.5, c: 0.1, h: 250 };

  it("omits the alpha channel when no alpha is given", () => {
    expect(oklchToCSS(color)).toBe("oklch(0.5000 0.1000 250.00)");
  });

  it("keeps an alpha of 0 as fully transparent", () => {
    expect(oklchToCSS(color, 0)).toBe("oklch(0.5000 0.1000 250.00 / 0.00%)");
  });

  it("writes a non-zero alpha as a percentage", () => {
    expect(oklchToCSS(color, 40)).toBe("oklch(0.5000 0.1000 250.00 / 40.00%)");
  });
});

describe("rgbToHex", () => {
  it("pads, rounds and clamps each channel", () => {
    expect(rgbToHex({ r: 5, g: 127.6, b: 300 })).toBe("#0580ff");
    expect(rgbToHex({ r: -4, g: 0, b: 255 })).toBe("#0000ff");
  });
});
