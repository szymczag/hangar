/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
import { isEqual, omit, pickBy, xor } from "lodash-es";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
// Hangar imports
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { useTranslation } from "@plane/i18n";
import { setToast } from "@plane/blocks/toast";
import type { TBaseIssue, TIssue } from "@plane/types";
import { EFileAssetType, EIssuesStoreType } from "@plane/types";
// hooks
import { useIssueModal } from "@/hooks/context/use-issue-modal";
import { useCycle } from "@/hooks/store/use-cycle";
import { useEditorAsset } from "@/hooks/store/use-editor-asset";
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useIssues } from "@/hooks/store/use-issues";
import { useModule } from "@/hooks/store/use-module";
import { useProject } from "@/hooks/store/use-project";
import { useIssueStoreType } from "@/hooks/use-issue-layout-store";
import { useIssuesActions } from "@/hooks/use-issues-actions";
import { useSubItemsCopy } from "@/hooks/use-sub-items-copy";
// services
import { FileService } from "@/services/file.service";
const fileService = new FileService();
// helpers
import {
  bindPendingEditorAssets,
  pendingAssetIdsInProject,
  relocatePendingEditorAssets,
} from "@/helpers/pending-editor-asset";
import type { TPendingEditorAsset } from "@/helpers/pending-editor-asset";
import { getWorkItemCreateErrorMessage, getWorkItemCreatedMessage } from "@/helpers/work-item-copy";
import { withInlinePropertyValues } from "@/helpers/work-item-property-values";
import { reportChecklistWarnings } from "@/helpers/workshop-checklist";
import type { TWorkItemCreatePayload, TWorkItemCreateResponse } from "@/helpers/work-item-property-values";
import { hasEnteredPropertyValues } from "@/helpers/workspace-draft-move";
// local imports
import { useCreateIssueToastActions } from "../create-issue-toast-action-items";
import { DraftIssueLayout } from "./draft-issue-layout";
import { IssueFormRoot } from "./form";
import type { IssueFormProps } from "./form";
import type { IssuesModalProps } from "./modal";

