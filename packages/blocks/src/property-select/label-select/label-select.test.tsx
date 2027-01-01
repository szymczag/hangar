/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import { initPromise, setLanguage } from "@plane/i18n";
import { LabelSelect } from "./label-select";

/** The real locale files, so a key missing from them shows up as its raw name. */
describe("LabelSelect empty state", () => {
  beforeAll(() => initPromise);
  afterAll(() => setLanguage("en"));

  const search = async (canCreate: boolean) => {
    cleanup();
    render(
      <LabelSelect
        getValues={() => Promise.resolve({ results: [], next_page_results: false })}
        value={[]}
        onChange={vi.fn()}
        variant="pill-sm"
        createLabel={{ canCreate, onCreate: () => new Promise<never>(() => {}) }}
      />
    );
    fireEvent.click(screen.getByRole("button"));
    const popup = await screen.findByRole("dialog");
    fireEvent.change(within(popup).getByRole("combobox"), { target: { value: "Urgent" } });
  };

  it.each([
    ["en", "No matching labels", 'Add "Urgent" to labels', 'Adding "Urgent"...'],
    ["pl", "Brak pasujących etykiet", "Dodaj „Urgent” do etykiet", "Dodawanie „Urgent”..."],
  ] as const)("reads as text in %s", async (language, noMatch, add, adding) => {
    await setLanguage(language);

    await search(false);
    expect(await screen.findByText(noMatch)).toBeTruthy();

    await search(true);
    fireEvent.click(await screen.findByText(add));
    expect(await screen.findByText(adding)).toBeTruthy();
  });
});
