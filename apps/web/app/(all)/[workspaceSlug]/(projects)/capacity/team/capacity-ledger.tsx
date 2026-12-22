/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { TZDate } from "@date-fns/tz";
import { useViewerTimezone } from "../shared/viewer-timezone";
import { useMemo, useState } from "react";
import { Button } from "@makeplane/propel/components/button";
import { TextButton } from "@makeplane/propel/components/text-button";
import { AlertCircleOutline, CalendarOutline } from "@makeplane/propel/icons";
import { Spinner } from "@plane/blocks/spinner";
import { useTranslation } from "@plane/i18n";
import type { TCapacityInterval, TTrainerCapacity, TTrainerProfile } from "@/services/capacity.service";
import {
  availableRanges,
  clippedRanges,
  dayBounds,
  intervalPosition,
  formatRange,
  rangeMinutes,
} from "../shared/capacity-timeline.utils";
import { availabilityLabel, errorMessage, formatMinutes } from "../shared/capacity-format.utils";
import type { useCapacityData } from "../shared/use-capacity-data";
import { WeekStepper } from "../shared/week-stepper";
import { DayTabs } from "./day-tabs";
import { TrainerDayTimeline } from "./trainer-day-timeline";

function trainerDayMetrics(trainer: TTrainerCapacity, dayStart: Date, dayEnd: Date) {
  const free = availableRanges(trainer.intervals, dayStart, dayEnd);
  const rangesFor = (kind: "working" | "google_busy" | "workshop" | "workshop_hold") =>
    clippedRanges(
      trainer.intervals.filter((interval) => interval.kind === kind),
      dayStart,
      dayEnd
    );
  const conflicts = trainer.conflicts.filter((conflict) => intervalPosition(conflict, dayStart, dayEnd));
  return {
    free,
    freeMinutes: rangeMinutes(free),
    workingMinutes: rangeMinutes(rangesFor("working")),
    googleBusyMinutes: rangeMinutes(rangesFor("google_busy")),
    workshopMinutes: rangeMinutes(rangesFor("workshop")),
    holdMinutes: rangeMinutes(rangesFor("workshop_hold")),
    conflicts,
  };
}

type Props = {
  /** Everything the ledger reads comes from one hook, so the caller owns the week. */
  data: ReturnType<typeof useCapacityData>;
  isAdmin: boolean;
  ownProfile: TTrainerProfile | null | undefined;
  /** Opens the schedule editor for a trainer; the caller decides where that lives. */
  onManageSchedule: (trainerId: string) => void;
  /** Opting in is a personal action. `/capacity/team` passes null and links instead. */
  becomeTrainer: { onClick: () => void; busy: boolean } | null;
  /** Which interval kinds to draw; omitted means all of them. */
  layers?: Set<TCapacityInterval["kind"]>;
  /** Whether Saturday and Sunday get a tab. Training happens on weekdays. */
  showWeekends?: boolean;
  onShowWeekends?: (next: boolean) => void;
};

/**
 * The capacity ledger: who has time this week, and what is already on it.
 *
 * Lifted out of the single capacity page so `/capacity/team` and the existing
 * `/capacity` can both render it during the changeover, rather than the same
 * three hundred lines living in two files for a release.
 *
 * The selected day is local state, because it is this section's own tab and
 * nothing else has an opinion about it. The week is not: the planner reads the
 * same window, so it stays with the caller's hook.
 */
