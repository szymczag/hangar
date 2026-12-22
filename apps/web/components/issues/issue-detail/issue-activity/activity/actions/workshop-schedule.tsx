/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import { CalendarOutline } from "@makeplane/propel/icons";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
// Hangar extension
import { WorkshopScheduleActivityMessage } from "@/components/issues/issue-detail-widgets/workshop-sessions/activity-message";
// components
import { IssueActivityBlockComponent } from "./";

type TIssueWorkshopScheduleActivity = { activityId: string; ends: "top" | "bottom" | undefined };

export const IssueWorkshopScheduleActivity = observer(function IssueWorkshopScheduleActivity(
  props: TIssueWorkshopScheduleActivity
) {
  const { activityId, ends } = props;
  // hooks
  const {
    activity: { getActivityById },
  } = useIssueDetail();

  const activity = getActivityById(activityId);

  if (!activity) return <></>;
  return (
    <IssueActivityBlockComponent
      icon={<CalendarOutline width={14} height={14} className="text-secondary" aria-hidden="true" />}
      activityId={activityId}
      ends={ends}
    >
      <WorkshopScheduleActivityMessage
        verb={activity.verb}
        oldValue={activity.old_value}
        newValue={activity.new_value}
      />
    </IssueActivityBlockComponent>
  );
});
