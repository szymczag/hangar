/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
// hooks
import { ModuleOutline } from "@makeplane/propel/icons";
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
// components
import { ActivitySentence, IssueActivityBlockComponent } from "./";
// icons

type TIssueModuleActivity = { activityId: string; ends: "top" | "bottom" | undefined };

export const IssueModuleActivity = observer(function IssueModuleActivity(props: TIssueModuleActivity) {
  const { activityId, ends } = props;
  // hooks
  const {
    activity: { getActivityById },
  } = useIssueDetail();

  const activity = getActivityById(activityId);

  if (!activity) return <></>;

  const isRemoved = activity.verb !== "created" && activity.verb !== "updated";
  return (
    <IssueActivityBlockComponent
      icon={<ModuleOutline className="h-4 w-4 flex-shrink-0 text-secondary" />}
      activityId={activityId}
      ends={ends}
    >
      <ActivitySentence
        activityId={activityId}
        name={isRemoved ? "module_removed" : activity.verb === "created" ? "module_added" : "module_set"}
        components={{
          value: (
            <a
              href={`/${activity.workspace_detail?.slug}/projects/${activity.project}/modules/${isRemoved ? activity.old_identifier : activity.new_identifier}`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 truncate font-medium text-primary hover:underline"
            >
              <span className="truncate">{isRemoved ? activity.old_value : activity.new_value}</span>
            </a>
          ),
        }}
      />
    </IssueActivityBlockComponent>
  );
});
