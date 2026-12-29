/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
import { Link } from "react-router";
import useSWR from "swr";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { AddOutline, AlertCircleOutline, CalendarOutline, ChevronRightOutline } from "@makeplane/propel/icons";
import { ConfirmDialog } from "@plane/blocks/dialog";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { useViewerTimezone } from "@/app/(all)/[workspaceSlug]/(projects)/capacity/shared/viewer-timezone";
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useMember } from "@/hooks/store/use-member";
import { useIssueTypes } from "@/plane-web/hooks/use-issue-types";
import { CapacityService, type TWorkshopSchedule } from "@/services/capacity.service";
import { WorkshopSessionRow } from "./content";
import {
  describeCalendarRetryError,
  describeChecklistDates,
  describeScheduleSaveError,
  isSchedulable,
  newSession,
  sessionsSignature,
  toEditableSessions,
  toScheduleInput,
  WORKSHOP_SESSIONS_ANCHOR,
  type TEditableSession,
  type TScheduleError,
} from "./helper";

const capacityService = new CapacityService();

/** Shared with the sidebar summary, so both read one cache entry. */
export const workshopScheduleKey = (workspaceSlug: string, projectId: string, issueId: string) =>
  ["workshop-schedule", workspaceSlug, projectId, issueId] as const;

type Props = {
  workspaceSlug: string;
  projectId: string;
  issueId: string;
  issueTypeId: string | null;
  assigneeIds: string[];
  /** Whether a sub-work item has no due date. It may be one made by hand, which a schedule never dates. */
  hasUndatedSubItems?: boolean;
  disabled?: boolean;
};

/**
 * Workshop sessions, as a section of the work item rather than a property of it.
 *
 * It lived in the properties sidebar and could not fit there: seven stacked
 * label/value rows per session, in a column `md:w-1/4` wide whose label gutter
 * is a fixed 120px, against `datetime-local` inputs the browser will not shrink
 * below roughly the same width. Three sessions produced twenty-one rows, none of
 * them legible.
 *
 * Sitting beside sub-work-items, links and attachments it gets the body's full
 * width, and because it is mounted from `IssueDetailWidgetCollapsibles` it
 * appears in the peek panel and the full-screen peek too -- neither of which
 * rendered it at all before.
 *
 * Open state is local rather than the widget store's `openWidgets`, because that
 * store is keyed by `TWorkItemWidgets`, a closed union in upstream
 * `packages/types`. Keeping it local avoids widening an upstream type for a fork
 * feature.
 */
