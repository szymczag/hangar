/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useId, useMemo, useState } from "react";
import { observer } from "mobx-react";
import useSWR from "swr";
import { SelectField } from "@makeplane/propel/components/select-field";
import { TextButton } from "@makeplane/propel/components/text-button";
import { useTranslation } from "@plane/i18n";
import { useIntlLocale } from "@/app/(all)/[workspaceSlug]/(projects)/capacity/shared/use-intl-locale";
import { describeOffset, itemsByDay, previewDueDate, summarizeChecklist } from "@/helpers/workshop-checklist";
import type { TWorkshopTime } from "@/helpers/workshop-checklist";
import { useMember } from "@/hooks/store/use-member";
import { CapacityService } from "@/services/capacity.service";
import type { TWorkshopChecklistItem, TWorkshopChecklistTemplate } from "@/services/capacity.service";

const capacityService = new CapacityService();

/** Stands for null, which the select reads as "nothing chosen yet". */
const NO_CHECKLIST = "none";

type TDates = {
  /** Whether adding a session will date the tasks; an imported training has its session already. */
  isDatedLater?: boolean;
  /** When the workshop takes place, once that is known. */
  time?: TWorkshopTime;
  /** The project's time zone, in which the server counts the days. */
  timeZone?: string;
};

/** Every task of the template with its day, its date once known, and who gets it. */
const ChecklistTasks = observer(function ChecklistTasks({
  id,
  workspaceSlug,
  items,
  isDatedLater = true,
  time,
  timeZone,
}: TDates & { id: string; workspaceSlug: string; items: TWorkshopChecklistItem[] }) {
  const { t } = useTranslation();
  const locale = useIntlLocale();
  const { getUserDetails } = useMember();
  const namesRoles = items.some((item) => item.role_id);
  const { data: roles } = useSWR(
    namesRoles ? `WORKSHOP_ROLES_${workspaceSlug}` : null,
    () => capacityService.listWorkshopRoles(workspaceSlug),
    { revalidateOnFocus: false }
  );

  const assignee = (item: TWorkshopChecklistItem) => {
    if (item.assignee_mode === "fixed" && item.assignee_id)
      return getUserDetails(item.assignee_id)?.display_name ?? t("workshop_planner.templates.unknown_person");
    const role = item.assignee_mode === "role" && roles?.results.find(({ id: roleId }) => roleId === item.role_id);
    return role
      ? t("workshop_checklist.role", { name: role.name })
      : t(`workshop_planner.templates.assignee_mode.${item.assignee_mode}`);
  };
  const dueDate = (item: TWorkshopChecklistItem) => {
    const due = time && timeZone ? previewDueDate(time, item.offset_days, timeZone) : undefined;
    if (!due) return undefined;
    if (due.isPassed) return t("workshop_checklist.due_today");
    // A calendar day, read and written in UTC so that no zone moves it.
    return new Date(due.date).toLocaleDateString(locale, {
      weekday: "short",
      day: "numeric",
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    });
  };

  return (
    <div id={id} className="rounded-md border border-subtle px-3 py-2">
      {isDatedLater && !time && (
        <p className="pb-1 text-caption-sm-regular text-tertiary">{t("workshop_planner.checklist_dates.later")}</p>
      )}
      <ul className="divide-y divide-subtle">
        {itemsByDay(items).map((item) => (
          <li key={item.id ?? item.position} className="flex flex-col gap-0.5 py-1.5">
            <span className="text-body-xs-medium break-words text-primary">{item.title}</span>
            <span className="text-caption-sm-regular text-secondary">
              {[describeOffset(item.offset_days, t), dueDate(item), assignee(item)].filter(Boolean).join(" · ")}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
});

type TWorkshopChecklistFieldProps = TDates & {
  workspaceSlug: string;
  templates: TWorkshopChecklistTemplate[];
  /** The chosen template, or null for none. */
  value: string | null;
  onChange: (value: string | null) => void;
  /** A copy brings its own sub-work items, so there is nothing to choose. */
  isReplacedByCopy?: boolean;
  /** Set while the templates could not be loaded: says what applies meanwhile and offers to try again. */
  onRetry?: () => void;
};

/** Which checklist a new Workshop starts with, and what is in it. Nothing in a workspace without templates. */
export function WorkshopChecklistField(props: TWorkshopChecklistFieldProps) {
  const {
    workspaceSlug,
    templates,
    value,
    onChange,
    isReplacedByCopy = false,
    onRetry,
    isDatedLater,
    time,
    timeZone,
  } = props;
  const { t } = useTranslation();
  const [isOpen, setIsOpen] = useState(false);
  const tasksId = useId();
  // Memoized because the select keeps its options in an effect's dependencies.
  const options = useMemo(
    () => [
      // The default first, the others in the order the server gives them.
      ...[
        ...templates.filter((template) => template.is_default),
        ...templates.filter((template) => !template.is_default),
      ].map((template) => ({
        value: template.id,
        label: template.is_default
          ? t("workshop_planner.create.checklist_default", { name: template.name })
          : template.name,
      })),
      { value: NO_CHECKLIST, label: t("workshop_planner.create.checklist_none") },
    ],
    [templates, t]
  );
  if (onRetry && !isReplacedByCopy)
    return (
      <div role="status" className="flex flex-wrap items-center gap-2">
        <p className="text-caption-sm-regular text-secondary">{t("workshop_checklist.not_loaded")}</p>
        <TextButton variant="primary" size="md" onClick={onRetry} label={t("workshop_planner.retry")} />
      </div>
    );
  if (templates.length === 0) return null;

  const items = (!isReplacedByCopy && templates.find((template) => template.id === value)?.items) || undefined;
  return (
    <div className="flex flex-col gap-1.5">
      <SelectField<string>
        label={t("workshop_planner.create.checklist")}
        size="md"
        options={options}
        value={isReplacedByCopy ? NO_CHECKLIST : (value ?? NO_CHECKLIST)}
        disabled={isReplacedByCopy}
        hint={isReplacedByCopy ? t("workshop_checklist.replaced_by_copy") : items && summarizeChecklist(items, t)}
        onValueChange={(next) => {
          if (next !== null) onChange(next === NO_CHECKLIST ? null : next);
        }}
      />
      {items && items.length > 0 && (
        <>
          <div>
            <TextButton
              variant="primary"
              size="md"
              aria-expanded={isOpen}
              aria-controls={isOpen ? tasksId : undefined}
              onClick={() => setIsOpen((current) => !current)}
              label={t(isOpen ? "workshop_checklist.hide_tasks" : "workshop_checklist.show_tasks")}
            />
          </div>
          {isOpen && (
            <ChecklistTasks
              id={tasksId}
              workspaceSlug={workspaceSlug}
              items={items}
              isDatedLater={isDatedLater}
              time={time}
              timeZone={timeZone}
            />
          )}
        </>
      )}
    </div>
  );
}
