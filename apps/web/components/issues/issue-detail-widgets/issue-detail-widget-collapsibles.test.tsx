// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { IssueDetailWidgetCollapsibles } from "./issue-detail-widget-collapsibles";

/** When the sessions of a Workshop without a schedule say that the tasks get their dates later. */

const state = vi.hoisted(() => ({ dates: undefined as (string | null)[] | undefined }));

vi.mock("swr", () => ({ default: () => ({ data: null, isLoading: false, mutate: vi.fn() }) }));
vi.mock("react-router", () => ({ Link: () => null }));
vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@plane/blocks/dialog", () => ({ ConfirmDialog: () => null }));
vi.mock("@plane/blocks/toast", () => ({ setToast: vi.fn() }));
vi.mock("@/services/capacity.service", () => ({ CapacityService: vi.fn() }));
vi.mock("@/app/(all)/[workspaceSlug]/(projects)/capacity/shared/viewer-timezone", () => ({
  useViewerTimezone: () => "Europe/Warsaw",
}));
vi.mock("@/hooks/store/use-member", () => ({ useMember: () => ({}) }));
vi.mock("@/plane-web/hooks/use-issue-types", () => ({
  useIssueTypes: () => ({ getTypeById: () => ({ system_key: "workshop" }) }),
}));
vi.mock("@/hooks/store/use-issue-detail", () => ({
  useIssueDetail: () => ({
    issue: {
      getIssueById: (id: string) =>
        id === "workshop" ? { type_id: "type", assignee_ids: [] } : { target_date: state.dates?.[Number(id)] },
    },
    subIssues: { subIssuesByIssueId: () => state.dates?.map((_, index) => String(index)) },
    attachment: { getAttachmentsCountByIssueId: () => 0, getAttachmentsUploadStatusByIssueId: () => [] },
    relation: { getRelationCountByIssueId: () => 0 },
  }),
}));
vi.mock("@/components/relations", () => ({ useTimeLineRelationOptions: () => ({}) }));
vi.mock("./attachments", () => ({ AttachmentsCollapsible: () => null }));
vi.mock("./links", () => ({ LinksCollapsible: () => null }));
vi.mock("./relations", () => ({ RelationsCollapsible: () => null }));
vi.mock("./sub-issues", () => ({ SubIssuesCollapsible: () => null }));

afterEach(cleanup);

describe("the note about due dates to come", () => {
  it.each([
    ["is hidden while the sub-work items are not loaded", undefined, false],
    ["is hidden without sub-work items", [], false],
    ["is hidden when all of them have a date", ["2027-05-01", "2027-05-02"], false],
    ["is shown when one has none", ["2027-05-01", null], true],
  ])("%s", (_, dates, isShown) => {
    state.dates = dates;
    render(
      <IssueDetailWidgetCollapsibles
        workspaceSlug="acme"
        projectId="project"
        issueId="workshop"
        disabled={false}
        issueServiceType={"issues" as never}
      />
    );
    expect(!!screen.queryByText("workshop_planner.checklist_dates.later")).toBe(isShown);
  });
});
