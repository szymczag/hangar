/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import type { TTrainerCapacity } from "@/services/capacity.service";
import { trainerDayMetrics } from "./capacity-ledger.utils";

const at = (day: number, hour: number) => new Date(Date.UTC(2026, 11, day, hour)).toISOString();
const dayStart = new Date(at(22, 0));
const dayEnd = new Date(at(23, 0));

const trainer = (overrides: Partial<TTrainerCapacity>): TTrainerCapacity => ({
  trainer_id: "t",
  display_name: "T",
  timezone: "UTC",
  connection_status: "connected",
  availability_status: "fresh",
  working_minutes: 0,
  google_busy_minutes: 0,
  workshop_minutes: 0,
  hold_minutes: 0,
  unavailable_minutes: 0,
  available_minutes: 0,
  intervals: [],
  conflicts: [],
  ...overrides,
});

describe("trainerDayMetrics", () => {
  it("adds up each kind of time within the day and leaves the rest free", () => {
    const metrics = trainerDayMetrics(
      trainer({
        intervals: [
          { start: at(22, 8), end: at(22, 16), kind: "working" },
          { start: at(22, 10), end: at(22, 11), kind: "google_busy" },
          { start: at(22, 13), end: at(22, 14), kind: "workshop" },
          { start: at(22, 14), end: at(22, 15), kind: "workshop_hold" },
        ],
      }),
      dayStart,
      dayEnd
    );
    expect(metrics).toMatchObject({
      freeMinutes: 300,
      workingMinutes: 480,
      googleBusyMinutes: 60,
      workshopMinutes: 60,
      holdMinutes: 60,
    });
    expect(metrics.free).toEqual([
      { start: at(22, 8), end: at(22, 10) },
      { start: at(22, 11), end: at(22, 13) },
      { start: at(22, 15), end: at(22, 16) },
    ]);
  });

  it("clips intervals and conflicts to the day", () => {
    const metrics = trainerDayMetrics(
      trainer({
        intervals: [{ start: at(21, 20), end: at(22, 2), kind: "working" }],
        conflicts: [
          { start: at(22, 1), end: at(22, 2), kind: "overlap" },
          { start: at(23, 9), end: at(23, 10), kind: "overlap" },
        ],
      }),
      dayStart,
      dayEnd
    );
    expect(metrics.workingMinutes).toBe(120);
    expect(metrics.conflicts).toHaveLength(1);
  });

  it("has nothing free for a trainer with no booking hours", () => {
    const metrics = trainerDayMetrics(trainer({}), dayStart, dayEnd);
    expect(metrics.free).toEqual([]);
    expect(metrics.freeMinutes).toBe(0);
    expect(metrics.conflicts).toEqual([]);
  });
});
