/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { ALL_ISSUES } from "@plane/constants";
import type { TGroupedIssues, TIssue, TSubGroupedIssues } from "@plane/types";

/**
 * The group ids present in a grouped response. Parent and Epic groups are not a
 * fixed list like states or priorities, so their columns come from the response.
 */
export const getResponseGroupIds = (
  groupedIssueIds: TGroupedIssues | TSubGroupedIssues | undefined,
  level: "group" | "sub_group" = "group"
): string[] => {
  if (!groupedIssueIds || Array.isArray(groupedIssueIds)) return [];
  if (level === "group") return Object.keys(groupedIssueIds);
  const subGroupIds = new Set<string>();
  Object.values(groupedIssueIds).forEach((group) => {
    if (group && !Array.isArray(group)) Object.keys(group).forEach((subGroupId) => subGroupIds.add(subGroupId));
  });
  return Array.from(subGroupIds);
};

/** The groups of a grouped response that hold a work item, or the given one. The API also names empty ones. */
export const getFilledGroupIds = (
  groupedIssueIds: TGroupedIssues | TSubGroupedIssues | undefined,
  level: "group" | "sub_group" = "group",
  issueId?: string
): string[] => {
  const isFilled = (issueIds: string[]) => (issueId ? issueIds.includes(issueId) : issueIds.length > 0);
  const filledGroupIds = new Set<string>();
  Object.entries((groupedIssueIds ?? {}) as Record<string, string[] | TGroupedIssues>).forEach(([groupId, group]) => {
    if (Array.isArray(group)) {
      if (level === "group" && isFilled(group)) filledGroupIds.add(groupId);
      return;
    }
    Object.entries(group ?? {}).forEach(([subGroupId, issueIds]) => {
      if (isFilled(issueIds)) filledGroupIds.add(level === "group" ? groupId : subGroupId);
    });
  });
  return Array.from(filledGroupIds);
};

/** The groups that are not among the project's own cycles or modules: archived ones, or ones not loaded yet. */
export const getUnlistedGroupIds = (groupIds: string[] | undefined, listed: { id: string }[]): string[] => {
  const listedIds = new Set(listed.map(({ id }) => id));
  return (groupIds ?? []).filter((id) => id !== "None" && id !== ALL_ISSUES && !listedIds.has(id));
};

/** The name of a group where only text fits: accessible names, tooltips and collapsed columns. */
export const getGroupLabel = (name: string, isArchived: boolean | undefined, t: (key: string) => string) =>
  isArchived ? `${name} (${t("issue.archived_group.label")})` : name;

/** Work item groups in identifier order; unresolved ones last. The "None" group is left to the caller. */
export const orderWorkItemGroups = (
  groupIds: string[] | undefined,
  getWorkItem: (workItemId: string) => TIssue | undefined
): { workItemId: string; workItem: TIssue | undefined }[] => {
  const groups: { workItemId: string; workItem: TIssue | undefined }[] = [];
  for (const groupId of groupIds ?? []) {
    if (groupId === "None" || groupId === ALL_ISSUES) continue;
    groups.push({ workItemId: groupId, workItem: getWorkItem(groupId) });
  }
  // `toSorted` needs a newer lib target than this app compiles against, and the
  // array is local, so sorting it in place is safe.
  // oxlint-disable-next-line no-array-sort
  groups.sort(
    (first, second) =>
      (first.workItem?.sequence_id ?? Number.MAX_SAFE_INTEGER) -
      (second.workItem?.sequence_id ?? Number.MAX_SAFE_INTEGER)
  );
  return groups;
};
