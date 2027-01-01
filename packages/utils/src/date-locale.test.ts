/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { autorun } from "mobx";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { formatWeekday, getCalendarLocaleProps, localizeDateRange, setDateLocale, toIntlLocale } from "./date-locale";
import {
  calculateTimeAgo,
  calculateTimeAgoShort,
  formatDateRange,
  renderFormattedDate,
  renderFormattedDateTime,
  renderFormattedDateWithoutYear,
  renderFormattedPayloadDate,
  renderFormattedTime,
} from "./datetime";

const NOW = new Date(2027, 0, 20, 15, 5);
const SECOND = 1000;
const MINUTE = 60 * SECOND;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;
const before = (ms: number) => new Date(NOW.getTime() - ms);

beforeEach(() => vi.useFakeTimers({ now: NOW }));
afterEach(() => {
  setDateLocale("en");
  vi.useRealTimers();
});

describe("dates in English stay as they were", () => {
  it.each([
    [undefined, "Jan 01, 2027"],
    ["MMM", "Jan"],
    ["MMM, yyyy", "Jan, 2027"],
    ["MMM d, yyyy h:mma", "Jan 1, 2027 3:05PM"],
    ["EEEE, MMM d", "Friday, Jan 1"],
    ["d MMMM, yyyy", "1 January, 2027"],
  ])("token %s gives %s", (token, expected) => {
    expect(renderFormattedDate(new Date(2027, 0, 1, 15, 5), token)).toBe(expected);
  });

  it("covers the other helpers", () => {
    expect(renderFormattedDateWithoutYear("2027-01-01")).toBe("Jan 01");
    expect(renderFormattedTime(NOW, "12-hour")).toBe("03:05 PM");
    expect(renderFormattedDateTime(NOW)).toBe("Jan 20, 2027 at 15:05");
    expect(formatDateRange(new Date(2027, 0, 24), new Date(2027, 0, 28))).toBe("Jan 24 - 28, 2027");
    expect(formatDateRange(new Date(2027, 0, 24), new Date(2027, 1, 6))).toBe("Jan 24 - Feb 06, 2027");
    expect(formatDateRange(new Date(2026, 11, 24), new Date(2027, 1, 6))).toBe("Dec 24, 2026 - Feb 06, 2027");
    expect(formatWeekday(0, "EEE")).toBe("Sun");
    expect(localizeDateRange(NOW, NOW, "MMM yyyy")).toBeUndefined();
    expect(getCalendarLocaleProps()).toBeUndefined();
  });

  it("covers relative times", () => {
    expect(calculateTimeAgo(before(5 * SECOND))).toBe("less than a minute ago");
    expect(calculateTimeAgo(before(5 * HOUR))).toBe("about 5 hours ago");
    expect(calculateTimeAgo(before(3 * DAY))).toBe("3 days ago");
    expect(calculateTimeAgoShort(before(5 * SECOND))).toBe("5s ago");
    expect(calculateTimeAgoShort(before(70 * DAY))).toBe("2mo ago");
  });
});

describe("dates follow the app language", () => {
  it("puts a Polish date in Polish order", () => {
    setDateLocale("pl");
    expect(renderFormattedDate("2027-01-01")).toBe("1 sty 2027");
    expect(renderFormattedDateWithoutYear("2027-01-01")).toBe("1 sty");
    expect(renderFormattedDate("2027-01-01", "MMMM yyyy")).toBe("styczeń 2027");
    expect(renderFormattedDate("2027-01-01", "d MMMM, yyyy")).toBe("1 stycznia 2027");
    expect(renderFormattedDate(new Date(2027, 0, 1, 15, 5), "MMM d, yyyy h:mma")).toBe("1 sty 2027, 15:05");
    expect(renderFormattedDateTime(NOW)).toBe("20 sty 2027, 15:05");
    expect(formatDateRange(new Date(2027, 0, 24), new Date(2027, 0, 28))).toBe("24–28 sty 2027");
    expect(formatDateRange(new Date(2027, 0, 24), null)).toBe("24 sty 2027");
    expect(formatWeekday(1, "EEEE")).toBe("poniedziałek");
  });

  it("knows the app's own code for Ukrainian", () => {
    expect(toIntlLocale("ua")).toBe("uk");
    setDateLocale("ua");
    expect(renderFormattedDate("2027-01-01")).toBe("1 січ. 2027 р.");
    expect(calculateTimeAgo(before(5 * DAY))).toBe("5 днів тому");
  });

  it("puts the year first in Japanese", () => {
    setDateLocale("ja");
    expect(renderFormattedDate("2027-01-01")).toBe("2027年1月1日");
    expect(renderFormattedTime(NOW, "12-hour")).toBe("午後03:05");
    expect(calculateTimeAgo(before(2 * DAY))).toBe("2 日前");
  });

  it.each([
    [5 * SECOND, "teraz"],
    [MINUTE, "1 minutę temu"],
    [5 * MINUTE, "5 minut temu"],
    [22 * MINUTE, "22 minuty temu"],
    [DAY, "1 dzień temu"],
    [2 * DAY, "2 dni temu"],
    [5 * DAY, "5 dni temu"],
    [40 * DAY, "1 miesiąc temu"],
    [800 * DAY, "2 lata temu"],
    [-3 * DAY, "za 3 dni"],
  ])("says how long ago %i ms was in Polish: %s", (ms, expected) => {
    setDateLocale("pl");
    expect(calculateTimeAgo(before(ms))).toBe(expected);
  });

  it("shortens relative times in Polish", () => {
    setDateLocale("pl");
    expect(calculateTimeAgoShort(before(5 * MINUTE))).toBe("5 min temu");
    expect(calculateTimeAgoShort(before(3 * DAY))).toBe("3 dni temu");
  });

  it("tells observers, which may show no other text", () => {
    const seen: (string | undefined)[] = [];
    const stop = autorun(() => seen.push(renderFormattedDate("2027-01-01")));
    setDateLocale("pl");
    stop();
    expect(seen).toEqual(["Jan 01, 2027", "1 sty 2027"]);
  });
});

describe.each(["en", "pl", "ua", "ja"])("data and missing values in %s", (language) => {
  beforeEach(() => setDateLocale(language));

  it("keeps payload and numeric formats", () => {
    expect(renderFormattedPayloadDate(new Date(2027, 0, 1))).toBe("2027-01-01");
    expect(renderFormattedDate("2027-01-01", "yyyy-MM-dd")).toBe("2027-01-01");
    expect(renderFormattedDate("2027-01-01", "dd/MM/yyyy")).toBe("01/01/2027");
    expect(renderFormattedTime(NOW)).toBe("15:05");
  });

  it("gives nothing for an empty or invalid date", () => {
    expect(renderFormattedDate(null)).toBeUndefined();
    expect(renderFormattedDate("")).toBeUndefined();
    expect(renderFormattedDate("not a date")).toBeUndefined();
    expect(renderFormattedDateWithoutYear("not a date")).toBe("");
    expect(renderFormattedTime("not a date", "12-hour")).toBe("");
    expect(calculateTimeAgo(null)).toBe("");
    expect(calculateTimeAgoShort("")).toBe("");
    expect(formatDateRange(null, undefined)).toBe("");
  });
});
