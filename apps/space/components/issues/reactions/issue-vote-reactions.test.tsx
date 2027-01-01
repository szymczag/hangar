// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { initPromise, setLanguage } from "@plane/i18n";
import { IssueVotes } from "./issue-vote-reactions";

const voter = (id: string, vote: 1 | -1) => ({ vote, actor_details: { id, display_name: id } });

vi.mock("next/navigation", () => ({
  usePathname: () => "/issues/anchor",
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/hooks/store/use-user", () => ({ useUser: () => ({ data: undefined }) }));
vi.mock("@/hooks/use-is-in-iframe", () => ({ default: () => false }));
vi.mock("@/hooks/store/use-issue-details", () => ({
  useIssueDetails: () => ({
    details: {
      up: { vote_items: [voter("Ada", 1), voter("Jan", 1)] },
      down: { vote_items: [voter("Ada", -1)] },
    },
  }),
}));

/** The real locale files, so a key missing from them shows up as its raw name. */
describe("votes dialog", () => {
  beforeAll(() => initPromise);
  afterEach(cleanup);
  afterAll(() => setLanguage("en"));

  it.each([
    ["en", "up", /^Click to view upvotes/, "Votes", ["2 upvotes", "0 downvotes"], "No downvotes yet"],
    ["en", "down", /^Click to view downvotes/, "Votes", ["0 upvotes", "1 downvote"], "No upvotes yet"],
    ["pl", "up", /zobaczyć głosy za/, "Głosy", ["2 głosy za", "0 głosów przeciw"], "Nie ma jeszcze głosów przeciw"],
    ["pl", "down", /zobaczyć głosy przeciw/, "Głosy", ["0 głosów za", "1 głos przeciw"], "Nie ma jeszcze głosów za"],
  ] as const)("reads as text in %s for %s votes", async (language, issueId, open, title, tabs, empty) => {
    await setLanguage(language);
    render(<IssueVotes anchor="anchor" issueIdFromProps={issueId} />);
    fireEvent.click(screen.getByRole("button", { name: open }));

    expect(await screen.findByRole("dialog", { name: title })).toBeTruthy();
    expect(screen.getAllByRole("tab").map((tab) => tab.textContent)).toEqual(tabs);

    fireEvent.click(screen.getByRole("tab", { name: tabs[issueId === "up" ? 1 : 0] }));
    expect(await screen.findByText(empty)).toBeTruthy();
  });
});
