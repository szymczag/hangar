// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { useViewerTimezone } from "../shared/viewer-timezone";
import { useState } from "react";
import { Link } from "react-router";
import { Button } from "@makeplane/propel/components/button";
import { Icon } from "@makeplane/propel/components/icon";
import { Input, InputGroup } from "@makeplane/propel/components/input";
import { SearchOutline } from "@makeplane/propel/icons";
import { useTranslation } from "@plane/i18n";
import type { TWorkshopPlanDraft } from "@/services/capacity.service";
import { dateTimeLabel, workItemPath } from "./workshop-planner.utils";
import { useIntlLocale } from "../shared/use-intl-locale";

export function PlanToolbar({
  workspaceSlug,
  drafts,
  currentId,
  dirty,
  busy,
  canSave,
  onSave,
  onSelect,
  onDelete,
  loadError = false,
  hasMore = false,
  loadingMore = false,
  onRetry,
  onLoadMore,
}: {
  workspaceSlug: string;
  drafts: TWorkshopPlanDraft[];
  currentId: string | null;
  dirty: boolean;
  busy: boolean;
  canSave: boolean;
  onSave: () => void;
  onSelect: (draft: TWorkshopPlanDraft | null) => void;
  onDelete: () => void;
  /** The saved plans could not be fetched, which is not the same as having none. */
  loadError?: boolean;
  hasMore?: boolean;
  loadingMore?: boolean;
  onRetry?: () => void;
  onLoadMore?: () => void;
}) {
  const { t } = useTranslation();
  const locale = useIntlLocale();
  const timeZone = useViewerTimezone();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const current = drafts.find((draft) => draft.id === currentId);
  return (
    <header className="space-y-4 border-b border-subtle p-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-h5-semibold text-primary">{t("workshop_planner.sidebar.planner")}</h2>
          <p className="mt-1 text-body-xs-regular text-secondary">{t("workshop_planner.toolbar.subtitle")}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            label={t("workshop_planner.toolbar.saved_plans")}
            disabled={busy}
            onClick={() => setOpen(!open)}
            aria-expanded={open}
          />
          <Button
            variant="secondary"
            size="sm"
            stretch="auto"
            label={t("workshop_planner.toolbar.new_plan")}
            disabled={busy}
            onClick={() => onSelect(null)}
          />
        </div>
      </div>
      {open && (
        <div className="rounded-lg border border-subtle p-3">
          <div className="mb-2">
            <InputGroup size="lg">
              <Icon icon={SearchOutline} tint="placeholder" />
              <Input
                size="lg"
                type="text"
                aria-label={t("workshop_planner.toolbar.search_plans")}
                placeholder={t("workshop_planner.toolbar.search_plans")}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </InputGroup>
          </div>
          <ul aria-label={t("workshop_planner.toolbar.saved_plans")} className="max-h-64 space-y-1 overflow-y-auto">
            {drafts
              .filter((draft) =>
                `${draft.title} ${draft.issue?.name ?? ""}`.toLowerCase().includes(query.toLowerCase())
              )
              .map((draft) => (
                <li key={draft.id} className="flex items-start gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    aria-current={draft.id === currentId ? "true" : undefined}
                    onClick={() => {
                      onSelect(draft);
                      setOpen(false);
                    }}
                    className="min-w-0 flex-1 rounded px-3 py-2 text-left hover:bg-surface-2"
                  >
                    <span className="block text-body-sm-medium">
                      {draft.title}
                      {draft.issue ? ` · ${draft.issue.project_identifier}-${draft.issue.sequence_id}` : ""}
                    </span>
                    <span className="block text-body-xs-regular text-secondary">
                      {draft.created_at
                        ? `${t("workshop_planner.toolbar.created", { date: dateTimeLabel(draft.created_at, locale, timeZone) })} · `
                        : ""}
                      {t("workshop_planner.toolbar.updated", {
                        date: dateTimeLabel(draft.updated_at, locale, timeZone),
                      })}
                    </span>
                    {draft.hold && (
                      <span className="block text-body-xs-regular text-accent-primary">
                        {t("workshop_planner.toolbar.held_session", {
                          start: dateTimeLabel(draft.hold.workshop_starts_at, locale, timeZone),
                          expires: dateTimeLabel(draft.hold.expires_at, locale, timeZone),
                        })}
                      </span>
                    )}
                    {!draft.hold && draft.last_session && (
                      <span className="block text-body-xs-regular text-secondary">
                        {t("workshop_planner.toolbar.scheduled", {
                          date: dateTimeLabel(draft.last_session.starts_at, locale, timeZone),
                        })}
                      </span>
                    )}
                  </button>
                  {draft.issue ? (
                    <Link
                      to={workItemPath(workspaceSlug, draft.issue)}
                      className="shrink-0 rounded px-2 py-2 text-11 text-accent-primary hover:underline"
                    >
                      {t("workshop_planner.open_work_item", {
                        identifier: `${draft.issue.project_identifier}-${draft.issue.sequence_id}`,
                      })}
                    </Link>
                  ) : null}
                </li>
              ))}
          </ul>
          {loadError ? (
            <div role="alert" className="flex flex-wrap items-center gap-2">
              <p className="text-body-xs-regular text-danger-primary">{t("workshop_planner.plans.load_failed")}</p>
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                label={t("workshop_planner.retry")}
                onClick={onRetry}
              />
            </div>
          ) : !drafts.length ? (
            <p className="text-body-xs-regular text-secondary">{t("workshop_planner.toolbar.no_plans")}</p>
          ) : hasMore ? (
            <div className="mt-2">
              <Button
                variant="secondary"
                size="sm"
                stretch="auto"
                label={t("workshop_planner.plans.load_more")}
                loading={loadingMore}
                disabled={loadingMore}
                onClick={onLoadMore}
              />
            </div>
          ) : null}
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-body-sm-medium">{current?.title ?? t("workshop_planner.toolbar.new_plan")}</p>
          <p role="status" className="text-body-xs-regular text-secondary">
            {dirty
              ? t("workshop_planner.toolbar.unsaved")
              : current
                ? t("workshop_planner.toolbar.saved")
                : t("workshop_planner.toolbar.not_saved")}
          </p>
        </div>
        <div className="flex gap-2">
          <Button
            variant="primary"
            size="sm"
            stretch="auto"
            label={t("workshop_planner.toolbar.save")}
            disabled={!canSave || busy || !dirty}
            onClick={onSave}
          />
          {currentId && (
            <Button
              variant="secondary"
              size="sm"
              stretch="auto"
              label={t("workshop_planner.toolbar.delete")}
              disabled={busy}
              onClick={onDelete}
            />
          )}
        </div>
      </div>
    </header>
  );
}
