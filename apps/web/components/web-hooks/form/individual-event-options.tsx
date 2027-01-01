/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { Control } from "react-hook-form";
import { Controller } from "react-hook-form";
import { CheckboxField } from "@makeplane/propel/components/checkbox-field";
import { useTranslation } from "@plane/i18n";
import type { IWebhook } from "@plane/types";

export const INDIVIDUAL_WEBHOOK_OPTIONS: {
  key: keyof IWebhook;
  i18n_label: string;
  i18n_description: string;
}[] = [
  {
    key: "project",
    i18n_label: "common.projects",
    i18n_description: "workspace_settings.settings.webhooks.events.project.description",
  },
  {
    key: "cycle",
    i18n_label: "common.cycles",
    i18n_description: "workspace_settings.settings.webhooks.events.cycle.description",
  },
  {
    key: "issue",
    i18n_label: "common.work_items",
    i18n_description: "workspace_settings.settings.webhooks.events.work_item.description",
  },
  {
    key: "module",
    i18n_label: "common.modules",
    i18n_description: "workspace_settings.settings.webhooks.events.module.description",
  },
  {
    key: "issue_comment",
    i18n_label: "workspace_settings.settings.webhooks.events.work_item_comment.label",
    i18n_description: "workspace_settings.settings.webhooks.events.work_item_comment.description",
  },
];

type Props = {
  control: Control<IWebhook, any>;
};

export function WebhookIndividualEventOptions({ control }: Props) {
  const { t } = useTranslation();
  return (
    <div className="grid grid-cols-1 gap-x-4 gap-y-8 px-6 lg:grid-cols-2">
      {INDIVIDUAL_WEBHOOK_OPTIONS.map((option) => (
        <Controller
          key={option.key}
          control={control}
          name={option.key}
          render={({ field: { onChange, value } }) => (
            <CheckboxField
              name={option.key}
              label={t(option.i18n_label)}
              size="lg"
              description={t(option.i18n_description)}
              stretch="full"
              checked={value === true}
              onCheckedChange={onChange}
            />
          )}
        />
      ))}
    </div>
  );
}
