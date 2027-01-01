/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";
import { observer } from "mobx-react";
// plane imports
import { Trans } from "@plane/i18n";
import type { TNotification } from "@plane/types";
import {
  cn,
  convertMinutesToHoursMinutesString,
  renderFormattedDate,
  sanitizeCommentForNotification,
  stripAndTruncateHTML,
} from "@plane/utils";
// components
import { ChecklistNotificationMessage } from "@/components/workspace-notifications/notification-card/checklist-message";
import { PriorityName } from "@/components/core/priority-name";
import { getIntakeSentence } from "@/components/issues/issue-detail/issue-activity/activity/actions/helpers/activity";
import { LiteTextEditor } from "@/components/editor/lite-text";
import {
  ADDITIONAL_NOTIFICATION_CONTENT_MAP,
  renderAdditionalAction,
  renderAdditionalValue,
  shouldShowConnector,
} from "../../notification-card/content";

// Types
export type TNotificationFieldData = {
  field: string | undefined;
  newValue: string | undefined;
  oldValue: string | undefined;
  verb: string | undefined;
};

export type TNotificationContentDetails = {
  /** The whole sentence, as a key in `activity_feed.notification`. `action` and `showConnector` are then unused. */
  sentence?: string;
  action?: ReactNode;
  value?: ReactNode;
  showConnector?: boolean;
};

export type TNotificationContentHandler = (data: TNotificationFieldData) => TNotificationContentDetails | null;

export type TNotificationContentMap = {
  [key: string]: TNotificationContentHandler;
};

// Fork (see FORK.md): a cleared estimate names the value it had. The API writes a missing value as "None".
const getEstimateContent: TNotificationContentHandler = ({ field, newValue, oldValue, verb }) => {
  const isRemoved = verb === "removed";
  const value = isRemoved ? oldValue : newValue;
  if (!value || value === "None") return { sentence: "estimate_cleared" };
  return {
    sentence: `${field}_${isRemoved ? "removed" : "set"}`,
    value: field === "estimate_time" ? convertMinutesToHoursMinutesString(Number(value)).trim() : value,
  };
};

// Fields that name one value, which is empty once it is removed.
const getChangeContent =
  (
    added: string,
    removed: string,
    render = (value: string | undefined): ReactNode => value
  ): TNotificationContentHandler =>
  ({ newValue, oldValue }) =>
    newValue !== "" ? { sentence: added, value: render(newValue) } : { sentence: removed, value: render(oldValue) };

// Fields whose row tells what happened by its verb.
const getVerbContent =
  (name: string): TNotificationContentHandler =>
  ({ newValue, verb }) => ({
    sentence: `${name}_${verb === "created" ? "added" : verb === "deleted" ? "removed" : "updated"}`,
    value: newValue,
  });

// A relation is added by an "updated" row.
const getRelationContent =
  (name: string): TNotificationContentHandler =>
  ({ newValue, verb }) => ({ sentence: `${name}_${verb === "deleted" ? "removed" : "added"}`, value: newValue });

// Base notification content map for core fields
export const BASE_NOTIFICATION_CONTENT_MAP: TNotificationContentMap = {
  // Like other relations, added by an "updated" row. Names the other work item, also once removed.
  duplicate: ({ newValue, oldValue, verb }) =>
    verb === "deleted"
      ? { sentence: "duplicate_removed", value: oldValue }
      : { sentence: "duplicate_added", value: newValue },
  assignees: getChangeContent("assignee_added", "assignee_removed"),
  start_date: getChangeContent("start_date_set", "start_date_removed", renderFormattedDate),
  target_date: getChangeContent("due_date_set", "due_date_removed", renderFormattedDate),
  labels: getChangeContent("label_added", "label_removed"),
  parent: getChangeContent("parent_set", "parent_removed"),
  relates_to: getRelationContent("relates_to"),
  blocking: getRelationContent("blocking"),
  blocked_by: getRelationContent("blocked_by"),
  comment: ({ newValue, verb }, renderCommentBox?: boolean) =>
    verb === "deleted"
      ? { sentence: "comment_removed" }
      : { sentence: "comment_added", value: renderCommentBox ? null : sanitizeCommentForNotification(newValue) },
  archived_at: ({ newValue }) => ({ sentence: newValue === "restore" ? "restored" : "archived" }),
  None: () => ({ sentence: "created_assigned" }),
  // The card of a deleted attachment shows the name only
  attachment: ({ verb }) => (verb === "deleted" ? { action: null } : { sentence: "attachment_added" }),
  description: ({ newValue, verb }) => {
    const value = stripAndTruncateHTML(newValue || "", 55);
    // Fork (see FORK.md): a mention in a new work item
    if (verb === "created") return { sentence: value ? "created_with_description" : "created", value };
    return { sentence: value ? "description_set" : "description_updated", value };
  },
  name: ({ newValue }) => ({ sentence: "name_set", value: newValue }),
  state: ({ newValue }) => ({ sentence: "state_set", value: newValue }),
  priority: ({ newValue }) => ({ sentence: "priority_set", value: <PriorityName value={newValue ?? ""} /> }),
  type: ({ newValue, verb }) => ({ sentence: verb === "removed" ? "type_removed" : "type_set", value: newValue }),
  link: getVerbContent("link"),
  worklog: getVerbContent("worklog"),
  workshop_schedule: getVerbContent("workshop"),
  intake: ({ verb }) => ({ sentence: getIntakeSentence(verb) }),
  estimate_point: getEstimateContent,
  estimate_points: getEstimateContent,
  estimate_categories: getEstimateContent,
  estimate_time: getEstimateContent,
  // Fork (see FORK.md): one notification for all the checklist tasks a person got, or whose due date a move changed.
  checklist_tasks_assigned: ({ newValue }) => ({
    action: null,
    value: <ChecklistNotificationMessage event="tasks_assigned" count={newValue} />,
    showConnector: false,
  }),
  checklist_due_dates: ({ newValue }) => ({
    action: null,
    value: <ChecklistNotificationMessage event="due_dates_changed" count={newValue} />,
    showConnector: false,
  }),
};

