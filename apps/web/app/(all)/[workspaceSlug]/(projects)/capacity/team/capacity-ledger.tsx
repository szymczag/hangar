/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { TZDate } from "@date-fns/tz";
import { useViewerTimezone } from "../shared/viewer-timezone";
import { useMemo, useState } from "react";
import type { TCapacityInterval, TTrainerCapacity, TTrainerProfile } from "@/services/capacity.service";
import { dayBounds } from "../shared/capacity-timeline.utils";
import type { useCapacityData } from "../shared/use-capacity-data";
import { CapacityLedgerHeader } from "./capacity-ledger-header";
import type { TBecomeTrainer } from "./capacity-ledger-header";
import { TrainerPager } from "./capacity-ledger-pager";
import { LedgerEmpty, LedgerLoadFailed, LedgerLoading } from "./capacity-ledger-states";
import { TrainerDayCard, TrainerDayTable } from "./capacity-ledger-trainers";
import { DayTabs } from "./day-tabs";

type Props = {
  /** Everything the ledger reads comes from one hook, so the caller owns the week. */
  data: ReturnType<typeof useCapacityData>;
  isAdmin: boolean;
  ownProfile: TTrainerProfile | null | undefined;
  /** Opens the schedule editor for a trainer; the caller decides where that lives. */
  onManageSchedule: (trainerId: string) => void;
  /** Opting in is a personal action. `/capacity/team` passes null and links instead. */
  becomeTrainer: TBecomeTrainer | null;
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
  const canManage = (trainer: TTrainerCapacity) => isAdmin || trainer.trainer_id === ownProfile?.user_id;

  return (
    <section className="overflow-hidden rounded-xl border border-subtle bg-surface-1">
      <CapacityLedgerHeader
        becomeTrainer={becomeTrainer}
        ownProfile={ownProfile}
        weekStart={weekStart}
        weekEnd={weekEnd}
        onWeekChange={setWeekStart}
      />
      {(capacityLoading || trainersLoading) && !capacity ? (
        <LedgerLoading />
      ) : capacityError && !capacity ? (
        <LedgerLoadFailed error={capacityError} onRetry={() => refreshCapacity()} />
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
            {capacity.trainers.map((trainer) => (
              <TrainerDayCard
                key={trainer.trainer_id}
                trainer={trainer}
                dayStart={selectedDay.start}
                dayEnd={selectedDay.end}
                timeZone={timeZone}
                canManage={canManage(trainer)}
                onManageSchedule={onManageSchedule}
              />
            ))}
          </div>
          <TrainerDayTable
            trainers={capacity.trainers}
            dayStart={selectedDay.start}
            dayEnd={selectedDay.end}
            timeZone={timeZone}
            layers={layers}
            refreshFailed={Boolean(capacityError)}
            canManage={canManage}
            onManageSchedule={onManageSchedule}
          />
        </div>
      ) : (
        <LedgerEmpty becomeTrainer={becomeTrainer} ownProfile={ownProfile} />
      )}
      {(cursorHistory.length > 0 || trainerPage?.next_cursor) && (
        <TrainerPager
          trainerCursor={trainerCursor}
          setTrainerCursor={setTrainerCursor}
          cursorHistory={cursorHistory}
          setCursorHistory={setCursorHistory}
          nextCursor={trainerPage?.next_cursor}
        />
      )}
    </section>
  );
}
