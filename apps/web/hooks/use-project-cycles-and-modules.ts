/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useParams } from "next/navigation";
import useSWR from "swr";
import { useCycle } from "./store/use-cycle";
import { useModule } from "./store/use-module";

/**
 * Loads the project's cycles and modules, unless they are there already, for a page outside the project layout, which
 * loads them for every page in it. Lists take their columns and the names on the cards from them.
 */
export const useProjectCyclesAndModules = () => {
  const params = useParams();
  const workspaceSlug = params.workspaceSlug?.toString() ?? "";
  const projectId = params.projectId?.toString() ?? "";
  const { getProjectCycleDetails, fetchAllCycles } = useCycle();
  const { getProjectModuleDetails, fetchModules } = useModule();

  useSWR(getProjectCycleDetails(projectId) ? null : `CYCLES_OUTSIDE_PROJECT_LAYOUT_${workspaceSlug}_${projectId}`, () =>
    fetchAllCycles(workspaceSlug, projectId)
  );
  useSWR(
    getProjectModuleDetails(projectId) ? null : `MODULES_OUTSIDE_PROJECT_LAYOUT_${workspaceSlug}_${projectId}`,
    () => fetchModules(workspaceSlug, projectId)
  );
};
