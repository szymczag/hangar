/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect } from "react";
import type { ReactElement, ReactNode } from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
// store hooks
// icons
import {
  ArchiveOutline,
  AttachOutline,
  CalendarOutline,
  ChatOutline,
  CyclesOutline,
  DuplicateOfOutline,
  EpicOutline,
  EstimateOutline,
  GridOutline,
  IntakeOutline,
  LabelsOutline,
  LinkOutline,
  MembersOutline,
  ModuleOutline,
  PriorityMedium,
  RelatesToOutline,
  TimeTrackingOutline,
  WorkItemsOutline,
} from "@makeplane/propel/icons";
import { BlockedIcon, BlockerIcon } from "@plane/blocks/icons";
import { Tooltip } from "@makeplane/propel/components/tooltip";
import { Trans, useTranslation } from "@plane/i18n";
import type { IIssueActivity } from "@plane/types";
import { convertMinutesToHoursMinutesString, renderFormattedDate, generateWorkItemLink } from "@plane/utils";
// helpers
import { useLabel } from "@/hooks/store/use-label";
import { usePlatformOS } from "@/hooks/use-platform-os";
// Hangar extension
import { WorklogActivityMessage } from "@/plane-web/components/issues/worklog/activity/message";
import { getIntakeSentence } from "@/components/issues/issue-detail/issue-activity/activity/actions/helpers/activity";
import { WorkshopScheduleActivityMessage } from "@/components/issues/issue-detail-widgets/workshop-sessions/activity-message";
import { PriorityName } from "./priority-name";
// types

/** The work item a row is about. `children` names one that no longer exists. */
export function IssueLink({ activity, children }: { activity: IIssueActivity; children?: ReactNode }) {
  const { t } = useTranslation();
  // router params
  const { workspaceSlug } = useParams();
  const { isMobile } = usePlatformOS();

  const workItemLink = generateWorkItemLink({
    workspaceSlug: workspaceSlug?.toString() ?? activity.workspace_detail?.slug,
    projectId: activity?.project,
    issueId: activity?.issue,
    projectIdentifier: activity?.project_detail?.identifier,
    sequenceId: activity?.issue_detail?.sequence_id,
  });

  return (
    <Tooltip
      label={activity?.issue_detail ? activity.issue_detail.name : t("activity_feed.work_item_deleted")}
      layout="stacked"
      disabled={isMobile}
    >
      {activity?.issue_detail ? (
        <a
          aria-disabled={activity.issue === null}
          href={workItemLink}
          target={activity.issue === null ? "_self" : "_blank"}
          rel={activity.issue === null ? "" : "noopener noreferrer"}
          className="inline items-center gap-1 font-medium text-primary hover:underline"
        >
          <span className="whitespace-nowrap">{`${activity.project_detail.identifier}-${activity.issue_detail.sequence_id}`}</span>{" "}
          <span className="font-regular break-all">{activity.issue_detail?.name}</span>
        </a>
      ) : (
        <span className="inline-flex items-center gap-1 font-medium whitespace-nowrap text-primary">{children}</span>
      )}
    </Tooltip>
  );
}

function UserLink({ activity }: { activity: IIssueActivity }) {
  // router params
  const { workspaceSlug } = useParams();

  return (
    <a
      href={`/${workspaceSlug ?? activity.workspace_detail?.slug}/profile/${
        activity.new_identifier ?? activity.old_identifier
      }`}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center font-medium text-primary hover:underline"
    >
      {activity.new_value && activity.new_value !== "" ? activity.new_value : activity.old_value}
    </a>
  );
}

