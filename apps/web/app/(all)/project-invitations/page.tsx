/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import useSWR from "swr";
// plane imports
import { Button } from "@makeplane/propel/components/button";
import { EmptyStateDetailed } from "@plane/blocks/empty-state";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { renderFormattedDate } from "@plane/utils";
// components
import { LogoSpinner } from "@/components/common/logo-spinner";
// helpers
import { EPageTypes } from "@/helpers/authentication.helper";
import { getProjectInvitationLink } from "@/helpers/project-invitation";
import { getInvitationState } from "@/helpers/workspace-invitation";
// hooks
import { useUser, useUserProfile } from "@/hooks/store/user";
import { useWorkspace } from "@/hooks/store/use-workspace";
import { useAppRouter } from "@/hooks/use-app-router";
// wrappers
import { AuthenticationWrapper } from "@/lib/wrappers/authentication-wrapper";
// services
import projectMemberService from "@/services/project/project-member.service";

// Why the API refuses to add the person, which it says only when they accept.
// The invitation is not spent, so the same link works once the reason is gone.
const REFUSALS = {
  workspace_invitation_required: "former_member",
  sender_cannot_invite: "not_allowed",
} as const;

type TRefusal = (typeof REFUSALS)[keyof typeof REFUSALS];

const getRefusal = (error: unknown): TRefusal | undefined =>
  REFUSALS[(error as { code?: keyof typeof REFUSALS } | undefined)?.code as keyof typeof REFUSALS];

function ProjectInvitationPage() {
  // router
  const router = useAppRouter();
  const searchParams = useSearchParams();
  const link = getProjectInvitationLink(searchParams);
  // states
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [refusal, setRefusal] = useState<TRefusal | undefined>(undefined);
  // store hooks
  const { t } = useTranslation();
  const { data: currentUser, signOut } = useUser();
  const { data: userProfile } = useUserProfile();
  const { fetchWorkspaces } = useWorkspace();

  // The answer says whether the invitation is for the signed-in account, so it
  // is read again when the account changes. Signed out, the store holds the
  // body of the 401 answer, which has no id.
  const {
    data: invitation,
    error,
    isValidating,
    mutate,
  } = useSWR(link && `PROJECT_INVITATION_${link.invitationId}_${currentUser?.id ?? ""}`, () =>
    link ? projectMemberService.getProjectInvitation(link) : undefined
  );

  const projectPath = link && `/${link.slug}/projects/${link.projectId}/issues`;

  const answer = async (accepted: boolean) => {
    if (!link || !projectPath) return;
    setIsSubmitting(true);
    try {
      await projectMemberService.answerProjectInvitation(link, { accepted, token: link.token });
      // The project page looks the workspace up in this list.
      if (accepted) await fetchWorkspaces().catch(() => undefined);
      if (!accepted) router.replace("/");
      else if (userProfile?.is_onboarded) router.replace(projectPath);
      // A new account passes through onboarding, which then follows next_path.
      else router.replace(`/onboarding?next_path=${encodeURIComponent(projectPath)}`);
    } catch (err: unknown) {
      setIsSubmitting(false);
      const reason = getRefusal(err);
      setRefusal(reason);
      if (reason) return;
      setToast({ type: "error", title: t("error"), message: t("project_invitation.answer_failed") });
      // It may have expired or been withdrawn while the page was open.
      void mutate();
    }
  };

  const handleSignOut = () =>
    signOut().catch(() =>
      setToast({ type: "error", title: t("error"), message: t("project_invitation.sign_out_failed") })
    );

  const homeButton = (
    <Button
      variant="primary"
      size="lg"
      stretch="auto"
      label={t(currentUser?.id ? "project_invitation.go_home" : "project_invitation.sign_in")}
      nativeButton={false}
      render={<Link href="/" />}
    />
  );

  const renderContent = () => {
    const isMissing = (error as { response?: { status?: number } } | undefined)?.response?.status === 404;

    if (!link || !projectPath || isMissing)
      return (
        <EmptyStateDetailed
          align="center"
          assetKey="invalid-link"
          title={t("project_invitation.inactive_title")}
          description={t("project_invitation.inactive_description")}
          customButton={homeButton}
        />
      );

    if (!invitation)
      return error && !isValidating ? (
        <EmptyStateDetailed
          align="center"
          assetKey="invalid-link"
          title={t("project_invitation.load_failed_title")}
          description={t("project_invitation.load_failed_description")}
          actions={[{ label: t("project_invitation.try_again"), variant: "primary", onClick: () => void mutate() }]}
        />
      ) : (
        <LogoSpinner />
      );

    const project = invitation.project.name;
    const workspace = invitation.workspace.name;

    if (invitation.accepted && invitation.is_invitee)
      return (
        <EmptyStateDetailed
          align="center"
          assetKey="project"
          title={t("project_invitation.accepted_title", { project })}
          customButton={
            <Button
              variant="primary"
              size="lg"
              stretch="auto"
              label={t("open_project")}
              nativeButton={false}
              render={<Link href={projectPath} />}
            />
          }
        />
      );

    const state = getInvitationState(invitation, new Date());

    if (state === "declined")
      return (
        <EmptyStateDetailed
          align="center"
          assetKey="invalid-link"
          title={t("project_invitation.answered_title")}
          description={t("project_invitation.answered_description")}
          customButton={homeButton}
        />
      );

    if (state === "expired")
      return (
        <EmptyStateDetailed
          align="center"
          assetKey="invalid-link"
          title={t("project_invitation.expired_title", { project })}
          description={t("project_invitation.expired_description")}
        />
      );

    if (currentUser?.id && !invitation.is_invitee)
      return (
        <EmptyStateDetailed
          align="center"
          assetKey="inbox"
          title={t("project_invitation.wrong_account_title")}
          description={t("project_invitation.wrong_account_description", { email: currentUser.email })}
          actions={[{ label: t("sign_out"), variant: "primary", onClick: () => void handleSignOut() }]}
        />
      );

    if (refusal)
      return (
        <EmptyStateDetailed
          align="center"
          assetKey="invalid-link"
          title={t(`project_invitation.${refusal}_title`, { workspace })}
          description={t(`project_invitation.${refusal}_description`)}
          customButton={homeButton}
        />
      );

    return (
      <EmptyStateDetailed
        align="center"
        assetKey="inbox"
        title={t("project_invitation.title", { project })}
        description={t("project_invitation.description", {
          workspace,
          date: renderFormattedDate(new Date(invitation.expires_at)) ?? "",
        })}
        actions={[
          {
            label: t("project_invitation.accept"),
            variant: "primary",
            disabled: isSubmitting,
            onClick: () => void answer(true),
          },
          {
            label: t("project_invitation.ignore"),
            variant: "secondary",
            disabled: isSubmitting,
            onClick: () => void answer(false),
          },
        ]}
      />
    );
  };

  return (
    <AuthenticationWrapper pageType={EPageTypes.PUBLIC}>
      <div className="flex h-full w-full flex-col items-center justify-center px-3">{renderContent()}</div>
    </AuthenticationWrapper>
  );
}

export default observer(ProjectInvitationPage);
