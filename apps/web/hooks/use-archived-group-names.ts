/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { sortBy } from "lodash-es";
import { useParams } from "next/navigation";
import useSWR from "swr";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import type { TGroupedIssues, TIssueGroupByOptions, TSubGroupedIssues } from "@plane/types";
import { getFilledGroupIds, getUnlistedGroupIds } from "@/helpers/work-item-hierarchy-groups";
import { useCycle } from "./store/use-cycle";
import { useModule } from "./store/use-module";
import { useUserPermissions } from "./store/user";

/**
 * Loads the names of the archived cycles and modules the work items are grouped by. The project loads only its active
 * ones, so a group that is not among them is archived, or was made after they loaded. Sends nothing without such a
 * group. Guests have no archive pages, so for them only the second case is looked up.
 */
export const useArchivedGroupNames = (
  groupedIssueIds: TGroupedIssues | TSubGroupedIssues | undefined,
  groupBy: TIssueGroupByOptions | null | undefined,
  subGroupBy?: TIssueGroupByOptions | null
) => {
  const params = useParams();
  const workspaceSlug = params.workspaceSlug?.toString() ?? "";
  const projectId = params.projectId?.toString() ?? "";
  const { getProjectCycleDetails, getCycleById, fetchArchivedCycles, fetchAllCycles } = useCycle();
  const { getProjectModuleDetails, getModuleById, fetchArchivedModules, fetchModules } = useModule();
  const { allowPermissions } = useUserPermissions();
  const canSeeArchives = allowPermissions(
    [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
    EUserPermissionsLevel.PROJECT
  );

  const getUnnamed = (
    type: "cycle" | "module",
    listed: { id: string }[] | null,
    getById: (id: string) => unknown
  ): string[] => {
    const level = groupBy === type ? "group" : subGroupBy === type ? "sub_group" : undefined;
    if (!level || !listed) return [];
    return getUnlistedGroupIds(getFilledGroupIds(groupedIssueIds, level), listed).filter((id) => !getById(id));
  };
  const getKey = (type: string, ids: string[]) =>
    ids.length > 0 && workspaceSlug
      ? `ARCHIVED_GROUPS_${type}_${projectId}_${canSeeArchives}_${sortBy(ids).join()}`
      : null;
  const options = { revalidateIfStale: false, revalidateOnFocus: false, revalidateOnReconnect: false };

  const cycleIds = getUnnamed("cycle", getProjectCycleDetails(projectId), getCycleById);
  useSWR(
    getKey("CYCLE", cycleIds),
    async () => {
      if (canSeeArchives) await fetchArchivedCycles(workspaceSlug, projectId);
      if (cycleIds.some((id) => !getCycleById(id))) await fetchAllCycles(workspaceSlug, projectId);
    },
    options
  );

  const moduleIds = getUnnamed("module", getProjectModuleDetails(projectId), getModuleById);
  useSWR(
    getKey("MODULE", moduleIds),
    async () => {
      if (canSeeArchives) await fetchArchivedModules(workspaceSlug, projectId);
      if (moduleIds.some((id) => !getModuleById(id))) await fetchModules(workspaceSlug, projectId);
    },
    options
  );
};
