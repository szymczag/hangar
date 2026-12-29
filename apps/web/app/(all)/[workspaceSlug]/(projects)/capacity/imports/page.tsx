/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useMemo, useState } from "react";
import { observer } from "mobx-react";
import { useSearchParams } from "react-router";
import useSWR from "swr";
import { Button } from "@makeplane/propel/components/button";
import { Checkbox } from "@makeplane/propel/components/checkbox";
import { Icon } from "@makeplane/propel/components/icon";
import { SelectField } from "@makeplane/propel/components/select-field";
import { CalendarOutline } from "@makeplane/propel/icons";
import { EUserPermissions, EUserPermissionsLevel } from "@plane/constants";
import { Loader } from "@plane/blocks/skeleton";
import { setToast } from "@plane/blocks/toast";
import { useTranslation } from "@plane/i18n";
import { NotAuthorizedView } from "@/components/auth-screens/not-authorized-view";
import { PageHead } from "@/components/core/page-title";
import { WorkshopChecklistField } from "@/components/workshops/checklist-field";
import { getWorkshopErrorMessage, reportChecklistWarnings } from "@/helpers/workshop-checklist";
import { useInstance } from "@/hooks/store/use-instance";
import { useProject } from "@/hooks/store/use-project";
import { useUserPermissions } from "@/hooks/store/user";
import { useChecklistChoice } from "@/hooks/use-workshop-checklist";
import { CapacityService, type TPendingTrainingImport } from "@/services/capacity.service";
import type { Route } from "./+types/page";
import {
  errorMessage,
  formatDateTime,
  formatMonthParam,
  parseMonthParam,
  shiftMonth,
} from "../shared/capacity-format.utils";
import { useIntlLocale } from "../shared/use-intl-locale";
import { MonthStepper } from "../shared/month-stepper";
import { useViewerTimezone } from "../shared/viewer-timezone";

const capacityService = new CapacityService();

/** What came back instead of a Workshop, in words rather than codes. */
const SKIP_REASONS = new Set([
  "already_imported",
  "already_linked",
  "no_longer_active",
  "trainer_not_in_project",
  "workshops_not_enabled",
]);

/** One recognized training: its selection box, name, trainers, time, length and answer. */
function TrainingImportRow({
  row,
  selected,
  onToggle,
}: {
  row: TPendingTrainingImport;
  selected: boolean;
  onToggle: () => void;
}) {
  const { t } = useTranslation();
  const locale = useIntlLocale();
  return (
    <tr className="border-t border-subtle">
      <td className="px-3 py-3">
        <Checkbox
          aria-label={t("workshop_planner.imports.select_row", {
            training: row.title ?? t("workshop_planner.imports.training_fallback"),
            trainer: row.display_name,
          })}
          checked={selected}
          onCheckedChange={onToggle}
        />
      </td>
      <th scope="row" className="px-3 py-3 font-medium">
        {row.title ?? row.rule_label}
      </th>
      <td className="px-3 py-3">
        {/* Every trainer on the training, with whoever has not
            answered marked: importing takes all of them into one
            Workshop, so the row has to say who "all" is. */}
        {(row.trainers?.length
          ? row.trainers
          : [{ trainer_id: row.trainer_id, display_name: row.display_name, status: row.status }]
        ).map((trainer) => (
          <span key={trainer.trainer_id} className="block">
            {trainer.display_name}
            {trainer.status !== "confirmed" && (
              <span className="ml-1 text-tertiary">{t("workshop_planner.imports.trainer_not_answered")}</span>
            )}
          </span>
        ))}
      </td>
      <td className="px-3 py-3">{formatDateTime(row.starts_at, locale)}</td>
      <td className="px-3 py-3">{Math.round((row.minutes / 60) * 10) / 10}h</td>
      <td className="px-3 py-3">
        {row.status === "confirmed"
          ? t("workshop_planner.imports.accepted")
          : t("workshop_planner.imports.not_answered_yet")}
      </td>
    </tr>
  );
}

/**
 * Trainings that exist in the calendar but not yet as work items.
 *
 * The transitional surface. While the next months of training are planned in
 * the shared calendar, this is how they become Workshops that can carry a
 * checklist, a status and a client contact.
 *
 * Reviewed rather than automatic on purpose: a shared calendar carries plenty
 * that is not a workshop, and undoing a mistaken import means deleting work
 * items somebody may already have written on.
 */
