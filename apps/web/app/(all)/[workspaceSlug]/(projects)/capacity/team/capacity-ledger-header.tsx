/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Button } from "@makeplane/propel/components/button";
import { CalendarOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import type { TTrainerProfile } from "@/services/capacity.service";
import { WeekStepper } from "../shared/week-stepper";

/** Opting in is a personal action. `/capacity/team` passes null and links instead. */
export type TBecomeTrainer = { onClick: () => void; busy: boolean };

type BecomeTrainerProps = {
  becomeTrainer: TBecomeTrainer;
  ownProfile: TTrainerProfile | null | undefined;
};

/** Opt in, or opt back in after a suspension. */
export function BecomeTrainerButton({ becomeTrainer, ownProfile }: BecomeTrainerProps) {
  const { t } = useTranslation();
  return (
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
  );
}

type HeaderProps = {
  /** Shown only to a person without an active trainer profile. */
  becomeTrainer: TBecomeTrainer | null;
  ownProfile: TTrainerProfile | null | undefined;
  weekStart: Date;
  weekEnd: Date;
  onWeekChange: (next: (current: Date) => Date) => void;
};

/** The ledger's title, the opt-in, and the week it shows. */
export function CapacityLedgerHeader({ becomeTrainer, ownProfile, weekStart, weekEnd, onWeekChange }: HeaderProps) {
  const { t } = useTranslation();
  const hasActiveProfile = ownProfile?.status === "active";
  return (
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
          <BecomeTrainerButton becomeTrainer={becomeTrainer} ownProfile={ownProfile} />
        ) : null}
        <WeekStepper weekStart={weekStart} weekEnd={weekEnd} onChange={onWeekChange} />
      </div>
    </div>
  );
}
