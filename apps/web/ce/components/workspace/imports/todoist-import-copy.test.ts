/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import en from "../../../../../../packages/i18n/src/locales/en/workspace-settings.json";
import pl from "../../../../../../packages/i18n/src/locales/pl/workspace-settings.json";

type Messages = { [key: string]: string | Messages };

const flatten = (messages: Messages, prefix = ""): [string, string][] =>
  Object.entries(messages).flatMap(([key, value]) =>
    typeof value === "string" ? [[prefix + key, value] as [string, string]] : flatten(value, `${prefix}${key}.`)
  );

describe("the Todoist import in Polish", () => {
  // The locale sync check compares keys only, so English copied into the Polish file passes it.
  it("has no text left in English", () => {
    const english = new Map(flatten(en.workspace_settings.settings.todoist_import));
    const polish = flatten(pl.workspace_settings.settings.todoist_import);
    expect(polish.length).toBeGreaterThan(0);
    expect(polish.filter(([key, text]) => english.get(key) === text)).toEqual([]);
  });
});