const CapacityImportsPage = observer(function CapacityImportsPage({ params }: Route.ComponentProps) {
  const workspaceSlug = params.workspaceSlug;
  const { t } = useTranslation();
  const { config } = useInstance();
  const featureEnabled = config?.is_google_calendar_capacity_enabled === true;
  const { allowPermissions } = useUserPermissions();
  const isAdmin = allowPermissions([EUserPermissions.ADMIN], EUserPermissionsLevel.WORKSPACE);
  const { joinedProjectIds, getProjectById } = useProject();
  const timeZone = useViewerTimezone();
  const [searchParams, setSearchParams] = useSearchParams();

  const monthStart = useMemo(
    () => parseMonthParam(searchParams.get("month"), new Date(), timeZone),
    [searchParams, timeZone]
  );
  const monthEnd = useMemo(() => shiftMonth(monthStart, 1), [monthStart]);

  const [projectId, setProjectId] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [importing, setImporting] = useState(false);
  const checklist = useChecklistChoice(workspaceSlug, isAdmin);

  const setMonth = (next: (current: Date) => Date) =>
    setSearchParams(
      (previous) => {
        const current = parseMonthParam(previous.get("month"), new Date(), timeZone);
        const updated = new URLSearchParams(previous);
        updated.set("month", formatMonthParam(next(current)));
        return updated;
      },
      { replace: true, preventScrollReset: true }
    );

  const { data, error, isLoading, mutate } = useSWR(
    featureEnabled && isAdmin ? ["training-imports", workspaceSlug, monthStart.toISOString()] : null,
    () => capacityService.listPendingTrainingImports(workspaceSlug, monthStart.toISOString(), monthEnd.toISOString()),
    { revalidateOnFocus: false }
  );

  const rows = data?.results ?? [];
  const projectOptions = joinedProjectIds.map((id) => ({ value: id, label: getProjectById(id)?.name ?? id }));

  const toggle = (id: string) =>
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const runImport = async () => {
    if (!projectId || selected.size === 0) return;
    setImporting(true);
    try {
      const result = await capacityService.importTrainings(workspaceSlug, projectId, [...selected], checklist.payload);
      setSelected(new Set());
      await mutate();
      const skipped = result.skipped.length;
      const tasks = result.created.reduce((sum, row) => sum + (row.checklist?.created ?? 0), 0);
      const messages = [
        tasks > 0 && t("workshop_checklist.added", { count: tasks }),
        skipped > 0 &&
          t("workshop_planner.imports.skipped", {
            count: skipped,
            reasons: [
              ...new Set(
                result.skipped.map((row) =>
                  SKIP_REASONS.has(row.reason) ? t(`workshop_planner.imports.skip_reasons.${row.reason}`) : row.reason
                )
              ),
            ].join(", "),
          }),
      ].filter(Boolean);
      setToast({
        type: skipped ? "warning" : "success",
        title: t("workshop_planner.imports.created", { count: result.created.length }),
        message: messages.join(" ") || undefined,
      });
      reportChecklistWarnings(
        result.created.map((row) => row.checklist),
        t
      );
    } catch (reason: unknown) {
      checklist.resetIfGone(reason);
      setToast({
        type: "error",
        title: t("workshop_planner.imports.failed"),
        message:
          getWorkshopErrorMessage(reason, t) ?? errorMessage(reason, t("workshop_planner.my_capacity.try_again")),
      });
    } finally {
      setImporting(false);
    }
  };

  if (config && !featureEnabled) return <NotAuthorizedView section="settings" className="h-auto" />;
  if (!isAdmin) return <NotAuthorizedView section="settings" className="h-auto" />;

  return (
    <div className="h-full overflow-y-auto bg-surface-2">
      <div className="mx-auto flex max-w-[1440px] flex-col gap-5 p-4 md:p-6">
        <PageHead title={t("workshop_planner.imports.title")} />

        <div className="flex flex-wrap items-center gap-3">
          <div className="mr-auto">
            <h1 className="text-body-lg-medium">{t("workshop_planner.imports.title")}</h1>
            <p className="mt-1 text-body-xs-regular text-secondary">{t("workshop_planner.imports.description")}</p>
          </div>
          <MonthStepper monthStart={monthStart} onChange={setMonth} />
        </div>

        {error && (
          <p role="alert" className="text-body-xs-regular text-danger-primary">
            {errorMessage(error, t("workshop_planner.imports.load_failed"))}
          </p>
        )}

        {isLoading ? (
          <Loader className="space-y-3">
            <Loader.Item height="40px" />
            <Loader.Item height="200px" />
          </Loader>
        ) : (
          <section
            aria-label={t("workshop_planner.imports.region")}
            className="rounded-xl border border-subtle bg-surface-1 p-5"
          >
            <div className="flex flex-wrap items-end gap-3">
              <div className="min-w-56">
                <SelectField<string>
                  label={t("workshop_planner.imports.project")}
                  size="lg"
                  placeholder={t("workshop_planner.imports.project_placeholder")}
                  options={projectOptions}
                  value={projectId || null}
                  onValueChange={(value) => setProjectId(value ?? "")}
                />
              </div>
              <Button
                variant="primary"
                size="lg"
                stretch="auto"
                loading={importing}
                disabled={!projectId || selected.size === 0}
                onClick={() => void runImport()}
                icon={<Icon icon={CalendarOutline} />}
                label={
                  selected.size > 0
                    ? t("workshop_planner.imports.import_count", { count: selected.size })
                    : t("workshop_planner.imports.import")
                }
              />
              {rows.length > 0 && (
                <Button
                  variant="secondary"
                  size="lg"
                  stretch="auto"
                  onClick={() =>
                    setSelected((current) =>
                      current.size === rows.length ? new Set() : new Set(rows.map((row) => row.id))
                    )
                  }
                  label={
                    selected.size === rows.length
                      ? t("workshop_planner.imports.clear_selection")
                      : t("workshop_planner.imports.select_all")
                  }
                />
              )}
            </div>

            <div className="mt-4 max-w-md empty:hidden">
              <WorkshopChecklistField
                workspaceSlug={workspaceSlug}
                templates={checklist.templates}
                value={checklist.value}
                onChange={checklist.setValue}
                onRetry={checklist.retry}
                isDatedLater={false}
              />
            </div>

            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-body-xs-regular">
                <thead className="text-secondary">
                  <tr>
                    <th className="px-3 py-2 font-medium">
                      <span className="sr-only">{t("workshop_planner.imports.columns.select")}</span>
                    </th>
                    {(["training", "trainer", "when", "length", "response"] as const).map((column) => (
                      <th key={column} className="px-3 py-2 font-medium">
                        {t(`workshop_planner.imports.columns.${column}`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <TrainingImportRow
                      key={row.id}
                      row={row}
                      selected={selected.has(row.id)}
                      onToggle={() => toggle(row.id)}
                    />
                  ))}
                  {rows.length === 0 && (
                    <tr>
                      <td colSpan={6} className="px-3 py-6 text-center text-secondary">
                        {t("workshop_planner.imports.empty")}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </div>
    </div>
  );
});

export default CapacityImportsPage;
