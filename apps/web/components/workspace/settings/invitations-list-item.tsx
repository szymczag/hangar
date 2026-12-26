/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
// plane imports
import { ROLE, EUserPermissions } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import {
  ChevronDownOutline,
  DeleteOutline,
  LinkOutline,
  MailOutline,
  MoreHorizontalOutline,
} from "@makeplane/propel/icons";
import { Avatar } from "@makeplane/propel/components/avatar";
import { Badge } from "@makeplane/propel/components/badge";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@makeplane/propel/components/menu";
import type { TContextMenuItem } from "@plane/blocks/context-menu";
import { getRenderableItems, resolveItemVariant } from "@plane/blocks/context-menu";
import { Select, SelectDropdownPlacementContext } from "@plane/blocks/select";
import { setToast, useCopyWithToast } from "@plane/blocks/toast";
import { copyTextToClipboard, renderFormattedDate } from "@plane/utils";
// components
import { ConfirmWorkspaceMemberRemove } from "@/components/workspace/confirm-workspace-member-remove";
// helpers
import { canManageWorkspaceInvitation } from "@/helpers/workspace-invite-access";
import { getInvitationState } from "@/helpers/workspace-invitation";
// hooks
import { useInstance } from "@/hooks/store/use-instance";
import { useMember } from "@/hooks/store/use-member";
import { useUser, useUserPermissions } from "@/hooks/store/user";

type TRoleOption = { key: number; label: string };

type Props = {
  invitationId: string;
};

// The role list opens flush with the trigger's right edge, as `placement="bottom-end"` did.
const ROLE_DROPDOWN_PLACEMENT = { side: "bottom", align: "end" } as const;

