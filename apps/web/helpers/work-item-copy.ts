/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { getUploadRateLimit, getUploadRateLimitMessage, MAX_WAIT_IN_SECONDS } from "./upload-rate-limit";
import { getPropertyValuesErrorMessage } from "./work-item-property-values";
import type { TWorkItemCreateResponse } from "./work-item-property-values";
import { getWorkshopErrorMessage } from "./workshop-checklist";

/** The most sub-work items one copy may include; the server refuses more. */
export const MAX_COPIED_SUB_ITEMS = 100;

type TCopySource = { issueId: string | undefined; projectId: string | null | undefined; count: number };

/** Whether a new work item in `projectId` can start with the source's sub-work items at all. */
export const offersSubItemsCopy = (source: TCopySource, projectId: string | null | undefined): boolean =>
  !!source.issueId && source.count > 0 && source.projectId === projectId;

/** The part of the create body that asks the server to copy them, or nothing. */
export const subItemsCopyPayload = (
  source: TCopySource,
  projectId: string | null | undefined,
  isEnabled: boolean
): { copy_sub_items_from?: string } =>
  isEnabled && source.count <= MAX_COPIED_SUB_ITEMS && offersSubItemsCopy(source, projectId)
    ? { copy_sub_items_from: source.issueId }
    : {};

type TTranslate = (key: string, params?: Record<string, unknown>) => string;

/** A successful create, with the number of tasks a new Workshop got from its checklist. */
export const getWorkItemCreatedMessage = (response: TWorkItemCreateResponse, t: TTranslate): string => {
  const count = response.checklist?.created ?? 0;
  return count > 0 ? t("workshop_checklist.created", { count }) : t("issue_created_successfully");
};

/** What a refused save says, or `fallback`. A copy over the hourly limit says how long to wait. */
export const getWorkItemCreateErrorMessage = (
  error: any,
  t: TTranslate,
  fallback: string,
  trainerMessage?: string
): string => {
  const limit = getUploadRateLimit(error);
  if (limit?.kind === "retry_after" && limit.seconds <= MAX_WAIT_IN_SECONDS)
    return t("work_item_copy.sub_items.rate_limited", { minutes: Math.ceil(limit.seconds / 60) });
  if (limit) return getUploadRateLimitMessage(error, { t, fallback });
  return (
    error?.error ??
    getWorkshopErrorMessage(error, t, trainerMessage) ??
    getPropertyValuesErrorMessage(error) ??
    fallback
  );
};
