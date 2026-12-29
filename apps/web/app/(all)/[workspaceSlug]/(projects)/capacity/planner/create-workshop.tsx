// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { useMemo, useState } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
import { Button } from "@makeplane/propel/components/button";
import { SelectField } from "@makeplane/propel/components/select-field";
import { useTranslation } from "@plane/i18n";
import { CreateUpdateIssueModal } from "@/components/issues/issue-modal/modal";
import type { TWorkshopTime } from "@/helpers/workshop-checklist";
import { useProject } from "@/hooks/store/use-project";
import { issueTypeService } from "@/plane-web/services/issue-type.service";
import type { TPlanIssue } from "@/services/capacity.service";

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
  if (missing) return <p className="text-body-xs-regular text-secondary">{t("workshop_planner.create.not_offered")}</p>;
  return null;
}

export const CreateWorkshop = observer(function CreateWorkshop({
  workspaceSlug,
  title,
  trainerIds,
  time,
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
  /** When that session is: the dialog dates the checklist from it. */
  time?: TWorkshopTime;
  disabled: boolean;
  onCreated: (issue: TPlanIssue) => void;
}) {
  const { t } = useTranslation();
  const { joinedProjectIds, getProjectById, fetchProjectDetails } = useProject();
  const [projectId, setProjectId] = useState("");
  const [open, setOpen] = useState(false);
  const {
    data: types,
    error,
    isValidating,
    mutate,
  } = useSWR(projectId ? ["planner-workshop-types", workspaceSlug, projectId] : null, () =>
    issueTypeService.getIssueTypes(workspaceSlug, projectId)
  );
  // The list of projects comes without the time zone, in which the dialog dates the checklist.
  useSWR(projectId ? ["planner-workshop-project", workspaceSlug, projectId] : null, () =>
    fetchProjectDetails(workspaceSlug, projectId)
  );
  const workshop = types?.find((type) => type.system_key === "workshop");
  const projectOptions = useMemo(
    () => joinedProjectIds.map((id) => ({ value: id, label: getProjectById(id)?.name ?? id })),
    [joinedProjectIds, getProjectById]
  );
  return (
    <div className="space-y-2">
      <SelectField<string>
        label={t("workshop_planner.create.project_label")}
        size="md"
        placeholder={t("workshop_planner.create.project_placeholder")}
        options={projectOptions}
        value={projectId || null}
        disabled={disabled}
        onValueChange={(next) => setProjectId(next ?? "")}
      />
      <Button
        variant="secondary"
        size="sm"
        stretch="auto"
        label={t("workshop_planner.create.button")}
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
          modalTitle={t("workshop_planner.create.button")}
          workshopTime={time}
          data={{ name: title, project_id: projectId, type_id: workshop.id, assignee_ids: trainerIds }}
          onSubmit={async (issue) => {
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
