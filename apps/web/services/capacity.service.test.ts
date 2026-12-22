/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  CapacityRequestError,
  CapacityService,
  type TTrainerProfile,
  type TWorkshopSchedule,
} from "./capacity.service";

const csrfToken = "server-issued-csrf-token";
const csrfHeaders = { headers: { "X-CSRFTOKEN": csrfToken } };

describe("CapacityService CSRF requests", () => {
  let service: CapacityService;

  beforeEach(() => {
    service = new CapacityService();
    vi.spyOn(service, "get").mockResolvedValue({ data: { csrf_token: csrfToken } } as never);
  });

  it("sends the server-issued token when opting in", async () => {
    const profile = { id: "trainer-id" } as TTrainerProfile;
    const post = vi.spyOn(service, "post").mockResolvedValue({ data: profile } as never);

    await expect(service.optIn("workspace")).resolves.toBe(profile);

    expect(service.get).toHaveBeenCalledWith("/auth/get-csrf-token/");
    expect(post).toHaveBeenCalledWith("/api/workspaces/workspace/capacity/trainers/me/", undefined, csrfHeaders);
  });

  it("sends the token when updating a trainer schedule", async () => {
    const profile = { id: "trainer-id" } as TTrainerProfile;
    const patch = vi.spyOn(service, "patch").mockResolvedValue({ data: profile } as never);

    await service.updateSchedule("workspace", "user-id", 7, { timezone: "Europe/Warsaw" });

    expect(patch).toHaveBeenCalledWith(
      "/api/workspaces/workspace/capacity/trainers/user-id/schedule/",
      { timezone: "Europe/Warsaw", schedule_revision: 7 },
      csrfHeaders
    );
  });

  it("sends the token when starting Google authorization", async () => {
    const post = vi
      .spyOn(service, "post")
      .mockResolvedValue({ data: { authorization_url: "https://accounts.google.test/authorize" } } as never);

    await service.startGoogle("workspace");

    expect(post).toHaveBeenCalledWith("/api/workspaces/workspace/capacity/google/start/", undefined, csrfHeaders);
  });

  it("sends the token when selecting calendars", async () => {
    const put = vi.spyOn(service, "put").mockResolvedValue({ data: { selected: 2, revision: 4 } } as never);

    await service.selectCalendars("workspace", ["primary", "training"], 3);

    expect(put).toHaveBeenCalledWith(
      "/api/workspaces/workspace/capacity/google/calendars/",
      { calendar_ids: ["primary", "training"], selection_revision: 3 },
      csrfHeaders
    );
  });

  it.each([
    [false, undefined],
    [true, { force_local: "true" }],
  ])("sends the token and correct query parameters when disconnecting Google", async (forceLocal, params) => {
    const deleteRequest = vi.spyOn(service, "delete").mockResolvedValue({ data: undefined } as never);

    await service.disconnectGoogle("workspace", forceLocal);

    expect(deleteRequest).toHaveBeenCalledWith("/api/workspaces/workspace/capacity/google/calendars/", undefined, {
      ...csrfHeaders,
      params,
    });
  });

  it("sends the token when saving a workshop schedule", async () => {
    const schedule = {
      sessions: [
        {
          starts_at: "2026-09-07T09:00:00+02:00",
          ends_at: "2026-09-07T10:00:00+02:00",
          preparation_minutes: 15,
          travel_before_minutes: 0,
          travel_after_minutes: 0,
          trainer_ids: ["trainer-id"],
        },
      ],
    };
    const savedSchedule = {
      issue_id: "issue-id",
      ...schedule.sessions[0],
      sessions: schedule.sessions.map((session) => ({ ...session, id: "session-id" })),
    } satisfies TWorkshopSchedule;
    const put = vi.spyOn(service, "put").mockResolvedValue({ data: savedSchedule } as never);

    await expect(service.saveWorkshopSchedule("workspace", "project-id", "issue-id", schedule)).resolves.toBe(
      savedSchedule
    );

    expect(put).toHaveBeenCalledWith(
      "/api/workspaces/workspace/projects/project-id/work-items/issue-id/workshop-schedule/",
      schedule,
      csrfHeaders
    );
  });

  it("treats a missing workshop schedule as an empty property", async () => {
    vi.mocked(service.get).mockRejectedValue({ response: { status: 404 } });

    await expect(service.getWorkshopSchedule("workspace", "project-id", "issue-id")).resolves.toBeNull();
  });

  it("preserves a workshop schedule loading failure", async () => {
    vi.mocked(service.get).mockRejectedValue({ response: { status: 503 } });

    const error = await service
      .getWorkshopSchedule("workspace", "project-id", "issue-id")
      .catch((reason: unknown) => reason);

    expect(error).toBeInstanceOf(CapacityRequestError);
    expect(error).toMatchObject({ status: 503, message: "Workshop schedule could not be loaded." });
  });

  it("sends the token when deleting a workshop schedule", async () => {
    const deleteRequest = vi.spyOn(service, "delete").mockResolvedValue({ data: undefined } as never);

    await service.deleteWorkshopSchedule("workspace", "project-id", "issue-id");

    expect(deleteRequest).toHaveBeenCalledWith(
      "/api/workspaces/workspace/projects/project-id/work-items/issue-id/workshop-schedule/",
      undefined,
      csrfHeaders
    );
  });

  it("saves a coordinator planning draft with CSRF and optimistic revision", async () => {
    const payload = {
      title: "NetSec workshop",
      duration_minutes: 240,
      preparation_minutes: 30,
      travel_before_minutes: 60,
      travel_after_minutes: 60,
      trainer_ids: ["trainer-id"],
      issue_id: null,
    };
    const put = vi
      .spyOn(service, "put")
      .mockResolvedValue({ data: { ...payload, id: "draft-id", revision: 4 } } as never);

    await service.updateWorkshopPlanDraft("workspace", "draft-id", 3, payload);

    expect(put).toHaveBeenCalledWith(
      "/api/workspaces/workspace/capacity/plans/draft-id/",
      { ...payload, revision: 3 },
      csrfHeaders
    );
  });

  it("spends a hold by scheduling it, pinned to the revision it was read at", async () => {
    const post = vi
      .spyOn(service, "post")
      .mockResolvedValue({ data: { revision: 4, issue: {}, session: {} } } as never);

    await service.scheduleWorkshopPlan("workspace", "draft-id", 3);

    // The revision is the whole optimistic-concurrency story: scheduling a plan
    // that moved under you would book a block nobody chose.
    expect(post).toHaveBeenCalledWith(
      "/api/workspaces/workspace/capacity/plans/draft-id/schedule/",
      { revision: 3 },
      csrfHeaders
    );
  });

  it("searches Workshop work items through the capacity endpoint, not the generic one", async () => {
    const get = vi.spyOn(service, "get").mockResolvedValue({ data: { results: [] } } as never);

    await service.searchWorkshops("workspace", "netsec");

    // Deliberately not /entity-search/: only Workshop work items in projects the
    // viewer is a member of can be planned, and that filter lives server-side.
    expect(get).toHaveBeenCalledWith("/api/workspaces/workspace/capacity/workshops/", {
      params: { query: "netsec" },
    });
  });

  it("asks for saved plans a page at a time", async () => {
    const get = vi
      .spyOn(service, "get")
      .mockResolvedValue({ data: { results: [{ id: "d1" }], count: 60, next_offset: 50 } } as never);

    await expect(service.listWorkshopPlanDrafts("workspace", 50)).resolves.toEqual({
      results: [{ id: "d1" }],
      count: 60,
      next_offset: 50,
    });
    expect(get).toHaveBeenCalledWith("/api/workspaces/workspace/capacity/plans/", {
      params: { limit: 50, offset: 50 },
    });
  });

  it("reads an unpaged list of saved plans as the last page", async () => {
    vi.spyOn(service, "get").mockResolvedValue({ data: { results: [{ id: "d1" }] } } as never);

    await expect(service.listWorkshopPlanDrafts("workspace")).resolves.toEqual({
      results: [{ id: "d1" }],
      count: null,
      next_offset: null,
    });
  });

  it("creates and releases a workshop hold with CSRF", async () => {
    const post = vi.spyOn(service, "post").mockResolvedValue({ data: { hold: {}, revision: 2 } } as never);
    const deleteRequest = vi.spyOn(service, "delete").mockResolvedValue({ data: { revision: 3 } } as never);

    await service.holdWorkshopPlan("workspace", "draft-id", 1, "trainer-id", "2026-09-07T08:30:00Z");
    await service.releaseWorkshopPlanHold("workspace", "draft-id");

    expect(post).toHaveBeenCalledWith(
      "/api/workspaces/workspace/capacity/plans/draft-id/hold/",
      { revision: 1, trainer_id: "trainer-id", workshop_starts_at: "2026-09-07T08:30:00Z" },
      csrfHeaders
    );
    expect(deleteRequest).toHaveBeenCalledWith(
      "/api/workspaces/workspace/capacity/plans/draft-id/hold/",
      undefined,
      csrfHeaders
    );
  });

  it("does not send a mutation when the CSRF endpoint omits the token", async () => {
    vi.mocked(service.get).mockResolvedValue({ data: {} } as never);
    const post = vi.spyOn(service, "post");

    await expect(service.optIn("workspace")).rejects.toThrow("CSRF token not found");
    expect(post).not.toHaveBeenCalled();
  });

  it("retains status, DRF detail, and Retry-After for capacity throttling", async () => {
    vi.mocked(service.get).mockRejectedValue({
      response: {
        status: 429,
        data: { detail: "Request was throttled." },
        headers: { "retry-after": "12" },
      },
    });

    const error = await service
      .getCapacity("workspace", "2026-09-07T00:00:00Z", "2026-09-14T00:00:00Z", [])
      .catch((reason: unknown) => reason);

    expect(error).toBeInstanceOf(CapacityRequestError);
    expect(error).toMatchObject({
      name: "CapacityRequestError",
      message: "Request was throttled.",
      status: 429,
      retryAfterSeconds: 12,
    });
  });
});

