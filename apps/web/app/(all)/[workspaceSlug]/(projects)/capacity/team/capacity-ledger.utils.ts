/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TTrainerCapacity } from "@/services/capacity.service";
import { availableRanges, clippedRanges, intervalPosition, rangeMinutes } from "../shared/capacity-timeline.utils";

/** One trainer's free ranges, booked minutes and conflicts within a day. */
export function trainerDayMetrics(trainer: TTrainerCapacity, dayStart: Date, dayEnd: Date) {
  const free = availableRanges(trainer.intervals, dayStart, dayEnd);
  const rangesFor = (kind: "working" | "google_busy" | "workshop" | "workshop_hold") =>
    clippedRanges(
      trainer.intervals.filter((interval) => interval.kind === kind),
      dayStart,
      dayEnd
    );
  const conflicts = trainer.conflicts.filter((conflict) => intervalPosition(conflict, dayStart, dayEnd));
  return {
    free,
    freeMinutes: rangeMinutes(free),
    workingMinutes: rangeMinutes(rangesFor("working")),
    googleBusyMinutes: rangeMinutes(rangesFor("google_busy")),
    workshopMinutes: rangeMinutes(rangesFor("workshop")),
    holdMinutes: rangeMinutes(rangesFor("workshop_hold")),
    conflicts,
  };
}
