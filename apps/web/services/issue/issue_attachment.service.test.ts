/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import { IssueAttachmentService } from "./issue_attachment.service";

const ASSET_ID = "3fa85f64-5717-4562-b3fc-2c963f66afa6";

afterEach(() => vi.restoreAllMocks());

describe("IssueAttachmentService.deleteIssueAttachment", () => {
  it("sends no request for anything but an asset id", async () => {
    const service = new IssueAttachmentService();
    const remove = vi.spyOn(service, "delete").mockResolvedValue({ data: {} } as never);

    await expect(service.deleteIssueAttachment("ws", "project", "issue", "../../users/me")).rejects.toThrow(
      "Invalid asset id"
    );
    expect(remove).not.toHaveBeenCalled();

    await service.deleteIssueAttachment("ws", "project", "issue", ASSET_ID);
    expect(remove).toHaveBeenCalledWith(
      `/api/assets/v2/workspaces/ws/projects/project/issues/issue/attachments/${ASSET_ID}/`
    );
  });
});
