/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";
import type { TTrainingReportRow, TTrainingSyncStatus } from "@/services/capacity.service";
import { formatHours } from "../shared/capacity-format.utils";

/** Why a row is not counted, in the words somebody planning staffing needs. */
const SYNC_KEYS: Record<TTrainingSyncStatus, string | null> = {
  ok: null,
  stale: "workshop_planner.reports.table.sync.stale",
  never_synced: "workshop_planner.reports.table.sync.never_synced",
  consent_missing: "workshop_planner.reports.table.sync.consent_missing",
  reauth_required: "workshop_planner.reports.table.sync.reauth_required",
  not_connected: "workshop_planner.reports.table.sync.not_connected",
  access_lost: "workshop_planner.reports.table.sync.access_lost",
};

const COLUMNS = [
  "trainer",
  "workshops",
  "sessions",
  "delivered",
  "buffer",
  "external_confirmed",
  "external_pending",
] as const;

/**
 * A row per trainer, saying plainly where a figure cannot be trusted.
 *
 * The external columns show a dash rather than zero for a trainer who is not
 * counted, because those two statements differ: a zero is a measurement, and a
 * dash is the absence of one.
 */
export function ReportTable({ rows }: { rows: TTrainingReportRow[] }) {
  const { t } = useTranslation();
  return (
    <div className="mt-4 overflow-x-auto">
      <table className="w-full text-left text-body-xs-regular">
        <thead className="text-secondary">
          <tr>
            {COLUMNS.map((column) => (
              <th key={column} className="px-3 py-2 font-medium">
                {t(`workshop_planner.reports.table.columns.${column}`)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.trainer_id} className="border-t border-subtle">
              <th scope="row" className="px-3 py-3 font-medium">
                {row.display_name}
                {!row.counts_towards_totals && (
                  <span className="font-normal mt-0.5 block text-warning-primary">
                    {t(SYNC_KEYS[row.sync_status] ?? "workshop_planner.reports.table.not_counted")}
                  </span>
                )}
              </th>
              <td className="px-3 py-3">{row.workshop_count}</td>
              <td className="px-3 py-3">{row.session_count}</td>
              <td className="px-3 py-3">{formatHours(row.delivery_minutes)}</td>
              <td className="px-3 py-3">{formatHours(row.buffer_minutes)}</td>
              <td className="px-3 py-3">
                {row.counts_towards_totals
                  ? `${row.external_confirmed_sessions} · ${formatHours(row.external_confirmed_minutes)}`
                  : "—"}
              </td>
              <td className="px-3 py-3">
                {row.counts_towards_totals
                  ? `${row.external_pending_sessions} · ${formatHours(row.external_pending_minutes)}`
                  : "—"}
              </td>
            </tr>
          ))}
          {rows.length === 0 && (
            <tr>
              <td colSpan={COLUMNS.length} className="px-3 py-6 text-center text-secondary">
                {t("workshop_planner.reports.table.empty")}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
