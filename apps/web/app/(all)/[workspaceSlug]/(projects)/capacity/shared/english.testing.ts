/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import workspace from "../../../../../../../../packages/i18n/src/locales/en/workspace.json";

/**
 * A `t` for tests that reads the English workspace strings, so a test can
 * assert what a person reads rather than the key behind it. Handles the two
 * ICU forms these strings use: `{name}` arguments and a `{count, plural, ...}`
 * block. Unknown keys come back unchanged.
 */
export function englishT(key: string, params: Record<string, unknown> = {}): string {
  let value: unknown = workspace;
  for (const part of key.split(".")) value = (value as Record<string, unknown> | undefined)?.[part];
  if (typeof value !== "string") return key;
  const plural = /^\{(\w+), plural, (.*)\}$/s.exec(value);
  let text = value;
  if (plural) {
    const count = Number(params[plural[1]]);
    const branches = Object.fromEntries([...plural[2].matchAll(/(=\d+|\w+)\s*\{([^}]*)\}/g)].map((m) => [m[1], m[2]]));
    text = (
      branches[`=${count}`] ??
      branches[new Intl.PluralRules("en").select(count)] ??
      branches.other ??
      ""
    ).replace(/#/g, String(count));
  }
  return text.replace(/\{(\w+)\}/g, (match, name: string) => (name in params ? String(params[name]) : match));
}