describe("CapacityService workshop checklists", () => {
  let service: CapacityService;

  beforeEach(() => {
    service = new CapacityService();
    vi.spyOn(service, "get").mockResolvedValue({ data: { csrf_token: csrfToken } } as never);
  });

  it("sends the token when saving a template", async () => {
    const put = vi.spyOn(service, "put").mockResolvedValue({ data: { id: "template-id" } } as never);
    const template = {
      name: "Standard workshop",
      is_default: true,
      items: [
        {
          position: 0,
          title: "Prepare materials",
          description: "",
          assignee_id: null,
          assignee_mode: "workshop_trainer" as const,
          role_id: null,
          offset_days: -7,
        },
      ],
    };

    await service.updateChecklistTemplate("workspace", "template-id", template);

    expect(put).toHaveBeenCalledWith(
      "/api/workspaces/workspace/capacity/checklist-templates/template-id/",
      template,
      csrfHeaders
    );
  });

  it("sends the token when saving a role's current holders", async () => {
    const put = vi.spyOn(service, "put").mockResolvedValue({ data: { id: "role-id" } } as never);

    await service.updateWorkshopRole("workspace", "role-id", {
      name: "Streaming",
      member_ids: ["user-a", "user-b"],
    });

    expect(put).toHaveBeenCalledWith(
      "/api/workspaces/workspace/capacity/workshop-roles/role-id/",
      { name: "Streaming", member_ids: ["user-a", "user-b"] },
      csrfHeaders
    );
  });

  it("omits the template so the server picks the workspace default", async () => {
    const post = vi.spyOn(service, "post").mockResolvedValue({ data: { created: [], skipped_assignees: [] } } as never);

    await service.applyChecklist("workspace", "project-id", "issue-id");

    expect(post).toHaveBeenCalledWith(
      "/api/workspaces/workspace/projects/project-id/work-items/issue-id/apply-checklist/",
      undefined,
      csrfHeaders
    );
  });

  it("names the template when one was chosen", async () => {
    const post = vi.spyOn(service, "post").mockResolvedValue({ data: { created: [], skipped_assignees: [] } } as never);

    await service.applyChecklist("workspace", "project-id", "issue-id", "template-id");

    expect(post).toHaveBeenCalledWith(
      "/api/workspaces/workspace/projects/project-id/work-items/issue-id/apply-checklist/",
      { template_id: "template-id" },
      csrfHeaders
    );
  });
});

describe("CapacityService search cancellation", () => {
  it("passes the search signal to the HTTP request", async () => {
    const service = new CapacityService();
    const controller = new AbortController();
    const get = vi.spyOn(service, "get").mockResolvedValue({ data: { trainers: [] } } as never);
    await service.getCapacity("workspace", "from", "to", ["trainer"], controller.signal);
    expect(get).toHaveBeenCalledWith("/api/workspaces/workspace/capacity/", {
      params: { from: "from", to: "to", trainer_ids: "trainer" },
      signal: controller.signal,
    });
  });
});
