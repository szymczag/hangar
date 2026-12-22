/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import useSWR from "swr";
import { Button } from "@makeplane/propel/components/button";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { useInstance } from "@/hooks/store/use-instance";
import { CapacityService } from "@/services/capacity.service";

const capacityService = new CapacityService();

/** What the card says about the project's Workshops. */
function workshopsDescription(
  data: { enabled: boolean; workshop_count: number },
  t: (key: string, params?: Record<string, unknown>) => string
) {
  if (!data.enabled) return t("workshop_planner.workshops_card.off_description");
  if (data.workshop_count > 0)
    return t("workshop_planner.workshops_card.in_use_description", { count: data.workshop_count });
  return t("workshop_planner.workshops_card.on_description");
}

/**
 * Whether this project holds training.
 *
 * The Workshop type used to arrive in every project as soon as anybody in the
 * workspace became a trainer, which put a training-specific type in the picker of
 * projects with nothing to do with training. A project now opts in here, and only
 * its administrators decide.
 *
 * Turning it off is refused while the project holds a Workshop, and the button
 * says so before anybody presses it rather than after: those Workshops would be
 * left as work items of a type their own project no longer offers.
 */
export function WorkshopsCard({
  workspaceSlug,
  projectId,
  isAdmin,
  onChanged,
}: {
  workspaceSlug: string;
  projectId: string;
  isAdmin: boolean;
  onChanged: () => void;
}) {
  const { t } = useTranslation();
  const { config } = useInstance();
  const capacityEnabled = config?.is_google_calendar_capacity_enabled === true;
  const [busy, setBusy] = useState(false);
  const { data, mutate } = useSWR(capacityEnabled ? ["project-workshops", workspaceSlug, projectId] : null, () =>
    capacityService.getProjectWorkshops(workspaceSlug, projectId)
  );

  if (!capacityEnabled || !data) return null;

  const inUse = data.workshop_count > 0;

  const toggle = async (enabled: boolean) => {
    setBusy(true);
    try {
      await mutate(await capacityService.setProjectWorkshops(workspaceSlug, projectId, enabled), false);
      onChanged();
      setToast({
        type: "success",
        title: enabled
          ? t("workshop_planner.workshops_card.enabled_toast_title")
          : t("workshop_planner.workshops_card.disabled_toast_title"),
        message: enabled
          ? t("workshop_planner.workshops_card.enabled_toast_message")
          : t("workshop_planner.workshops_card.disabled_toast_message"),
      });
    } catch (cause) {
      const message =
        cause && typeof cause === "object" && "error" in cause && typeof cause.error === "string"
          ? cause.error
          : t("workshop_planner.try_again");
      setToast({ type: "error", title: t("workshop_planner.workshops_card.change_failed"), message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex items-center justify-between gap-4 rounded-lg border border-subtle p-4">
      <div>
        <p className="text-body-sm-medium">
          {data.enabled ? t("workshop_planner.workshops_card.enabled") : t("workshop_planner.workshops_card.disabled")}
        </p>
        <p className="text-body-xs-regular text-tertiary">{workshopsDescription(data, t)}</p>
        {!isAdmin ? (
          <p className="mt-1 text-body-xs-regular text-tertiary">{t("workshop_planner.workshops_card.admin_only")}</p>
        ) : null}
      </div>
      {isAdmin &&
        (data.enabled ? (
          <Button
            variant="secondary"
            size="md"
            stretch="auto"
            label={t("workshop_planner.workshops_card.turn_off")}
            disabled={busy || inUse}
            onClick={() => void toggle(false)}
          />
        ) : (
          <Button
            variant="primary"
            size="md"
            stretch="auto"
            label={busy ? t("workshop_planner.workshops_card.enabling") : t("workshop_planner.workshops_card.enable")}
            disabled={busy}
            onClick={() => void toggle(true)}
          />
        ))}
    </div>
  );
}
