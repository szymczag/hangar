/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
// hooks
import { WorkItemsOutline } from "@makeplane/propel/icons";
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
// components
import { ActivitySentence, IssueActivityBlockComponent } from "./";

type TIssueTypeActivity = { activityId: string; ends: "top" | "bottom" | undefined };

export const IssueTypeActivity = observer(function IssueTypeActivity(props: TIssueTypeActivity) {
  const { activityId, ends } = props;
  // hooks
  const {
    activity: { getActivityById },
  } = useIssueDetail();

  const activity = getActivityById(activityId);

  if (!activity) return <></>;
  return (
    <IssueActivityBlockComponent
      icon={<WorkItemsOutline className="h-4 w-4 flex-shrink-0 text-secondary" />}
      activityId={activityId}
      ends={ends}
    >
      <ActivitySentence
        activityId={activityId}
        name={activity.new_value ? "type_set" : "type_removed"}
        components={{ value: <span className="font-medium text-primary">{activity.new_value}</span> }}
      />
    </IssueActivityBlockComponent>
  );
});
