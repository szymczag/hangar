/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import useSWR from "swr";
import type { TIssue } from "@plane/types";
import { defaultTemplateId, isChecklistGoneError } from "@/helpers/workshop-checklist";
import { useInstance } from "@/hooks/store/use-instance";
import { useIssueTypes } from "@/plane-web/hooks/use-issue-types";
import { CapacityService } from "@/services/capacity.service";

const capacityService = new CapacityService();

/** The workspace's checklist templates and which one is chosen: the default until somebody chooses. */
export const useChecklistChoice = (workspaceSlug: string | undefined, isNeeded: boolean) => {
  const { config } = useInstance();
  const [choice, setChoice] = useState<string | null | undefined>(undefined);
  const isEnabled = isNeeded && !!workspaceSlug && config?.is_google_calendar_capacity_enabled === true;
  const [isSlow, setIsSlow] = useState(false);
  const {
    data,
    error: loadError,
    mutate,
  } = useSWR(
    isEnabled ? `WORKSHOP_CHECKLIST_TEMPLATES_${workspaceSlug}` : null,
    () => capacityService.listChecklistTemplates(workspaceSlug as string),
    { revalidateOnFocus: false, onLoadingSlow: () => setIsSlow(true) }
  );
  const templates = (isEnabled && data?.results) || [];
  /** Back to the default, with a fresh list. */
  const reset = () => {
    setChoice(undefined);
    void mutate();
  };
  const isGone = !!choice && !templates.some((template) => template.id === choice);
  const value = choice === undefined || isGone ? defaultTemplateId(templates) : choice;

  return {
    templates,
    value,
    setValue: setChoice,
    /** Loads the list again; set only while it is missing because that failed or takes long. */
    retry: isEnabled && !data && (loadError || isSlow) ? () => void mutate() : undefined,
    reset,
    /** After a refused save: the server no longer has the chosen template. */
    resetIfGone: (error: unknown) => {
      if (isChecklistGoneError(error)) reset();
    },
    /**
     * Names what the field shows, also when that is the default, so a default
     * changed meanwhile adds nothing else. Without templates the server decides.
     */
    payload: templates.length > 0 ? { checklist_template_id: value } : {},
  };
};

type TWorkItemChecklistArgs = {
  workspaceSlug: string | undefined;
  projectId: string | null | undefined;
  typeId: string | null | undefined;
  /** The work item being edited, if any. A draft becomes a work item only when it is moved. */
  data: Partial<TIssue> | undefined;
  isDraft: boolean;
  moveToIssue: boolean;
  /** The copied sub-work items take the place of a checklist. */
  isReplacedByCopy: boolean;
};

/** The checklist in the work item dialog: offered when saving makes the work item a Workshop. */
export const useWorkItemChecklist = (args: TWorkItemChecklistArgs) => {
  const { workspaceSlug, projectId, typeId, data, isDraft, moveToIssue, isReplacedByCopy } = args;
  const { getTypeById } = useIssueTypes(workspaceSlug, projectId);
  const isAlreadyWorkshop = !isDraft && !!data?.id && data.type_id === typeId;
  const becomesWorkshop =
    (!isDraft || moveToIssue) && !isAlreadyWorkshop && getTypeById(typeId)?.system_key === "workshop";
  const choice = useChecklistChoice(workspaceSlug, becomesWorkshop);

  return { ...choice, isReplacedByCopy, payload: isReplacedByCopy ? {} : choice.payload };
};
