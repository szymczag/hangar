/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";
import type { TCapacityInterval, TTrainerCapacity } from "@/services/capacity.service";
import { isOnlyTraining } from "../shared/capacity-timeline.utils";

const duration = (minutes: number) => `${Math.floor(minutes / 60)}h ${minutes % 60}m`;

export function TeamWorkload({
  trainers,
  layers,
}: {
  trainers: TTrainerCapacity[];
  layers?: Set<TCapacityInterval["kind"]>;
}) {
  const { t } = useTranslation();
  if (!trainers.some((trainer) => trainer.workload)) return null;
  // With only training on the timeline, the Hangar-side columns are noise:
  // the question being asked is about the calendar, not about delivery.
  const trainingOnly = layers ? isOnlyTraining(layers) : false;
  return (
    <section
      aria-label={t("workshop_planner.team.workload.title")}
      className="rounded-xl border border-subtle bg-surface-1 p-5"
    >
      <h2 className="text-body-sm-medium">{t("workshop_planner.team.workload.title")}</h2>
      <p className="mt-1 text-body-xs-regular text-secondary">{t("workshop_planner.team.workload.description")}</p>
      <div className="mt-4 overflow-x-auto">
        <table className="w-full text-left text-body-xs-regular">
          <thead className="text-secondary">
            <tr>
              {(trainingOnly
                ? (["trainer", "google_training", "pending_invitations"] as const)
                : ([
                    "trainer",
                    "workshops",
                    "sessions",
                    "delivery",
                    "buffer",
                    "reservations",
                    "google_training",
                    "pending_invitations",
                  ] as const)
              ).map((column) => (
                <th key={column} className="px-3 py-2 font-medium">
                  {t(`workshop_planner.team.workload.columns.${column}`)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {trainers.map((trainer) => {
              const workload = trainer.workload;
              return (
                <tr key={trainer.trainer_id} className="border-t border-subtle">
                  <th scope="row" className="px-3 py-3 font-medium">
                    {trainer.display_name}
                  </th>
                  {!trainingOnly && (
                    <>
                      <td className="px-3 py-3">{workload?.workshop_count ?? "—"}</td>
                      <td className="px-3 py-3">{workload?.session_count ?? "—"}</td>
                      <td className="px-3 py-3">{workload ? duration(workload.delivery_minutes) : "—"}</td>
                      <td className="px-3 py-3">{workload ? duration(workload.buffer_minutes) : "—"}</td>
                      <td className="px-3 py-3">
                        {workload ? `${workload.hold_count} · ${duration(workload.hold_minutes)}` : "—"}
                      </td>
                    </>
                  )}
                  <td className="px-3 py-3">
                    {trainer.training_status === "not_configured" || !trainer.training_workload
                      ? "—"
                      : `${trainer.training_workload.confirmed_sessions} · ${duration(trainer.training_workload.confirmed_minutes)}`}
                    {trainer.training_status && !["fresh", "not_configured"].includes(trainer.training_status) && (
                      <p className="text-danger-primary">
                        {trainer.training_status === "consent_required"
                          ? t("workshop_planner.team.workload.consent_required")
                          : t("workshop_planner.team.workload.unverified")}
                      </p>
                    )}
                  </td>
                  <td className="px-3 py-3">
                    {trainer.training_workload
                      ? `${trainer.training_workload.pending_sessions} · ${duration(trainer.training_workload.pending_minutes)}`
                      : "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
