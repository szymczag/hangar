// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

/**
 * A label group's actions menu (edit, delete) and drag handle are offered only
 * to a user who can edit the project's labels.
 */

import React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { IIssueLabel } from "@plane/types";

vi.mock("mobx-react", () => ({ observer: (component: unknown) => component }));
vi.mock("@plane/hooks", () => ({ useOutsideClickDetector: () => undefined }));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("./label-drag-n-drop-HOC", () => ({
  LabelDndHOC: ({
    children,
  }: {
    children: (isDragging: boolean, isDroppingInLabel: boolean, dragHandleRef: { current: null }) => React.ReactNode;
  }) => <>{children(false, false, { current: null })}</>,
}));
vi.mock("./project-setting-label-item", () => ({ ProjectSettingLabelItem: () => null }));
vi.mock("./create-update-label-inline", () => ({ CreateUpdateLabelInline: () => null }));

import { ProjectSettingLabelGroup } from "./project-setting-label-group";

const label = { id: "label-1", name: "Area", color: "#3366ff", parent: null } as IIssueLabel;

function renderGroup(isEditable: boolean) {
  render(
    <ProjectSettingLabelGroup
      label={label}
      labelChildren={[]}
      handleLabelDelete={vi.fn()}
      isUpdating={false}
      setIsUpdating={vi.fn()}
      isLastChild
      onDrop={vi.fn()}
      labelOperationsCallbacks={{ createLabel: vi.fn(), updateLabel: vi.fn() }}
      isEditable={isEditable}
    />
  );
}

describe("ProjectSettingLabelGroup", () => {
  afterEach(cleanup);

  it("offers the group's actions to a user who can edit labels", () => {
    renderGroup(true);
    expect(screen.getByRole("button", { name: "aria_labels.common.more_actions" })).toBeTruthy();
  });

  it("hides the group's actions from a user who cannot edit labels", () => {
    renderGroup(false);
    expect(screen.getByText("Area")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "aria_labels.common.more_actions" })).toBeNull();
  });
});