// Helper to get content details from maps
const getNotificationContentDetails = (
  fieldData: TNotificationFieldData,
  renderCommentBox?: boolean
): TNotificationContentDetails | null => {
  const { field } = fieldData;
  if (!field) return null;

  // Check base map first
  const baseHandler = BASE_NOTIFICATION_CONTENT_MAP[field];
  if (baseHandler) {
    // Special case for comment field that needs renderCommentBox
    if (field === "comment") {
      return (baseHandler as (data: TNotificationFieldData, renderCommentBox?: boolean) => TNotificationContentDetails)(
        fieldData,
        renderCommentBox
      );
    }
    return baseHandler(fieldData);
  }

  // Check additional map from plane-web (EE extensions)
  const additionalHandler = ADDITIONAL_NOTIFICATION_CONTENT_MAP[field];
  if (additionalHandler) {
    return additionalHandler(fieldData);
  }

  return null;
};

export const NotificationContent = observer(function NotificationContent({
  notification,
  workspaceId,
  workspaceSlug,
  projectId,
  renderCommentBox = false,
  isUnread = false,
}: {
  notification: TNotification;
  workspaceId: string;
  workspaceSlug: string;
  projectId: string;
  renderCommentBox?: boolean;
  isUnread?: boolean;
}) {
  const { data, triggered_by_details: triggeredBy } = notification;
  const emphasisClassName = isUnread ? "font-semibold" : "font-medium";
  const notificationField = data?.issue_activity.field;
  const newValue = data?.issue_activity.new_value;
  const oldValue = data?.issue_activity.old_value;
  const verb = data?.issue_activity.verb;

  const fieldData: TNotificationFieldData = {
    field: notificationField,
    newValue,
    oldValue,
    verb,
  };

  const renderTriggerName = () => (
    <span className={cn("text-primary", emphasisClassName)}>
      {triggeredBy?.is_bot ? triggeredBy.first_name : triggeredBy?.display_name}{" "}
    </span>
  );

  const renderComment = () => (
    <div className="origin-left scale-75">
      <LiteTextEditor
        editable={false}
        id=""
        initialValue={newValue ?? ""}
        workspaceId={workspaceId}
        workspaceSlug={workspaceSlug}
        projectId={projectId}
        displayConfig={{
          fontSize: "small-font",
        }}
      />
    </div>
  );

  // Get content details from map
  const contentDetails = getNotificationContentDetails(fieldData, renderCommentBox);

  // Render action - use map value if defined, otherwise fall through to default handler
  // Note: undefined = fall through to default, null = explicitly no action text
  const renderAction = (): ReactNode => {
    if (!notificationField) return "";
    // Check if action is explicitly defined in map (including null)
    if (contentDetails && "action" in contentDetails) return contentDetails.action;
    // Fallback to default action handler for fields not in map or without action defined
    return renderAdditionalAction(notificationField, verb);
  };

  // Render value - use map value if defined, otherwise fall through to default handler
  const renderValue = (): ReactNode => {
    // Check if value is explicitly defined in map
    if (contentDetails && "value" in contentDetails) return contentDetails.value;
    // Fallback to default value handler for fields not in map or without value defined
    return renderAdditionalValue(notificationField, newValue, oldValue);
  };

  // Determine if connector should be shown - prefer map value, fallback to function
  const showConnector =
    contentDetails?.showConnector !== undefined ? contentDetails.showConnector : shouldShowConnector(notificationField);

  if (contentDetails?.sentence) {
    const value = <span className={cn("text-primary", emphasisClassName)}>{contentDetails.value}</span>;
    return (
      <>
        {renderTriggerName()}
        <span className="text-tertiary">
          <Trans
            i18nKey={`activity_feed.notification.${contentDetails.sentence}`}
            components={{ value, comment: renderCommentBox ? renderComment() : value }}
          />
        </span>
      </>
    );
  }

  return (
    <>
      {renderTriggerName()}
      <span className="text-tertiary">{renderAction()} </span>
      {verb !== "deleted" && (
        <>
          {showConnector && <span className="text-tertiary">to </span>}
          <span className={cn("text-primary", emphasisClassName)}>{renderValue()}</span>
          {"."}
        </>
      )}
    </>
  );
});
