// @vitest-environment jsdom
/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cleanup, render } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { initPromise } from "@plane/i18n";
import type { TNotification } from "@plane/types";
import { NotificationContent } from "./content";

vi.mock("@/components/editor/lite-text", () => ({ LiteTextEditor: () => null }));

beforeAll(() => initPromise);
afterEach(cleanup);

it.each([
  ["updated", "<p>see this</p>", "Ada updated description to see this."],
  ["created", "<p>see this</p>", "Ada created the work item with the description see this."],
  // A mention has no text of its own here
  [
    "created",
    '<p><mention-component entity_name="user_mention"></mention-component></p>',
    "Ada created the work item.",
  ],
])("tells about a mention in a description that was %s: %s", (verb, new_value, text) => {
  const notification = {
    data: { issue_activity: { field: "description", old_value: "None", new_value, verb } },
    triggered_by_details: { display_name: "Ada" },
  } as unknown as TNotification;
  const { container } = render(
    <NotificationContent notification={notification} workspaceId="w" workspaceSlug="w" projectId="p" />
  );
  expect(container.textContent?.replace(/\s+/g, " ").replace(" .", ".")).toBe(text);
});