export function WorkshopSessionsCollapsible({
  workspaceSlug,
  projectId,
  issueId,
  issueTypeId,
  assigneeIds,
  hasUndatedSubItems = false,
  disabled = false,
}: Props) {
  const { t } = useTranslation();
  const { getTypeById } = useIssueTypes(workspaceSlug, projectId);
  const { getUserDetails } = useMember();
  const {
    subIssues: { fetchSubIssues },
  } = useIssueDetail();
  const isWorkshop = getTypeById(issueTypeId)?.system_key === "workshop";

  /**
   * Trainers in a fixed order, by name.
   *
   * `assignee_ids` arrives from `ArrayAgg("assignee_id", distinct=True)` with no
   * `ordering`, and `array_agg(DISTINCT ...)` makes no promise about the order it
   * returns. So the checkbox list reshuffled between requests -- caught by a
   * screenshot of this panel that would not hold still, and visible to anyone
   * who reloads a workshop and finds the trainers swapped.
   *
   * Sorted here rather than in the query because that annotation is upstream's
   * and appears seventeen times across three files; every work item upstream
   * inherits the same unordered list. This is the fork's own surface, and by
   * name matches the order the capacity ledger now uses.
   */
  const orderedAssigneeIds = useMemo(
    () =>
      // ES2022 is the web app's current target; the copied array keeps sort() mutation local.
      // oxlint-disable-next-line unicorn/no-array-sort
      [...assigneeIds].sort((left, right) => {
        const name = (id: string) => getUserDetails(id)?.display_name ?? id;
        return name(left).localeCompare(name(right)) || left.localeCompare(right);
      }),
    [assigneeIds, getUserDetails]
  );

  const { data, error, isLoading, mutate } = useSWR<TWorkshopSchedule | null>(
    isWorkshop ? workshopScheduleKey(workspaceSlug, projectId, issueId) : null,
    () => capacityService.getWorkshopSchedule(workspaceSlug, projectId, issueId)
  );

  const timezone = useViewerTimezone();
  // The ordered list here too: a schedule saved before multi-session support has
  // its trainers synthesised from the assignees, and that list is written back on
  // the next save.
  const serverSessions = useMemo(
    () => toEditableSessions(data, orderedAssigneeIds, timezone),
    [data, orderedAssigneeIds, timezone]
  );
  const [sessions, setSessions] = useState<TEditableSession[]>(serverSessions);
  // What the buffer was last loaded from. While the buffer still matches it the
  // editor follows the server; once someone has typed, a background refresh
  // (focus, another tab, the sidebar summary) must not throw their edits away.
  const [baseline, setBaseline] = useState<TEditableSession[]>(serverSessions);
  // Compared by content: the list is rebuilt whenever the assignees or member
  // details change identity, which is not a new server copy.
  const serverKey = JSON.stringify(serverSessions.map(({ localId: _localId, ...session }) => session));
  const [loadedFrom, setLoadedFrom] = useState(serverKey);
  const [saving, setSaving] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [isOpen, setIsOpen] = useState(true);
  const dirty = !disabled && sessionsSignature(sessions) !== sessionsSignature(baseline);

  // Adopt a new server copy while rendering, not in an effect, so the stale
  // buffer is never painted. A dirty buffer keeps the edits.
  if (loadedFrom !== serverKey) {
    setLoadedFrom(serverKey);
    if (!dirty) {
      setSessions(serverSessions);
      setBaseline(serverSessions);
    }
  }

  if (!isWorkshop) return null;

  const errorText = (described: TScheduleError) =>
    "key" in described ? t(described.key, described.params) : described.text;

  const updateSession = (localId: string, patch: Partial<TEditableSession>) =>
    setSessions((current) =>
      current.map((session) => (session.localId === localId ? { ...session, ...patch } : session))
    );

  // Offered only when something is actually stuck, because a button that is
  // always there invites clicking at a calendar that is working perfectly well.
  const needsRetry = sessions.some((session) =>
    (session.calendar_sync ?? []).some((state) => state.state === "failed" || state.state === "blocked_no_writer")
  );
  const retryCalendar = async () => {
    setRetrying(true);
    try {
      await capacityService.resyncWorkshopCalendar(workspaceSlug, projectId, issueId);
      await mutate();
      setToast({
        type: "success",
        title: t("workshop_planner.sessions.retrying.title"),
        message: t("workshop_planner.sessions.retrying.message"),
      });
    } catch (cause: unknown) {
      setToast({
        type: "error",
        title: t("workshop_planner.sessions.retry_failed.title"),
        message: errorText(describeCalendarRetryError(cause)),
      });
    } finally {
      setRetrying(false);
    }
  };

  // The server dated the checklist's tasks with the schedule. The schedule is
  // saved either way, so a list that fails to load says nothing here.
  const refreshTaskDates = () => fetchSubIssues(workspaceSlug, projectId, issueId).catch(() => undefined);

  const save = async () => {
    if (!isSchedulable(sessions)) return;
    setSaving(true);
    try {
      const saved = await capacityService.saveWorkshopSchedule(
        workspaceSlug,
        projectId,
        issueId,
        toScheduleInput(sessions, timezone)
      );
      // Saved, so the buffer is clean again and takes the server's copy (with
      // its new session ids) on the refresh below.
      setBaseline(sessions);
      await Promise.all([mutate(), refreshTaskDates()]);
      setToast({
        type: "success",
        title: t("workshop_planner.sessions.saved.title"),
        message:
          describeChecklistDates(saved?.checklist_dates, t) ||
          t("workshop_planner.sessions.saved.message", { count: sessions.length }),
      });
    } catch (cause: unknown) {
      setToast({
        type: "error",
        title: t("workshop_planner.sessions.save_failed.title"),
        message: errorText(describeScheduleSaveError(cause)),
      });
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    setSaving(true);
    try {
      await capacityService.deleteWorkshopSchedule(workspaceSlug, projectId, issueId);
      setSessions([]);
      setBaseline([]);
      setConfirmRemove(false);
      await Promise.all([mutate(null, { revalidate: false }), refreshTaskDates()]);
      setToast({
        type: "success",
        title: t("workshop_planner.sessions.removed.title"),
        message: t("workshop_planner.sessions.removed.message"),
      });
    } catch {
      setToast({
        type: "error",
        title: t("workshop_planner.sessions.remove_failed.title"),
        message: t("workshop_planner.sessions.remove_failed.message"),
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <section id={WORKSHOP_SESSIONS_ANCHOR} className="py-2">
      <div className="flex items-center gap-2">
        <button
          type="button"
          aria-expanded={isOpen}
          onClick={() => setIsOpen((open) => !open)}
          className="flex min-w-0 flex-1 items-center gap-2 rounded-sm py-1 text-left hover:bg-surface-2"
        >
          <ChevronRightOutline
            className={`size-4 shrink-0 text-tertiary transition-transform ${isOpen ? "rotate-90" : ""}`}
          />
          <CalendarOutline className="size-4 shrink-0 text-tertiary" />
          <span className="text-body-sm-medium text-primary">{t("workshop_planner.sessions.title")}</span>
          <span className="text-body-xs-regular text-tertiary">
            {sessions.length ? `${sessions.length}` : t("workshop_planner.sessions.none_scheduled")}
          </span>
        </button>
        <span role="status" className="shrink-0 text-11 text-warning-primary">
          {dirty ? t("workshop_planner.sessions.unsaved") : null}
        </span>
      </div>

      {isOpen ? (
        <div className="mt-2 flex flex-col gap-3">
          {error ? (
            <p role="alert" className="flex items-center gap-2 text-body-xs-regular text-danger-primary">
              <AlertCircleOutline className="size-4 shrink-0" />
              {t("workshop_planner.sessions.load_failed")}
            </p>
          ) : null}

          {sessions.map((session, index) => (
            <WorkshopSessionRow
              key={session.localId}
              session={session}
              index={index}
              total={sessions.length}
              assigneeIds={orderedAssigneeIds}
              disabled={disabled}
              timezone={timezone}
              onChange={(patch) => updateSession(session.localId, patch)}
              onRemove={() => setSessions((current) => current.filter((item) => item.localId !== session.localId))}
            />
          ))}

          {!sessions.length && !isLoading ? (
            <p className="text-body-xs-regular text-tertiary">
              {disabled ? t("workshop_planner.sessions.empty_read_only") : t("workshop_planner.sessions.empty")}
            </p>
          ) : null}

          {hasUndatedSubItems && !data && !isLoading && !error ? (
            <p className="text-body-xs-regular text-tertiary">{t("workshop_planner.checklist_dates.later")}</p>
          ) : null}

          {disabled ? (
            <span className="text-11 text-placeholder">{t("workshop_planner.sessions.times_in", { timezone })}</span>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                icon={<Icon icon={AddOutline} />}
                label={t("workshop_planner.sessions.add")}
                onClick={() => setSessions((current) => [...current, newSession(orderedAssigneeIds)])}
              />
              <Button
                variant="primary"
                size="sm"
                stretch="auto"
                label={t("workshop_planner.sessions.save")}
                loading={saving || isLoading}
                disabled={!isSchedulable(sessions) || Boolean(error)}
                onClick={save}
              />
              {data ? (
                <Button
                  variant="secondary"
                  size="sm"
                  stretch="auto"
                  label={t("workshop_planner.sessions.remove_all.button")}
                  disabled={saving}
                  onClick={() => setConfirmRemove(true)}
                />
              ) : null}
              {needsRetry ? (
                <Button
                  variant="secondary"
                  size="sm"
                  stretch="auto"
                  label={t("workshop_planner.sessions.retry_calendar")}
                  loading={retrying}
                  onClick={retryCalendar}
                />
              ) : null}
              <Link to={`/${workspaceSlug}/capacity/planner/`} className="text-11 text-accent-primary hover:underline">
                {t("workshop_planner.sessions.open_planner")}
              </Link>
              <span className="ml-auto text-11 text-placeholder">
                {t("workshop_planner.sessions.times_in", { timezone })}
              </span>
            </div>
          )}
        </div>
      ) : null}
      <ConfirmDialog
        isOpen={confirmRemove}
        handleClose={() => {
          if (!saving) setConfirmRemove(false);
        }}
        handleSubmit={remove}
        isSubmitting={saving}
        title={t("workshop_planner.sessions.remove_all.title")}
        content={t("workshop_planner.sessions.remove_all.content")}
        primaryButtonText={{
          default: t("workshop_planner.sessions.remove_all.confirm"),
          loading: t("workshop_planner.sessions.remove_all.loading"),
        }}
      />
    </section>
  );
}
