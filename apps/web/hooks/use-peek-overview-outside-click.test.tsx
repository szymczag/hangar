// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { Popover, PopoverContent, PopoverTrigger } from "@makeplane/propel/components/popover";
import { EIssueServiceType } from "@plane/types";
import { SubIssuesActionButton } from "@/components/issues/issue-detail-widgets/sub-issues/quick-action-button";
import usePeekOverviewOutsideClickDetector from "./use-peek-overview-outside-click";

/**
 * Which presses close the peek. The menus are the real ones, in portals of their own; closing
 * unmounts the peek as in the application, so a press that closes it also loses its click.
 */

const mocks = vi.hoisted(() => ({ create: vi.fn(), existing: vi.fn(), close: vi.fn() }));

vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/hooks/store/use-issue-detail", () => ({
  useIssueDetail: () => ({
    issue: { getIssueById: (id: string) => ({ id }) },
    toggleCreateIssueModal: mocks.create,
    toggleSubIssuesModal: mocks.existing,
    setIssueCrudOperationState: () => {},
    issueCrudOperationState: { create: {}, existing: {} },
  }),
}));

const Peek = ({ onClose }: { onClose: () => void }) => {
  const ref = useRef<HTMLDivElement>(null);
  const press = usePeekOverviewOutsideClickDetector(ref, onClose, "one", ["main-sidebar"]);
  return createPortal(
    <div ref={ref} data-testid="peek" {...press}>
      <svg data-testid="peek-icon" />
      <SubIssuesActionButton issueId="one" issueServiceType={EIssueServiceType.ISSUES} />
      <Popover>
        <PopoverTrigger>filters</PopoverTrigger>
        <PopoverContent>
          <div data-testid="filter">
            <svg data-testid="filter-icon" />
          </div>
        </PopoverContent>
      </Popover>
    </div>,
    document.body
  );
};

const Page = () => {
  const [isOpen, setIsOpen] = useState(true);
  const close = () => {
    mocks.close();
    setIsOpen(false);
  };
  return (
    <>
      <div data-testid="board">
        <svg data-testid="board-icon" />
      </div>
      <div id="issue-one">
        <svg data-testid="same-card-icon" />
      </div>
      <div id="issue-two" data-testid="other-card" />
      <div data-prevent-outside-click>
        <svg data-testid="protected-icon" />
      </div>
      <div id="main-sidebar" data-prevent-outside-click data-testid="sidebar" />
      {isOpen && <Peek onClose={close} />}
    </>
  );
};

/** What a mouse does. The click goes only to what the press has left in the page. */
const press = (target: Element) => {
  fireEvent.pointerDown(target, { pointerType: "mouse", button: 0 });
  fireEvent.mouseDown(target);
  if (!target.isConnected) return;
  fireEvent.pointerUp(target, { pointerType: "mouse", button: 0 });
  fireEvent.mouseUp(target);
  fireEvent.click(target);
};

const openMenu = async () => {
  press(screen.getByRole("button", { name: "issue.add.sub_issue" }));
  await screen.findByRole("menu");
};

beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
  Object.assign(Element.prototype, { getAnimations: () => [] });
});

beforeEach(() => {
  render(<Page />);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("a press in a menu opened from the peek", () => {
  const parts = [
    ["the text", (row: HTMLElement, name: string) => screen.getByText(name)],
    ["the empty part", (row: HTMLElement) => row],
    ["the icon", (row: HTMLElement) => row.querySelector("svg")!],
  ] as const;

  it.each(
    (["common.create_new", "common.add_existing"] as const).flatMap((name) =>
      parts.map(([part, find]) => [part, name, find] as const)
    )
  )("runs the entry and keeps the peek: %s of %s", async (_, name, find) => {
    await openMenu();
    press(find(screen.getByRole("menuitem", { name }), name));
    expect(mocks.close).not.toHaveBeenCalled();
    expect(screen.queryByTestId("peek")).not.toBeNull();
    expect(mocks.create).toHaveBeenCalledTimes(name === "common.create_new" ? 1 : 0);
    expect(mocks.existing).toHaveBeenCalledTimes(name === "common.add_existing" ? 1 : 0);
  });

  it.each(["filter", "filter-icon"])("keeps the peek in a popover without any mark: %s", async (id) => {
    press(screen.getByRole("button", { name: "filters" }));
    press(await screen.findByTestId(id));
    expect(mocks.close).not.toHaveBeenCalled();
  });

  it("closes the peek at once when it lands beside the menu", async () => {
    await openMenu();
    // The layer the open menu puts over the page
    const layer = document.querySelector('[role="presentation"]:empty');
    expect(layer).not.toBeNull();
    press(layer!);
    expect(mocks.close).toHaveBeenCalledTimes(1);
  });
});

describe("any other press", () => {
  it.each(["board", "board-icon", "other-card", "sidebar"])("closes the peek: %s", (id) => {
    press(screen.getByTestId(id));
    expect(mocks.close).toHaveBeenCalledTimes(1);
  });

  it("closes the peek after an earlier press inside it", () => {
    press(screen.getByTestId("peek"));
    press(screen.getByTestId("board"));
    expect(mocks.close).toHaveBeenCalledTimes(1);
  });

  it.each(["peek", "peek-icon", "same-card-icon", "protected-icon"])("keeps it: %s", (id) => {
    press(screen.getByTestId(id));
    expect(mocks.close).not.toHaveBeenCalled();
  });
});
