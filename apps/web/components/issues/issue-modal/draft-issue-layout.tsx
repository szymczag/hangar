/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { isEmpty } from "lodash-es";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
// Hangar imports
import { useTranslation } from "@plane/i18n";
import { setToast } from "@plane/blocks/toast";
import type { TIssue } from "@plane/types";
import { isEmptyHtmlString } from "@plane/utils";
// hooks
import { useIssueModal } from "@/hooks/context/use-issue-modal";
import { useEditorAsset } from "@/hooks/store/use-editor-asset";
// helpers
import { isEditorAssetWorkPending } from "@/helpers/pending-editor-asset";
import { hasEnteredPropertyValues } from "@/helpers/workspace-draft-move";
import { useWorkspaceDraftIssues } from "@/hooks/store/workspace-draft";
// local imports
import { ConfirmIssueDiscard } from "../confirm-issue-discard";
import { IssueFormRoot } from "./form";
import type { IssueFormProps } from "./form";

export interface DraftIssueProps extends IssueFormProps {
  changesMade: Partial<TIssue> | null;
  onChange: (formData: Partial<TIssue> | null) => void;
  /** Binds the dialog's pasted images to the draft once it is saved. */
  onDraftCreated?: (draft: { id?: string; project_id?: string | null }) => Promise<void>;
  /** Whether the dialog's images are being copied into a newly chosen project. */
  isRelocatingAssets?: boolean;
}

export const DraftIssueLayout = observer(function DraftIssueLayout(props: DraftIssueProps) {
  const {
    changesMade,
    created,
    data,
    isRelocatingAssets = false,
    onChange,
    onClose,
    onDraftCreated,
    projectId,
  } = props;
  // states
  const [issueDiscardModal, setIssueDiscardModal] = useState(false);
  // router params
  const { workspaceSlug } = useParams();
  // store hooks
  const { issuePropertyValues } = useIssueModal();
  const { createIssue } = useWorkspaceDraftIssues();
  const { assetsUploadPercentage } = useEditorAsset();
  const { t } = useTranslation();
  // Fork (see FORK.md): a draft keeps no custom property values. Say so before
  // and after saving one, rather than dropping typed values silently.
  const dropsPropertyValues = hasEnteredPropertyValues(issuePropertyValues);

  const sanitizeChanges = (): Partial<TIssue> => {
    const sanitizedChanges = { ...changesMade };
    Object.entries(sanitizedChanges).forEach(([key, value]) => {
      const issueKey = key as keyof TIssue;
      if (value === null || value === undefined || value === "") delete sanitizedChanges[issueKey];
      if (typeof value === "object" && isEmpty(value)) delete sanitizedChanges[issueKey];
      if (Array.isArray(value) && value.length === 0) delete sanitizedChanges[issueKey];
      if (issueKey === "project_id") delete sanitizedChanges.project_id;
      if (issueKey === "priority" && value && value === "none") delete sanitizedChanges.priority;
      if (
        issueKey === "description_html" &&
        changesMade?.description_html &&
        isEmptyHtmlString(changesMade.description_html, ["img"])
      )
        delete sanitizedChanges.description_html;
    });
    return sanitizedChanges;
  };

  const handleClose = () => {
    // If the user is updating an existing work item, we don't need to show the discard modal
    if (data?.id || created) {
      onClose();
      setIssueDiscardModal(false);
    } else {
      if (changesMade) {
        const sanitizedChanges = sanitizeChanges();
        if (isEmpty(sanitizedChanges)) {
          onClose();
          setIssueDiscardModal(false);
        } else setIssueDiscardModal(true);
      } else {
        onClose();
        setIssueDiscardModal(false);
      }
    }
  };

  // An image still uploading, or still being copied into a newly chosen project,
  // is not bindable yet; saving now would leave it out of the draft, so every
  // save path waits until that work has finished.
  const refuseWhileUploading = () => {
    if (!isEditorAssetWorkPending({ uploadStatus: assetsUploadPercentage, isRelocatingAssets })) return false;
    setToast({ type: "error", title: `${t("error")}!`, message: t("editor_is_not_ready_to_discard_changes") });
    return true;
  };

  const handleCreateDraftIssue = async () => {
    if (!changesMade || !workspaceSlug || !projectId) return;
    if (refuseWhileUploading()) return;

    const payload = {
      ...changesMade,
      name: changesMade?.name && changesMade?.name?.trim() !== "" ? changesMade.name?.trim() : "Untitled",
      // Fork (see FORK.md row 347): the form's project; the prop is the one the dialog opened with.
      project_id: changesMade.project_id ?? projectId,
    };

    try {
      const response = await createIssue(workspaceSlug.toString(), payload);
      if (response) {
        await onDraftCreated?.({ id: response.id, project_id: response.project_id ?? projectId });
        setToast(
          dropsPropertyValues
            ? {
                type: "warning",
                title: t("workspace_draft_issues.toasts.created.success"),
                message: t("workspace_draft_issues.properties_not_kept"),
              }
            : {
                type: "success",
                title: `${t("success")}!`,
                message: t("workspace_draft_issues.toasts.created.success"),
              }
        );
        onChange(null);
        setIssueDiscardModal(false);
        onClose();
      }
    } catch (_error) {
      setToast({
        type: "error",
        title: `${t("error")}!`,
        message: t("workspace_draft_issues.toasts.created.error"),
      });
    }
  };

  const handleDraftAndClose = () => {
    const sanitizedChanges = sanitizeChanges();
    if (!data?.id && !created && !isEmpty(sanitizedChanges)) {
      if (refuseWhileUploading()) return;
      void handleCreateDraftIssue();
    }
    onClose();
  };

  return (
    <>
      <ConfirmIssueDiscard
        isOpen={issueDiscardModal}
        handleClose={() => setIssueDiscardModal(false)}
        onConfirm={handleCreateDraftIssue}
        note={dropsPropertyValues ? t("workspace_draft_issues.properties_not_kept") : undefined}
        onDiscard={() => {
          onChange(null);
          setIssueDiscardModal(false);
          onClose();
        }}
      />
      <IssueFormRoot {...props} onClose={handleClose} handleDraftAndClose={handleDraftAndClose} />
    </>
  );
});
