// oxlint-disable promise/always-return
// oxlint-disable no-shadow
// oxlint-disable jsx_a11y/prefer-tag-over-role
/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import React, { useState, useRef, useEffect } from "react";
import { observer } from "mobx-react";
import { useParams } from "next/navigation";
import { FormProvider, useForm } from "react-hook-form";
// editor
import { ETabIndices, DEFAULT_WORK_ITEM_FORM_VALUES } from "@plane/constants";
import type { EditorRefApi } from "@plane/editor";
// i18n
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import {
  DialogActions,
  DialogBody,
  DialogHeader,
  DialogHeading,
  DialogMain,
  DialogTitle,
} from "@makeplane/propel/components/dialog";
import { setToast } from "@plane/blocks/toast";
import type { TIssue, TWorkspaceDraftIssue } from "@plane/types";
// hooks
import { Switch } from "@makeplane/propel/components/switch";
import {
  convertWorkItemDataToSearchResponse,
  getUpdateFormDataForReset,
  getChangedIssuefields,
  getTabIndex,
} from "@plane/utils";
// components
import {
  IssueCopySubItems,
  IssueDefaultProperties,
  IssueDescriptionEditor,
  IssueParentTag,
  IssueProjectSelect,
  IssueTitleInput,
} from "@/components/issues/issue-modal/components";
import type { TCopySubItemsOption } from "@/components/issues/issue-modal/components";
import { WorkshopChecklistField } from "@/components/workshops/checklist-field";
// helpers
import { replaceEditorAssetSources } from "@/helpers/pending-editor-asset";
import { getWorkItemCreatedMessage, MAX_COPIED_SUB_ITEMS } from "@/helpers/work-item-copy";
import { getPropertyValuesErrorMessage } from "@/helpers/work-item-property-values";
import type { TWorkItemCreateResponse } from "@/helpers/work-item-property-values";
import { getWorkshopErrorMessage, reportChecklistWarnings } from "@/helpers/workshop-checklist";
import type { TWorkshopTime } from "@/helpers/workshop-checklist";
import { isDraftChangedError, moveWorkspaceDraftToProject } from "@/helpers/workspace-draft-move";
// hooks
import { useIssueModal } from "@/hooks/context/use-issue-modal";
import { useIssueDetail } from "@/hooks/store/use-issue-detail";
import { useProject } from "@/hooks/store/use-project";
import { useProjectState } from "@/hooks/store/use-project-state";
import { useWorkspaceDraftIssues } from "@/hooks/store/workspace-draft";
import { usePlatformOS } from "@/hooks/use-platform-os";
import { useWorkItemChecklist } from "@/hooks/use-workshop-checklist";
import { useProjectIssueProperties } from "@/hooks/use-project-issue-properties";
// Hangar extensions
import { WorkItemModalAdditionalProperties } from "@/plane-web/components/issues/issue-modal/modal-additional-properties";

export interface IssueFormProps {
  data?: Partial<TIssue>;
  issueTitleRef: React.MutableRefObject<HTMLInputElement | null>;
  isCreateMoreToggleEnabled: boolean;
  onAssetUpload: (assetId: string, projectId?: string) => void;
  /**
   * Moves the create dialog's pending images into the project it was switched
   * to and returns the src replacements to apply to the description.
   */
  relocatePendingAssets?: (
    html: string,
    toProjectId: string
  ) => Promise<{ replacements: Record<string, string | null>; apply: () => void }>;
  onCreateMoreToggleChange: (value: boolean) => void;
  /** Set for a copy of a work item that has sub-work items. */
  copySubItems?: TCopySubItemsOption;
  /** The work item, if a first save already created it and only a part of it is left to save. */
  created?: Partial<TIssue>;
  /** The time of the Workshop being created, where that is already known. */
  workshopTime?: TWorkshopTime;
  onChange?: (formData: Partial<TIssue> | null) => void;
  onClose: () => void;
  onSubmit: (values: Partial<TIssue>, is_draft_issue?: boolean) => Promise<void>;
  projectId: string;
  isDraft: boolean;
  moveToIssue?: boolean;
  modalTitle?: string;
  primaryButtonText?: {
    default: string;
    loading: string;
  };
  isDuplicateModalOpen: boolean;
  handleDuplicateIssueModal: (isOpen: boolean) => void;
  handleDraftAndClose?: () => void;
  isProjectSelectionDisabled?: boolean;
  showActionButtons?: boolean;
  dataResetProperties?: any[];
}

