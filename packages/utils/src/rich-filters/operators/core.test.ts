/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import { DATE_OPERATOR_LABELS_MAP, OPERATOR_LABELS_MAP } from "@plane/constants";

import { getDateOperatorLabel, getDateOperatorLabelI18nKey, getOperatorLabel, getOperatorLabelI18nKey } from "./core";

const enCommon = JSON.parse(
  readFileSync(new URL("../../../../i18n/src/locales/en/common.json", import.meta.url), "utf8")
) as Record<string, unknown>;

const translate = (key: string): unknown =>
  key.split(".").reduce<unknown>((node, part) => (node as Record<string, unknown> | undefined)?.[part], enCommon);

describe("operator label translation keys", () => {
  it.each(Object.keys(OPERATOR_LABELS_MAP))("%s has a key whose English text is its label", (operator) => {
    const key = getOperatorLabelI18nKey(operator as keyof typeof OPERATOR_LABELS_MAP);
    expect(key).toBeDefined();
    expect(translate(key!)).toBe(getOperatorLabel(operator as keyof typeof OPERATOR_LABELS_MAP));
  });

  it.each(Object.keys(DATE_OPERATOR_LABELS_MAP))("date %s has a key whose English text is its label", (operator) => {
    const key = getDateOperatorLabelI18nKey(operator as keyof typeof DATE_OPERATOR_LABELS_MAP);
    expect(key).toBeDefined();
    expect(translate(key!)).toBe(getDateOperatorLabel(operator as keyof typeof DATE_OPERATOR_LABELS_MAP));
  });

  it("returns no key without an operator", () => {
    expect(getOperatorLabelI18nKey(undefined)).toBeUndefined();
    expect(getDateOperatorLabelI18nKey(undefined)).toBeUndefined();
  });
});
