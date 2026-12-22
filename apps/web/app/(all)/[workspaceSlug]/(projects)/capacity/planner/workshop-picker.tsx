/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import { useState } from "react";
import useSWR from "swr";
import { Button } from "@makeplane/propel/components/button";
import { ComboboxField } from "@makeplane/propel/components/combobox-field";
import { Icon } from "@makeplane/propel/components/icon";
import { IconButton } from "@makeplane/propel/components/icon-button";
import { CloseOutline, WorkItemsOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import { CapacityService, type TPlanIssue } from "@/services/capacity.service";

const capacityService = new CapacityService();

/** `TRN-14 · NetSec workshop`, the way a work item is named out loud. */
export const workshopLabel = (issue: TPlanIssue) => `${issue.project_identifier}-${issue.sequence_id} · ${issue.name}`;
const issueId = (issue: TPlanIssue) => issue.id;

/**
 * Which Workshop work item this plan is for.
 *
 * The planner used to open on a free-text "What" field, which meant the answer
 * it produced had nowhere to go: a title typed here matched nothing, so the
 * trainer and the time were retyped into a work item by hand. Choosing the work
 * item up front is what lets the hold be spent instead.
 *
 * Unattached stays available, because "could we fit this at all?" is a real
 * question to ask before anyone has raised a Workshop. Such a plan can be saved
 * and held; only scheduling is refused, and the hold banner says so.
 */
export function WorkshopPicker({
  workspaceSlug,
  value,
  onChange,
  disabled = false,
}: {
  workspaceSlug: string;
  value: TPlanIssue | null;
  onChange: (issue: TPlanIssue | null) => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  // Keyed by the query, so SWR caches each search rather than refetching the
  // empty one every time the list is reopened.
  const { data, error, isLoading, mutate } = useSWR(open ? ["capacity-workshops", workspaceSlug, query] : null, () =>
    capacityService.searchWorkshops(workspaceSlug, query)
  );
  // The server does the searching; the chosen work item stays among the known
  // items so the trigger can name it whatever the current results are.
  const results = data?.results ?? [];
  const items = value && !results.some((issue) => issue.id === value.id) ? [value, ...results] : results;
  // A failed search is said in the footer, with its retry, not as "no matches".
  const empty = isLoading
    ? t("workshop_planner.picker.searching")
    : error
      ? null
      : query
        ? t("workshop_planner.picker.no_match")
        : t("workshop_planner.picker.none_visible");

  return (
    <div className="flex items-end gap-1">
      <div className="min-w-0 flex-1">
        <ComboboxField<string, TPlanIssue>
          label={t("workshop_planner.picker.label")}
          size="md"
          virtualized={false}
          icon={<Icon icon={WorkItemsOutline} />}
          placeholder={t("workshop_planner.picker.placeholder")}
          searchLabel={t("workshop_planner.picker.search")}
          disabled={disabled}
          open={open && !disabled}
          onOpenChange={setOpen}
          items={items}
          filteredItems={results}
          getItemValue={issueId}
          getItemLabel={workshopLabel}
          value={value?.id ?? null}
          onValueChange={(id) => onChange(items.find((issue) => issue.id === id) ?? null)}
          onInputValueChange={setQuery}
          empty={empty}
          footer={
            <div className="flex flex-col gap-1 p-1">
              {error ? (
                <div role="alert" className="flex flex-wrap items-center gap-2 px-2 py-1">
                  <p className="text-11 text-danger-primary">{t("workshop_planner.picker.search_failed")}</p>
                  <Button
                    variant="secondary"
                    size="sm"
                    stretch="auto"
                    label={t("workshop_planner.retry")}
                    onClick={() => void mutate()}
                  />
                </div>
              ) : null}
              <button
                type="button"
                onClick={() => {
                  onChange(null);
                  setOpen(false);
                }}
                className="w-full rounded px-2 py-1.5 text-left text-11 text-secondary hover:bg-surface-2"
              >
                {t("workshop_planner.picker.without")}
              </button>
            </div>
          }
        />
      </div>
      {/* The clear control is a sibling rather than part of the field, so it
          stays a control of its own for keyboards and screen readers. */}
      {value && !disabled ? (
        <IconButton
          variant="ghost"
          size="md"
          icon={<Icon icon={CloseOutline} />}
          aria-label={t("workshop_planner.picker.detach")}
          onClick={() => onChange(null)}
        />
      ) : null}
    </div>
  );
}
