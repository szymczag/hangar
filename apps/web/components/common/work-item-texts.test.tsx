/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { renderToStaticMarkup } from "react-dom/server";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { ANALYTICS_Y_AXIS_VALUES } from "@plane/constants";
import { initPromise, setLanguage, SUPPORTED_LANGUAGES, useTranslation } from "@plane/i18n";
import { cycleEstimateOptions } from "@/components/cycles/analytics-sidebar/issue-progress";
import { POWER_K_SEARCH_RESULTS_GROUPS_MAP } from "@/components/power-k/ui/modal/search-results-map";
import { TextWithValue } from "./text-with-value";

const LANGUAGES = SUPPORTED_LANGUAGES.map(({ value }) => value);

function Text({ id, params }: { id: string; params?: Record<string, unknown> }) {
  const { t } = useTranslation();
  return t(id, params);
}

function DeleteQuestion({ id, name }: { id: string; name: string }) {
  const { t } = useTranslation();
  return (
    <TextWithValue text={(value) => t(id, { value })}>
      <b>{name}</b>
    </TextWithValue>
  );
}

const text = (id: string, params?: Record<string, unknown>) =>
  renderToStaticMarkup(<Text id={id} params={params} />).replaceAll("&#x27;", "'");

/** The real locale files, so a missing key or plural form shows up here. */
describe("work item and epic texts", () => {
  beforeAll(() => initPromise);
  afterAll(() => setLanguage("en"));

  it.each([
    ["en", 1, "There is 1 work item in this project"],
    ["en", 2, "There are 2 work items in this project"],
    ["pl", 1, "W tym projekcie jest 1 element pracy"],
    ["pl", 3, "W tym projekcie są 3 elementy pracy"],
    ["pl", 5, "W tym projekcie jest 5 elementów pracy"],
    ["ru", 21, "В этом проекте 21 рабочий элемент"],
    ["ro", 20, "Există 20 de activități în acest proiect"],
    ["ja", 1, "このプロジェクトには 1 件の作業項目があります"],
  ] as const)("in %s count %i as: %s", async (language, count, expected) => {
    await setLanguage(language);
    expect(text("issue.count.in_project", { count })).toBe(expected);
  });

  // Without parseLngForICU the plural rules of "ua" are those of the runtime's own language.
  it.each([
    [1, "У цьому проєкті 1 робоча одиниця", "Перенести 1 робочу одиницю"],
    [2, "У цьому проєкті 2 робочі одиниці", "Перенести 2 робочі одиниці"],
    [5, "У цьому проєкті 5 робочих одиниць", "Перенести 5 робочих одиниць"],
    [21, "У цьому проєкті 21 робоча одиниця", "Перенести 21 робочу одиницю"],
  ])("decline Ukrainian after %i", async (count, inProject, transfer) => {
    await setLanguage("ua");
    expect(text("issue.count.in_project", { count })).toBe(inProject);
    expect(text("project_cycles.transfer_work_items", { count })).toBe(transfer);
  });

  it("put the styled name where each language wants it", async () => {
    const question = <DeleteQuestion id="issue.delete.confirmation" name="WEB-1" />;
    await setLanguage("pl");
    expect(renderToStaticMarkup(question)).toMatch(/^Czy .+ <b>WEB-1<\/b>\? /);
    await setLanguage("tr-TR");
    expect(renderToStaticMarkup(question)).toMatch(/^<b>WEB-1<\/b> iş öğesini silmek/);
  });

  it.each(LANGUAGES)("keep the name in %s", async (language) => {
    const keys = [
      "issue.delete.confirmation",
      "epic.delete.confirmation",
      "inbox_issue.modals.decline.content",
      "inbox_issue.modals.delete.content",
      "project_settings.labels.delete_modal.description",
      "project_settings.estimates.delete.description",
    ];
    await setLanguage(language);
    for (const key of keys) {
      const html = renderToStaticMarkup(<DeleteQuestion id={key} name="WEB-1" />);
      expect(html.split("<b>WEB-1</b>"), key).toHaveLength(2);
      expect(html, key).not.toMatch(/%value%|[{}]/);
    }
  });

  it.each(LANGUAGES)("translate the constants that hold a key in %s", async (language) => {
    const keys = [
      ...ANALYTICS_Y_AXIS_VALUES.map((option) => option.i18n_label),
      ...cycleEstimateOptions.map((option) => option.i18n_label),
      ...Object.values(POWER_K_SEARCH_RESULTS_GROUPS_MAP).map((group) => group.i18n_title),
    ];
    await setLanguage(language);
    for (const key of keys) expect(text(key), key).not.toBe(key);
  });

  it("show the metric names in Polish", async () => {
    await setLanguage("pl");
    expect(ANALYTICS_Y_AXIS_VALUES.map((option) => text(option.i18n_label))).toEqual([
      "Element pracy",
      "Oszacowanie",
      "Epik",
    ]);
  });
});
