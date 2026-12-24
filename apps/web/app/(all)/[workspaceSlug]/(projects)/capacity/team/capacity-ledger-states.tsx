/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Button } from "@makeplane/propel/components/button";
import { AlertCircleOutline, CalendarOutline } from "@makeplane/propel/icons";
import { Spinner } from "@plane/blocks/spinner";
import { useTranslation } from "@plane/i18n";
import type { TTrainerProfile } from "@/services/capacity.service";
import { errorMessage } from "../shared/capacity-format.utils";
import { BecomeTrainerButton } from "./capacity-ledger-header";
import type { TBecomeTrainer } from "./capacity-ledger-header";

/** The first week is still loading. */
export function LedgerLoading() {
  return (
    <div className="grid min-h-56 place-items-center">
      <Spinner />
    </div>
  );
}

/** The first week could not be loaded, so there is nothing older to show. */
export function LedgerLoadFailed({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const { t } = useTranslation();
  return (
    <div role="alert" className="flex min-h-56 flex-col items-center justify-center gap-2 px-5 text-center">
      <AlertCircleOutline className="size-6 text-danger-primary" />
      <h2 className="text-body-sm-medium">{t("workshop_planner.team.ledger.load_failed")}</h2>
      <p className="text-body-xs-regular text-secondary">
        {errorMessage(error, t("workshop_planner.team.ledger.load_failed_hint"))}
      </p>
      <Button
        variant="secondary"
        size="md"
        stretch="auto"
        onClick={() => onRetry()}
        label={t("workshop_planner.retry")}
      />
    </div>
  );
}

type EmptyProps = {
  becomeTrainer: TBecomeTrainer | null;
  ownProfile: TTrainerProfile | null | undefined;
};

/** Nobody has opted in yet. */
export function LedgerEmpty({ becomeTrainer, ownProfile }: EmptyProps) {
  const { t } = useTranslation();
  const hasActiveProfile = ownProfile?.status === "active";
  return (
    <div className="flex min-h-56 flex-col items-center justify-center gap-3 px-5 text-center">
      <CalendarOutline className="size-8 text-placeholder" />
      <div>
        <h2 className="text-body-sm-medium">{t("workshop_planner.team.ledger.empty_title")}</h2>
        <p className="mt-1 text-body-xs-regular text-secondary">{t("workshop_planner.team.ledger.empty_hint")}</p>
      </div>
      {becomeTrainer && !hasActiveProfile ? (
        <BecomeTrainerButton becomeTrainer={becomeTrainer} ownProfile={ownProfile} />
      ) : null}
    </div>
  );
}