const LabelPill = observer(function LabelPill({ labelId, workspaceSlug }: { labelId: string; workspaceSlug: string }) {
  // store hooks
  const { workspaceLabels, fetchWorkspaceLabels } = useLabel();

  useEffect(() => {
    if (!workspaceLabels) fetchWorkspaceLabels(workspaceSlug);
  }, [fetchWorkspaceLabels, workspaceLabels, workspaceSlug]);

  return (
    <span
      className="h-1.5 w-1.5 flex-shrink-0 rounded-full"
      style={{
        backgroundColor: workspaceLabels?.find((l) => l.id === labelId)?.color ?? "#000000",
      }}
      aria-hidden="true"
    />
  );
});

type TActivitySentenceProps = {
  activity: IIssueActivity;
  /** A key that `activity_feed.profile` has, and `activity_feed.work_item` too unless the issue always shows. */
  name: string;
  /** Name the work item, as a feed of several work items does. */
  showIssue?: boolean;
  components?: Record<string, ReactElement>;
};

/** What happened, as one translated sentence. */
function ActivitySentence({ activity, name, showIssue = true, components }: TActivitySentenceProps) {
  return (
    <Trans
      i18nKey={`activity_feed.${showIssue ? "profile" : "work_item"}.${name}`}
      components={{ ...components, issue: <IssueLink activity={activity} /> }}
    />
  );
}