export const WorkspaceInvitationsListItem = observer(function WorkspaceInvitationsListItem(props: Props) {
  const { invitationId } = props;
  // router
  const { workspaceSlug } = useParams();
  // states
  const [removeMemberModal, setRemoveMemberModal] = useState(false);
  const [isResending, setIsResending] = useState(false);
  // plane hooks
  const { t } = useTranslation();
  const copyWithToast = useCopyWithToast();
  // store hooks
  const { workspaceInfoBySlug } = useUserPermissions();
  const { data: currentUser } = useUser();
  const { config } = useInstance();
  const {
    workspace: {
      updateMemberInvitation,
      resendMemberInvitation,
      deleteMemberInvitation,
      getWorkspaceInvitationDetails,
    },
  } = useMember();
  // derived values
  const invitationDetails = getWorkspaceInvitationDetails(invitationId);
  const currentWorkspaceMemberInfo = workspaceInfoBySlug(workspaceSlug.toString());
  const currentWorkspaceRole = currentWorkspaceMemberInfo?.role;
  // Admins manage every invitation; a member, where the instance lets members
  // invite, only the ones they sent. The role select and the actions menu follow
  // the same rule as the server.
  const canManageInvitation = canManageWorkspaceInvitation(
    currentWorkspaceRole,
    config?.members_can_invite,
    invitationDetails?.created_by,
    currentUser?.id
  );
  const hasRoleChangeAccess = canManageInvitation;
  // non-admins can only assign roles up to their own
  const roleOptions: TRoleOption[] = Object.entries(ROLE)
    .map(([key, label]) => ({ key: parseInt(key, 10), label }))
    .filter(
      (role) =>
        !(currentWorkspaceRole && Number(currentWorkspaceRole) !== 20 && Number(currentWorkspaceRole) < role.key)
    );

  const handleRemoveInvitation = async () => {
    try {
      if (!workspaceSlug || !invitationDetails) return;

      await deleteMemberInvitation(workspaceSlug.toString(), invitationDetails.id);
      setToast({
        type: "success",
        title: "Success!",
        message: "Invitation removed successfully.",
      });
    } catch (err: unknown) {
      const error = err as { error?: string };
      setToast({
        type: "error",
        title: "Error!",
        message: error?.error || "Something went wrong. Please try again.",
      });
    }
  };

  if (!invitationDetails || !currentWorkspaceMemberInfo) return null;

  const invitationState = getInvitationState(invitationDetails, new Date());
  const expiryDate = invitationDetails.expires_at
    ? renderFormattedDate(new Date(invitationDetails.expires_at))
    : undefined;

  const handleResend = async () => {
    setIsResending(true);
    try {
      await resendMemberInvitation(workspaceSlug.toString(), invitationDetails.id);
      setToast({
        type: "success",
        title: "Success!",
        message: t("workspace_settings.settings.members.invitation.resent", { email: invitationDetails.email }),
      });
    } catch (err: unknown) {
      setToast({
        type: "error",
        title: "Error!",
        message: (err as { error?: string } | undefined)?.error || t("something_went_wrong_please_try_again"),
      });
    } finally {
      setIsResending(false);
    }
  };

  const handleCopyText = async () => {
    // new URL() throws on a malformed invite link; that is a failed copy too, inside the callback.
    await copyWithToast(
      () => copyTextToClipboard(new URL(invitationDetails.invite_link, window.location.origin).href),
      {
        title: t("common.link_copied"),
        message: t("entity.link_copied_to_clipboard", { entity: t("common.invite") }),
      }
    );
  };

  const MENU_ITEMS: TContextMenuItem[] = [
    {
      key: "copy-link",
      action: () => void handleCopyText(),
      title: t("common.actions.copy_link"),
      icon: LinkOutline,
      shouldRender: invitationState === "pending" && !!invitationDetails.invite_link,
    },
    {
      key: "resend",
      action: () => void handleResend(),
      title: t("common.resend"),
      icon: MailOutline,
      disabled: isResending,
      shouldRender: canManageInvitation && invitationState === "pending",
    },
    {
      key: "remove",
      action: () => {
        setRemoveMemberModal(true);
      },
      title: t("common.remove"),
      icon: DeleteOutline,
      shouldRender: canManageInvitation,
      variant: "danger",
    },
  ];

  return (
    <>
      <ConfirmWorkspaceMemberRemove
        isOpen={removeMemberModal}
        onClose={() => setRemoveMemberModal(false)}
        userDetails={{
          id: invitationDetails.id,
          display_name: `${invitationDetails.email}`,
        }}
        onSubmit={handleRemoveInvitation}
      />
      <div className="group flex h-full w-full items-center justify-between rounded px-3 py-4 hover:bg-layer-transparent-hover">
        <div className="flex items-center gap-x-4 gap-y-2">
          <Avatar
            size="lg"
            alt={invitationDetails.email}
            fallback={(invitationDetails.email ?? "?")[0]?.toUpperCase()}
          />
          <div>
            <h4 className="cursor-default text-body-xs-regular">{invitationDetails.email}</h4>
            {expiryDate && invitationState !== "declined" && (
              <p className="text-caption-sm-regular text-tertiary">
                {invitationState === "pending"
                  ? t("workspace_settings.settings.members.invitation.expires_on", { date: expiryDate })
                  : t("workspace_settings.settings.members.invitation.expired_on", { date: expiryDate })}
              </p>
            )}
          </div>
        </div>
        <div className="flex items-center gap-2 text-caption-sm-regular">
          {canManageInvitation && invitationState === "expired" && (
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              label={t("common.resend")}
              loading={isResending}
              onClick={() => void handleResend()}
            />
          )}
          {invitationState === "pending" && <Badge variant="warning" size="sm" label={t("common.pending")} />}
          {invitationState === "expired" && (
            <Badge variant="danger" size="sm" label={t("workspace_settings.settings.members.invitation.expired")} />
          )}
          {invitationState === "declined" && <Badge variant="neutral" size="sm" label={t("declined")} />}
          <SelectDropdownPlacementContext.Provider value={ROLE_DROPDOWN_PLACEMENT}>
            <Select<TRoleOption>
              value={roleOptions.find((role) => role.key === invitationDetails.role) ?? null}
              onChange={(val) => {
                const value = Number(val) as EUserPermissions;
                if (!workspaceSlug || !value) return;

                updateMemberInvitation(workspaceSlug.toString(), invitationDetails.id, {
                  role: value,
                }).catch((err: unknown) => {
                  const error = err as { error?: string };
                  setToast({
                    type: "error",
                    title: "Error!",
                    message: error?.error || "An error occurred while updating member role. Please try again.",
                  });
                });
              }}
              getValues={() => roleOptions}
              getOptionValue={(role) => String(role.key)}
              getOptionLabel={(role) => role.label}
              disabled={!hasRoleChangeAccess}
              showSearch={false}
              pinSelected={false}
            >
              <Select.Trigger<TRoleOption>
                variant="pill-sm"
                appendIcon={hasRoleChangeAccess ? <ChevronDownOutline /> : undefined}
              >
                <span className="min-w-0 truncate">{ROLE[invitationDetails.role]}</span>
              </Select.Trigger>
            </Select>
          </SelectDropdownPlacementContext.Provider>
          {canManageInvitation && (
            <Menu>
              <MenuTrigger
                render={
                  <IconButton
                    variant="ghost"
                    size="sm"
                    aria-label={t("aria_labels.common.more_actions")}
                    icon={<Icon icon={MoreHorizontalOutline} />}
                  />
                }
              />
              <MenuContent side="bottom" align="end">
                {getRenderableItems(MENU_ITEMS).map((item) => (
                  <MenuItem
                    key={item.key}
                    variant={resolveItemVariant(item)}
                    icon={item.icon ? <Icon icon={item.icon} /> : undefined}
                    label={item.title ?? ""}
                    description={item.description}
                    disabled={item.disabled}
                    onClick={() => {
                      item.action();
                    }}
                  />
                ))}
              </MenuContent>
            </Menu>
          )}
        </div>
      </div>
    </>
  );
});
