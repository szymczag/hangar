// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModuleProgressSummary } from "./progress-summary";

/** `t` returns a key it does not know as it is, so a text missing from the catalogue shows its key to people. */

const ROOT = path.resolve(import.meta.dirname, "../../../../..");
const LOCALES = path.join(ROOT, "packages/i18n/src/locales");
const PANELS = ["modules/analytics-sidebar", "cycles/analytics-sidebar"];
/** Texts the panels take from a list or build from a state group, which the search below cannot see. */
const INDIRECT_KEYS = [
  "issues",
  "points",
  "common.assignees",
  "common.labels",
  "common.states",
  ...["backlog", "unstarted", "started", "completed", "cancelled"].map((group) => `workspace_projects.state.${group}`),
  ...["in_progress", "yet_to_start", "completed", "draft"].map((status) => `project_cycles.status.${status}`),
];

type Messages = { [key: string]: string | Messages };

const flatten = (messages: Messages, prefix = ""): [string, string][] =>
  Object.entries(messages).flatMap(([key, value]) =>
    typeof value === "string" ? [[prefix + key, value] as [string, string]] : flatten(value, `${prefix}${key}.`)
  );

const readLocale = (locale: string) =>
  new Map(
    readdirSync(path.join(LOCALES, locale)).flatMap((file) =>
      flatten(JSON.parse(readFileSync(path.join(LOCALES, locale, file), "utf8")) as Messages)
    )
  );

const english = readLocale("en");
const shown = vi.hoisted(() => ({ calls: [] as [string, Record<string, unknown> | undefined][] }));

vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, params?: Record<string, unknown>) => {
      shown.calls.push([key, params]);
      return english.get(key) ?? key;
    },
  }),
}));

afterEach(cleanup);

describe("the side panels of modules and cycles", () => {
  it.each(PANELS)("have an English text for every key they use: %s", (panel) => {
    const directory = path.join(ROOT, "apps/web/components", panel);
    const source = readdirSync(directory)
      .filter((file) => file.endsWith(".tsx") && !file.includes(".test."))
      .map((file) => readFileSync(path.join(directory, file), "utf8"))
      .join("\n");
    // Every quoted word of the first argument, so both sides of a condition
    const calls = [...source.matchAll(/\bt\(([^)]*)/g)].map(([, args]) => args.split("{")[0]);
    const keys = calls.flatMap((args) => Array.from(args.matchAll(/[?:(\s]*"([a-z0-9_.]+)"/g), ([, key]) => key));
    expect(keys.length).toBeGreaterThan(5);
    expect([...keys, ...INDIRECT_KEYS].filter((key) => !english.has(key))).toEqual([]);
  });

  it.each([
    ["burndown", "work items done"],
    ["points", "points done"],
  ] as const)("say how much of a module is done: %s", (plotType, text) => {
    shown.calls = [];
    render(
      <ModuleProgressSummary
        plotType={plotType}
        stateGroupCounts={{ backlog: 0, unstarted: 9, started: 0, completed: 3, cancelled: 0 }}
        total={12}
        percentage={25}
        completed={3}
        scope={12}
        isFilterable={false}
        selectedStateGroups={[]}
        onStateGroupClick={() => {}}
      />
    );
    expect(screen.getAllByText("25%")[0].nextElementSibling?.textContent).toContain(text);
    // The values of the call are the ones the text asks for, in every language
    const [key, params] = shown.calls.find(([, values]) => values)!;
    for (const locale of readdirSync(LOCALES)) {
      const message = readLocale(locale).get(key) ?? "";
      const names = new Set([...message.matchAll(/\{(\w+), (?:plural|number)/g)].map(([, name]) => name));
      expect([locale, names]).toEqual([locale, new Set(Object.keys(params!))]);
    }
  });
});
