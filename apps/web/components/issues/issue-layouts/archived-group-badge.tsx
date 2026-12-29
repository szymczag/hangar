/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Badge } from "@makeplane/propel/components/badge";
import { useTranslation } from "@plane/i18n";

/** Says next to the name of a cycle or module group that it is archived. */
export function ArchivedGroupBadge() {
  const { t } = useTranslation();
  return (
    // The margin keeps the header as high as those without a badge.
    <span className="-my-0.5 flex-shrink-0">
      <Badge variant="neutral" size="xs" label={t("issue.archived_group.label")} />
    </span>
  );
}

/** The name of a group where only text fits: accessible names, tooltips and collapsed columns. */
export const getGroupLabel = (name: string, isArchived: boolean | undefined, t: (key: string) => string) =>
  isArchived ? `${name} (${t("issue.archived_group.label")})` : name;
