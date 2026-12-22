// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { useState } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
import { Button } from "@makeplane/propel/components/button";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { CreateUpdateIssueModal } from "@/components/issues/issue-modal/modal";
import { useProject } from "@/hooks/store/use-project";
import { issueTypeService } from "@/plane-web/services/issue-type.service";
import { CapacityService } from "@/services/capacity.service";
import type { TPlanIssue, TWorkshopChecklistTemplate } from "@/services/capacity.service";

const capacityService = new CapacityService();

/** The checklist choice that applies no template; offered only without a workspace default. */
export const NO_CHECKLIST = "none";
/** The workspace default, which the server picks when no template is named. */
export const DEFAULT_CHECKLIST = "";

/**
 * Give a brand-new workshop the subtasks the coordinator chose for it.
 *
 * Best effort on purpose. A template deleted in the meantime answers 404, and
 * a workshop without a checklist is a perfectly good workshop -- neither is a
 * reason to fail the creation the person actually asked for. Only a partial
 * result is worth interrupting them about, because an assignee the template
 * names but the project cannot hold is something only they can fix.
 */
export async function applyChosenChecklist(
  workspaceSlug: string,
  projectId: string,
  issueId: string,
  templateId: string
) {
  if (templateId === NO_CHECKLIST) return;
  try {
    const result = await capacityService.applyChecklist(workspaceSlug, projectId, issueId, templateId || undefined);
    if (result.skipped_assignees.length > 0) {
      setToast({
        type: "warning",
        title: "Checklist added, some assignees skipped",
        message: "Some people named by the template cannot be assigned work in this project.",
      });
    }
  } catch {
    // The template is gone, or the feature is off. Nothing to say.
  }
}

/** Which checklist a new Workshop starts with: the default (or none without one), or another template. */
function ChecklistChoice({
  templates,
  value,
  disabled,
  onChange,
}: {
  templates: TWorkshopChecklistTemplate[];
  value: string;
  disabled: boolean;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  const defaultTemplate = templates.find((template) => template.is_default);
  return (
    <label className="block text-body-xs-medium">
      {t("workshop_planner.create.checklist")}
      <select
        aria-label={t("workshop_planner.create.checklist")}
        disabled={disabled}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="mt-1 h-9 w-full rounded border border-subtle bg-surface-1 px-2"
      >
        {defaultTemplate ? (
          <option value={DEFAULT_CHECKLIST}>
            {t("workshop_planner.create.checklist_default", { name: defaultTemplate.name })}
          </option>
        ) : (
          <option value={NO_CHECKLIST}>{t("workshop_planner.create.checklist_none")}</option>
        )}
        {templates
          .filter((template) => !template.is_default)
          .map((template) => (
            <option key={template.id} value={template.id}>
              {template.name}
            </option>
          ))}
      </select>
    </label>
  );
}

/** Why the chosen project cannot take a new Workshop yet: its types failed to load, or it offers none. */
function WorkshopTypeNotices({
  failed,
  retrying,
  disabled,
  onRetry,
  missing,
}: {
  failed: boolean;
  retrying: boolean;
  disabled: boolean;
  onRetry: () => void;
  missing: boolean;
}) {
  const { t } = useTranslation();
  if (failed)
    return (
      <div role="alert" className="flex flex-wrap items-center gap-2">
        <p className="text-body-xs-regular text-danger-primary">{t("workshop_planner.create.types_failed")}</p>
        <Button
          variant="secondary"
          size="sm"
          stretch="auto"
          label={t("workshop_planner.retry")}
          loading={retrying}
          disabled={disabled || retrying}
          onClick={onRetry}
        />
      </div>
    );
  if (missing)
    return (
      <p className="text-body-xs-regular text-secondary">
        This project does not offer Workshops. A project administrator can turn them on in the project&apos;s work item
        type settings.
      </p>
    );
  return null;
}

export const CreateWorkshop = observer(function CreateWorkshop({
  workspaceSlug,
  title,
  trainerIds,
  disabled,
  onCreated,
}: {
  workspaceSlug: string;
  title: string;
  /**
   * Who delivers the session being scheduled. A Workshop is refused without an
   * active trainer among its assignees, so they are its first assignees.
   */
  trainerIds: string[];
  disabled: boolean;
  onCreated: (issue: TPlanIssue) => void;
}) {
  const { t } = useTranslation();
  const { joinedProjectIds, getProjectById } = useProject();
  const [projectId, setProjectId] = useState("");
  const [open, setOpen] = useState(false);
  const [templateChoice, setTemplateChoice] = useState<string | null>(null);
  const {
    data: types,
    error,
    isValidating,
    mutate,
  } = useSWR(projectId ? ["planner-workshop-types", workspaceSlug, projectId] : null, () =>
    issueTypeService.getIssueTypes(workspaceSlug, projectId)
  );
  // Which checklist the new workshop starts with. The workspace default is
  // preselected and named, because a new Workshop always receives it; "none"
  // is offered only when there is no default to receive. When the templates
  // cannot be listed the server applies its default as it always did.
  const { data: templatePage } = useSWR(["planner-checklist-templates", workspaceSlug], () =>
    capacityService.listChecklistTemplates(workspaceSlug)
  );
  const templates = templatePage?.results ?? [];
  const hasDefault = templates.some((template) => template.is_default);
  const chosenTemplate = templateChoice ?? (templatePage && !hasDefault ? NO_CHECKLIST : DEFAULT_CHECKLIST);
  const workshop = types?.find((type) => type.system_key === "workshop");
  return (
    <div className="space-y-2">
      <label className="block text-body-xs-medium">
        Create a new workshop in
        <select
          aria-label="Workshop project"
          disabled={disabled}
          value={projectId}
          onChange={(event) => setProjectId(event.target.value)}
          className="mt-1 h-9 w-full rounded border border-subtle bg-surface-1 px-2"
        >
          <option value="">Choose a project</option>
          {joinedProjectIds.map((id) => (
            <option key={id} value={id}>
              {getProjectById(id)?.name}
            </option>
          ))}
        </select>
      </label>
      {templates.length > 0 && (
        <ChecklistChoice
          templates={templates}
          value={chosenTemplate}
          disabled={disabled}
          onChange={setTemplateChoice}
        />
      )}
      <Button
        variant="secondary"
        size="sm"
        stretch="auto"
        label="Create workshop"
        disabled={disabled || !workshop || trainerIds.length === 0}
        onClick={() => setOpen(true)}
      />
      {trainerIds.length === 0 && (
        <p className="text-body-xs-regular text-secondary">{t("workshop_planner.create.needs_trainer")}</p>
      )}
      <WorkshopTypeNotices
        failed={Boolean(error)}
        retrying={isValidating}
        disabled={disabled}
        onRetry={() => void mutate()}
        missing={Boolean(projectId && types && !workshop)}
      />
      {open && workshop && (
        <CreateUpdateIssueModal
          isOpen
          onClose={() => setOpen(false)}
          isProjectSelectionDisabled
          allowedProjectIds={[projectId]}
          modalTitle="Create workshop"
          data={{ name: title, project_id: projectId, type_id: workshop.id, assignee_ids: trainerIds }}
          onSubmit={async (issue) => {
            await applyChosenChecklist(workspaceSlug, projectId, issue.id, chosenTemplate);
            onCreated({
              id: issue.id,
              name: issue.name,
              sequence_id: issue.sequence_id,
              project_id: projectId,
              project_identifier: getProjectById(projectId)?.identifier ?? "",
            });
            setOpen(false);
          }}
        />
      )}
    </div>
  );
});
