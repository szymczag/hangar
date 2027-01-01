/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
// plane imports
import { WorkItemsOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import { EInboxIssueSource } from "@plane/types";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
// local imports
import { ActivitySentence, IssueActivityBlockComponent } from "./";

type TIssueDefaultActivity = { activityId: string; ends: "top" | "bottom" | undefined };

export const IssueDefaultActivity = observer(function IssueDefaultActivity(props: TIssueDefaultActivity) {
  const { activityId, ends } = props;
  const { t } = useTranslation();
  // hooks
  const {
    activity: { getActivityById },
  } = useIssueDetail();

  const activity = getActivityById(activityId);

  if (!activity) return <></>;
  const source = activity.source_data?.source;
  const sourceName =
    source === EInboxIssueSource.EMAIL
      ? t("project_settings.features.intake.email.title")
      : t("project_settings.features.intake.form.title");

  return (
    <IssueActivityBlockComponent
      activityId={activityId}
      icon={<WorkItemsOutline width={14} height={14} className="text-secondary" aria-hidden="true" />}
      ends={ends}
    >
      {activity.verb !== "created" ? (
        <ActivitySentence activityId={activityId} name="deleted" />
      ) : source && source !== EInboxIssueSource.IN_APP ? (
        <ActivitySentence
          activityId={activityId}
          name="created_via"
          components={{ value: <span className="font-medium">{sourceName}</span> }}
        />
      ) : (
        <ActivitySentence activityId={activityId} name="created" />
      )}
    </IssueActivityBlockComponent>
  );
});
