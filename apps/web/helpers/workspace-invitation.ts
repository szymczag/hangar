/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { validate as uuidValidate } from "uuid";
import type { IWorkspaceMemberInvitation } from "@plane/types";
import { SLUG_REGEX } from "@plane/utils";

// The invitation link the API mails: <web>/workspace-invitations/?invitation_id=…&slug=…&token=….
// The slug and the id go into API request paths, so only a workspace slug and a
// UUID are accepted. The join request and the redirect after it are built from
// these checked values, never from the invitation the API returns.

export type TInvitationPathParams = { slug: string; invitationId: string };

/** The checked slug and invitation id, or undefined when either is missing or malformed. */
export const getInvitationPathParams = (
  slug: string | null | undefined,
  invitationId: string | null | undefined
): TInvitationPathParams | undefined => {
  if (!slug || !invitationId) return undefined;
  if (!SLUG_REGEX.test(slug) || !uuidValidate(invitationId)) return undefined;
  return { slug, invitationId };
};

export type TInvitationState = "pending" | "expired" | "declined";

/**
 * What an unaccepted invitation can still do, by the rules of the API: an
 * answered one is over, and one without an expiry date counts as expired.
 */
export const getInvitationState = (
  invitation: Pick<IWorkspaceMemberInvitation, "responded_at" | "expires_at">,
  now: Date
): TInvitationState => {
  if (invitation.responded_at) return "declined";
  if (!invitation.expires_at || new Date(invitation.expires_at) <= now) return "expired";
  return "pending";
};
