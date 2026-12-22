/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import { Button } from "@makeplane/propel/components/button";
import { Spinner } from "@plane/blocks/spinner";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { errorMessage } from "../shared/capacity-format.utils";
import { NotAuthorizedView } from "@/components/auth-screens/not-authorized-view";
import { PageHead } from "@/components/core/page-title";
import { useInstance } from "@/hooks/store/use-instance";
import { useUserPermissions } from "@/hooks/store/user";
import type { Route } from "./+types/page";
import { useCapacityData } from "../shared/use-capacity-data";
import { WeekStepper } from "../shared/week-stepper";
import { WorkshopPlanner } from "./workshop-planner";

/**
 * Workshop planning: what needs to happen, who can deliver it, and when.
 *
 * The planner reads the same `GET /capacity/` response the team ledger renders
 * -- it derives candidate slots from those intervals rather than asking the
 * server for them. Calling `useCapacityData` here composes the same SWR key the
 * ledger does, so the two routes share one request rather than doubling it.
 *
 * That window is now steerable from here. The planner previously read the week
 * but was never handed the setter, so it sat on whatever week you happened to
 * load it on -- you could not plan a workshop a fortnight out except by letting
 * the "find the first opening" search walk there on its own.
 */
function WorkshopPlannerPage({ params }: Route.ComponentProps) {
  const workspaceSlug = params.workspaceSlug;
  const { t } = useTranslation();
  const { config } = useInstance();
  const { allowPermissions } = useUserPermissions();
  // Plans belong to workspace members: the plans and workshop endpoints refuse
  // a guest, so a guest is told so instead of meeting a page of failed requests.
  const canPlan = allowPermissions(
    [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
    EUserPermissionsLevel.WORKSPACE,
    workspaceSlug
  );
  const featureEnabled = config?.is_google_calendar_capacity_enabled === true;
  const {
    capacity,
    capacityLoading,
    capacityError,
    trainersLoading,
    trainersError,
    mutateTrainers,
    refreshCapacity,
    weekStart,
    weekEnd,
    setWeekStart,
  } = useCapacityData(workspaceSlug, featureEnabled && canPlan);

  const dataError = capacityError || trainersError;
  const currentRange =
    capacity &&
    new Date(capacity.from).getTime() === weekStart.getTime() &&
    new Date(capacity.to).getTime() === weekEnd.getTime();
  const capacityState = dataError ? "error" : !currentRange || capacityLoading || trainersLoading ? "loading" : "ready";
  const retry = () => {
    void Promise.allSettled([mutateTrainers(), refreshCapacity()]);
  };

  if ((config && !featureEnabled) || !canPlan) return <NotAuthorizedView section="general" className="h-auto" />;

  return (
    <div className="h-full overflow-y-auto bg-surface-2">
      <PageHead title={t("workshop_planner.sidebar.planner")} />
      <div className="mx-auto flex max-w-[1440px] flex-col gap-5 p-4 md:p-6">
        <div className="flex justify-end">
          <WeekStepper weekStart={weekStart} weekEnd={weekEnd} onChange={setWeekStart} />
        </div>
        {capacity?.trainers.length ? (
          <WorkshopPlanner
            workspaceSlug={workspaceSlug}
            trainers={capacity.trainers}
            weekStart={weekStart}
            weekEnd={weekEnd}
            onViewWeek={setWeekStart}
            capacityState={capacityState}
            capacityError={dataError ? errorMessage(dataError, t("workshop_planner.page.retry_week")) : undefined}
            onRetry={retry}
          />
        ) : dataError ? (
          <section role="alert" className="rounded-xl border border-subtle bg-surface-1 p-6">
            <h1 className="text-body-sm-medium">{t("workshop_planner.page.load_failed")}</h1>
            <p className="mt-1 text-body-xs-regular text-secondary">
              {errorMessage(dataError, t("workshop_planner.try_again"))}
            </p>
            <div className="mt-3">
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                label={t("workshop_planner.retry")}
                onClick={retry}
              />
            </div>
          </section>
        ) : capacityLoading || trainersLoading || !config ? (
          <div className="flex items-center justify-center py-16">
            <Spinner />
          </div>
        ) : (
          <section className="rounded-xl border border-subtle bg-surface-1 p-6">
            <h1 className="text-body-sm-medium text-primary">{t("workshop_planner.page.no_trainers_title")}</h1>
            <p className="mt-1 text-body-xs-regular text-secondary">{t("workshop_planner.page.no_trainers_body")}</p>
          </section>
        )}
      </div>
    </div>
  );
}

export default observer(WorkshopPlannerPage);
