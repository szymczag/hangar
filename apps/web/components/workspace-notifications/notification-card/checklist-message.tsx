/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";

type TChecklistNotificationMessage = {
  event: "tasks_assigned" | "due_dates_changed";
  /** The number of tasks, as the API sends it. */
  count: string | undefined;
};

/** What one notification says about several tasks of a Workshop's checklist. */
export function ChecklistNotificationMessage({ event, count }: TChecklistNotificationMessage) {
  const { t } = useTranslation();
  return <>{t(`workshop_planner.notification.${event}`, { count: Number(count) })}</>;
}
