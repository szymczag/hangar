/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { validate as uuidValidate } from "uuid";
import type { TInvitationPathParams } from "./workspace-invitation";
import { getInvitationPathParams } from "./workspace-invitation";

// The invitation link the API mails:
// <web>/project-invitations/?invitation_id=…&slug=…&project_id=…&token=….
// As in a workspace invitation link, only a slug and UUIDs go into API paths.

export type TProjectInvitationPathParams = TInvitationPathParams & { projectId: string };
export type TProjectInvitationLink = TProjectInvitationPathParams & { token: string };

/** The checked parts of the link, or undefined when one is missing or malformed. */
export const getProjectInvitationLink = (
  searchParams: Pick<URLSearchParams, "get">
): TProjectInvitationLink | undefined => {
  const params = getInvitationPathParams(searchParams.get("slug"), searchParams.get("invitation_id"));
  const projectId = searchParams.get("project_id");
  const token = searchParams.get("token");
  if (!params || !projectId || !uuidValidate(projectId) || !token) return undefined;
  return { ...params, projectId, token };
};
