// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TIssue } from "@plane/types";
import type { WorkshopChecklistField } from "@/components/workshops/checklist-field";
import { IssueFormRoot } from "./form";
import type { IssueFormProps } from "./form";

/** The real form and checklist choice: what is sent, and what a refusal or a save leaves in the dialog. */

type TFieldProps = Parameters<typeof WorkshopChecklistField>[0];

const mocks = vi.hoisted(() => ({
  Part: ({ children }: { children?: React.ReactNode }) => children,
  field: undefined as unknown,
  move: vi.fn(),
  setToast: vi.fn(),
  mutate: vi.fn(),
  templates: [] as { id: string; is_default: boolean; items: unknown[] }[],
}));

vi.mock("swr", () => ({ default: () => ({ data: { results: mocks.templates }, mutate: mocks.mutate }) }));
vi.mock("next/navigation", () => ({ useParams: () => ({ workspaceSlug: "acme", projectId: "project" }) }));
vi.mock("@plane/blocks/toast", () => ({ setToast: mocks.setToast }));
vi.mock("@plane/i18n", () => ({
  useTranslation: () => ({
    t: (key: string, values?: Record<string, unknown>) => (values ? `${key} ${JSON.stringify(values)}` : key),
  }),
}));
vi.mock("@makeplane/propel/components/dialog", () => ({
  DialogActions: mocks.Part,
  DialogBody: mocks.Part,
  DialogHeader: mocks.Part,
  DialogHeading: mocks.Part,
  DialogMain: mocks.Part,
  DialogTitle: mocks.Part,
}));
vi.mock("@/components/issues/issue-modal/components", async () => {
  const { useFormContext } = await import("react-hook-form");
  return {
    IssueCopySubItems: () => null,
    IssueDefaultProperties: () => null,
    IssueDescriptionEditor: () => null,
    IssueParentTag: () => null,
    IssueProjectSelect: () => null,
    IssueTitleInput: () => <input aria-label="title" {...useFormContext().register("name")} />,
  };
});
vi.mock("@/plane-web/components/issues/issue-modal/modal-additional-properties", () => ({
  WorkItemModalAdditionalProperties: () => null,
}));
vi.mock("@/components/workshops/checklist-field", () => ({
  WorkshopChecklistField: (props: unknown) => {
    mocks.field = props;
    return null;
  },
}));
vi.mock("@/services/capacity.service", () => ({ CapacityService: vi.fn() }));
vi.mock("@/hooks/store/use-instance", () => ({
  useInstance: () => ({ config: { is_google_calendar_capacity_enabled: true } }),
}));
vi.mock("@/plane-web/hooks/use-issue-types", () => ({
  useIssueTypes: () => ({ getTypeById: (id: string) => ({ system_key: id }) }),
}));
vi.mock("@/hooks/context/use-issue-modal", () => ({
  useIssueModal: () => ({
    getIssueTypeIdOnProjectChange: () => null,
    getPropertyValuesBundle: () => Promise.resolve({}),
    handleProjectEntitiesFetch: () => Promise.resolve(),
    handlePropertyValuesValidation: () => true,
    setIssuePropertyValues: () => {},
  }),
}));
vi.mock("@/hooks/store/use-issue-detail", () => ({ useIssueDetail: () => ({ issue: {} }) }));
vi.mock("@/hooks/store/use-project", () => ({ useProject: () => ({ getProjectById: () => undefined }) }));
vi.mock("@/hooks/store/use-project-state", () => ({ useProjectState: () => ({}) }));
vi.mock("@/hooks/store/workspace-draft", () => ({ useWorkspaceDraftIssues: () => ({ moveIssue: mocks.move }) }));
vi.mock("@/hooks/use-platform-os", () => ({ usePlatformOS: () => ({ isMobile: false }) }));
vi.mock("@/hooks/use-project-issue-properties", () => ({ useProjectIssueProperties: () => ({}) }));

const field = () => mocks.field as TFieldProps;
const title = () => screen.getByLabelText("title") as HTMLInputElement;
const onSubmit = vi.fn<IssueFormProps["onSubmit"]>();

const open = (props: Partial<IssueFormProps> = {}) =>
  act(async () => {
    render(
      <IssueFormRoot
        data={{ project_id: "project", type_id: "workshop", description_html: "<p></p>" }}
        issueTitleRef={{ current: null }}
        isCreateMoreToggleEnabled={false}
        onAssetUpload={() => {}}
        onCreateMoreToggleChange={() => {}}
        onClose={() => {}}
        onSubmit={onSubmit}
        projectId="project"
        isDraft={false}
        isDuplicateModalOpen={false}
        handleDuplicateIssueModal={() => {}}
        {...props}
      />
    );
  });
