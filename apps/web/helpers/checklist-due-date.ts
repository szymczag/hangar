/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { TZDate } from "@date-fns/tz";
import { addDays, format } from "date-fns";

/**
 * When a checklist task will be due, for a preview before the server creates it.
 *
 * The same rule as `target_date_for` in the API's `workshop_checklist` service,
 * which decides; both are tested with the same cases. `timeZone` is the project's.
 * The times are those of the first session's start and the last session's end.
 */
export const checklistDueDate = (
  workshop: { startsAt: string; endsAt: string; timeZone: string },
  offsetDays: number,
  now: Date = new Date()
): { date: string; isPassed: boolean } => {
  const day = (time: number) => new TZDate(time, workshop.timeZone);
  const first = day(new Date(workshop.startsAt).getTime());
  // An end at midnight belongs to the day before.
  const last = day(new Date(workshop.endsAt).getTime() - 1);
  const [counted, lastDay, today] = [addDays(offsetDays > 0 ? last : first, offsetDays), last, day(now.getTime())].map(
    (value) => format(value, "yyyy-MM-dd")
  );
  const isPassed = counted < today && today <= lastDay;
  return { date: isPassed ? today : counted, isPassed };
};
