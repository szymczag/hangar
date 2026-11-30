/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";
import {
  buildPropertyValuesBundle,
  getPropertyValuesErrorMessage,
  withInlinePropertyValues,
} from "./work-item-property-values";

describe("buildPropertyValuesBundle", () => {
  it("sends every property of the type, empty ones too, so the server checks the required ones", () => {
    expect(buildPropertyValuesBundle([{ id: "a" }, { id: "b" }], { a: ["Acme"] })).toEqual({ a: ["Acme"], b: [] });
  });

  it("drops values held for a property of another type", () => {
    expect(buildPropertyValuesBundle([{ id: "a" }], { a: ["1"], foreign: ["x"] })).toEqual({ a: ["1"] });
  });

  it("is an empty bundle for a type without properties", () => {
    expect(buildPropertyValuesBundle([], { a: ["1"] })).toEqual({});
  });
});

describe("withInlinePropertyValues", () => {
  it("adds the bundle to the create body without changing the rest", () => {
    const payload = { name: "Item", project_id: "p", type_id: "t" };
    expect(withInlinePropertyValues(payload, { a: ["1"] })).toEqual({ ...payload, property_values: { a: ["1"] } });
    expect(payload).not.toHaveProperty("property_values");
  });
});

describe("getPropertyValuesErrorMessage", () => {
  it("reads the refusal from a response body", () => {
    expect(getPropertyValuesErrorMessage({ property_values: ["Required properties missing: ['Customer']"] })).toBe(
      "Required properties missing: ['Customer']"
    );
  });

  it("reads the refusal from a whole response", () => {
    expect(
      getPropertyValuesErrorMessage({ status: 400, data: { property_values: { Tier: ["Invalid option"] } } })
    ).toBe("Tier: Invalid option");
  });

  it("is undefined for any other failure", () => {
    expect(getPropertyValuesErrorMessage({ error: "Something else" })).toBeUndefined();
    expect(getPropertyValuesErrorMessage(undefined)).toBeUndefined();
    expect(getPropertyValuesErrorMessage("boom")).toBeUndefined();
  });
});
