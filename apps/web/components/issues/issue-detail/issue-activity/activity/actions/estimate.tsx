/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import { EstimateOutline } from "@makeplane/propel/icons";
// plane imports
import { convertMinutesToHoursMinutesString } from "@plane/utils";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
// components
import { ActivitySentence, IssueActivityBlockComponent } from "./";

type TIssueEstimateActivity = { activityId: string; showIssue?: boolean; ends: "top" | "bottom" | undefined };

export const IssueEstimateActivity = observer(function IssueEstimateActivity(props: TIssueEstimateActivity) {
  const { activityId, showIssue = true, ends } = props;
  // hooks
  const {
    activity: { getActivityById },
  } = useIssueDetail();

  const activity = getActivityById(activityId);

  if (!activity) return <></>;

  const value = activity.new_value || activity.old_value;
  const label =
    value && activity.field === "estimate_time" ? convertMinutesToHoursMinutesString(Number(value)).trim() : value;
  const removedSentence = label && !showIssue ? "estimate_value_removed" : "estimate_removed";
  const sentence = activity.new_value ? "estimate_set" : removedSentence;

  return (
    <IssueActivityBlockComponent
      icon={<EstimateOutline className="h-3.5 w-3.5 text-secondary" aria-hidden="true" />}
      activityId={activityId}
      ends={ends}
    >
      <ActivitySentence
        activityId={activityId}
        name={sentence}
        showIssue={showIssue}
        components={{ value: <>{label}</> }}
      />
    </IssueActivityBlockComponent>
  );
});
