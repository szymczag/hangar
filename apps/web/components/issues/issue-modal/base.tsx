/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
import { isEmpty, isEqual, omit, pick, pickBy, without, xor } from "lodash-es";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
// Hangar imports
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { useTranslation } from "@plane/i18n";
import { dismissToast, setToast } from "@plane/blocks/toast";
import type { TBaseIssue, TIssue, TIssuePropertyValues } from "@plane/types";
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
import { useIssueTypes } from "@/plane-web/hooks/use-issue-types";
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
import { isRefusedCreate, newCreateAttempts, savedByEarlierAttempt } from "@/helpers/work-item-create-attempts";
import type { TCreateAttempts } from "@/helpers/work-item-create-attempts";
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

/** What the dialog was opened with, and what the server has by now. */
type TPartlySaved = {
  before: Partial<TIssue>;
  now: Partial<TIssue>;
  /** Set for a work item this dialog created, with the property values saved with it. */
  created?: TIssue;
  propertyValues?: TIssuePropertyValues;
};

/** The work item itself was saved, but the named part was not. */
class PartNotSavedError extends Error {
  constructor(
    readonly part: string,
    readonly saved: Partial<TIssue>,
    cause: unknown
  ) {
    super(`Not saved: ${part}`, { cause });
  }
}

