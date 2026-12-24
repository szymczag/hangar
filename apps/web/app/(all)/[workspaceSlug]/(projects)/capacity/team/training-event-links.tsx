/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */
import { useState } from "react";
import useSWR from "swr";
import { Button } from "@makeplane/propel/components/button";
import { useTranslation } from "@plane/i18n";
import { CapacityService } from "@/services/capacity.service";
import type { TPlanIssue, TTrainerCapacity } from "@/services/capacity.service";
import { WorkshopPicker } from "../planner/workshop-picker";
import { dateTimeLabel } from "../planner/workshop-planner.utils";
import { useIntlLocale } from "../shared/use-intl-locale";
import { errorMessage } from "../shared/capacity-format.utils";
import { useViewerTimezone } from "../shared/viewer-timezone";

const service = new CapacityService();
export function TrainingEventLinks({
  workspaceSlug,
  trainer,
  onChanged,
}: {
  workspaceSlug: string;
  trainer?: TTrainerCapacity;
  onChanged: () => Promise<unknown>;
}) {
  const { t } = useTranslation();
  const locale = useIntlLocale();
  const [eventKey, setEventKey] = useState<string | null>(null);
  const [issue, setIssue] = useState<TPlanIssue | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const timeZone = useViewerTimezone();
  const { data: schedule, error: scheduleError } = useSWR(
    issue ? ["capacity-link-sessions", workspaceSlug, issue.project_id, issue.id] : null,
    () => service.getWorkshopSchedule(workspaceSlug, issue!.project_id, issue!.id)
  );
  const events = trainer?.training_workload?.events ?? [];
  const activeEvent = events.find((event) => event.key === eventKey);
  const save = async (key: string, sessionId?: string) => {
    setBusy(true);
    setError("");
    try {
      if (sessionId) await service.linkTrainingEvent(workspaceSlug, key, sessionId);
      else await service.unlinkTrainingEvent(workspaceSlug, key);
      setEventKey(null);
      setIssue(null);
      await onChanged();
    } catch (cause) {
      setError(errorMessage(cause, t("workshop_planner.team.event_links.link_failed")));
    } finally {
      setBusy(false);
    }
  };
  if (!events.length) return null;
  return (
    <details className="rounded-xl border border-subtle bg-surface-1 p-5">
      <summary className="cursor-pointer text-body-sm-medium">{t("workshop_planner.team.event_links.title")}</summary>
      <p className="my-3 text-body-xs-regular text-secondary">{t("workshop_planner.team.event_links.description")}</p>
      {error && (
        <p role="alert" className="text-danger-primary">
          {error}
        </p>
      )}
      <ul className="space-y-2">
        {events.map((event) => (
          <li
            key={event.key}
            className="flex flex-wrap items-center justify-between gap-2 border-b border-subtle py-2 text-body-xs-regular"
          >
            <span>
              {dateTimeLabel(event.start, locale, timeZone)} ·{" "}
              {event.status === "confirmed" || event.status === "pending"
                ? t(`workshop_planner.team.event_links.status.${event.status}`)
                : event.status}
              {event.linked ? ` · ${t("workshop_planner.team.event_links.linked")}` : ""}
            </span>
            <Button
              size="sm"
              stretch="auto"
              variant="secondary"
              disabled={busy || trainer?.training_status !== "fresh"}
              onClick={() => (event.linked ? void save(event.key) : setEventKey(event.key))}
              label={
                event.linked
                  ? t("workshop_planner.team.event_links.unlink")
                  : t("workshop_planner.team.event_links.link")
              }
            />
          </li>
        ))}
      </ul>
      {activeEvent && (
        <div className="mt-4 space-y-3">
          <WorkshopPicker workspaceSlug={workspaceSlug} value={issue} onChange={setIssue} />
          {scheduleError && <p role="alert">{t("workshop_planner.team.event_links.sessions_failed")}</p>}
          {schedule?.sessions
            .filter(
              (session) =>
                session.trainer_ids.includes(trainer!.trainer_id) &&
                session.starts_at < activeEvent.end &&
                session.ends_at > activeEvent.start
            )
            .map((session) => (
              <Button
                key={session.id}
                variant="secondary"
                size="sm"
                stretch="auto"
                disabled={busy || !session.id}
                onClick={() => void save(activeEvent.key, session.id!)}
                label={dateTimeLabel(session.starts_at, locale, timeZone)}
              />
            ))}
          {issue && schedule === null && (
            <p className="text-body-xs-regular">{t("workshop_planner.team.event_links.no_sessions")}</p>
          )}
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            onClick={() => {
              setEventKey(null);
              setIssue(null);
            }}
            label={t("workshop_planner.team.event_links.cancel")}
          />
        </div>
      )}
    </details>
  );
}
