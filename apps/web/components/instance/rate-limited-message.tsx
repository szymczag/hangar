/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";

/** The instance read was refused with a 429; InstanceWrapper retries it. */
export function InstanceRateLimitedMessage() {
  const { t } = useTranslation();

  return (
    <div role="status" className="flex flex-col gap-2.5">
      <h1 className="text-left text-18 font-semibold text-primary">{t("instance_rate_limited.title")}</h1>
      <span className="text-left text-14 font-medium text-secondary">{t("instance_rate_limited.description")}</span>
    </div>
  );
}
