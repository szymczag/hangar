/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TIssue, TIssuePropertyValues, TWorkspaceDraftIssue } from "@plane/types";

/**
 * Whether the dialog holds any custom property value. A draft keeps none, so
 * saving one with values entered must say they are not kept.
 */
export const hasEnteredPropertyValues = (values: TIssuePropertyValues | null | undefined): boolean =>
  Object.values(values ?? {}).some(
    (entry) => Array.isArray(entry) && entry.some((value) => value !== null && value !== undefined && value !== "")
  );

/**
 * The body for `POST /draft-to-issue/<draft_id>/`: the draft as stored, overlaid
 * with what the move dialog shows, and the dialog's custom property values. The
 * work item endpoint refuses `type_id: null` (an untyped work item is not allowed
 * once types exist), and a draft without a type carries exactly that, so an
 * empty type is left out and the API applies the project's default type, as it
 * does for a new work item.
 *
 * The property values travel inline: a draft is not a work item and has no
 * values of its own, and the API writes them with the work item it creates, in
 * one transaction. A missing required value refuses the move and keeps the
 * draft, rather than leaving a work item without it.
 */
export const buildDraftToIssuePayload = (
  draft: Partial<TWorkspaceDraftIssue>,
  formValues: Partial<TIssue>,
  propertyValues?: TIssuePropertyValues
): Partial<TWorkspaceDraftIssue> & { property_values?: TIssuePropertyValues } => {
  const payload = { ...draft, ...formValues } as Partial<TWorkspaceDraftIssue> & {
    type_id?: string | null;
    property_values?: TIssuePropertyValues;
  };
  if (!payload.type_id) delete payload.type_id;
  if (propertyValues) payload.property_values = propertyValues;
  else delete payload.property_values;
  return payload;
};

/**
 * Converts a workspace draft into a work item together with the dialog's
 * custom property values. Either both are saved or the conversion rejects and
 * the draft stays.
 */
export const moveWorkspaceDraftToProject = async ({
  draft,
  formValues,
  propertyValues,
  moveIssue,
}: {
  draft: Partial<TWorkspaceDraftIssue>;
  formValues: Partial<TIssue>;
  propertyValues: TIssuePropertyValues;
  moveIssue: (payload: Partial<TWorkspaceDraftIssue>) => Promise<TIssue>;
}): Promise<TIssue> => moveIssue(buildDraftToIssuePayload(draft, formValues, propertyValues));

/**
 * Whether a rejected move failed because the draft changed after the dialog
 * read it (409 from `draft-to-issue`). The server checks the draft it locks
 * against the one the request was checked with; the user reloads and retries.
 */
export const isDraftChangedError = (error: unknown): boolean =>
  !!error && typeof error === "object" && (error as { status?: unknown }).status === 409;