export const CreateUpdateIssueModalBase = observer(function CreateUpdateIssueModalBase(props: IssuesModalProps) {
  const {
    data,
    isOpen,
    onClose,
    beforeFormSubmit,
    onSubmit,
    withDraftIssueWrapper = true,
    storeType: issueStoreFromProps,
    isDraft = false,
    fetchIssueDetails = true,
    moveToIssue = false,
    modalTitle,
    primaryButtonText,
    isProjectSelectionDisabled = false,
    showActionItemsOnUpdate = false,
    workshopTime,
  } = props;
  const issueStoreType = useIssueStoreType();

  let storeType = issueStoreFromProps ?? issueStoreType;
  // Fallback to project store if epic store is used in issue modal.
  if (storeType === EIssuesStoreType.EPIC) {
    storeType = EIssuesStoreType.PROJECT;
  }
  // ref
  const issueTitleRef = useRef<HTMLInputElement>(null);
  // states
  const [changesMade, setChangesMade] = useState<Partial<TIssue> | null>(null);
  const [createMore, setCreateMore] = useState(false);
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [description, setDescription] = useState<string | undefined>(undefined);
  const [uploadedAssets, setUploadedAssets] = useState<TPendingEditorAsset[]>([]);
  const [relocationsInFlight, setRelocationsInFlight] = useState(0);
  // Set when the work item itself was saved but a later step of the same edit failed.
  const [partlySaved, setPartlySaved] = useState<{ before: Partial<TIssue>; now: Partial<TIssue> } | null>(null);
  const [isDuplicateModalOpen, setIsDuplicateModalOpen] = useState(false);
  // store hooks
  const { t } = useTranslation();
  const { workspaceSlug, projectId: routerProjectId, cycleId, moduleId, workItem } = useParams();
  const { fetchCycleDetails } = useCycle();
  const { duplicateEditorAsset } = useEditorAsset();
  const { fetchModuleDetails } = useModule();
  const { issues } = useIssues(storeType);
  const { issues: projectIssues } = useIssues(EIssuesStoreType.PROJECT);
  const { issues: draftIssues } = useIssues(EIssuesStoreType.WORKSPACE_DRAFT);
  const { fetchIssue } = useIssueDetail();
  const subItemsCopy = useSubItemsCopy(data);
  const {
    allowedProjectIds,
    getPropertyValuesBundle,
    handleCreateUpdatePropertyValues,
    handleCreateSubWorkItem,
    issuePropertyValues,
    setIssuePropertyValues,
  } = useIssueModal();
  const { getProjectByIdentifier } = useProject();
  // current store details
  const { createIssue, updateIssue } = useIssuesActions(storeType);
  // propel: toast actions cross the boundary as data, never as JSX
  const buildCreateIssueToastActions = useCreateIssueToastActions();
  // derived values
  const routerProjectIdentifier = workItem?.toString().split("-")[0];
  const projectIdFromRouter = getProjectByIdentifier(routerProjectIdentifier)?.id;
  const projectId = data?.project_id ?? routerProjectId?.toString() ?? projectIdFromRouter;

  const fetchIssueDetail = async (issueId: string | undefined) => {
    setDescription(undefined);
    if (!workspaceSlug) return;

    if (!projectId || issueId === undefined || !fetchIssueDetails) {
      // Set description to the issue description from the props if available
      setDescription(data?.description_html || "<p></p>");
      return;
    }
    const response = await fetchIssue(workspaceSlug.toString(), projectId.toString(), issueId);
    if (response) setDescription(response?.description_html || "<p></p>");
  };

  useEffect(() => {
    // fetching issue details
    if (isOpen) fetchIssueDetail(data?.id ?? data?.sourceIssueId);

    // if modal is closed, reset active project to null
    // and return to avoid activeProjectId being set to some other project
    if (!isOpen) {
      setActiveProjectId(null);
      setPartlySaved(null);
      return;
    }

    // if data is present, set active project to the project of the
    // issue. This has more priority than the project in the url.
    if (data && data.project_id) {
      setActiveProjectId(data.project_id);
      return;
    }

    // if data is not present, set active project to the first project in the allowedProjectIds array
    if (allowedProjectIds && allowedProjectIds.length > 0 && !activeProjectId)
      setActiveProjectId(projectId?.toString() ?? allowedProjectIds?.[0]);

    // clearing up the description state when we leave the component
    return () => setDescription(undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.project_id, data?.id, data?.sourceIssueId, projectId, isOpen, activeProjectId]);

  const addIssueToCycle = async (issue: TIssue, targetCycleId: string) => {
    if (!workspaceSlug || !issue.project_id) return;

    await issues.addIssueToCycle(workspaceSlug.toString(), issue.project_id, targetCycleId, [issue.id]);
    fetchCycleDetails(workspaceSlug.toString(), issue.project_id, targetCycleId);
  };

  const addIssueToModule = async (issue: TIssue, moduleIds: string[]) => {
    if (!workspaceSlug || !issue.project_id) return;

    await Promise.all([
      issues.changeModulesInIssue(workspaceSlug.toString(), issue.project_id, issue.id, moduleIds, []),
      ...moduleIds.map(
        (targetModuleId) =>
          issue.project_id && fetchModuleDetails(workspaceSlug.toString(), issue.project_id, targetModuleId)
      ),
    ]);
  };

  const handleCreateMoreToggleChange = (value: boolean) => {
    setCreateMore(value);
  };

  const handleClose = (saveAsDraft?: boolean) => {
    if (changesMade && saveAsDraft && !data) {
      handleCreateIssue(changesMade, true);
    }

    setActiveProjectId(null);
    setChangesMade(null);
    onClose();
    handleDuplicateIssueModal(false);
  };

  /**
   * Binds the images pasted before the record existed to the work item or draft
   * just saved from this dialog. Only images held in the record's project are
   * sent; the server re-types them if the record is of the other kind. A failed
   * binding (after one retry) does not undo the saved record, so it is reported
   * as a warning rather than a failed save.
   */
  const bindDialogAssets = async (record: { id?: string; project_id?: string | null }) => {
    try {
      await bindPendingEditorAssets({
        fileService,
        workspaceSlug: workspaceSlug?.toString(),
        projectId: record.project_id,
        entityId: record.id,
        assetIds: pendingAssetIdsInProject(uploadedAssets, record.project_id),
      });
    } catch (error) {
      console.error(error);
      setToast({ type: "warning", title: t("warning"), message: t("editor_images_not_attached") });
    }
    setUploadedAssets([]);
  };

  /**
   * Copies the dialog's pending images into the project it was switched to, so
   * they can bind there. Returns the src replacements for the form to apply and
   * ``apply``, which records the copies; the form calls it only together with
   * the replacements, so the description and the bind list never disagree.
   */
  const relocatePendingAssets = async (html: string, toProjectId: string) => {
    if (!workspaceSlug) return { replacements: {}, apply: () => {} };
    const snapshot = uploadedAssets;
    setRelocationsInFlight((count) => count + 1);
    const { assets, replacements } = await relocatePendingEditorAssets({
      assets: snapshot,
      html,
      toProjectId,
      duplicate: async (assetId, targetProjectId) =>
        (
          await duplicateEditorAsset({
            assetId,
            entityType: isDraft ? EFileAssetType.DRAFT_ISSUE_DESCRIPTION : EFileAssetType.ISSUE_DESCRIPTION,
            projectId: targetProjectId,
            workspaceSlug: workspaceSlug.toString(),
          })
        ).asset_id,
    }).finally(() => setRelocationsInFlight((count) => count - 1));
    const before = new Set(snapshot);
    // Keep anything uploaded while the copies were being made.
    const apply = () => setUploadedAssets((prev) => [...assets, ...prev.filter((asset) => !before.has(asset))]);
    return { replacements, apply };
  };

  const handleCreateIssue = async (
    payload: Partial<TIssue>,
    is_draft_issue: boolean = false
  ): Promise<TIssue | undefined> => {
    if (!workspaceSlug || !payload.project_id) return;

    try {
      let response: TIssue | undefined;
      // Fork (see FORK.md): a work item is created with its custom property
      // values inline, so the server writes both in one transaction and refuses
      // the create when a required value is missing. A draft keeps no values.
      const createsWorkItem = !is_draft_issue && !isDraft;
      // The sub-work items of a copy travel the same way, saved with it or not at all.
      const createPayload: TWorkItemCreatePayload = createsWorkItem
        ? {
            ...withInlinePropertyValues(
              payload,
              await getPropertyValuesBundle({
                projectId: payload.project_id,
                workspaceSlug: workspaceSlug.toString(),
                issueTypeId: payload.type_id,
              })
            ),
            ...subItemsCopy.getPayload(payload.project_id),
          }
        : payload;
      // if draft issue, use draft issue store to create issue
      if (is_draft_issue) {
        response = (await draftIssues.createIssue(workspaceSlug.toString(), payload)) as TIssue;
      }
      // if cycle id in payload does not match the cycleId in url
      // or if the moduleIds in Payload does not match the moduleId in url
      // use the project issue store to create issues
      else if (
        (payload.cycle_id !== cycleId && storeType === EIssuesStoreType.CYCLE) ||
        (!payload.module_ids?.includes(moduleId?.toString()) && storeType === EIssuesStoreType.MODULE)
      ) {
        response = await projectIssues.createIssue(workspaceSlug.toString(), payload.project_id, createPayload);
      } // else just use the existing store type's create method
      else if (createIssue) {
        response = await createIssue(payload.project_id, createPayload);
      }

      if (!response) throw new Error();

      await bindDialogAssets(response);

      // check if we should add issue to cycle/module
      if (!is_draft_issue) {
        if (
          payload.cycle_id &&
          payload.cycle_id !== "" &&
          (payload.cycle_id !== cycleId || storeType !== EIssuesStoreType.CYCLE)
        ) {
          await addIssueToCycle(response, payload.cycle_id);
        }
        if (
          payload.module_ids &&
          payload.module_ids.length > 0 &&
          (!payload.module_ids.includes(moduleId?.toString()) || storeType !== EIssuesStoreType.MODULE)
        ) {
          await addIssueToModule(response, payload.module_ids);
        }
      }

      // The property values were saved with the work item.
      if (createsWorkItem) setIssuePropertyValues({});

      if (response.id && response.project_id) {
        // create sub work item
        await handleCreateSubWorkItem({
          workspaceSlug: workspaceSlug?.toString(),
          projectId: response.project_id,
          parentId: response.id,
        });
      }

      setToast({
        type: "success",
        title: t("success"),
        message: is_draft_issue ? `${t("draft_created")} ` : getWorkItemCreatedMessage(response, t),
        actionItems:
          !is_draft_issue && response?.project_id
            ? buildCreateIssueToastActions({ workspaceSlug: workspaceSlug.toString(), issueId: response.id })
            : undefined,
      });
      subItemsCopy.finish(response, createMore);
      reportChecklistWarnings([(response as TWorkItemCreateResponse).checklist], t);
      if (!createMore) handleClose();
      if (createMore && issueTitleRef) issueTitleRef?.current?.focus();
      setDescription("<p></p>");
      setChangesMade(null);
      return response;
    } catch (error: any) {
      setToast({
        type: "error",
        title: t("error"),
        message: getWorkItemCreateErrorMessage(
          error,
          t,
          t(is_draft_issue ? "draft_creation_failed" : "issue_creation_failed")
        ),
      });
      throw error;
    }
  };

  const handleCycleChange = async (currentIssue: Partial<TIssue> | undefined, payload: Partial<TIssue>) => {
    if (!workspaceSlug || !currentIssue?.project_id || !currentIssue?.id) return;
    // return if user is not trying to change the cycle, i.e
    // - cycle_id is not present in payload
    // - cycle_id is the same as the current cycle id
    if (!("cycle_id" in payload) || isEqual(currentIssue?.cycle_id, payload.cycle_id)) return;

    const slug = workspaceSlug.toString();

    // Removing the cycle
    const currentCycleId = currentIssue?.cycle_id;
    if (currentCycleId && payload.cycle_id === null) {
      await issues.removeIssueFromCycle(slug, currentIssue.project_id, currentCycleId, currentIssue.id);
      fetchCycleDetails(slug, currentIssue.project_id, currentCycleId).catch((error) => {
        console.error(error);
      });
    }

    // Adding the cycle
    const newCycleId = payload.cycle_id;
    if (newCycleId && newCycleId !== "" && (payload.cycle_id !== cycleId || storeType !== EIssuesStoreType.CYCLE)) {
      await addIssueToCycle(currentIssue as TBaseIssue, newCycleId);
    }
  };

  const handleModuleChange = async (currentIssue: Partial<TIssue>, payload: Partial<TIssue>) => {
    if (!workspaceSlug || !currentIssue?.project_id || !currentIssue?.id) return;
    // return if user is not trying to change the module, i.e
    // - module_ids is not present in payload
    // - module_ids is not an array
    // - module_ids is the same as the current module ids
    if (
      !("module_ids" in payload) ||
      !Array.isArray(payload.module_ids) ||
      isEqual(currentIssue?.module_ids, payload.module_ids)
    )
      return;

    const updatedModuleIds = xor(currentIssue.module_ids, payload.module_ids);
    const modulesToAdd: string[] = [];
    const modulesToRemove: string[] = [];

    for (const changedModuleId of updatedModuleIds) {
      if (currentIssue.module_ids?.includes(changedModuleId)) {
        modulesToRemove.push(changedModuleId);
      } else {
        modulesToAdd.push(changedModuleId);
      }
    }
    // update modules if there are modules to add or remove
    if (modulesToAdd.length > 0 || modulesToRemove.length > 0) {
      await issues.changeModulesInIssue(
        workspaceSlug.toString(),
        currentIssue.project_id,
        currentIssue.id,
        modulesToAdd,
        modulesToRemove
      );
    }
  };

  const handleUpdateIssue = async (payload: Partial<TIssue>): Promise<TIssue | undefined> => {
    if (!workspaceSlug || !payload.project_id || !data?.id) return;

    const before = partlySaved?.before ?? { ...data };
    let now = partlySaved?.now ?? before;
    // A value saved by the failed attempt and since put back is no change to the form, but it is one here.
    const wanted: Partial<TIssue> = {
      ...pickBy(before, (value, key) => !isEqual(value, now[key as keyof TIssue])),
      ...payload,
    };
    const fields = omit(wanted, ["cycle_id", "module_ids", "checklist_template_id"]);
    // What is being saved after the work item itself, for the message if it fails.
    let part: string | undefined;

    try {
      if (!partlySaved || !isEqual({ ...now, ...fields }, now)) {
        if (isDraft) await draftIssues.updateIssue(workspaceSlug.toString(), data.id, wanted);
        else if (updateIssue) await updateIssue(payload.project_id, data.id, wanted);
        now = { ...now, ...fields };
      }

      // Run cycle, module, and property changes sequentially to avoid
      // optimistic store writes from racing against each other.
      part = "common.cycle";
      await handleCycleChange(now, wanted);
      if ("cycle_id" in wanted) now = { ...now, cycle_id: wanted.cycle_id };
      part = "common.modules";
      await handleModuleChange(now, wanted);
      if ("module_ids" in wanted) now = { ...now, module_ids: wanted.module_ids };
      part = "common.custom_properties";
      await handleCreateUpdatePropertyValues({
        issueId: data.id,
        issueTypeId: payload.type_id,
        projectId: payload.project_id,
        workspaceSlug: workspaceSlug?.toString(),
        isDraft: isDraft,
      });

      // A draft keeps no property values: values typed into the move dialog
      // and saved with Update are not kept, so say so.
      if (isDraft && hasEnteredPropertyValues(issuePropertyValues)) {
        setToast({
          type: "warning",
          title: t("issue_updated_successfully"),
          message: t("workspace_draft_issues.properties_not_kept"),
        });
        handleClose();
        return;
      }

      setToast({
        type: "success",
        title: t("success"),
        message: t("issue_updated_successfully"),
        actionItems:
          showActionItemsOnUpdate && payload.project_id
            ? buildCreateIssueToastActions({ workspaceSlug: workspaceSlug.toString(), issueId: data.id })
            : undefined,
      });
      handleClose();
    } catch (error: any) {
      console.error(error);
      if (part) setPartlySaved({ before, now });
      // Naming a trainer assigns them only in a new Workshop, not in an edit.
      const describe = (fallback: string) =>
        getWorkItemCreateErrorMessage(error, t, fallback, "workshop_checklist.assignee_required");
      setToast({
        type: "error",
        title: t("error"),
        message: part
          ? `${t("issue_partly_updated", { part: t(part) })} ${describe("")}`.trim()
          : describe(t("issue_could_not_be_updated")),
      });
      // The form keeps what was entered only when it learns of the failure.
      throw error;
    }
  };

  const handleFormSubmit = async (payload: Partial<TIssue>, is_draft_issue: boolean = false) => {
    if (!workspaceSlug || !payload.project_id || !storeType) return;
    // remove sourceIssueId from payload since it is not needed
    if (data?.sourceIssueId) delete data.sourceIssueId;

    let response: TIssue | undefined = undefined;

    try {
      if (beforeFormSubmit) await beforeFormSubmit();
      if (!data?.id) response = await handleCreateIssue(payload, is_draft_issue);
      else response = await handleUpdateIssue(payload);
    } finally {
      if (response != undefined && onSubmit) await onSubmit(response);
    }
  };

  const handleFormChange = (formData: Partial<TIssue> | null) => setChangesMade(formData);

  const handleUpdateUploadedAssetIds = (assetId: string, assetProjectId?: string) =>
    setUploadedAssets((prev) => [...prev, { assetId, projectId: assetProjectId ?? activeProjectId ?? "" }]);

  const handleDuplicateIssueModal = (value: boolean) => setIsDuplicateModalOpen(value);

  // don't open the modal if there are no projects
  if (!allowedProjectIds || allowedProjectIds.length === 0 || !activeProjectId) return null;

  const commonIssueModalProps: IssueFormProps = {
    issueTitleRef: issueTitleRef,
    data: {
      ...data,
      // The type the server has by now: a work item that already became a Workshop takes no checklist.
      ...(partlySaved && { type_id: partlySaved.now.type_id }),
      description_html: description,
      cycle_id: data?.cycle_id ? data?.cycle_id : cycleId ? cycleId.toString() : null,
      module_ids: data?.module_ids ? data?.module_ids : moduleId ? [moduleId.toString()] : null,
    },
    onAssetUpload: handleUpdateUploadedAssetIds,
    relocatePendingAssets: data?.id ? undefined : relocatePendingAssets,
    onClose: handleClose,
    onSubmit: (payload) => handleFormSubmit(payload, isDraft),
    projectId: activeProjectId,
    isCreateMoreToggleEnabled: createMore,
    onCreateMoreToggleChange: handleCreateMoreToggleChange,
    copySubItems: subItemsCopy.option,
    workshopTime,
    isDraft: isDraft,
    moveToIssue: moveToIssue,
    modalTitle: modalTitle,
    primaryButtonText: primaryButtonText,
    isDuplicateModalOpen: isDuplicateModalOpen,
    handleDuplicateIssueModal: handleDuplicateIssueModal,
    isProjectSelectionDisabled: isProjectSelectionDisabled,
  };

  return (
    /* The modal it replaces passed no `handleClose`, so only its own form dismisses it. */
    <Dialog open={isOpen} disablePointerDismissal onOpenChange={() => {}}>
      <DialogContent size="lg" onClick={(e) => e.stopPropagation()}>
        {withDraftIssueWrapper ? (
          <DraftIssueLayout
            {...commonIssueModalProps}
            changesMade={changesMade}
            onChange={handleFormChange}
            onDraftCreated={bindDialogAssets}
            isRelocatingAssets={relocationsInFlight > 0}
          />
        ) : (
          <IssueFormRoot {...commonIssueModalProps} />
        )}
      </DialogContent>
    </Dialog>
  );
});
