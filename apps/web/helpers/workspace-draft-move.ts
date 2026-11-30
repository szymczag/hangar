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
 * with what the move dialog shows. The work item endpoint refuses `type_id:
 * null` (an untyped work item is not allowed once types exist), and a draft
 * without a type carries exactly that, so an empty type is left out and the API
 * applies the project's default type, as it does for a new work item.
 */
export const buildDraftToIssuePayload = (
  draft: Partial<TWorkspaceDraftIssue>,
  formValues: Partial<TIssue>
): Partial<TWorkspaceDraftIssue> => {
  const payload = { ...draft, ...formValues } as Partial<TWorkspaceDraftIssue> & { type_id?: string | null };
  if (!payload.type_id) delete payload.type_id;
  return payload;
};

export type TSaveMovedWorkItemPropertyValues = (target: {
  issueId: string;
  projectId: string;
  issueTypeId: string | null | undefined;
}) => Promise<void>;

export type TDraftMoveResult =
  | { status: "moved"; issue: TIssue }
  | { status: "moved_without_properties"; issue: TIssue; error: unknown };

/**
 * Converts a workspace draft into a work item, then saves the dialog's custom
 * property values against the new work item. A draft is not a work item and has
 * no property values of its own, so nothing is written under the draft's id.
 * The values follow the type the API gave the work item, in its project.
 *
 * A failed conversion rejects. Once the work item exists the draft is gone, so a
 * failed property write is reported as `moved_without_properties` rather than as
 * a failed move.
 */
export const moveWorkspaceDraftToProject = async ({
  draft,
  formValues,
  moveIssue,
  savePropertyValues,
}: {
  draft: Partial<TWorkspaceDraftIssue>;
  formValues: Partial<TIssue>;
  moveIssue: (payload: Partial<TWorkspaceDraftIssue>) => Promise<TIssue>;
  savePropertyValues: TSaveMovedWorkItemPropertyValues;
}): Promise<TDraftMoveResult> => {
  const issue = await moveIssue(buildDraftToIssuePayload(draft, formValues));
  const projectId = issue?.project_id ?? draft.project_id;
  if (!issue?.id || !projectId) {
    return { status: "moved_without_properties", issue, error: new Error("The work item has no id or project") };
  }
  try {
    await savePropertyValues({ issueId: issue.id, projectId, issueTypeId: issue.type_id });
    return { status: "moved", issue };
  } catch (error) {
    return { status: "moved_without_properties", issue, error };
  }
};
