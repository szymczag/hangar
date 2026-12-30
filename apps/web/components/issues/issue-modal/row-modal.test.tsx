// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { TIssue } from "@plane/types";
import { EIssuesStoreType } from "@plane/types";
import {
  AllIssueQuickActions,
  CycleIssueQuickActions,
  ModuleIssueQuickActions,
  ProjectIssueQuickActions,
  WorkItemDetailQuickActions,
} from "../issue-layouts/quick-action-dropdowns";
import type { IssuesModalProps } from "./modal";
import { RowIssueModalHost } from "./row-modal";

/** The edit and copy dialog of a work item's menu, which has to outlive the row the menu is in. */

const mocks = vi.hoisted(() => ({
  navigate: undefined as unknown as (path: string) => void,
  dialog: undefined as unknown,
  items: [] as { key: string; action: () => void }[],
}));

vi.mock("./modal", async () => {
  const { useState } = await import("react");
  return {
    CreateUpdateIssueModal: (props: IssuesModalProps) => {
      const [typed, setTyped] = useState("");
      if (!props.isOpen) return null;
      mocks.dialog = props;
      return <input aria-label="Title" value={typed} onChange={(event) => setTyped(event.target.value)} />;
    },
  };
});
vi.mock("@plane/blocks/context-menu", () => ({
  ContextMenu: ({ items }: { items: typeof mocks.items }) => {
    mocks.items = items;
    return null;
  },
  getRenderableItems: () => [],
  resolveItemVariant: () => undefined,
}));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("next/navigation", async () => {
  const { useLocation, useNavigate } = await import("react-router");
  return {
    useParams: () => ({ workspaceSlug: "acme", projectId: "project" }),
    usePathname: () => {
      mocks.navigate = useNavigate();
      return useLocation().pathname;
    },
  };
});
vi.mock("../archive-issue-modal", () => ({ ArchiveIssueModal: () => null }));
vi.mock("../delete-issue-modal", () => ({ DeleteIssueModal: () => null }));
vi.mock("@/hooks/store/use-issues", () => ({ useIssues: () => ({ issuesFilter: {} }) }));
vi.mock("@/hooks/store/use-project", () => ({ useProject: () => ({ getProjectIdentifierById: () => "ACME" }) }));
vi.mock("@/hooks/store/use-project-state", () => ({ useProjectState: () => ({ getStateById: () => undefined }) }));
vi.mock("@/hooks/store/user", () => ({ useUserPermissions: () => ({ allowPermissions: () => true }) }));

const issue = { id: "task", name: "Task", project_id: "project", sequence_id: 1 } as TIssue;
const dialog = () => mocks.dialog as IssuesModalProps;
const title = () => screen.queryByLabelText<HTMLInputElement>("Title");
const choose = (key: string) => act(() => mocks.items.find((item) => item.key === key)?.action());

const MENUS = [
  ["project", ProjectIssueQuickActions, EIssuesStoreType.PROJECT],
  ["cycle", CycleIssueQuickActions, EIssuesStoreType.CYCLE],
  ["module", ModuleIssueQuickActions, EIssuesStoreType.MODULE],
  ["workspace view", AllIssueQuickActions, EIssuesStoreType.GLOBAL],
  ["detail", WorkItemDetailQuickActions, EIssuesStoreType.PROJECT],
] as const;

type TMenu = (typeof MENUS)[number][1];

const page = (Menu: TMenu | undefined, props: object = {}) => (
  <MemoryRouter>
    <RowIssueModalHost />
    <main>
      {Menu && (
        <a id="issue-task" href="#task">
          <Menu issue={issue} parentRef={{ current: null }} handleDelete={async () => {}} {...props} />
        </a>
      )}
    </main>
  </MemoryRouter>
);

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("the dialog of a work item's menu", () => {
  it.each(MENUS)("stays with what was typed when the row goes away: %s", (_name, Menu, storeType) => {
    const { rerender } = render(page(Menu));
    expect(title()).toBeNull();
    choose("make-a-copy");
    expect(dialog()).toMatchObject({ storeType, data: { name: "Task (copy)", sourceIssueId: "task" } });
    expect(dialog().data).not.toHaveProperty("id");
    const input = title()!;
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "Typed");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    rerender(page(undefined));
    expect(title()).toBe(input);
    expect(input.value).toBe("Typed");
    act(() => dialog().onClose());
    expect(title()).toBeNull();
  });

  it("edits the work item and can be opened again", () => {
    render(page(ProjectIssueQuickActions));
    for (let time = 0; time < 2; time++) {
      choose("edit");
      expect(dialog().data).toBe(issue);
      act(() => dialog().onClose());
      expect(title()).toBeNull();
    }
    choose("make-a-copy");
    expect(dialog().data).not.toHaveProperty("id");
  });

  it("keeps what it was opened with when the row is drawn again", () => {
    const { rerender } = render(page(ProjectIssueQuickActions));
    choose("make-a-copy");
    const { data } = dialog();
    rerender(page(ProjectIssueQuickActions, { issue: { ...issue, name: "Renamed" } }));
    expect(dialog().data).toBe(data);
  });

  it("tells the peek when it opens and closes", () => {
    const toggleEditIssueModal = vi.fn();
    render(page(WorkItemDetailQuickActions, { toggleEditIssueModal }));
    choose("make-a-copy");
    act(() => dialog().onClose());
    expect(toggleEditIssueModal.mock.calls).toEqual([[true], [false]]);
  });

  it("closes when the page is left, and opens again on the next one", () => {
    render(page(ProjectIssueQuickActions));
    choose("edit");
    act(() => mocks.navigate("?peekId=task"));
    expect(title()).not.toBeNull();
    act(() => mocks.navigate("/acme/projects/project/cycles/cycle/"));
    expect(title()).toBeNull();
    choose("edit");
    expect(title()).not.toBeNull();
  });

  it("is not closed by the late save of the dialog before it", () => {
    render(page(ProjectIssueQuickActions));
    choose("edit");
    const closeFirst = dialog().onClose;
    act(() => closeFirst());
    choose("make-a-copy");
    act(() => closeFirst());
    expect(title()).not.toBeNull();
  });

  it.each([
    ["the row in its new place", "edit", "a", "issue-task"],
    ["the row a copy was made of", "make-a-copy", "a", "issue-task"],
    ["the card of a board, which is inside the element with the id", "edit", "div", "card"],
    ["the page when the row is gone", "edit", undefined, ""],
  ])("gives the focus to %s", (_name, entry, row, id) => {
    vi.useFakeTimers();
    const { rerender } = render(page(ProjectIssueQuickActions));
    choose(entry);
    rerender(page(undefined));
    if (row === "a") rerender(page(ProjectIssueQuickActions));
    if (row === "div")
      screen.getByRole("main").innerHTML = '<div id="issue-task"><a id="card" href="#task">Task</a></div>';
    act(() => {
      dialog().onClose();
      vi.runAllTimers();
    });
    expect(document.activeElement?.tagName).toBe(row ? "A" : "MAIN");
    expect(document.activeElement?.id).toBe(id);
  });

  it("leaves the focus where it already is", () => {
    vi.useFakeTimers();
    render(page(ProjectIssueQuickActions));
    choose("edit");
    act(() => dialog().onClose());
    const menu = document.body.appendChild(document.createElement("button"));
    menu.focus();
    act(() => vi.runAllTimers());
    expect(document.activeElement).toBe(menu);
    menu.remove();
  });
});