const save = () =>
  act(async () => {
    fireEvent.submit(title().closest("form") as HTMLFormElement);
  });
const type = (name: string) => act(async () => void fireEvent.input(title(), { target: { value: name } }));
const choose = (value: string | null) => act(async () => field().onChange(value));

const draft = { id: "draft", name: "NetSec", project_id: "project", type_id: "workshop", description_html: "<p></p>" };
const openDraft = () => open({ data: draft as Partial<TIssue>, isDraft: true, moveToIssue: true });
const move = () => act(async () => void fireEvent.click(screen.getByRole("button", { name: "add_to_project" })));
const toasts = () => mocks.setToast.mock.calls.map(([toast]) => [toast.type, toast.message]);

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    }
  );
  mocks.templates = [
    { id: "onsite", is_default: true, items: [] },
    { id: "online", is_default: false, items: [] },
  ];
  onSubmit.mockResolvedValue();
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("saving a Workshop", () => {
  it("keeps the title and the chosen checklist after a refusal, and sends them again", async () => {
    onSubmit.mockRejectedValueOnce({ assignees: ["No trainer"] });
    await open();
    await type("NetSec");
    await choose(null);
    await save();
    expect(title().value).toBe("NetSec");
    expect(field().value).toBeNull();
    await save();
    expect(onSubmit.mock.calls[1][0]).toMatchObject({ name: "NetSec", checklist_template_id: null });
  });

  it("starts the next one with the default again", async () => {
    await open();
    await type("NetSec");
    await choose("online");
    await save();
    expect(onSubmit.mock.calls[0][0]).toMatchObject({ checklist_template_id: "online" });
    expect(field().value).toBe("onsite");
    expect(mocks.mutate).toHaveBeenCalled();
  });

  it("saves the next one of Create more with the empty description it shows", async () => {
    const data = { project_id: "project", type_id: "workshop", description_html: "<p>Source</p>" };
    await open({ data, isCreateMoreToggleEnabled: true });
    await type("NetSec");
    await save();
    await type("Next");
    await save();
    expect(onSubmit.mock.calls.map(([payload]) => payload.description_html)).toEqual(["<p>Source</p>", "<p></p>"]);
  });

  it("offers and sends no checklist once the Workshop exists", async () => {
    await open({ created: { id: "new", type_id: "workshop" } });
    await type("NetSec");
    expect(field().templates).toEqual([]);
    await save();
    expect(onSubmit.mock.calls[0][0]).not.toHaveProperty("checklist_template_id");
  });

  it("sends no choice with a saved draft", async () => {
    await openDraft();
    await choose("online");
    await save();
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit.mock.calls[0][0]).not.toHaveProperty("checklist_template_id");
  });
});

describe("moving a draft to its project", () => {
  it("sends the choice, says how many tasks were added and who was left out", async () => {
    mocks.move.mockResolvedValue({
      id: "new",
      checklist: { created: 2, skipped_assignees: ["Anna"], failed: false },
    });
    await openDraft();
    await choose("online");
    await move();
    expect(mocks.move.mock.calls[0][2]).toMatchObject({ checklist_template_id: "online" });
    expect(toasts()).toEqual([
      ["success", 'workshop_checklist.created {"count":2}'],
      ["warning", 'workshop_checklist.skipped {"names":"Anna"}'],
    ]);
  });

  // The draft service rejects with the whole response.
  it("names the missing trainer and keeps the choice", async () => {
    mocks.move.mockRejectedValue({ status: 400, data: { assignees: ["No trainer"] } });
    await openDraft();
    await choose("online");
    await move();
    expect(toasts()).toEqual([["error", 'workshop_checklist.trainer_required {"assignees":"assignees"}']]);
    expect(field().value).toBe("online");
  });

  it("says that the template is gone and goes back to the default", async () => {
    mocks.move.mockRejectedValue({ status: 400, data: { checklist_template_id: ["Gone"] } });
    await openDraft();
    await choose("online");
    await move();
    expect(toasts()).toEqual([["error", "workshop_checklist.gone"]]);
    expect(field().value).toBe("onsite");
  });
});