export function CapacityLedger({
  data,
  isAdmin,
  ownProfile,
  onManageSchedule,
  becomeTrainer,
  layers,
  showWeekends = false,
  onShowWeekends,
}: Props) {
  const {
    capacity,
    capacityError,
    capacityLoading,
    trainerPage,
    trainersLoading,
    weekStart,
    setWeekStart,
    trainerCursor,
    setTrainerCursor,
    cursorHistory,
    setCursorHistory,
    refreshCapacity,
    weekEnd,
  } = data;
  const { t } = useTranslation();
  const timeZone = useViewerTimezone();
  const [selectedDayIndex, setSelectedDayIndex] = useState(() => {
    const day = new TZDate(Date.now(), timeZone).getDay();
    return day === 0 || day === 6 ? 0 : day - 1;
  });
  // Weekends are hidden by default: training runs on weekdays, and two dead
  // tabs took a seventh of a rail whose whole job is the week's shape. They are
  // a toggle rather than a removal because a weekend course is a real thing --
  // it is simply not what the rail is scanned for.
  const visibleDayCount = showWeekends ? 7 : 5;
  const selectedDayIndexInView = selectedDayIndex < visibleDayCount ? selectedDayIndex : 0;
  const selectedDay = useMemo(() => dayBounds(weekStart, selectedDayIndexInView), [selectedDayIndexInView, weekStart]);
  const hasActiveProfile = ownProfile?.status === "active";

  return (
    <section className="overflow-hidden rounded-xl border border-subtle bg-surface-1">
      <div className="flex flex-col justify-between gap-4 border-b border-subtle px-5 py-5 md:flex-row md:items-end">
        <div>
          <div className="mb-2 flex items-center gap-2 text-11 font-semibold tracking-[0.16em] text-placeholder uppercase">
            <CalendarOutline className="size-3.5" /> {t("workshop_planner.team.ledger.eyebrow")}
          </div>
          <h1 className="text-xl font-semibold text-primary">{t("workshop_planner.team.ledger.title")}</h1>
          <p className="mt-1 max-w-2xl text-body-sm-regular text-secondary">
            {t("workshop_planner.team.ledger.description")}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {becomeTrainer && !hasActiveProfile ? (
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              loading={becomeTrainer.busy}
              onClick={becomeTrainer.onClick}
              label={
                ownProfile
                  ? t("workshop_planner.team.ledger.reactivate_trainer")
                  : t("workshop_planner.team.ledger.become_trainer")
              }
            />
          ) : null}
          <WeekStepper weekStart={weekStart} weekEnd={weekEnd} onChange={setWeekStart} />
        </div>
      </div>
      {(capacityLoading || trainersLoading) && !capacity ? (
        <div className="grid min-h-56 place-items-center">
          <Spinner />
        </div>
      ) : capacityError && !capacity ? (
        <div role="alert" className="flex min-h-56 flex-col items-center justify-center gap-2 px-5 text-center">
          <AlertCircleOutline className="size-6 text-danger-primary" />
          <h2 className="text-body-sm-medium">{t("workshop_planner.team.ledger.load_failed")}</h2>
          <p className="text-body-xs-regular text-secondary">
            {errorMessage(capacityError, t("workshop_planner.team.ledger.load_failed_hint"))}
          </p>
          <Button
            variant="secondary"
            size="md"
            stretch="auto"
            onClick={() => refreshCapacity()}
            label={t("workshop_planner.retry")}
          />
        </div>
      ) : capacity?.trainers.length ? (
        <div>
          <DayTabs
            weekStart={weekStart}
            trainers={capacity.trainers}
            selectedIndex={selectedDayIndexInView}
            onSelect={setSelectedDayIndex}
            showWeekends={showWeekends}
            onShowWeekends={onShowWeekends}
          />
          <div className="divide-y divide-subtle lg:hidden">
            {capacity.trainers.map((trainer) => {
              const metrics = trainerDayMetrics(trainer, selectedDay.start, selectedDay.end);
              return (
                <article key={trainer.trainer_id} className="space-y-3 px-5 py-4">
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <h2 className="text-body-sm-medium text-primary">{trainer.display_name}</h2>
                      <p className="mt-1 text-11 text-secondary">
                        {availabilityLabel(trainer.availability_status, t)} · {trainer.timezone}
                      </p>
                    </div>
                    <div className="shrink-0 text-right">
                      <div className="text-body-sm-medium text-primary tabular-nums">
                        {t("workshop_planner.team.ledger.free", { duration: formatMinutes(metrics.freeMinutes) })}
                      </div>
                      <div className="text-11 text-placeholder">
                        {t("workshop_planner.team.ledger.of_total", {
                          duration: formatMinutes(metrics.workingMinutes),
                        })}
                      </div>
                    </div>
                  </div>
                  <div className="rounded-md border border-subtle bg-surface-2 px-3 py-2 text-body-xs-regular whitespace-normal">
                    <span className="font-medium text-primary">
                      {t("workshop_planner.team.ledger.available_label")}
                    </span>{" "}
                    <span className="text-secondary">
                      {metrics.free.length
                        ? metrics.free.map((range) => formatRange(range, timeZone)).join(", ")
                        : t("workshop_planner.team.ledger.no_free_time")}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-11 text-secondary">
                    <span>
                      {t("workshop_planner.team.ledger.google_busy", {
                        duration: formatMinutes(metrics.googleBusyMinutes),
                      })}
                    </span>
                    <span>
                      {t("workshop_planner.team.ledger.workshops", {
                        duration: formatMinutes(metrics.workshopMinutes),
                      })}
                    </span>
                    {metrics.holdMinutes ? (
                      <span>
                        {t("workshop_planner.team.ledger.holds", { duration: formatMinutes(metrics.holdMinutes) })}
                      </span>
                    ) : null}
                    {metrics.conflicts.length ? (
                      <span className="inline-flex items-center gap-1 text-danger-primary">
                        <AlertCircleOutline className="size-3" />{" "}
                        {t("workshop_planner.team.ledger.conflicts", { count: metrics.conflicts.length })}
                      </span>
                    ) : null}
                    {isAdmin || trainer.trainer_id === ownProfile?.user_id ? (
                      <span className="ml-auto">
                        <TextButton
                          variant="primary"
                          size="md"
                          onClick={() => onManageSchedule(trainer.trainer_id)}
                          label={t("workshop_planner.team.ledger.manage_schedule")}
                        />
                      </span>
                    ) : null}
                  </div>
                </article>
              );
            })}
          </div>
          <div className="hidden overflow-x-auto lg:block">
            <div className="min-w-[1120px]">
              {capacityError ? (
                <div
                  role="status"
                  className="border-b border-subtle bg-warning-secondary px-5 py-2 text-11 text-secondary"
                >
                  {t("workshop_planner.team.ledger.refreshing")}
                </div>
              ) : null}
              <div className="grid grid-cols-[210px_1fr_150px] items-end gap-5 border-b border-subtle bg-surface-2 px-5 py-3">
                <div className="text-11 font-semibold tracking-wide text-placeholder uppercase">
                  {t("workshop_planner.team.ledger.column_trainer")}
                </div>
                <div className="text-11 font-semibold tracking-wide text-placeholder uppercase">
                  {selectedDay.start.toLocaleDateString(undefined, {
                    weekday: "long",
                    day: "numeric",
                    month: "long",
                  })}
                </div>
                <div className="text-right text-11 font-semibold tracking-wide text-placeholder uppercase">
                  {t("workshop_planner.team.ledger.column_day_capacity")}
                </div>
              </div>
              <div className="divide-y divide-subtle">
                {capacity.trainers.map((trainer) => {
                  const metrics = trainerDayMetrics(trainer, selectedDay.start, selectedDay.end);
                  return (
                    <article
                      key={trainer.trainer_id}
                      className="grid grid-cols-[210px_1fr_150px] items-center gap-5 px-5 py-5"
                    >
                      <div>
                        <h2 className="text-body-sm-medium text-primary">{trainer.display_name}</h2>
                        <p className="mt-1 text-11 text-secondary">
                          {availabilityLabel(trainer.availability_status, t)} · {trainer.timezone}
                        </p>
                      </div>
                      <div>
                        <TrainerDayTimeline
                          trainer={trainer}
                          dayStart={selectedDay.start}
                          dayEnd={selectedDay.end}
                          layers={layers}
                        />
                        <div className="mt-2 flex gap-4 text-11 text-secondary">
                          <span>
                            {t("workshop_planner.team.ledger.google", {
                              duration: formatMinutes(metrics.googleBusyMinutes),
                            })}
                          </span>
                          <span>
                            {t("workshop_planner.team.ledger.workshops", {
                              duration: formatMinutes(metrics.workshopMinutes),
                            })}
                          </span>
                          {metrics.holdMinutes ? (
                            <span>
                              {t("workshop_planner.team.ledger.holds", {
                                duration: formatMinutes(metrics.holdMinutes),
                              })}
                            </span>
                          ) : null}
                        </div>
                      </div>
                      <div className="text-right">
                        <div className="text-lg font-semibold text-primary tabular-nums">
                          {formatMinutes(metrics.freeMinutes)}
                        </div>
                        <div className="text-11 text-placeholder">
                          {t("workshop_planner.team.ledger.of_total_free", {
                            duration: formatMinutes(metrics.workingMinutes),
                          })}
                        </div>
                        {metrics.conflicts.length ? (
                          <div className="mt-1 inline-flex items-center gap-1 text-11 text-danger-primary">
                            <AlertCircleOutline className="size-3" />{" "}
                            {t("workshop_planner.team.ledger.conflicts", { count: metrics.conflicts.length })}
                          </div>
                        ) : null}
                        {isAdmin || trainer.trainer_id === ownProfile?.user_id ? (
                          <div className="mt-2">
                            <TextButton
                              variant="primary"
                              size="md"
                              onClick={() => onManageSchedule(trainer.trainer_id)}
                              label={t("workshop_planner.team.ledger.manage_schedule")}
                            />
                          </div>
                        ) : null}
                      </div>
                    </article>
                  );
                })}
              </div>
              <div
                className="flex flex-wrap items-center gap-4 border-t border-subtle bg-surface-2 px-5 py-3 text-11 text-secondary"
                aria-label={t("workshop_planner.team.ledger.legend_aria")}
              >
                <span className="inline-flex items-center gap-1.5">
                  <span className="bg-success-secondary ring-success-primary/30 size-2.5 rounded-sm ring-1" />
                  {t("workshop_planner.team.ledger.legend_available")}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="bg-neutral-500/55 size-2.5 rounded-sm" />
                  {t("workshop_planner.team.ledger.legend_google_busy")}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="size-2.5 rounded-sm bg-accent-primary/70" />
                  {t("workshop_planner.team.ledger.legend_workshop")}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="border-danger-primary bg-danger-secondary size-2.5 rounded-sm border" />
                  {t("workshop_planner.team.ledger.legend_conflict")}
                </span>
                <span className="ml-auto">{t("workshop_planner.team.ledger.times_in", { timezone: timeZone })}</span>
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div className="flex min-h-56 flex-col items-center justify-center gap-3 px-5 text-center">
          <CalendarOutline className="size-8 text-placeholder" />
          <div>
            <h2 className="text-body-sm-medium">{t("workshop_planner.team.ledger.empty_title")}</h2>
            <p className="mt-1 text-body-xs-regular text-secondary">{t("workshop_planner.team.ledger.empty_hint")}</p>
          </div>
          {becomeTrainer && !hasActiveProfile ? (
            <Button
              variant="primary"
              size="md"
              stretch="auto"
              loading={becomeTrainer.busy}
              onClick={becomeTrainer.onClick}
              label={
                ownProfile
                  ? t("workshop_planner.team.ledger.reactivate_trainer")
                  : t("workshop_planner.team.ledger.become_trainer")
              }
            />
          ) : null}
        </div>
      )}
      {(cursorHistory.length > 0 || trainerPage?.next_cursor) && (
        <div className="flex items-center justify-end gap-2 border-t border-subtle px-5 py-3">
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            disabled={cursorHistory.length === 0}
            onClick={() => {
              setTrainerCursor(cursorHistory[cursorHistory.length - 1]);
              setCursorHistory((current) => current.slice(0, -1));
            }}
            label={t("workshop_planner.team.ledger.previous_trainers")}
          />
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            disabled={!trainerPage?.next_cursor}
            onClick={() => {
              setCursorHistory((current) => [...current, trainerCursor]);
              setTrainerCursor(trainerPage?.next_cursor ?? undefined);
            }}
            label={t("workshop_planner.team.ledger.next_trainers")}
          />
        </div>
      )}
    </section>
  );
}
