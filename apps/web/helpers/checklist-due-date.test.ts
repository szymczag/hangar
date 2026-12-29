/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import { checklistDueDate } from "./checklist-due-date";

const timeZone = "Europe/Warsaw";
const EARLY = "2026-01-01T00:00:00Z";
// 10 to 12 May 2026.
const threeDays = { startsAt: "2026-05-10T07:00:00Z", endsAt: "2026-05-12T15:00:00Z", timeZone };
const due = (workshop: typeof threeDays, offset: number, now = EARLY) =>
  checklistDueDate(workshop, offset, new Date(now));

// The cases of the API's test_workshop_checklist.py.
describe("checklistDueDate", () => {
  it("counts before and on the day from the first day, after from the last", () => {
    expect([-7, 0, 1].map((offset) => due(threeDays, offset).date)).toEqual(["2026-05-03", "2026-05-10", "2026-05-13"]);
  });

  it("counts days in the project's time zone", () => {
    const night = { startsAt: "2026-10-15T23:30:00Z", endsAt: "2026-10-16T02:00:00Z" };
    expect(due({ ...night, timeZone }, 0).date).toBe("2026-10-16");
    expect(due({ ...night, timeZone: "UTC" }, 0).date).toBe("2026-10-15");
  });

  it("gives a session that ends at midnight to the day before", () => {
    expect(due({ ...threeDays, endsAt: "2026-05-12T22:00:00Z" }, 1).date).toBe("2026-05-13");
    expect(due({ ...threeDays, endsAt: "2026-05-12T22:01:00Z" }, 1).date).toBe("2026-05-14");
  });

  it("counts calendar days across a change of the clock", () => {
    const november = { startsAt: "2026-11-01T09:00:00Z", endsAt: "2026-11-01T11:00:00Z", timeZone };
    expect(due(november, -7).date).toBe("2026-10-25");
    expect(due(november, -8).date).toBe("2026-10-24");
  });

  it.each([
    ["2026-05-03T10:00:00Z", "2026-05-03", false],
    ["2026-05-04T10:00:00Z", "2026-05-04", true],
    ["2026-05-11T10:00:00Z", "2026-05-11", true],
    ["2026-05-12T21:59:00Z", "2026-05-12", true], // still the last day in Warsaw
    ["2026-05-12T22:00:00Z", "2026-05-03", false],
    ["2026-05-13T10:00:00Z", "2026-05-03", false],
  ])("makes a passed day today until the workshop is over (%s)", (now, date, isPassed) => {
    expect(due(threeDays, -7, now)).toEqual({ date, isPassed });
  });
});
