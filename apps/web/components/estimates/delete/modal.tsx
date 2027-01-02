/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { observer } from "mobx-react";
// ui
import { Button } from "@makeplane/propel/components/button";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import {
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
// components
import { TextWithValue } from "@/components/common/text-with-value";
// hooks
import { useProjectEstimates } from "@/hooks/store/estimates";
import { useEstimate } from "@/hooks/store/estimates/use-estimate";
import { useProject } from "@/hooks/store/use-project";

type TDeleteEstimateModal = {
  workspaceSlug: string;
  projectId: string;
  estimateId: string | undefined;
  isOpen: boolean;
  handleClose: () => void;
};

export const DeleteEstimateModal = observer(function DeleteEstimateModal(props: TDeleteEstimateModal) {
  // props
  const { workspaceSlug, projectId, estimateId, isOpen, handleClose } = props;
  // hooks
  const { t } = useTranslation();
  const { areEstimateEnabledByProjectId, deleteEstimate } = useProjectEstimates();
  const { asJson: estimate } = useEstimate(estimateId);
  const { updateProject } = useProject();
  // states
  const [buttonLoader, setButtonLoader] = useState(false);

  const handleDeleteEstimate = async () => {
    if (!workspaceSlug || !projectId || !estimateId) return;
    setButtonLoader(true);
    try {
      await deleteEstimate(workspaceSlug, projectId, estimateId);
    } catch (_error) {
      setButtonLoader(false);
      setToast({
        type: "error",
        title: t("project_settings.estimates.toasts.deleted.error.title"),
        message: t("project_settings.estimates.toasts.deleted.error.message"),
      });
      return;
    }
    setToast({
      type: "success",
      title: t("project_settings.estimates.toasts.deleted.success.title"),
      message: t("project_settings.estimates.toasts.deleted.success.message"),
    });
    // The estimate is gone by now, so a failure here is not a failed deletion.
    try {
      if (areEstimateEnabledByProjectId(projectId)) {
        await updateProject(workspaceSlug, projectId, { estimate: null });
      }
    } catch (_error) {
      setToast({
        type: "error",
        title: t("project_settings.estimates.toasts.disabled.error.title"),
        message: t("project_settings.estimates.toasts.disabled.error.message"),
      });
    }
    setButtonLoader(false);
    handleClose();
  };

  return (
    <Dialog
      open={isOpen}
      disablePointerDismissal
      onOpenChange={(open, eventDetails) => {
        if (open) return;
        // The legacy modal took no `handleClose`, so Escape was swallowed: only Cancel closed it.
        if (eventDetails.reason === "escape-key") return;
        handleClose();
      }}
    >
      <DialogContent size="md">
        <DialogMain>
          {/* heading */}
          <DialogHeader>
            <DialogHeading>
              <DialogTitle>{t("project_settings.estimates.delete.title")}</DialogTitle>
            </DialogHeading>
          </DialogHeader>

          {/* estimate steps */}
          <DialogBody tabIndex={0}>
            <div className="text-body-sm-regular text-secondary">
              <TextWithValue text={(value) => t("project_settings.estimates.delete.description", { value })}>
                <span className="font-bold text-primary">{estimate?.name}</span>
              </TextWithValue>
            </div>
          </DialogBody>
        </DialogMain>

        <DialogActions>
          <Button
            variant="secondary"
            size="md"
            onClick={handleClose}
            disabled={buttonLoader}
            stretch="auto"
            label={t("common.cancel")}
          />
          <Button
            variant="danger"
            size="md"
            onClick={handleDeleteEstimate}
            disabled={buttonLoader}
            stretch="auto"
            label={buttonLoader ? t("common.deleting") : t("project_settings.estimates.delete.button")}
          />
        </DialogActions>
      </DialogContent>
    </Dialog>
  );
});
