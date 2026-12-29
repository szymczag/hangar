/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it, vi } from "vitest";
import { UploadRateLimitError } from "@/helpers/upload-rate-limit";
import { IssueService } from "./issue.service";

const body = { error_code: 5900, error_message: "RATE_LIMIT_EXCEEDED" };
const refused = () => {
  const service = new IssueService();
  vi.spyOn(service, "post").mockRejectedValue({
    response: { status: 429, data: body, headers: { "retry-after": "1741" } },
  });
  return service;
};

describe("IssueService.createIssue", () => {
  it("keeps the wait of a refused copy with sub-work items", async () => {
    const copy = { name: "Copy", copy_sub_items_from: "source" };
    const error: unknown = await refused()
      .createIssue("acme", "project", copy)
      .catch((reason: unknown) => reason);
    expect(error).toBeInstanceOf(UploadRateLimitError);
    expect(error).toMatchObject({ retryAfter: "1741", data: body });
  });

  it("rejects any other creation with the response body, as before", async () => {
    await expect(refused().createIssue("acme", "project", { name: "Plain" })).rejects.toBe(body);
  });
});
