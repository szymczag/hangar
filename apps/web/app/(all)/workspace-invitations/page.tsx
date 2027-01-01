/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useState } from "react";
import { observer } from "mobx-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import useSWR from "swr";
// plane imports
import { AnchorButton } from "@makeplane/propel/components/anchor-button";
import { Button } from "@makeplane/propel/components/button";
import { EmptyStateDetailed } from "@plane/blocks/empty-state";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { renderFormattedDate } from "@plane/utils";
// components
import { LogoSpinner } from "@/components/common/logo-spinner";
// constants
import { WORKSPACE_INVITATION } from "@plane/constants";
// helpers
import { EPageTypes } from "@/helpers/authentication.helper";
import { getInvitationPathParams, getInvitationState } from "@/helpers/workspace-invitation";
// hooks
import { useUser } from "@/hooks/store/user";
import { useWorkspace } from "@/hooks/store/use-workspace";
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
  const { t } = useTranslation();
  // router
  const router = useAppRouter();
  // query params
  const searchParams = useSearchParams();
  // both go into API request paths: only a workspace slug and a UUID are used
  const invitationParams = getInvitationPathParams(searchParams.get("slug"), searchParams.get("invitation_id"));
  const token = searchParams.get("token");
  // states
  const [isSubmitting, setIsSubmitting] = useState(false);
  // store hooks
  const { data: userData, signOut } = useUser();
  // signed out, the store holds the body of the 401 answer: only an id makes a user
  const currentUser = userData?.id ? userData : undefined;
  const { workspaces, fetchWorkspaces } = useWorkspace();

  const {
    data: invitationDetail,
    error,
    isValidating,
    mutate,
  } = useSWR(
    invitationParams && WORKSPACE_INVITATION(invitationParams.invitationId),
    invitationParams
      ? () => workspaceService.getWorkspaceInvitation(invitationParams.slug, invitationParams.invitationId)
      : null
  );

  // Signing in can add the membership and use the invitation up, so somebody
  // already in the workspace goes there whatever the link still answers.
  const joinedSlug =
    currentUser && Object.values(workspaces).some((workspace) => workspace.slug === invitationParams?.slug)
      ? invitationParams?.slug
      : undefined;

  useEffect(() => {
    if (joinedSlug) router.replace(`/${joinedSlug}`);
  }, [joinedSlug, router]);

  const respond = async (accepted: boolean) => {
    if (!invitationParams) return;
    setIsSubmitting(true);
    try {
      await workspaceService.joinWorkspace(invitationParams.slug, invitationParams.invitationId, { accepted, token });
      // The workspace page looks the workspace up in this list.
      if (accepted) await fetchWorkspaces().catch(() => undefined);
      router.replace(accepted ? `/${invitationParams.slug}` : "/");
    } catch (err: unknown) {
      setIsSubmitting(false);
      const reason = (err as { error?: string } | undefined)?.error;
      setToast({
        type: "error",
        title: "Error!",
        message: reason
          ? `${reason}. If you were invited more than once, use the link in the newest email.`
          : "Something went wrong. Please try again.",
      });
      // It may have expired or been withdrawn while the page was open.
      void mutate();
    }
  };

  const handleSignOut = () =>
    signOut().catch(() =>
      setToast({ type: "error", title: "Error!", message: "Failed to sign out. Please try again." })
    );

  const renderContent = () => {
    if (joinedSlug) return <LogoSpinner />;

    const isMissing = (error as { response?: { status?: number } } | undefined)?.response?.status === 404;

    if (invitationParams && !isMissing && !invitationDetail)
      return error && !isValidating ? (
        <EmptyStateDetailed
          align="center"
          assetKey="invalid-link"
          title="We could not load this invitation."
          description="The server did not answer. Your invitation has not changed."
          actions={[{ label: "Try again", variant: "primary", onClick: () => void mutate() }]}
        />
      ) : (
        <LogoSpinner />
      );

    if (invitationDetail?.accepted && !isMissing)
      return (
        <EmptyStateDetailed
          align="center"
          assetKey="project"
          title={t("workspace_invitation.already_member_title", { workspace: invitationDetail.workspace.name })}
          description={t("workspace_invitation.description")}
          customButton={
            <Button
              variant="primary"
              size="lg"
              stretch="auto"
              label={t("project_invitation.go_home")}
              nativeButton={false}
              render={<Link href="/" />}
            />
          }
        />
      );

    const invitationState = invitationDetail && !isMissing ? getInvitationState(invitationDetail, new Date()) : null;

    if (invitationDetail && invitationState === "expired")
      return (
        <EmptyStateDetailed
          align="center"
          assetKey="invalid-link"
          title={`Your invitation to ${invitationDetail.workspace.name} has expired`}
          description={
            invitationDetail.expires_at
              ? `It expired on ${renderFormattedDate(new Date(invitationDetail.expires_at))}. Ask the person who invited you to send it again.`
              : "Ask the person who invited you to send it again."
          }
        />
      );

    if (invitationDetail && invitationState === "pending") {
      if (currentUser && currentUser.email.toLowerCase() !== invitationDetail.email.toLowerCase())
        return (
          <EmptyStateDetailed
            align="center"
            assetKey="inbox"
            title={`This invitation is for ${invitationDetail.email}`}
            description={`You are signed in as ${currentUser.email}. Sign out, then open the link again and sign in as ${invitationDetail.email}.`}
            actions={[{ label: "Sign out", variant: "primary", onClick: () => void handleSignOut() }]}
          />
        );

      return (
        <EmptyStateDetailed
          align="center"
          assetKey="inbox"
          title={t("workspace_invitation.title", { workspace: invitationDetail.workspace.name })}
          description={t("workspace_invitation.description")}
          actions={[
            {
              label: t("project_invitation.accept"),
              variant: "primary",
              disabled: isSubmitting,
              onClick: () => void respond(true),
            },
            {
              label: t("project_invitation.ignore"),
              variant: "secondary",
              disabled: isSubmitting,
              onClick: () => void respond(false),
            },
          ]}
        />
      );
    }

    return (
      <EmptyStateDetailed
        align="center"
        assetKey="invalid-link"
        title={t("workspace_invitation.inactive_title")}
        description={t("workspace_invitation.description")}
        customButton={
          <div className="flex flex-col items-center gap-4">
            <Button
              variant="primary"
              size="lg"
              stretch="auto"
              label={!currentUser ? t("project_invitation.sign_in") : t("project_invitation.go_home")}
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
                    label={t("home.star_us_on_github")}
                  />
                  <AnchorButton
                    variant="secondary"
                    size="md"
                    href="https://github.com/szymczag/hangar/issues"
                    external
                    label={t("workspace_invitation.open_github_issue")}
                  />
                </>
              )}
              <AnchorButton
                variant="secondary"
                size="md"
                render={<Link href="/" />}
                label={t("workspace_invitation.start_from_empty_project")}
              />
            </div>
          </div>
        }
      />
    );
  };

  return (
    <AuthenticationWrapper pageType={EPageTypes.PUBLIC}>
      <div className="flex h-full w-full flex-col items-center justify-center px-3">{renderContent()}</div>
    </AuthenticationWrapper>
  );
}

export default observer(WorkspaceInvitationPage);