/** What the form has to know about it: the work item it created, or the type an edited one has by now. */
const describePartlySaved = (partlySaved: TPartlySaved | null, copySubItems: IssueFormProps["copySubItems"]) => {
  // Left out below: once a copy is created its sub-work items exist, so a retry has none to copy.
  if (!partlySaved) return { copySubItems };
  const { created, now } = partlySaved;
  return created ? { created: { id: created.id, type_id: now.type_id } } : { savedType: { type_id: now.type_id } };
};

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
  // Set when the work item itself was saved but a later step of the same save failed.
  const [partlySaved, setPartlySaved] = useState<TPartlySaved | null>(null);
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
  const { getTypeById } = useIssueTypes(workspaceSlug?.toString(), activeProjectId);
  const saveErrorToast = useRef<string | undefined>(undefined);
  const leftOutReportedFor = useRef<string | undefined>(undefined);
  // The dialog can be closed while a save is running, and the save goes on.
  const isSaving = useRef(false);
  const closedWhileSaving = useRef(false);
  const createdToReport = useRef<TIssue | undefined>(undefined);
  // The attempts to create the work item the dialog is showing, until the server has it.
  const createAttempts = useRef<TCreateAttempts | undefined>(undefined);
  // The work item that did not get the checklist or the copies the form showed last.
  const choiceIgnoredFor = useRef<string | undefined>(undefined);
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
      createAttempts.current = undefined;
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

    // Fork (see FORK.md): not loading the work item again. The store has it, and a failure of that
    // request would look like a cycle that was not saved.
    await issues.addIssueToCycle(workspaceSlug.toString(), issue.project_id, targetCycleId, [issue.id], false);
    // The store of a cycle's page has refreshed that cycle.
    if (storeType === EIssuesStoreType.CYCLE && targetCycleId === cycleId) return;
    fetchCycleDetails(workspaceSlug.toString(), issue.project_id, targetCycleId).catch(console.error);
  };

  const handleCreateMoreToggleChange = (value: boolean) => {
    setCreateMore(value);
  };

  const closeDialog = (saveAsDraft?: boolean) => {
    if (closedWhileSaving.current) return;
    closedWhileSaving.current = isSaving.current;
    if (changesMade && saveAsDraft && !data && !partlySaved) {
      handleCreateIssue(changesMade, true);
    }

    setActiveProjectId(null);
    setChangesMade(null);
    onClose();
    handleDuplicateIssueModal(false);
  };

  /** Tells whoever opened the dialog about the work item it created, once. */
  const reportCreated = async () => {
    const created = createdToReport.current;
    createdToReport.current = undefined;
    if (created) await onSubmit?.(created);
  };

  /** Closing without the rest: the work item exists, so it is reported. A running save does that at its end. */
  const handleClose = (saveAsDraft?: boolean) => {
    if (!isSaving.current) void reportCreated();
    closeDialog(saveAsDraft);
    if (partlySaved?.created) reportLeftOut(partlySaved.created);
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
      // Kept for the next save, if there is one.
      return;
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

    let response: TWorkItemCreateResponse | undefined;
    let attempts: TCreateAttempts | undefined;
    try {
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
      if (createsWorkItem) {
        attempts = createAttempts.current ??= newCreateAttempts();
        attempts.sent.push({
          payload,
          propertyValues: issuePropertyValues,
          copiesFrom: createPayload.copy_sub_items_from,
        });
        createPayload.idempotency_key = attempts.key;
      }
      // if draft issue, use draft issue store to create issue
      if (is_draft_issue) {
        response = (await draftIssues.createIssue(workspaceSlug.toString(), payload)) as TIssue;
      }
      // Fork (see FORK.md): the stores of a cycle and a module create the work item and add it to
      // theirs in one call, which cannot say that only the second failed. savePartsApart adds it.
      else if (storeType === EIssuesStoreType.CYCLE || storeType === EIssuesStoreType.MODULE) {
        response = await projectIssues.createIssue(workspaceSlug.toString(), payload.project_id, createPayload);
      } // else just use the existing store type's create method
      else if (createIssue) {
        response = await createIssue(payload.project_id, createPayload);
      }

      if (!response) throw new Error();

      if (!response.already_created) {
        await bindDialogAssets(response);
        if (!is_draft_issue)
          await savePartsApart({ ...payload, id: response.id, cycle_id: null, module_ids: null }, payload);
        // The property values were saved with the work item.
        if (createsWorkItem) setIssuePropertyValues({});
        await finishCreate(response, is_draft_issue);
        return response;
      }
    } catch (error: any) {
      // The work item is gone, as the message says. The next save creates a new one.
      if (error?.already_created) createAttempts.current = undefined;
      if (!response && isRefusedCreate(error)) attempts?.sent.pop();
      if (response && error instanceof PartNotSavedError) {
        createdToReport.current = response;
        setPartlySaved({
          before: error.saved,
          now: error.saved,
          created: response,
          propertyValues: issuePropertyValues,
        });
        // Closing the dialog could not name them yet. Before the error, which has to lie in front.
        if (closedWhileSaving.current) reportLeftOut(response);
      }
      showSaveError(describeSaveError(error, t(is_draft_issue ? "draft_creation_failed" : "issue_creation_failed")));
      throw error;
    }
    if (attempts) return finishEarlierCreate(attempts, response, payload);
  };

  /**
   * Fork (see FORK.md row 341): the answer to an earlier attempt was lost, but it created the work item.
   * What the form says now is saved as after a partly failed create: only what the server may not have.
   */
  const finishEarlierCreate = (
    attempts: TCreateAttempts,
    { already_created: _, ...existing }: TWorkItemCreateResponse,
    payload: Partial<TIssue>
  ) => {
    const { saved, propertyValues, changesType, ignoresChoice } = savedByEarlierAttempt(attempts, existing);
    if (ignoresChoice) choiceIgnoredFor.current = existing.id;
    const earlier: TPartlySaved = { before: saved, now: saved, created: existing, propertyValues };
    createdToReport.current = existing;
    setPartlySaved(earlier);
    return handleUpdateIssue(changesType ? payload : omit(payload, ["checklist_template_id"]), earlier);
  };

  const finishCreate = async (response: TIssue, isDraftIssue = false) => {
    if (response.id && response.project_id) {
      // create sub work item
      await handleCreateSubWorkItem({
        workspaceSlug: workspaceSlug?.toString() ?? "",
        projectId: response.project_id,
        parentId: response.id,
      });
    }

    setToast({
      type: "success",
      title: t("success"),
      message: isDraftIssue ? `${t("draft_created")} ` : getWorkItemCreatedMessage(response, t),
      actionItems:
        !isDraftIssue && response.project_id
          ? buildCreateIssueToastActions({ workspaceSlug: workspaceSlug?.toString() ?? "", issueId: response.id })
          : undefined,
    });
    setPartlySaved(null);
    createAttempts.current = undefined;
    setUploadedAssets([]);
    if (!createMore) closeDialog();
    if (createMore && issueTitleRef) issueTitleRef?.current?.focus();
    setDescription("<p></p>");
    setChangesMade(null);
    reportLeftOut(response);
  };

  /**
   * Names the people the server left out of a new work item. Said once, when the dialog is done with
   * it: after a partly failed save it would cover the message about the part that was not saved.
   */
  const reportLeftOut = (created: TWorkItemCreateResponse) => {
    // Closing during a retry comes here twice: at once, and when the retry is answered.
    if (leftOutReportedFor.current === created.id) return;
    leftOutReportedFor.current = created.id;
    subItemsCopy.finish(created, createMore);
    reportChecklistWarnings([created.checklist], t);
    if (choiceIgnoredFor.current === created.id)
      setToast({ type: "warning", title: t("warning"), message: t("work_item_copy.already_created") });
  };

  const showSaveError = (message: string) => {
    saveErrorToast.current = setToast({ type: "error", title: t("error"), message });
  };

  /** What a failed save says. When the work item itself was saved, it names the part that was not. */
  const describeSaveError = (error: any, fallback: string, trainerMessage?: string) =>
    error instanceof PartNotSavedError
      ? `${t("issue_partly_updated", { part: t(error.part) })} ${getWorkItemCreateErrorMessage(error.cause, t, "", trainerMessage)}`.trim()
      : getWorkItemCreateErrorMessage(error, t, fallback, trainerMessage);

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
    if (newCycleId && newCycleId !== "") {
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
      // The store of a module's page has refreshed that module.
      const modulesToRefresh = storeType === EIssuesStoreType.MODULE ? without(modulesToAdd, moduleId) : modulesToAdd;
      for (const id of modulesToRefresh)
        fetchModuleDetails(workspaceSlug.toString(), currentIssue.project_id, id).catch(console.error);
    }
  };

  /**
   * Saves what has requests of its own, one after the other: optimistic store writes must not race
   * each other. `saved` is what the server has, which a failure hands on for the retry.
   */
  const savePartsApart = async (
    saved: Partial<TIssue>,
    wanted: Partial<TIssue>,
    savePropertyValues?: () => Promise<void>
  ) => {
    let now = saved;
    let part = "common.cycle";
    try {
      await handleCycleChange(now, wanted);
      if ("cycle_id" in wanted) now = { ...now, cycle_id: wanted.cycle_id };
      part = "common.modules";
      await handleModuleChange(now, wanted);
      if ("module_ids" in wanted) now = { ...now, module_ids: wanted.module_ids };
      part = "common.custom_properties";
      await savePropertyValues?.();
    } catch (error) {
      throw new PartNotSavedError(part, now, error);
    }
  };

  /**
   * Naming a trainer assigns them, but an edit unassigns nobody. In a new work item whose form has no
   * assignee, trainers changed since the create therefore take the place of the first ones.
   */
  const getChangedTrainers = (payload: Partial<TIssue>, earlier: TPartlySaved | null): Partial<TIssue> => {
    if (!earlier?.created || !isEmpty(payload.assignee_ids)) return {};
    if (isEqual(issuePropertyValues, earlier.propertyValues)) return {};
    const property = getTypeById(payload.type_id)?.properties?.find((p) => p.system_key === "workshop_trainer");
    const trainers = property && (issuePropertyValues[property.id] as string[] | undefined);
    return trainers?.length ? { assignee_ids: trainers } : {};
  };

  const handleUpdateIssue = async (payload: Partial<TIssue>, earlier = partlySaved): Promise<TIssue | undefined> => {
    const issueId = data?.id ?? earlier?.created?.id;
    if (!workspaceSlug || !payload.project_id || !issueId) return;

    const before = earlier?.before ?? { ...data };
    let now = earlier?.now ?? before;
    // A value saved by the failed attempt and since put back is no change to the form, but it is one here.
    const wanted: Partial<TIssue> = {
      ...pickBy(before, (value, key) => !isEqual(value, now[key as keyof TIssue])),
      ...payload,
      ...getChangedTrainers(payload, earlier),
    };
    const fields = omit(wanted, ["cycle_id", "module_ids", "checklist_template_id"]);
    const changes = pickBy(fields, (value, key) => !isEqual(value, now[key as keyof TIssue]));
    let created = earlier?.created;

    try {
      if (!earlier || !isEmpty(changes)) {
        // A retry names only what changed, so nothing the server filled in itself is taken back.
        const body = earlier ? { ...changes, ...pick(wanted, ["checklist_template_id"]) } : wanted;
        if (isDraft) await draftIssues.updateIssue(workspaceSlug.toString(), issueId, body);
        // The store shows at once what an update names. The update does not save these two, so
        // naming them would show them as saved even when their own requests fail.
        else if (updateIssue) await updateIssue(payload.project_id, issueId, omit(body, ["cycle_id", "module_ids"]));
        now = { ...now, ...fields };
        if (created) created = createdToReport.current = { ...created, ...changes };
      }
      if (created && uploadedAssets.length > 0) await bindDialogAssets(created);

      const { project_id: projectIdOfItem, type_id: issueTypeId } = payload;
      await savePartsApart(now, wanted, async () => {
        // A new work item was saved together with its property values.
        if (created && isEqual(issuePropertyValues, earlier?.propertyValues)) return;
        await handleCreateUpdatePropertyValues({
          issueId,
          issueTypeId,
          projectId: projectIdOfItem,
          workspaceSlug: workspaceSlug.toString(),
          isDraft,
        });
      });

      if (created) {
        setIssuePropertyValues({});
        await finishCreate(created);
        return created;
      }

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
            ? buildCreateIssueToastActions({ workspaceSlug: workspaceSlug.toString(), issueId })
            : undefined,
      });
      handleClose();
    } catch (error: any) {
      console.error(error);
      if (error instanceof PartNotSavedError) setPartlySaved({ ...earlier, before, now: error.saved, created });
      // Closing the dialog could not name them yet. Before the error, which has to lie in front.
      if (created && closedWhileSaving.current) reportLeftOut(created);
      // Naming a trainer assigns them only in a new Workshop, not in an edit.
      showSaveError(describeSaveError(error, t("issue_could_not_be_updated"), "workshop_checklist.assignee_required"));
      // The form keeps what was entered only when it learns of the failure.
      throw error;
    }
  };

  const handleFormSubmit = async (payload: Partial<TIssue>, is_draft_issue: boolean = false) => {
    if (!workspaceSlug || !payload.project_id || !storeType) return;
    // remove sourceIssueId from payload since it is not needed
    if (data?.sourceIssueId) delete data.sourceIssueId;
    // What the last attempt said no longer holds.
    if (saveErrorToast.current) dismissToast(saveErrorToast.current);
    saveErrorToast.current = undefined;

    let response: TIssue | undefined = undefined;

    isSaving.current = true;
    try {
      if (beforeFormSubmit && !partlySaved) await beforeFormSubmit();
      if (!data?.id && !partlySaved) response = await handleCreateIssue(payload, is_draft_issue);
      else response = await handleUpdateIssue(payload);
    } finally {
      isSaving.current = false;
      createdToReport.current = response ?? createdToReport.current;
      if (response || closedWhileSaving.current) {
        closedWhileSaving.current = false;
        await reportCreated();
      }
    }
  };

  const handleFormChange = (formData: Partial<TIssue> | null) => setChangesMade(formData);

  const handleUpdateUploadedAssetIds = (assetId: string, assetProjectId?: string) =>
    setUploadedAssets((prev) => [...prev, { assetId, projectId: assetProjectId ?? activeProjectId ?? "" }]);

  const handleDuplicateIssueModal = (value: boolean) => setIsDuplicateModalOpen(value);

  // don't open the modal if there are no projects
  if (!allowedProjectIds || allowedProjectIds.length === 0 || !activeProjectId) return null;

  const partlySavedForForm = describePartlySaved(partlySaved, subItemsCopy.option);
  const commonIssueModalProps: IssueFormProps = {
    issueTitleRef: issueTitleRef,
    data: {
      ...data,
      // A work item that already became a Workshop takes no checklist.
      ...partlySavedForForm.savedType,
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
    copySubItems: partlySavedForForm.copySubItems,
    workshopTime,
    isDraft: isDraft,
    moveToIssue: moveToIssue,
    modalTitle: modalTitle,
    primaryButtonText: primaryButtonText,
    isDuplicateModalOpen: isDuplicateModalOpen,
    handleDuplicateIssueModal: handleDuplicateIssueModal,
    created: partlySavedForForm.created,
    isProjectSelectionDisabled: isProjectSelectionDisabled || !!partlySavedForForm.created,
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
