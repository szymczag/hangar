/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { isEqual, pickBy } from "lodash-es";
import { v4 as uuidv4 } from "uuid";
import type { TIssue, TIssuePropertyValues } from "@plane/types";
import { UploadRateLimitError } from "./upload-rate-limit";
import type { TWorkItemCreatePayload } from "./work-item-property-values";

type TAttempt = { payload: TWorkItemCreatePayload; propertyValues: TIssuePropertyValues; copiesFrom?: string };

/** The attempts to create one work item. They share a key, so the server creates it once. */
export type TCreateAttempts = { key: string; sent: TAttempt[] };

export const newCreateAttempts = (): TCreateAttempts => ({ key: uuidv4(), sent: [] });

/** The bodies of creates answered with 400. The service rejects with the body alone, which has no status. */
const refusals = new WeakSet<object>();

/** Called by the service with the response of every failed create. */
export const noteFailedCreate = (response: { status?: number; data?: unknown } | undefined) => {
  if (response?.status === 400 && response.data && typeof response.data === "object") refusals.add(response.data);
};

/**
 * Whether the server refused the create, so that the attempt left no work item: a 400, or the hourly
 * limit of copies. The body alone does not say it, because a gateway's timeout can have one too.
 */
export const isRefusedCreate = (error: unknown): boolean =>
  error instanceof UploadRateLimitError || (typeof error === "object" && error !== null && refusals.has(error));

/**
 * What the server has of the current form, when an earlier attempt turns out to have created the work
 * item. Nothing says which one, because an answer can be lost before or after the server has read the
 * request. So only what every attempt said alike counts as saved, and the rest is to be sent again.
 */
export const savedByEarlierAttempt = ({ sent }: TCreateAttempts, existing: TIssue) => {
  const current = sent[sent.length - 1];
  // The key counts per project, so an attempt in another one did not create this work item.
  const attempts = sent.filter(({ payload }) => payload.project_id === current.payload.project_id);
  const { type_id: typeId, checklist_template_id: checklist } = current.payload;
  // A checklist can be chosen only for what becomes a Workshop with this save.
  const changesType = !!typeId && typeId !== existing.type_id;
  const saved: Partial<TIssue> = {
    ...pickBy(current.payload, (value, key) =>
      attempts.every(({ payload }) => isEqual(payload[key as keyof TIssue], value))
    ),
    ...(typeId ? { type_id: existing.type_id } : {}),
    id: existing.id,
    cycle_id: existing.cycle_id,
    module_ids: existing.module_ids,
  };
  return {
    saved,
    propertyValues: attempts.every(({ propertyValues }) => isEqual(propertyValues, current.propertyValues))
      ? current.propertyValues
      : undefined,
    changesType,
    /** Read only when a work item is created, so a change made between the attempts has no effect. */
    ignoresChoice: attempts.some(
      ({ payload, copiesFrom }) =>
        copiesFrom !== current.copiesFrom ||
        // Only an attempt with the type it has can have created it. A checklist is still added to what
        // becomes a Workshop now.
        (payload.type_id === existing.type_id &&
          payload.checklist_template_id !== checklist &&
          !(changesType && checklist !== undefined))
    ),
  };
};
