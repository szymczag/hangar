/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";
import { observer } from "mobx-react";
// plane imports
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
// components
import { NotAuthorizedView } from "@/components/auth-screens/not-authorized-view";
import { CycleModuleListLayoutLoader } from "@/components/ui/loader/cycle-module-list-loader";
// hooks
import { useUserPermissions } from "@/hooks/store/user";

type Props = {
  workspaceSlug: string;
  projectId: string;
  children: ReactNode;
};

/**
 * An archive whose list the API gives to the project's members and admins only. The archives are outside the project
 * layout, so the role may still be loading; the list, which asks for its data once drawn, waits for it.
 */
export const MembersOnlyArchive = observer(function MembersOnlyArchive(props: Props) {
  const { workspaceSlug, projectId, children } = props;
  // store hooks
  const { allowPermissions, getProjectRoleByWorkspaceSlugAndProjectId } = useUserPermissions();

  if (getProjectRoleByWorkspaceSlugAndProjectId(workspaceSlug, projectId) === undefined)
    return <CycleModuleListLayoutLoader />;

  const canSeeArchive = allowPermissions(
    [EUserPermissions.ADMIN, EUserPermissions.MEMBER],
    EUserPermissionsLevel.PROJECT,
    workspaceSlug,
    projectId
  );
  return canSeeArchive ? children : <NotAuthorizedView className="h-full" />;
});
