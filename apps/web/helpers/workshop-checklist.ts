/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { setToast } from "@plane/blocks/toast";
import type { TWorkshopChecklistItem, TWorkshopChecklistTemplate } from "@/services/capacity.service";

/** What the server did with the checklist of a new Workshop; absent when there was none to add. */
export type TChecklistReport = {
  created: number;
  /** Names of people who cannot hold work in the project. */
  skipped_assignees: string[];
  failed: boolean;
};

/** From the start of the first session to the end of the last one. */
export type TWorkshopTime = { startsAt: string; endsAt: string };

type TTranslate = (key: string, params?: Record<string, unknown>) => string;

/** The template a new Workshop gets when nobody chooses: the default one, or null for none. */
export const defaultTemplateId = (templates: TWorkshopChecklistTemplate[]): string | null =>
  templates.find((template) => template.is_default)?.id ?? null;

/** "30 days before the workshop" */
export const describeOffset = (days: number, t: TTranslate): string => {
  if (days === 0) return t("workshop_checklist.when_on_the_day");
  return days < 0
    ? t("workshop_checklist.when_before", { count: -days })
    : t("workshop_checklist.when_after", { count: days });
};

/** In date order, as the tasks will come due. */
export const itemsByDay = (items: TWorkshopChecklistItem[]): TWorkshopChecklistItem[] =>
  // `toSorted` needs a newer lib target than this app compiles against.
  // eslint-disable-next-line unicorn/no-array-sort
  [...items].sort((a, b) => a.offset_days - b.offset_days || a.position - b.position);

/** "12 tasks, the first 30 days before the workshop" */
export const summarizeChecklist = (items: TWorkshopChecklistItem[], t: TTranslate): string => {
  const [first] = itemsByDay(items);
  if (!first) return t("workshop_checklist.empty");
  return t("workshop_checklist.summary", { count: items.length, when: describeOffset(first.offset_days, t) });
};

/**
 * The due date the server will set: the local day the workshop starts on in the
 * project's time zone, plus the offset. Undefined for a zone the browser lacks.
 */
export const checklistDueDate = (startsAt: string, offsetDays: number, timeZone: string): Date | undefined => {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone,
      year: "numeric",
      month: "numeric",
      day: "numeric",
    }).formatToParts(new Date(startsAt));
    const read = (type: string) => Number(parts.find((part) => part.type === type)?.value);
    // Midnight UTC stands for the calendar day; it is formatted in UTC again.
    return new Date(Date.UTC(read("year"), read("month") - 1, read("day") + offsetDays));
  } catch {
    return undefined;
  }
};

/** Warns, once each, about checklists that could not be added and people who got no tasks. */
export const reportChecklistWarnings = (reports: ReadonlyArray<TChecklistReport | null | undefined>, t: TTranslate) => {
  const failed = reports.filter((report) => report?.failed).length;
  const names = [...new Set(reports.flatMap((report) => report?.skipped_assignees ?? []))];
  const warn = (message: string) => setToast({ type: "warning", title: t("warning"), message });
  if (failed > 0) warn(t("workshop_checklist.failed", { count: failed }));
  if (names.length > 0) warn(t("workshop_checklist.skipped", { names: names.join(", ") }));
};

/** The body of a refusal. Some services throw it, others the whole response around it. */
const refusalBody = (error: unknown): object => {
  const body = (error as { data?: unknown } | null | undefined)?.data ?? error;
  return body && typeof body === "object" ? body : {};
};

/** Whether the server refused the request because the chosen template is gone. */
export const isChecklistGoneError = (error: unknown): boolean => {
  const body = refusalBody(error);
  return "checklist_template_id" in body || (body as { code?: unknown }).code === "checklist_template_not_found";
};

/**
 * Why the server refused a new Workshop, in words that name the field to fill in,
 * or undefined for any other refusal. `assignees` comes only from the trainer rules.
 */
export const getWorkshopErrorMessage = (
  error: unknown,
  t: TTranslate,
  trainerMessage = "workshop_checklist.trainer_required"
): string | undefined => {
  if ("assignees" in refusalBody(error)) return t(trainerMessage, { assignees: t("assignees") });
  if (isChecklistGoneError(error)) return t("workshop_checklist.gone");
  return undefined;
};
