/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { redirect } from "react-router";
// plane imports
import { SitesProjectPublishService } from "@plane/services";
// components
import { LogoSpinner } from "@/components/common/logo-spinner";
// helpers
import { NOT_FOUND_PATH, projectAnchorRedirectPath, type ProjectAnchorLookup } from "@/helpers/project-anchor-redirect";
import type { Route } from "./+types/page";

const publishService = new SitesProjectPublishService();

export const clientLoader = async ({ params, request }: Route.ClientLoaderArgs) => {
  const { workspaceSlug, projectId } = params;

  // Validate required params
  if (!workspaceSlug || !projectId) {
    throw redirect(NOT_FOUND_PATH);
  }

  let lookup: ProjectAnchorLookup;
  try {
    const response = await publishService.retrieveSettingsByProjectId(workspaceSlug, projectId);
    lookup = { ok: true, entityName: response?.entity_name, anchor: response?.anchor };
  } catch (error) {
    lookup = { ok: false, status: (error as { status?: number } | undefined)?.status };
  }

  throw redirect(
    projectAnchorRedirectPath({
      workspaceSlug,
      projectId,
      search: new URL(request.url).searchParams,
      framed: window.self !== window.top,
      lookup,
    })
  );
};

export default function IssuesPage() {
  return (
    <div className="flex h-screen min-h-[500px] w-full items-center justify-center">
      <LogoSpinner />
    </div>
  );
}
