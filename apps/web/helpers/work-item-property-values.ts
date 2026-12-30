/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TIssue, TIssuePropertyValues } from "@plane/types";
import type { TChecklistReport } from "./workshop-checklist";

/**
 * A work item create body that carries its custom property values inline.
 * The create endpoints write them in the same transaction as the work item, and
 * refuse the whole request when a required value is missing, so a work item is
 * never left without its required values.
 */
export type TWorkItemCreatePayload = Partial<TIssue> & {
  property_values?: TIssuePropertyValues;
  copy_sub_items_from?: string;
  /** The checklist a new Workshop starts with; null for none, absent for the default one. */
  checklist_template_id?: string | null;
  /** The same for every attempt to create one work item, which the server then creates once. */
  idempotency_key?: string;
};

/**
 * The create response; the count comes only with `copy_sub_items_from`, the checklist only for a Workshop.
 * `already_created`: an earlier attempt with the same key made the work item, and this one changed nothing.
 */
export type TWorkItemCreateResponse = TIssue & {
  skipped_assignees?: number;
  checklist?: TChecklistReport;
  already_created?: boolean;
};

/**
 * The bundle for a work item of one type: every active property of that type
 * with what the dialog holds for it. Empty properties are sent too, so the
 * server checks the required ones rather than the bundle simply leaving them
 * out. Values held for another type are dropped; the server would refuse them.
 */
export const buildPropertyValuesBundle = (
  properties: ReadonlyArray<{ id: string }>,
  values: TIssuePropertyValues
): TIssuePropertyValues => {
  const bundle: TIssuePropertyValues = {};
  for (const property of properties) {
    bundle[property.id] = values[property.id] ?? [];
  }
  return bundle;
};

/** The create body with the property values inline. */
export const withInlinePropertyValues = (
  payload: Partial<TIssue>,
  propertyValues: TIssuePropertyValues
): TWorkItemCreatePayload => ({ ...payload, property_values: propertyValues });

const describeDetail = (detail: unknown): string | undefined => {
  if (detail === undefined || detail === null) return undefined;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => describeDetail(item) ?? "").join(" ") || undefined;
  if (typeof detail === "object") {
    return (
      Object.entries(detail)
        .map(([key, value]) => `${key}: ${describeDetail(value) ?? ""}`)
        .join("; ") || undefined
    );
  }
  return undefined;
};

/**
 * The server's reason for refusing the inline property values, if that is why
 * a create or a move failed. The services reject with either the response body
 * or the whole response, so both shapes are read.
 */
export const getPropertyValuesErrorMessage = (error: unknown): string | undefined => {
  if (!error || typeof error !== "object") return undefined;
  const body = error as { property_values?: unknown; data?: { property_values?: unknown } | null };
  return describeDetail(body.property_values ?? body.data?.property_values);
};
