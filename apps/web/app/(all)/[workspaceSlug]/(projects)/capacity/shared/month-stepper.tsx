/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { ChevronLeftOutline, ChevronRightOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import { formatMonthYear, shiftMonth } from "./capacity-format.utils";
import { useIntlLocale } from "./use-intl-locale";

type Props = {
  monthStart: Date;
  onChange: (next: (current: Date) => Date) => void;
};

/**
 * Move the report a month at a time, and say which month you are on.
 *
 * The week stepper names both ends of its range because a Monday-to-Monday span
 * reads as eight days. A month needs no such care: naming it is unambiguous, so
 * this shows the month rather than a pair of dates.
 */
export function MonthStepper({ monthStart, onChange }: Props) {
  const { t } = useTranslation();
  const locale = useIntlLocale();
  return (
    <div className="flex items-center gap-2">
      <IconButton
        variant="secondary"
        size="md"
        icon={<Icon icon={ChevronLeftOutline} />}
        aria-label={t("workshop_planner.format.previous_month")}
        onClick={() => onChange((current) => shiftMonth(current, -1))}
      />
      <div className="min-w-40 text-center text-body-xs-medium">{formatMonthYear(monthStart, locale)}</div>
      <IconButton
        variant="secondary"
        size="md"
        icon={<Icon icon={ChevronRightOutline} />}
        aria-label={t("workshop_planner.format.next_month")}
        onClick={() => onChange((current) => shiftMonth(current, 1))}
      />
    </div>
  );
}
