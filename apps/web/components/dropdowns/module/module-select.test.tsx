/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

type Props = { value: { id: string; name: string }[]; onChange: (ids: string[]) => void };

// What `ModuleSelect` hands the blocks select, captured on render.
const captured = vi.hoisted(() => ({ props: undefined as Props | undefined }));
vi.mock("@plane/blocks/property-select", () => ({
  ModuleSelect: (props: Props) => {
    captured.props = props;
    return null;
  },
}));
vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "acme" }) }));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/hooks/store/use-module", () => ({
  useModule: () => ({
    getModuleById: (id: string) => (id === "known" ? { id, name: "Export overhaul" } : null),
    getProjectModuleIds: () => ["known"],
    fetchModules: async () => undefined,
  }),
}));

import { ModuleSelect } from "./module-select";

describe("ModuleSelect", () => {
  it("keeps a module it does not know, under a generic name instead of its id", () => {
    renderToStaticMarkup(
      <ModuleSelect multiple projectId="project" value={["known", "archived"]} onChange={() => {}} variant="pill-md" />
    );
    expect(captured.props?.value).toEqual([
      { id: "known", name: "Export overhaul" },
      { id: "archived", name: "common.module" },
    ]);
  });
});
