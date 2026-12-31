/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
// plane imports
import { EUserPermissions, EUserPermissionsLevel, PROJECT_ME_INFORMATION } from "@plane/constants";
// components
import { NotAuthorizedView } from "@/components/auth-screens/not-authorized-view";
import { CycleModuleListLayoutLoader } from "@/components/ui/loader/cycle-module-list-loader";
// hooks
import { useUserPermissions } from "@/hooks/store/user";
// store
import { isMemberInfoRefusal } from "@/store/user/base-permissions.store";

type Props = {
  workspaceSlug: string;
  projectId: string;
  /** Guests of the project may see this archive too. */
  allowGuests?: boolean;
  children: ReactNode;
};

/**
 * An archive whose list the API gives to the project's members and admins only, or to its guests too. The archives are outside the project
 * layout, so the role may still be loading; the list, which asks for its data once drawn, waits for it.
 */
export const MembersOnlyArchive = observer(function MembersOnlyArchive(props: Props) {
  const { workspaceSlug, projectId, allowGuests = false, children } = props;
  // store hooks
  const { allowPermissions, fetchUserProjectInfo, getProjectRoleByWorkspaceSlugAndProjectId } = useUserPermissions();
  // derived values
  const isRoleKnown = getProjectRoleByWorkspaceSlugAndProjectId(workspaceSlug, projectId) !== undefined;

  // No role can mean that the roles are still loading, that the project is too new to be among them, or that the user
  // is not in the project. Only the project itself can tell, as in the project layout.
  const { error } = useSWR(
    isRoleKnown ? null : PROJECT_ME_INFORMATION(workspaceSlug, projectId),
    () => fetchUserProjectInfo(workspaceSlug, projectId),
    { shouldRetryOnError: (requestError) => !isMemberInfoRefusal(requestError) }
  );

  if (!isRoleKnown && !isMemberInfoRefusal(error)) return <CycleModuleListLayoutLoader />;

  const canSeeArchive = allowPermissions(
    [EUserPermissions.ADMIN, EUserPermissions.MEMBER, ...(allowGuests ? [EUserPermissions.GUEST] : [])],
    EUserPermissionsLevel.PROJECT,
    workspaceSlug,
    projectId
  );
  return canSeeArchive ? children : <NotAuthorizedView className="h-full" />;
});
