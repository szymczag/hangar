/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import useSWR from "swr";
// plane imports
import { AnchorButton } from "@makeplane/propel/components/anchor-button";
import { Button } from "@makeplane/propel/components/button";
import { EmptyStateDetailed } from "@plane/blocks/empty-state";
// components
import { LogoSpinner } from "@/components/common/logo-spinner";
// constants
import { WORKSPACE_INVITATION } from "@plane/constants";
// helpers
import { EPageTypes } from "@/helpers/authentication.helper";
import { getInvitationPathParams } from "@/helpers/workspace-invitation";
// hooks
import { useUser } from "@/hooks/store/user";
import { useAppRouter } from "@/hooks/use-app-router";
// wrappers
import { AuthenticationWrapper } from "@/lib/wrappers/authentication-wrapper";
import { WorkspaceService } from "@/services/workspace.service";
import { showExternalLinks } from "@/helpers/external-links";
import { useInstance } from "@/hooks/store/use-instance";
// services

// service initialization
const workspaceService = new WorkspaceService();

function WorkspaceInvitationPage() {
  const { config: instanceConfigForLinks } = useInstance();
  const linksAllowed = showExternalLinks(instanceConfigForLinks);
  // router
  const router = useAppRouter();
  // query params
  const searchParams = useSearchParams();
  // both go into API request paths: only a workspace slug and a UUID are used
  const invitationParams = getInvitationPathParams(searchParams.get("slug"), searchParams.get("invitation_id"));
  const token = searchParams.get("token");
  // store hooks
  const { data: currentUser } = useUser();

  const { data: invitationDetail, error } = useSWR(
    invitationParams && WORKSPACE_INVITATION(invitationParams.invitationId),
    invitationParams
      ? () => workspaceService.getWorkspaceInvitation(invitationParams.slug, invitationParams.invitationId)
      : null
  );

  const handleAccept = () => {
    if (!invitationDetail || !invitationParams) return;
    workspaceService
      .joinWorkspace(invitationParams.slug, invitationParams.invitationId, {
        accepted: true,
        token: token,
      })
      .then(() => {
        if (invitationDetail.email === currentUser?.email) {
          router.push(`/${invitationParams.slug}`);
        } else {
          router.push("/");
        }
        return undefined;
      })
      .catch((err: unknown) => console.error(err));
  };

  const handleReject = () => {
    if (!invitationDetail || !token || !invitationParams) return;
    void workspaceService
      .joinWorkspace(invitationParams.slug, invitationParams.invitationId, {
        accepted: false,
        token: token,
      })
      .then(() => {
        router.push("/");
        return undefined;
      })
      .catch((err: unknown) => console.error(err));
  };

  return (
    <AuthenticationWrapper pageType={EPageTypes.PUBLIC}>
      <div className="flex h-full w-full flex-col items-center justify-center px-3">
        {invitationDetail && !invitationDetail.responded_at ? (
          error ? (
            <EmptyStateDetailed
              align="center"
              assetKey="invalid-link"
              assetClassName="size-40"
              title="INVITATION NOT FOUND"
            />
          ) : (
            <EmptyStateDetailed
              align="center"
              assetKey="inbox"
              title={`You have been invited to ${invitationDetail.workspace.name}`}
              description="Your workspace is where you'll create projects, collaborate on your work items, and organize different streams of work in your Hangar account."
              actions={[
                { label: "Accept", variant: "primary", onClick: handleAccept },
                { label: "Ignore", variant: "secondary", onClick: handleReject },
              ]}
            />
          )
        ) : error || invitationDetail?.responded_at || !invitationParams ? (
          invitationDetail?.accepted ? (
            <EmptyStateDetailed
              align="center"
              assetKey="project"
              title={`You are already a member of ${invitationDetail.workspace.name}`}
              description="Your workspace is where you'll create projects, collaborate on your work items, and organize different streams of work in your Hangar account."
              customButton={
                <Button
                  variant="primary"
                  size="lg"
                  stretch="auto"
                  label="Continue to home"
                  nativeButton={false}
                  render={<Link href="/" />}
                />
              }
            />
          ) : (
            <EmptyStateDetailed
              align="center"
              assetKey="invalid-link"
              title="This invitation link is not active anymore."
              description="Your workspace is where you'll create projects, collaborate on your work items, and organize different streams of work in your Hangar account."
              customButton={
                <div className="flex flex-col items-center gap-4">
                  <Button
                    variant="primary"
                    size="lg"
                    stretch="auto"
                    label={!currentUser ? "Sign in to continue" : "Continue to home"}
                    nativeButton={false}
                    render={<Link href="/" />}
                  />
                  <div className="flex flex-wrap items-center justify-center gap-x-4 gap-y-2">
                    {linksAllowed && (
                      <>
                        <AnchorButton
                          variant="secondary"
                          size="md"
                          href="https://github.com/szymczag/hangar"
                          external
                          label="Star us on GitHub"
                        />
                        <AnchorButton
                          variant="secondary"
                          size="md"
                          href="https://github.com/szymczag/hangar/issues"
                          external
                          label="Open a GitHub issue"
                        />
                      </>
                    )}
                    <AnchorButton
                      variant="secondary"
                      size="md"
                      render={<Link href="/" />}
                      label="Or start from an empty project"
                    />
                  </div>
                </div>
              }
            />
          )
        ) : (
          <div className="flex h-full w-full items-center justify-center">
            <LogoSpinner />
          </div>
        )}
      </div>
    </AuthenticationWrapper>
  );
}

export default observer(WorkspaceInvitationPage);
