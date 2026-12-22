/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";

/** The activity field a Workshop's sessions are recorded under. */
export const WORKSHOP_SCHEDULE_ACTIVITY_FIELD = "workshop_schedule";

type TWorkshopScheduleActivityMessage = {
  /** The activity row's verb: "created", "updated" or "deleted". */
  verb: string;
  /** The sessions before the change, already formatted by the server in the workshop's zone. */
  oldValue: string | null | undefined;
  /** The sessions after the change, formatted the same way. */
  newValue: string | null | undefined;
};

/**
 * What a Workshop schedule activity row says: "scheduled the workshop: …",
 * "rescheduled the workshop from … to …" or "removed the workshop schedule (…)".
 *
 * One wording for every feed that prints these rows -- the work item's own
 * activity and a user's profile activity.
 */
export function WorkshopScheduleActivityMessage({ verb, oldValue, newValue }: TWorkshopScheduleActivityMessage) {
  const { t } = useTranslation();
  if (verb === "created") return <>{t("workshop_planner.activity.scheduled", { sessions: newValue ?? "" })}</>;
  if (verb === "deleted") return <>{t("workshop_planner.activity.unscheduled", { sessions: oldValue ?? "" })}</>;
  return <>{t("workshop_planner.activity.rescheduled", { from: oldValue ?? "", to: newValue ?? "" })}</>;
}
