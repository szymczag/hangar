/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import useSWR from "swr";
import { CalendarOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import { SidebarPropertyListItem } from "@/components/common/layout/sidebar/property-list-item";
import { useViewerTimezone } from "@/app/(all)/[workspaceSlug]/(projects)/capacity/shared/viewer-timezone";
import { useIntlLocale } from "@/app/(all)/[workspaceSlug]/(projects)/capacity/shared/use-intl-locale";
import { useIssueTypes } from "@/plane-web/hooks/use-issue-types";
import { CapacityService, type TWorkshopSchedule } from "@/services/capacity.service";
import {
  instantFromLocalValue,
  toEditableSessions,
  WORKSHOP_SESSIONS_ANCHOR,
  workshopScheduleKey,
} from "@/components/issues/issue-detail-widgets/workshop-sessions";

const capacityService = new CapacityService();

type Props = {
  workspaceSlug: string;
  projectId: string;
  issueId: string;
  issueTypeId: string | null;
  assigneeIds: string[];
};

/**
 * What the properties panel says about a workshop's sessions.
 *
 * The editor used to live here, and could not: seven stacked label/value rows
 * per session, in a panel `md:w-1/4` wide whose label gutter is a fixed 120px,
 * against `datetime-local` inputs the browser refuses to shrink. It now sits in
 * the work item body with the other widgets, and this is the summary that points
 * at it -- which is what every peer property does, a short value with the real
 * editing surface somewhere it fits.
 *
 * The summary wraps rather than truncates: at 1440px the value column is too
 * narrow for "3 sessions · Jan 16 – Jan 18", and an ellipsis hid the end date.
 * The date span never breaks inside itself, so the line breaks after the "·".
 *
 * The SWR key is shared with the section, so this reads the same cache entry and
 * updates the moment a save revalidates it.
 */
export function WorkshopScheduleProperty({ workspaceSlug, projectId, issueId, issueTypeId, assigneeIds }: Props) {
  const { t } = useTranslation();
  const { getTypeById } = useIssueTypes(workspaceSlug, projectId);
  const isWorkshop = getTypeById(issueTypeId)?.system_key === "workshop";
  const timeZone = useViewerTimezone();
  const locale = useIntlLocale();

  const { data } = useSWR<TWorkshopSchedule | null>(
    isWorkshop ? workshopScheduleKey(workspaceSlug, projectId, issueId) : null,
    () => capacityService.getWorkshopSchedule(workspaceSlug, projectId, issueId)
  );

  if (!isWorkshop) return null;

  const sessions = toEditableSessions(data, assigneeIds, timeZone).filter(
    (session) => session.starts_at && session.ends_at
  );
  const instant = (value: string) => instantFromLocalValue(value, timeZone)?.getTime() ?? Number.NaN;
  const starts = sessions.map((session) => instant(session.starts_at));
  const ends = sessions.map((session) => instant(session.ends_at));

  const span =
    starts.length > 0
      ? `${new Date(Math.min(...starts)).toLocaleDateString(locale, {
          day: "numeric",
          month: "short",
          timeZone,
        })} – ${new Date(Math.max(...ends)).toLocaleDateString(locale, { day: "numeric", month: "short", timeZone })}`
      : null;

  return (
    <SidebarPropertyListItem icon={CalendarOutline} label={t("workshop_planner.schedule_property.label")}>
      <button
        type="button"
        onClick={() =>
          document.getElementById(WORKSHOP_SESSIONS_ANCHOR)?.scrollIntoView({ behavior: "smooth", block: "center" })
        }
        className="w-full px-2 text-left text-body-xs-regular whitespace-normal text-secondary hover:text-primary"
      >
        {sessions.length
          ? t("workshop_planner.schedule_property.sessions", { count: sessions.length })
          : t("workshop_planner.schedule_property.not_scheduled")}
        {span ? (
          <>
            {" · "}
            <span className="whitespace-nowrap">{span}</span>
          </>
        ) : null}
      </button>
    </SidebarPropertyListItem>
  );
}
