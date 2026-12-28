/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useId } from "react";
import { useTranslation } from "@plane/i18n";
import { Switch } from "@makeplane/propel/components/switch";
import { MAX_COPIED_SUB_ITEMS } from "@/helpers/work-item-copy";

export type TCopySubItemsOption = {
  /** The project of the copied work item; the option applies only there. */
  projectId: string | null | undefined;
  count: number;
  isEnabled: boolean;
  onChange: (value: boolean) => void;
};

/** "Make a copy": whether the sub-work items of the source come along. */
export function IssueCopySubItems(props: Omit<TCopySubItemsOption, "projectId">) {
  const { count, isEnabled, onChange } = props;
  const { t } = useTranslation();
  const hintId = useId();
  const isTooMany = count > MAX_COPIED_SUB_ITEMS;
  const label = t("work_item_copy.sub_items.label", { count });

  return (
    <div className="flex flex-col gap-1 pt-3">
      <label className="inline-flex w-fit cursor-pointer items-center gap-1.5">
        <Switch
          size="sm"
          checked={isEnabled && !isTooMany}
          disabled={isTooMany}
          onCheckedChange={(checked) => onChange(checked)}
          aria-label={label}
          aria-describedby={hintId}
        />
        <span className="text-caption-sm-regular">{label}</span>
      </label>
      <p id={hintId} className="text-caption-sm-regular text-tertiary">
        {isTooMany
          ? t("work_item_copy.sub_items.too_many", { max: MAX_COPIED_SUB_ITEMS })
          : t("work_item_copy.sub_items.hint")}
      </p>
    </div>
  );
}
