/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { TextButton } from "@makeplane/propel/components/text-button";
import { AlertCircleOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import type { TCapacityInterval, TTrainerCapacity } from "@/services/capacity.service";
import { formatRange } from "../shared/capacity-timeline.utils";
import { availabilityLabel, formatMinutes, formatWeekdayDayMonth } from "../shared/capacity-format.utils";
import { useIntlLocale } from "../shared/use-intl-locale";
import { trainerDayMetrics } from "./capacity-ledger.utils";
import { TrainerDayTimeline } from "./trainer-day-timeline";

type TrainerProps = {
  trainer: TTrainerCapacity;
  dayStart: Date;
  dayEnd: Date;
  timeZone: string;
  /** Admins manage every schedule; a trainer manages their own. */
  canManage: boolean;
  onManageSchedule: (trainerId: string) => void;
};

/** A trainer's day as a card, for screens too narrow for the timeline. */
export function TrainerDayCard({ trainer, dayStart, dayEnd, timeZone, canManage, onManageSchedule }: TrainerProps) {
  const { t } = useTranslation();
  const locale = useIntlLocale();
  const metrics = trainerDayMetrics(trainer, dayStart, dayEnd);
  return (
    <article className="space-y-3 px-5 py-4">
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
        <span className="font-medium text-primary">{t("workshop_planner.team.ledger.available_label")}</span>{" "}
        <span className="text-secondary">
          {metrics.free.length
            ? metrics.free.map((range) => formatRange(range, locale, timeZone)).join(", ")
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
          <span>{t("workshop_planner.team.ledger.holds", { duration: formatMinutes(metrics.holdMinutes) })}</span>
        ) : null}
        {metrics.conflicts.length ? (
          <span className="inline-flex items-center gap-1 text-danger-primary">
            <AlertCircleOutline className="size-3" />{" "}
            {t("workshop_planner.team.ledger.conflicts", { count: metrics.conflicts.length })}
          </span>
        ) : null}
        {canManage ? (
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
}

/** A trainer's day as a row of the timeline table. */
export function TrainerDayRow({
  trainer,
  dayStart,
  dayEnd,
  layers,
  canManage,
  onManageSchedule,
}: Omit<TrainerProps, "timeZone"> & { layers?: Set<TCapacityInterval["kind"]> }) {
  const { t } = useTranslation();
  const metrics = trainerDayMetrics(trainer, dayStart, dayEnd);
  return (
    <article className="grid grid-cols-[210px_1fr_150px] items-center gap-5 px-5 py-5">
      <div>
        <h2 className="text-body-sm-medium text-primary">{trainer.display_name}</h2>
        <p className="mt-1 text-11 text-secondary">
          {availabilityLabel(trainer.availability_status, t)} · {trainer.timezone}
        </p>
      </div>
      <div>
        <TrainerDayTimeline trainer={trainer} dayStart={dayStart} dayEnd={dayEnd} layers={layers} />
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
        <div className="text-lg font-semibold text-primary tabular-nums">{formatMinutes(metrics.freeMinutes)}</div>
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
        {canManage ? (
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
}

/** What each colour on the timeline means, and which zone its times are in. */
export function LedgerLegend({ timeZone }: { timeZone: string }) {
  const { t } = useTranslation();
  return (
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
  );
}

type TableProps = Omit<TrainerProps, "trainer" | "canManage"> & {
  trainers: TTrainerCapacity[];
  layers?: Set<TCapacityInterval["kind"]>;
  /** A refresh failed; the rows are the last week that loaded. */
  refreshFailed: boolean;
  canManage: (trainer: TTrainerCapacity) => boolean;
};

/** The wide layout: one timeline row per trainer under a day heading. */
export function TrainerDayTable({
  trainers,
  dayStart,
  dayEnd,
  timeZone,
  layers,
  refreshFailed,
  canManage,
  onManageSchedule,
}: TableProps) {
  const { t } = useTranslation();
  const locale = useIntlLocale();
  return (
    <div className="hidden overflow-x-auto lg:block">
      <div className="min-w-[1120px]">
        {refreshFailed ? (
          <div role="status" className="border-b border-subtle bg-warning-secondary px-5 py-2 text-11 text-secondary">
            {t("workshop_planner.team.ledger.refreshing")}
          </div>
        ) : null}
        <div className="grid grid-cols-[210px_1fr_150px] items-end gap-5 border-b border-subtle bg-surface-2 px-5 py-3">
          <div className="text-11 font-semibold tracking-wide text-placeholder uppercase">
            {t("workshop_planner.team.ledger.column_trainer")}
          </div>
          <div className="text-11 font-semibold tracking-wide text-placeholder uppercase">
            {formatWeekdayDayMonth(dayStart, locale)}
          </div>
          <div className="text-right text-11 font-semibold tracking-wide text-placeholder uppercase">
            {t("workshop_planner.team.ledger.column_day_capacity")}
          </div>
        </div>
        <div className="divide-y divide-subtle">
          {trainers.map((trainer) => (
            <TrainerDayRow
              key={trainer.trainer_id}
              trainer={trainer}
              dayStart={dayStart}
              dayEnd={dayEnd}
              layers={layers}
              canManage={canManage(trainer)}
              onManageSchedule={onManageSchedule}
            />
          ))}
        </div>
        <LedgerLegend timeZone={timeZone} />
      </div>
    </div>
  );
}
