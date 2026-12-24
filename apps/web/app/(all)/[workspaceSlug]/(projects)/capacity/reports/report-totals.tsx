/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";
import type { TTrainingReportRow } from "@/services/capacity.service";
import { formatDateTime, formatHours } from "../shared/capacity-format.utils";
import { useIntlLocale } from "../shared/use-intl-locale";
import { rowTotal } from "./report-totals.utils";

/**
 * What the workspace ran this month, and how much of it is trustworthy.
 *
 * A trainer whose calendar could not be read is left out of every total and
 * counted separately. Folding them in at zero would read as "ran nothing" to
 * somebody deciding who takes the next workshop, which is the opposite of what
 * the data says.
 */

export function ReportTotals({ rows, dataAsOf }: { rows: TTrainingReportRow[]; dataAsOf: string | null | undefined }) {
  const { t } = useTranslation();
  const locale = useIntlLocale();
  const excluded = rows.filter((row) => !row.counts_towards_totals).length;
  const counted = rows.length - excluded;

  return (
    <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
      <h2 className="text-body-sm-medium">{t("workshop_planner.reports.totals.counted", { count: counted })}</h2>
      <span className="text-body-xs-regular text-secondary">
        {t("workshop_planner.reports.totals.summary", {
          workshops: rowTotal(rows, "workshop_count"),
          delivered: formatHours(rowTotal(rows, "delivery_minutes")),
          external: formatHours(rowTotal(rows, "external_confirmed_minutes")),
        })}
      </span>
      {dataAsOf && (
        <span className="text-body-xs-regular text-secondary">
          {t("workshop_planner.reports.totals.data_as_of", { date: formatDateTime(dataAsOf, locale) })}
        </span>
      )}
      {excluded > 0 && (
        <span className="text-body-xs-regular text-warning-primary">
          {t("workshop_planner.reports.totals.not_counted", { count: excluded })}
        </span>
      )}
    </div>
  );
}