function ActivityUrl({ href, children }: { href: string | null | undefined; children?: ReactNode }) {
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

/** The cycle or module a row is about. */
function ActivityParentLink(props: { activity: IIssueActivity; type: "cycles" | "modules"; workspaceSlug: string }) {
  const { activity, type, workspaceSlug } = props;
  const isRemoved = activity.verb !== "created" && activity.verb !== "updated";
  return (
    <a
      href={`/${workspaceSlug}/projects/${activity.project}/${type}/${isRemoved ? activity.old_identifier : activity.new_identifier}`}
      target="_blank"
      rel="noopener noreferrer"
      className="inline items-center gap-1 font-medium text-primary hover:underline"
    >
      <span className="break-all">{isRemoved ? activity.old_value : activity.new_value}</span>
    </a>
  );
}

function ActivityLabel({
  id,
  name,
  workspaceSlug,
}: {
  id: string | null | undefined;
  name: string | null | undefined;
  workspaceSlug: string;
}) {
  return (
    <span className="inline-flex items-center gap-2 rounded-full border border-strong px-2 py-0.5 text-caption-sm-regular">
      <LabelPill labelId={id ?? ""} workspaceSlug={workspaceSlug} />
      <span className="line-clamp-1 flex-shrink font-medium break-all text-primary">{name}</span>
    </span>
  );
}

type TActivityDetails = {
  message: (activity: IIssueActivity, showIssue: boolean, workspaceSlug: string) => React.ReactNode;
  icon: React.ReactNode;
};

// The field is named after the kind of estimate. Old rows have "estimate_point".
const estimateDetails: TActivityDetails = {
  message: (activity, showIssue) => (
    <ActivitySentence
      activity={activity}
      name={activity.new_value ? "estimate_set" : "estimate_removed"}
      showIssue={showIssue}
      components={{
        value: (
          <>
            {activity.field === "estimate_time"
              ? convertMinutesToHoursMinutesString(Number(activity.new_value)).trim()
              : activity.new_value}
          </>
        ),
      }}
    />
  ),
  icon: <EstimateOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
};

// Old rows name the field "inbox".
const intakeDetails: TActivityDetails = {
  message: (activity, showIssue) => (
    <ActivitySentence activity={activity} name={getIntakeSentence(activity.verb)} showIssue={showIssue} />
  ),
  icon: <IntakeOutline className="size-3 text-secondary" aria-hidden="true" />,
};

const activityDetails: { [key: string]: TActivityDetails } = {
  assignees: {
    message: (activity, showIssue) => (
      <ActivitySentence
        activity={activity}
        name={activity.old_value === "" ? "assignee_added" : "assignee_removed"}
        showIssue={showIssue}
        components={{ value: <UserLink activity={activity} /> }}
      />
    ),
    icon: <MembersOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  archived_at: {
    message: (activity) => (
      <ActivitySentence activity={activity} name={activity.new_value === "restore" ? "restored" : "archived"} />
    ),
    icon: <ArchiveOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  attachment: {
    message: (activity, showIssue) => (
      <ActivitySentence
        activity={activity}
        name={activity.verb === "created" ? "attachment_added" : "attachment_removed"}
        showIssue={showIssue}
      />
    ),
    icon: <AttachOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  description: {
    message: (activity, showIssue) => (
      <ActivitySentence activity={activity} name="description_updated" showIssue={showIssue} />
    ),
    icon: <ChatOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  estimate_point: estimateDetails,
  estimate_points: estimateDetails,
  estimate_categories: estimateDetails,
  estimate_time: estimateDetails,
  issue: {
    message: (activity) => {
      if (activity.verb === "created") return <ActivitySentence activity={activity} name="created" />;
      if (activity.verb === "converted") return <ActivitySentence activity={activity} name="converted_to_epic" />;
      return <ActivitySentence activity={activity} name="deleted" />;
    },
    icon: <WorkItemsOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  epic: {
    message: (activity) => {
      if (activity.verb === "created") return <ActivitySentence activity={activity} name="created" />;
      if (activity.verb === "converted") return <ActivitySentence activity={activity} name="converted_to_work_item" />;
      return <ActivitySentence activity={activity} name="deleted" />;
    },
    icon: <EpicOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  labels: {
    message: (activity, showIssue, workspaceSlug) => {
      if (activity.old_value === "")
        return (
          <span className="overflow-hidden">
            <ActivitySentence
              activity={activity}
              name="label_added"
              showIssue={showIssue}
              components={{
                value: (
                  <ActivityLabel id={activity.new_identifier} name={activity.new_value} workspaceSlug={workspaceSlug} />
                ),
              }}
            />
          </span>
        );
      return (
        <ActivitySentence
          activity={activity}
          name="label_removed"
          showIssue={showIssue}
          components={{
            value: (
              <ActivityLabel id={activity.old_identifier} name={activity.old_value} workspaceSlug={workspaceSlug} />
            ),
          }}
        />
      );
    },
    icon: <LabelsOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  link: {
    message: (activity, showIssue) => {
      if (activity.verb === "created")
        return (
          <ActivitySentence
            activity={activity}
            name="link_added"
            showIssue={showIssue}
            components={{ url: <ActivityUrl href={activity.new_value} /> }}
          />
        );
      return (
        <ActivitySentence
          activity={activity}
          name={activity.verb === "updated" ? "link_updated" : "link_removed"}
          showIssue={showIssue}
          components={{ url: <ActivityUrl href={activity.old_value} /> }}
        />
      );
    },
    icon: <LinkOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  cycles: {
    message: (activity, showIssue, workspaceSlug) => {
      const components = {
        value: <ActivityParentLink activity={activity} type="cycles" workspaceSlug={workspaceSlug} />,
      };
      if (activity.verb === "created")
        return (
          <ActivitySentence activity={activity} name="cycle_added" showIssue={showIssue} components={components} />
        );
      if (activity.verb === "updated")
        return <ActivitySentence activity={activity} name="cycle_set" showIssue={false} components={components} />;
      return <ActivitySentence activity={activity} name="cycle_removed" components={components} />;
    },
    icon: <CyclesOutline height={12} width={12} className="text-secondary" aria-hidden="true" />,
  },
  modules: {
    message: (activity, showIssue, workspaceSlug) => {
      const components = {
        value: <ActivityParentLink activity={activity} type="modules" workspaceSlug={workspaceSlug} />,
      };
      if (activity.verb === "created")
        return (
          <ActivitySentence activity={activity} name="module_added" showIssue={showIssue} components={components} />
        );
      if (activity.verb === "updated")
        return <ActivitySentence activity={activity} name="module_set" showIssue={false} components={components} />;
      return <ActivitySentence activity={activity} name="module_removed" components={components} />;
    },
    icon: <ModuleOutline className="h-3 w-3 !text-secondary" aria-hidden="true" />,
  },
  name: {
    message: (activity, showIssue) => (
      <ActivitySentence
        activity={activity}
        name="name_set"
        showIssue={showIssue}
        components={{ value: <span className="break-all">{activity.new_value}</span> }}
      />
    ),
    icon: <ChatOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  parent: {
    message: (activity, showIssue) => (
      <ActivitySentence
        activity={activity}
        name={activity.new_value ? "parent_set" : "parent_removed"}
        showIssue={showIssue}
        components={{
          value: (
            <span className="font-medium whitespace-nowrap text-primary">
              {activity.new_value || activity.old_value}
            </span>
          ),
        }}
      />
    ),
    icon: <MembersOutline className="h-3 w-3 !text-secondary" aria-hidden="true" />,
  },
  priority: {
    message: (activity, showIssue) => (
      <ActivitySentence
        activity={activity}
        name="priority_set"
        showIssue={showIssue}
        components={{
          value: (
            <span className="font-medium text-primary">
              <PriorityName value={activity.new_value || "none"} capitalized />
            </span>
          ),
        }}
      />
    ),
    icon: <PriorityMedium width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  relates_to: {
    message: (activity, showIssue) => {
      if (activity.old_value === "")
        return (
          <ActivitySentence
            activity={activity}
            name="relates_to_added"
            showIssue={showIssue}
            components={{
              value: <span className="font-medium whitespace-nowrap text-primary">{activity.new_value}</span>,
            }}
          />
        );
      return (
        <ActivitySentence
          activity={activity}
          name="relates_to_removed"
          showIssue={false}
          components={{
            value: <span className="font-medium whitespace-nowrap text-primary">{activity.old_value}</span>,
          }}
        />
      );
    },
    icon: <RelatesToOutline height="12" width="12" className="text-secondary" />,
  },
  blocking: {
    message: (activity, showIssue) => {
      if (activity.old_value === "")
        return (
          <ActivitySentence
            activity={activity}
            name="blocking_added"
            showIssue={showIssue}
            components={{
              value: <span className="font-medium whitespace-nowrap text-primary">{activity.new_value}</span>,
            }}
          />
        );
      return (
        <ActivitySentence
          activity={activity}
          name="blocking_removed"
          showIssue={false}
          components={{
            value: <span className="font-medium whitespace-nowrap text-primary">{activity.old_value}</span>,
          }}
        />
      );
    },
    icon: <BlockerIcon height="12" width="12" className="text-secondary" />,
  },
  blocked_by: {
    message: (activity, showIssue) => {
      if (activity.old_value === "")
        return (
          <ActivitySentence
            activity={activity}
            name="blocked_by_added"
            showIssue={showIssue}
            components={{
              value: <span className="font-medium whitespace-nowrap text-primary">{activity.new_value}</span>,
            }}
          />
        );
      return (
        <ActivitySentence
          activity={activity}
          name="blocked_by_removed"
          showIssue={showIssue}
          components={{
            value: <span className="font-medium whitespace-nowrap text-primary">{activity.old_value}</span>,
          }}
        />
      );
    },
    icon: <BlockedIcon height="12" width="12" className="text-secondary" />,
  },
  duplicate: {
    message: (activity, showIssue) => {
      if (activity.old_value === "")
        return (
          <ActivitySentence
            activity={activity}
            name="duplicate_added"
            showIssue={showIssue}
            components={{
              value: <span className="font-medium whitespace-nowrap text-primary">{activity.new_value}</span>,
            }}
          />
        );
      return (
        <ActivitySentence
          activity={activity}
          name="duplicate_removed"
          showIssue={showIssue}
          components={{
            value: <span className="font-medium whitespace-nowrap text-primary">{activity.old_value}</span>,
          }}
        />
      );
    },
    icon: <DuplicateOfOutline width={12} height={12} className="text-secondary" />,
  },
  state: {
    message: (activity, showIssue) => (
      <ActivitySentence
        activity={activity}
        name="state_set"
        showIssue={showIssue}
        components={{ value: <span className="font-medium break-all text-primary">{activity.new_value}</span> }}
      />
    ),
    icon: <GridOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  start_date: {
    message: (activity, showIssue) => (
      <ActivitySentence
        activity={activity}
        name={activity.new_value ? "start_date_set" : "start_date_removed"}
        showIssue={showIssue}
        components={{
          value: (
            <span className="font-medium whitespace-nowrap text-primary">
              {renderFormattedDate(activity.new_value)}
            </span>
          ),
        }}
      />
    ),
    icon: <CalendarOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  target_date: {
    message: (activity, showIssue) => (
      <ActivitySentence
        activity={activity}
        name={activity.new_value ? "due_date_set" : "due_date_removed"}
        showIssue={showIssue}
        components={{
          value: (
            <span className="font-medium whitespace-nowrap text-primary">
              {renderFormattedDate(activity.new_value)}
            </span>
          ),
        }}
      />
    ),
    icon: <CalendarOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  inbox: intakeDetails,
  intake: intakeDetails,
  type: {
    message: (activity, showIssue) => (
      <ActivitySentence
        activity={activity}
        name={activity.new_value ? "type_set" : "type_removed"}
        showIssue={showIssue}
        components={{ value: <span className="font-medium break-all text-primary">{activity.new_value}</span> }}
      />
    ),
    icon: <WorkItemsOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  // Fork (see FORK.md): a worklog row reads as it does in the work item's own
  // feed ("logged 45m"). Only feeds that already left out the rows this reader
  // may not see reach here (S20, `isWorklogHiddenForRole`).
  worklog: {
    message: (activity, showIssue) => (
      <WorklogActivityMessage
        verb={activity.verb}
        oldValue={activity.old_value}
        newValue={activity.new_value}
        issue={showIssue ? <IssueLink activity={activity} /> : undefined}
      />
    ),
    icon: <TimeTrackingOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
  // Fork (see FORK.md): a Workshop's sessions changing reads as it does in the
  // work item's own feed.
  workshop_schedule: {
    message: (activity, showIssue) => {
      if (!showIssue)
        return (
          <WorkshopScheduleActivityMessage
            verb={activity.verb}
            oldValue={activity.old_value}
            newValue={activity.new_value}
          />
        );
      if (activity.verb === "created")
        return (
          <ActivitySentence
            activity={activity}
            name="workshop_added"
            components={{ value: <>{activity.new_value}</> }}
          />
        );
      if (activity.verb === "deleted")
        return (
          <ActivitySentence
            activity={activity}
            name="workshop_removed"
            components={{ value: <>{activity.old_value}</> }}
          />
        );
      return (
        <ActivitySentence
          activity={activity}
          name="workshop_updated"
          components={{ old: <>{activity.old_value}</>, value: <>{activity.new_value}</> }}
        />
      );
    },
    icon: <CalendarOutline width={12} height={12} className="text-secondary" aria-hidden="true" />,
  },
};

export function ActivityIcon({ activity }: { activity: IIssueActivity }) {
  return <>{activityDetails[activity.field as keyof typeof activityDetails]?.icon}</>;
}

type ActivityMessageProps = {
  activity: IIssueActivity;
  showIssue?: boolean;
};

export function ActivityMessage({ activity, showIssue = false }: ActivityMessageProps) {
  // router params
  const { workspaceSlug } = useParams();
  const activityField = activity.field ?? "issue";

  return (
    <>
      {activityDetails[activityField as keyof typeof activityDetails]?.message(
        activity,
        showIssue,
        workspaceSlug ? workspaceSlug.toString() : (activity.workspace_detail?.slug ?? "")
      )}
    </>
  );
}
