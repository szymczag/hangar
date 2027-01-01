/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";
import { observer } from "mobx-react";
import { ChatOutline } from "@makeplane/propel/icons";
// hooks
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
// components
import { ActivitySentence, IssueActivityBlockComponent } from "./";

function ActivityUrl({ href, children }: { href: string | undefined; children?: ReactNode }) {
  return (
    <a
      href={`${href}`}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
    >
      {children}
    </a>
  );
}

type TIssueLinkActivity = { activityId: string; showIssue?: boolean; ends: "top" | "bottom" | undefined };

export const IssueLinkActivity = observer(function IssueLinkActivity(props: TIssueLinkActivity) {
  const { activityId, showIssue = false, ends } = props;
  // hooks
  const {
    activity: { getActivityById },
  } = useIssueDetail();

  const activity = getActivityById(activityId);

  if (!activity) return <></>;
  return (
    <IssueActivityBlockComponent
      icon={<ChatOutline width={14} height={14} className="text-secondary" aria-hidden="true" />}
      activityId={activityId}
      ends={ends}
    >
      <ActivitySentence
        activityId={activityId}
        name={
          activity.verb === "created" ? "link_added" : activity.verb === "updated" ? "link_updated" : "link_removed"
        }
        showIssue={showIssue}
        components={{
          url: <ActivityUrl href={activity.verb === "created" ? activity.new_value : activity.old_value} />,
        }}
      />
    </IssueActivityBlockComponent>
  );
});
