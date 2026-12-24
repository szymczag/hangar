/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { TZDate } from "@date-fns/tz";
import { describe, expect, it } from "vitest";
import { formatDayMonth, formatDayMonthYear, formatMonthYear } from "./capacity-format.utils";

// Late enough in the day that Auckland and Honolulu are on different dates, so
// a label formatted in the runner's zone instead of the date's own would differ.
const INSTANT = Date.UTC(2026, 11, 21, 18, 0);
const ZONES = ["Pacific/Auckland", "Pacific/Honolulu", "UTC"];

describe("calendar labels", () => {
  it.each(ZONES)("match toLocaleDateString for a TZDate in %s", (zone) => {
    const date = new TZDate(INSTANT, zone);
    expect(formatDayMonth(date, undefined)).toBe(
      date.toLocaleDateString(undefined, { day: "numeric", month: "short" })
    );
    expect(formatDayMonthYear(date, undefined)).toBe(
      date.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })
    );
    expect(formatMonthYear(date, undefined)).toBe(
      date.toLocaleDateString(undefined, { month: "long", year: "numeric" })
    );
  });

  it("keep each zone's own date when the same instant is formatted in turn", () => {
    const auckland = new TZDate(INSTANT, "Pacific/Auckland");
    const honolulu = new TZDate(INSTANT, "Pacific/Honolulu");
    expect(formatDayMonth(auckland, undefined)).not.toBe(formatDayMonth(honolulu, undefined));
    expect(formatDayMonth(auckland, undefined)).toBe(
      auckland.toLocaleDateString(undefined, { day: "numeric", month: "short" })
    );
  });

  it("match toLocaleDateString for a plain Date", () => {
    const date = new Date(INSTANT);
    expect(formatDayMonth(date, undefined)).toBe(
      date.toLocaleDateString(undefined, { day: "numeric", month: "short" })
    );
    expect(formatMonthYear(date, undefined)).toBe(
      date.toLocaleDateString(undefined, { month: "long", year: "numeric" })
    );
  });
});
