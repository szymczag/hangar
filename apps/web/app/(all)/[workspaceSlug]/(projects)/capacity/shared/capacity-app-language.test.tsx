/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { TZDate } from "@date-fns/tz";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  formatDate,
  formatDateTime,
  formatDayMonth,
  formatDayMonthYear,
  formatMonthYear,
  formatWeekdayDayMonth,
} from "./capacity-format.utils";
import { formatRange } from "./capacity-timeline.utils";
import { MonthStepper } from "./month-stepper";
import { toIntlLocale } from "./use-intl-locale";
import { WeekStepper } from "./week-stepper";

const i18n = vi.hoisted(() => ({ currentLocale: "en" }));
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({ t: (key: string) => key, currentLocale: i18n.currentLocale }),
}));

// Noon UTC on a Tuesday, so the date is the same in every zone used below.
const INSTANT = Date.UTC(2026, 11, 22, 12, 0);

beforeEach(() => {
  i18n.currentLocale = "en";
});

describe("capacity dates follow the app language", () => {
  it("formats calendar labels in Polish when the app language is pl", () => {
    const date = new TZDate(INSTANT, "Europe/Warsaw");
    expect(formatDayMonth(date, "pl")).toBe("22 gru");
    expect(formatDayMonthYear(date, "pl")).toBe("22 gru 2026");
    expect(formatMonthYear(date, "pl")).toBe("grudzień 2026");
    expect(formatWeekdayDayMonth(date, "pl")).toBe("wtorek, 22 grudnia");
    expect(formatDate(INSTANT, "pl")).toBe(new Intl.DateTimeFormat("pl").format(INSTANT));
    expect(formatDateTime(INSTANT, "pl")).toBe(new Intl.DateTimeFormat("pl").format(INSTANT));
  });

  it("keeps one cached formatter per locale, not one shared by all", () => {
    const date = new TZDate(INSTANT, "UTC");
    expect(formatMonthYear(date, "en")).toBe("December 2026");
    expect(formatMonthYear(date, "pl")).toBe("grudzień 2026");
    expect(formatMonthYear(date, "de")).toBe("Dezember 2026");
    expect(formatMonthYear(date, "en")).toBe("December 2026");
  });

  it("keeps the zone in the cache key alongside the locale", () => {
    // Late enough that Auckland is already on the next day.
    const late = Date.UTC(2026, 11, 21, 18, 0);
    expect(formatDayMonth(new TZDate(late, "Pacific/Auckland"), "pl")).toBe("22 gru");
    expect(formatDayMonth(new TZDate(late, "Pacific/Honolulu"), "pl")).toBe("21 gru");
  });

  it("formats time ranges in the app language", () => {
    const range = { start: "2026-12-22T08:00:00.000Z", end: "2026-12-22T13:30:00.000Z" };
    expect(formatRange(range, "en-US", "UTC")).toBe("08:00 AM–01:30 PM");
    expect(formatRange(range, "pl", "UTC")).toBe("08:00–13:30");
  });

  it("maps the app's Ukrainian code to the tag Intl knows", () => {
    expect(toIntlLocale("ua")).toBe("uk");
    expect(toIntlLocale("pl")).toBe("pl");
    expect(toIntlLocale(undefined)).toBeUndefined();
    expect(formatMonthYear(new TZDate(INSTANT, "UTC"), toIntlLocale("ua"))).toBe("грудень 2026 р.");
  });

  it("renders the week and month steppers in the app language", () => {
    i18n.currentLocale = "pl";
    const weekStart = new TZDate(2026, 11, 21, "Europe/Warsaw");
    const weekEnd = new TZDate(2026, 11, 28, "Europe/Warsaw");
    const week = renderToStaticMarkup(<WeekStepper weekStart={weekStart} weekEnd={weekEnd} onChange={() => {}} />);
    const month = renderToStaticMarkup(<MonthStepper monthStart={weekStart} onChange={() => {}} />);
    expect(week).toContain("21 gru –");
    expect(week).toContain("27 gru 2026");
    expect(month).toContain("grudzień 2026");
  });
});
