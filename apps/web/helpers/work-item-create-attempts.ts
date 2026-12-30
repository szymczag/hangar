/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { isEqual, pickBy } from "lodash-es";
import { v4 as uuidv4 } from "uuid";
import type { TIssue, TIssuePropertyValues } from "@plane/types";
import type { TWorkItemCreatePayload } from "./work-item-property-values";

type TAttempt = { payload: TWorkItemCreatePayload; propertyValues: TIssuePropertyValues; copiesFrom?: string };

/** The attempts to create one work item. They share a key, so the server creates it once. */
export type TCreateAttempts = { key: string; sent: TAttempt[] };

export const newCreateAttempts = (): TCreateAttempts => ({ key: uuidv4(), sent: [] });

/**
 * What the server has of the current form, when an earlier attempt turns out to have created the work
 * item. Nothing says which one, because an answer can be lost before or after the server has read the
 * request. So only what every attempt said alike counts as saved, and the rest is to be sent again.
 */
export const savedByEarlierAttempt = ({ sent }: TCreateAttempts, existing: TIssue) => {
  const current = sent[sent.length - 1];
  // The key counts per project, so an attempt in another one did not create this work item.
  const attempts = sent.filter(({ payload }) => payload.project_id === current.payload.project_id);
  const { type_id: typeId } = current.payload;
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
        (!changesType && payload.checklist_template_id !== current.payload.checklist_template_id)
    ),
  };
};