export const IssueFormRoot = observer(function IssueFormRoot(props: IssueFormProps) {
  const { t } = useTranslation();
  const {
    data,
    issueTitleRef,
    onAssetUpload,
    relocatePendingAssets,
    onChange,
    onClose,
    onSubmit,
    projectId: defaultProjectId,
    isCreateMoreToggleEnabled,
    onCreateMoreToggleChange,
    copySubItems,
    created,
    workshopTime,
    isDraft,
    moveToIssue = false,
    modalTitle = `${data?.id ? t("update") : isDraft ? t("create_a_draft") : t("create_new_issue")}`,
    primaryButtonText = {
      default: `${data?.id ? t("update") : isDraft ? t("save_to_drafts") : t("save")}`,
      loading: `${data?.id ? t("updating") : t("saving")}`,
    },
    isProjectSelectionDisabled = false,
    showActionButtons = true,
    dataResetProperties = [],
  } = props;

  // states
  const [gptAssistantModal, setGptAssistantModal] = useState(false);
  const [isMoving, setIsMoving] = useState<boolean>(false);
  const [isRelocatingAssets, setIsRelocatingAssets] = useState(false);

  // refs
  const editorRef = useRef<EditorRefApi>(null);
  const submitBtnRef = useRef<HTMLButtonElement | null>(null);
  const formRef = useRef<HTMLFormElement | null>(null);
  const modalContainerRef = useRef<HTMLDivElement | null>(null);

  // router
  const { workspaceSlug, projectId: routeProjectId } = useParams();

  // store hooks
  const { getProjectById } = useProject();
  const {
    workItemTemplateId,
    isApplyingTemplate,
    selectedParentIssue,
    setWorkItemTemplateId,
    setSelectedParentIssue,
    getIssueTypeIdOnProjectChange,
    handleProjectEntitiesFetch,
    handlePropertyValuesValidation,
    getPropertyValuesBundle,
    setIssuePropertyValues,
    handleTemplateChange,
  } = useIssueModal();
  const { isMobile } = usePlatformOS();
  const { moveIssue } = useWorkspaceDraftIssues();

  const {
    issue: { getIssueById },
  } = useIssueDetail();
  const { fetchCycles } = useProjectIssueProperties();
  const { getStateById } = useProjectState();

  // form info
  const methods = useForm<TIssue>({
    defaultValues: { ...DEFAULT_WORK_ITEM_FORM_VALUES, project_id: defaultProjectId, ...data },
    reValidateMode: "onChange",
  });
  const {
    formState,
    formState: { defaultValues, isDirty, isSubmitting, dirtyFields },
    handleSubmit,
    reset,
    watch,
    control,
    getValues,
    setValue,
  } = methods;

  const projectId = watch("project_id");
  const previousProjectIdRef = useRef(projectId);
  const shownCopySubItems = copySubItems?.projectId === projectId ? copySubItems : undefined;
  const checklist = useWorkItemChecklist({
    workspaceSlug: workspaceSlug?.toString(),
    projectId,
    typeId: watch("type_id"),
    data: created ?? data,
    isDraft,
    moveToIssue,
    isReplacedByCopy: !!shownCopySubItems?.isEnabled && shownCopySubItems.count <= MAX_COPIED_SUB_ITEMS,
  });

  const isDisabled = isSubmitting || isApplyingTemplate || isRelocatingAssets;

  const { getIndex } = getTabIndex(ETabIndices.ISSUE_FORM, isMobile);

  //reset few fields on projectId change
  useEffect(() => {
    if (isDirty) {
      if (workItemTemplateId) {
        // reset work item template id
        setWorkItemTemplateId(null);
        reset({ ...DEFAULT_WORK_ITEM_FORM_VALUES, project_id: projectId });
        editorRef.current?.clearEditor();
      } else {
        // Fork (see FORK.md row 347): the fields kept from the old project start clean only if they were untouched.
        const values = getValues();
        reset(getUpdateFormDataForReset(projectId, defaultValues as Partial<TIssue>));
        reset(getUpdateFormDataForReset(projectId, values), { keepDefaultValues: true });
      }
    }
    if (projectId && routeProjectId !== projectId) fetchCycles(workspaceSlug?.toString(), projectId);

    // A pending image binds only in the project it was uploaded to. When the
    // project changes, copy the images the description shows into the new one
    // and re-point them, or drop those that cannot be copied.
    // A copy superseded by another project change (or by closing the dialog) is
    // dropped whole: neither the description nor the bind list takes it, and the
    // next change copies from the images the description still shows.
    let cancelled = false;
    const fromProjectId = previousProjectIdRef.current;
    previousProjectIdRef.current = projectId;
    if (relocatePendingAssets && fromProjectId && projectId && fromProjectId !== projectId) {
      const relocate = async (toProjectId: string) => {
        setIsRelocatingAssets(true);
        try {
          const { replacements, apply } = await relocatePendingAssets(getValues("description_html") ?? "", toProjectId);
          if (cancelled) return;
          apply();
          if (Object.keys(replacements).length > 0) {
            const next = replaceEditorAssetSources(getValues("description_html") ?? "", replacements);
            setValue("description_html", next);
            editorRef.current?.setEditorValue(next);
          }
        } catch (error) {
          console.error(error);
        }
        if (!cancelled) setIsRelocatingAssets(false);
      };
      void relocate(projectId);
    }
    return () => {
      cancelled = true;
    };

    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  // Reset form when data prop changes
  useEffect(() => {
    if (data) {
      reset({ ...DEFAULT_WORK_ITEM_FORM_VALUES, project_id: projectId, ...data });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...dataResetProperties]);

  // Update the issue type id when the project id changes
  useEffect(() => {
    if (!projectId) return;
    let cancelled = false;

    const loadProjectSchema = async () => {
      try {
        await handleProjectEntitiesFetch({
          workspaceSlug: workspaceSlug?.toString(),
          workItemProjectId: projectId,
          workItemTypeId: watch("type_id") ?? undefined,
        });
        if (cancelled || watch("type_id")) return;
        const issueTypeIdOnProjectChange = getIssueTypeIdOnProjectChange(projectId);
        if (issueTypeIdOnProjectChange) setValue("type_id", issueTypeIdOnProjectChange, { shouldValidate: true });
      } catch (error) {
        console.error(error);
        if (!cancelled)
          setToast({
            type: "error",
            title: `${t("error")}!`,
            message: "Failed to load work item types. Please retry before submitting.",
          });
      }
    };

    void loadProjectSchema();
    return () => {
      cancelled = true;
    };

    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, projectId]);

  useEffect(() => {
    if (workItemTemplateId && editorRef.current) {
      handleTemplateChange({
        workspaceSlug: workspaceSlug?.toString(),
        reset,
        editorRef,
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workItemTemplateId]);

  const handleFormSubmit = async (formData: Partial<TIssue>, is_draft_issue = false) => {
    // Check if the editor is ready to discard. While its code is still loading it holds nothing the form does
    // not, so the form can be saved once the description itself is there.
    if (!(editorRef.current?.isEditorReadyToDiscard() ?? data?.description_html !== undefined)) {
      setToast({
        type: "error",
        title: t("error"),
        message: t("editor_is_not_ready_to_discard_changes"),
      });
      return;
    }

    // check for required properties validation. A draft holds no property
    // values, so saving one does not ask for them.
    if (
      !isDraft &&
      !is_draft_issue &&
      !handlePropertyValuesValidation({
        projectId: projectId,
        workspaceSlug: workspaceSlug?.toString(),
        watch: watch,
      })
    )
      return;

    const submitData = !data?.id
      ? formData
      : {
          ...getChangedIssuefields(formData, dirtyFields as { [key: string]: boolean | undefined }),
          project_id: getValues<"project_id">("project_id"),
          id: data.id,
          description_html: formData.description_html ?? "<p></p>",
          type_id: getValues<"type_id">("type_id"),
        };

    // this condition helps to move the issues from draft to project issues
    if (formData.hasOwnProperty("is_draft")) submitData.is_draft = formData.is_draft;

    // A draft holds no checklist choice either.
    const checklistPayload = isDraft || is_draft_issue ? {} : checklist.payload;
    await onSubmit({ ...submitData, ...checklistPayload }, is_draft_issue)
      .then(() => {
        checklist.reset();
        setGptAssistantModal(false);
        if (isCreateMoreToggleEnabled && workItemTemplateId) {
          handleTemplateChange({
            workspaceSlug: workspaceSlug?.toString(),
            reset,
            editorRef,
          });
        } else {
          reset({
            ...DEFAULT_WORK_ITEM_FORM_VALUES,
            ...(isCreateMoreToggleEnabled ? { ...data } : {}),
            project_id: getValues<"project_id">("project_id"),
            type_id: getValues<"type_id">("type_id"),
            description_html: "<p></p>",
          });
          editorRef?.current?.clearEditor();
        }
      })
      .catch((error) => {
        console.error(error);
        checklist.resetIfGone(error);
      });
  };

  const handleMoveToProjects = async () => {
    if (!data?.id || !data?.project_id || !data) return;
    const draftId = data.id;
    // The work item is created with the dialog's type, so its required
    // properties must be filled before converting, not after.
    if (!handlePropertyValuesValidation({ projectId, workspaceSlug: workspaceSlug?.toString(), watch })) return;
    setIsMoving(true);
    try {
      // Fork (see FORK.md): a draft has no property values. They travel inline
      // with the conversion and are written with the work item it creates, so
      // the move succeeds with them or not at all.
      const formValues = getValues();
      const propertyValues = await getPropertyValuesBundle({
        projectId: formValues.project_id ?? data.project_id,
        workspaceSlug: workspaceSlug?.toString(),
        issueTypeId: formValues.type_id,
      });
      const created: TWorkItemCreateResponse = await moveWorkspaceDraftToProject({
        draft: data as Partial<TWorkspaceDraftIssue>,
        formValues: { ...formValues, ...checklist.payload },
        propertyValues,
        moveIssue: (payload) => moveIssue(workspaceSlug.toString(), draftId, payload),
      });
      setIssuePropertyValues({});
      if (created.checklist?.created)
        setToast({ type: "success", title: t("success"), message: getWorkItemCreatedMessage(created, t) });
      reportChecklistWarnings([created.checklist], t);
    } catch (error) {
      checklist.resetIfGone(error);
      setToast({
        type: "error",
        title: "Error!",
        message: isDraftChangedError(error)
          ? t("workspace_draft_issues.toasts.moved.changed")
          : (getWorkshopErrorMessage(error, t) ??
            getPropertyValuesErrorMessage(error) ??
            "Failed to move work item to project. Please try again."),
      });
    } finally {
      setIsMoving(false);
    }
  };

  const condition = Boolean(
    (watch("name") && watch("name") !== "") || (watch("description_html") && watch("description_html") !== "<p></p>")
  );

  const handleFormChange = () => {
    if (!onChange) return;

    if (isDirty && condition) onChange(watch());
    else onChange(null);
  };

  // executing this useEffect when the parent_id coming from the component prop
  useEffect(() => {
    const parentId = watch("parent_id") || undefined;
    if (!parentId) return;
    if (parentId === selectedParentIssue?.id || selectedParentIssue) return;

    const issue = getIssueById(parentId);
    if (!issue) return;

    const projectDetails = getProjectById(issue.project_id);
    if (!projectDetails) return;

    const stateDetails = getStateById(issue.state_id);

    setSelectedParentIssue(
      convertWorkItemDataToSearchResponse(workspaceSlug?.toString(), issue, projectDetails, stateDetails)
    );
  }, [watch, getIssueById, getProjectById, selectedParentIssue, getStateById, setSelectedParentIssue, workspaceSlug]);

  // Fork (see FORK.md row 347): also when the text appears or goes, as handleFormChange still sees the text from before,
  // and after a project change, which resets fields and then copies the images into the new project
  useEffect(() => {
    if (!onChange) return;

    if (isDirty && condition) onChange(watch());
    else onChange(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isDirty, condition, projectId, isRelocatingAssets]);

  useEffect(() => {
    const formElement = formRef?.current;
    const modalElement = modalContainerRef?.current;

    if (!formElement || !modalElement) return;

    const resizeObserver = new ResizeObserver(() => {
      modalElement.style.maxHeight = `${formElement?.offsetHeight}px`;
    });

    resizeObserver.observe(formElement);

    return () => {
      resizeObserver.disconnect();
    };
  }, [formRef, modalContainerRef]);

  return (
    <FormProvider {...methods}>
      {/* The form relays DialogContent's max-height into Main/Body: the description scrolls in
          DialogBody, default properties stay pinned in Main and buttons live in DialogActions. */}
      <div className="flex min-h-0 flex-1 gap-2 bg-transparent">
        <form
          ref={formRef}
          onSubmit={handleSubmit((data) => handleFormSubmit(data))}
          className="flex min-h-0 w-full flex-1 flex-col"
        >
          <DialogMain>
            <DialogHeader>
              <DialogHeading>
                <DialogTitle>{modalTitle}</DialogTitle>
              </DialogHeading>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-x-1">
                  <IssueProjectSelect
                    control={control}
                    disabled={!!data?.id || !!data?.sourceIssueId || isProjectSelectionDisabled}
                    handleFormChange={handleFormChange}
                  />
                </div>
              </div>
              {watch("parent_id") && selectedParentIssue && (
                <IssueParentTag
                  control={control}
                  selectedParentIssue={selectedParentIssue}
                  handleFormChange={handleFormChange}
                  setSelectedParentIssue={setSelectedParentIssue}
                />
              )}
            </DialogHeader>
            {/* Full-width field: outside the header, so it clears the header's close-button end padding and
                lines up with the description below. */}
            <IssueTitleInput
              control={control}
              issueTitleRef={issueTitleRef}
              formState={formState}
              handleFormChange={handleFormChange}
            />
            {/* `-mr-1.5` lets the body reach the title's end edge: the scrollport's x-clip otherwise leaves it a few px short. */}
            <DialogBody tabIndex={0} render={<div className="vertical-scrollbar -mr-1.5 scrollbar-sm" />}>
              <IssueDescriptionEditor
                control={control}
                isDraft={isDraft}
                issueName={watch("name")}
                issueId={data?.id}
                descriptionHtmlData={data?.description_html}
                editorRef={editorRef}
                submitBtnRef={submitBtnRef}
                gptAssistantModal={gptAssistantModal}
                workspaceSlug={workspaceSlug?.toString()}
                projectId={projectId}
                handleFormChange={handleFormChange}
                handleDescriptionHTMLDataChange={(description_html) =>
                  setValue<"description_html">("description_html", description_html)
                }
                setGptAssistantModal={setGptAssistantModal}
                handleGptAssistantClose={() => reset(getValues())}
                onAssetUpload={onAssetUpload}
              />
              {/* Fork: the selected work item type's custom properties. Upstream renders no slot for
                  them; the provider validates the required ones and saves the values. A draft holds
                  none, so a draft dialog shows them only when moving it to a project. */}
              {(!isDraft || moveToIssue) && (
                <WorkItemModalAdditionalProperties
                  isDraft={isDraft}
                  projectId={projectId}
                  workItemId={data?.id}
                  workspaceSlug={workspaceSlug?.toString()}
                />
              )}
              <div className="pt-3 empty:hidden">
                <WorkshopChecklistField
                  workspaceSlug={workspaceSlug?.toString()}
                  templates={checklist.templates}
                  value={checklist.value}
                  onChange={checklist.setValue}
                  onRetry={checklist.retry}
                  isReplacedByCopy={checklist.isReplacedByCopy}
                  time={workshopTime}
                  timeZone={getProjectById(projectId)?.timezone}
                />
              </div>
            </DialogBody>
            <div className="shrink-0">
              <IssueDefaultProperties
                control={control}
                id={data?.id}
                projectId={projectId}
                workspaceSlug={workspaceSlug?.toString()}
                selectedParentIssue={selectedParentIssue}
                startDate={watch("start_date")}
                targetDate={watch("target_date")}
                parentId={watch("parent_id")}
                isDraft={isDraft}
                handleFormChange={handleFormChange}
                setSelectedParentIssue={setSelectedParentIssue}
              />
              {shownCopySubItems && (
                <IssueCopySubItems
                  count={shownCopySubItems.count}
                  isEnabled={shownCopySubItems.isEnabled}
                  onChange={shownCopySubItems.onChange}
                />
              )}
            </div>
          </DialogMain>
          {showActionButtons && (
            <DialogActions>
              {!data?.id && (
                <label className="inline-flex cursor-pointer items-center gap-1.5" tabIndex={getIndex("create_more")}>
                  <Switch
                    size="sm"
                    checked={isCreateMoreToggleEnabled}
                    onCheckedChange={(checked) => onCreateMoreToggleChange(checked)}
                    aria-label={t("create_more")}
                  />
                  <span className="text-caption-sm-regular">{t("create_more")}</span>
                </label>
              )}
              <div tabIndex={getIndex("discard_button")}>
                <Button
                  variant="secondary"
                  size="md"
                  stretch="auto"
                  onClick={() => {
                    if (editorRef.current?.isEditorReadyToDiscard() ?? true) {
                      onClose();
                    } else {
                      setToast({
                        type: "error",
                        title: "Error!",
                        message: "Editor is still processing changes. Please wait before proceeding.",
                      });
                    }
                  }}
                  label={t("discard")}
                />
              </div>
              <div tabIndex={isDraft ? getIndex("submit_button") : getIndex("draft_button")}>
                <Button
                  variant={moveToIssue ? "secondary" : "primary"}
                  size="md"
                  stretch="auto"
                  type="submit"
                  ref={submitBtnRef}
                  loading={isSubmitting}
                  disabled={isDisabled}
                  label={isSubmitting ? primaryButtonText.loading : primaryButtonText.default}
                />
              </div>
              {moveToIssue && (
                <Button
                  variant="primary"
                  type="button"
                  loading={isMoving}
                  onClick={handleMoveToProjects}
                  disabled={isMoving}
                  size="md"
                  stretch="auto"
                  label={t("add_to_project")}
                />
              )}
            </DialogActions>
          )}
        </form>
      </div>
    </FormProvider>
  );
});
