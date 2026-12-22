/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import useSWR from "swr";
import { Button } from "@makeplane/propel/components/button";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { NotAuthorizedView } from "@/components/auth-screens/not-authorized-view";
import { PageHead } from "@/components/core/page-title";
import { useInstance } from "@/hooks/store/use-instance";
import { useUserPermissions } from "@/hooks/store/user";
import { CapacityService } from "@/services/capacity.service";
import type { Route } from "./+types/page";
import { ScheduleEditor } from "../shared/schedule-editor";
import { useCapacityData } from "../shared/use-capacity-data";
import { formatLayerParam, parseLayerParam } from "../shared/capacity-timeline.utils";
import { LayerFilter } from "./layer-filter";
import { TrainingEventLinks } from "./training-event-links";
import { TrainingRules } from "./training-rules";
import { TeamWorkload } from "./team-workload";
import { CapacityLedger } from "./capacity-ledger";

const capacityService = new CapacityService();

/**
 * Who has time this week, and how it is already booked.
 *
 * Two things differ deliberately from the combined page this is replacing.
 *
 * Opting in as a trainer is not offered here. It is a personal action that only
 * looked at home in the ledger's header because there was nowhere else for it to
 * be; it belongs on `/capacity`, and the empty state points there.
 *
 * Editing a schedule is admin-only and opens over the page rather than pushing
 * the whole ledger down, which is what the inline editor used to do on a long
 * trainer list. A trainer editing their own hours does that on `/capacity`.
 */
export default function TeamCapacityPage({ params }: Route.ComponentProps) {
  const workspaceSlug = params.workspaceSlug;
  const { t } = useTranslation();
  const { config } = useInstance();
  const featureEnabled = config?.is_google_calendar_capacity_enabled === true;
  const { allowPermissions } = useUserPermissions();
  const isAdmin = allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.WORKSPACE);

  const data = useCapacityData(workspaceSlug, featureEnabled);
  const [editingTrainerId, setEditingTrainerId] = useState<string | null>(null);
  const [searchParams, setSearchParams] = useSearchParams();

  // In the URL rather than in state, like the week beside it: "here is the
  // week, showing only training" is a thing somebody pastes into a message.
  const layers = useMemo(() => parseLayerParam(searchParams.get("layers")), [searchParams]);
  const setLayers = (next: Parameters<typeof formatLayerParam>[0]) =>
    setSearchParams(
      (previous) => {
        const updated = new URLSearchParams(previous);
        const value = formatLayerParam(next);
        if (value) updated.set("layers", value);
        else updated.delete("layers");
        return updated;
      },
      { replace: true, preventScrollReset: true }
    );

  // Weekends off by default, and in the URL beside the week and the layers so a
  // link to "that Saturday" carries the weekend with it.
  const showWeekends = searchParams.get("weekends") === "1";
  const setShowWeekends = (next: boolean) =>
    setSearchParams(
      (previous) => {
        const updated = new URLSearchParams(previous);
        if (next) updated.set("weekends", "1");
        else updated.delete("weekends");
        return updated;
      },
      { replace: true, preventScrollReset: true }
    );

  const { data: ownProfile, mutate: mutateOwnProfile } = useSWR(
    featureEnabled ? ["capacity-trainer-self", workspaceSlug] : null,
    () => capacityService.getOwnTrainerProfile(workspaceSlug)
  );

  // Only an admin edits from here, so resolve against the trainer list alone --
  // the combined page also had to consider the viewer's own profile, because the
  // same state served the self-edit path.
  const editingProfile = data.trainers?.find((trainer) => trainer.user_id === editingTrainerId);

  if (config && !featureEnabled) return <NotAuthorizedView section="settings" className="h-auto" />;

  return (
    <div className="h-full overflow-y-auto bg-surface-2">
      <PageHead title={t("workshop_planner.team.page_title")} />
      <div className="mx-auto flex max-w-[1440px] flex-col gap-5 p-4 md:p-6">
        <LayerFilter layers={layers} onChange={setLayers} />

        <CapacityLedger
          layers={layers}
          showWeekends={showWeekends}
          onShowWeekends={setShowWeekends}
          data={data}
          isAdmin={isAdmin}
          ownProfile={ownProfile}
          onManageSchedule={(trainerId) => isAdmin && setEditingTrainerId(trainerId)}
          becomeTrainer={null}
        />

        <TeamWorkload trainers={data.capacity?.trainers ?? []} layers={layers} />
        <TrainingEventLinks
          workspaceSlug={workspaceSlug}
          trainer={data.capacity?.trainers.find((trainer) => trainer.trainer_id === ownProfile?.user_id)}
          onChanged={data.refreshCapacity}
        />
        {isAdmin && <TrainingRules workspaceSlug={workspaceSlug} onChanged={data.refreshCapacity} />}

        {isAdmin && editingProfile ? (
          <section
            aria-label={t("workshop_planner.team.manage_aria", { name: editingProfile.display_name })}
            className="flex flex-col gap-4 rounded-xl border border-subtle bg-surface-1 p-5"
          >
            <div className="flex items-center justify-between">
              <h2 className="text-body-sm-medium">
                {t("workshop_planner.team.managing", { name: editingProfile.display_name })}
              </h2>
              <Button
                variant="secondary"
                size="md"
                stretch="auto"
                onClick={() => setEditingTrainerId(null)}
                label={t("workshop_planner.team.close")}
              />
            </div>
            <ScheduleEditor
              key={`${editingProfile.id}-${editingProfile.schedule_revision}-schedule`}
              profile={editingProfile}
              workspaceSlug={workspaceSlug}
              onSaved={async () => {
                await Promise.all([data.mutateTrainers(), mutateOwnProfile()]);
                await data.refreshCapacity();
              }}
            />
          </section>
        ) : null}
      </div>
    </div>
  );
}
