/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { TIssueActivity } from "@plane/types";

/** The sentence in `activity_feed.work_item` for a relation that was added or removed. */
export const getRelationActivitySentence = (activity: TIssueActivity): string | undefined => {
  switch (activity.field) {
    case "blocking":
    case "blocked_by":
    case "duplicate":
    case "relates_to":
      return `${activity.field}_${activity.old_value === "" ? "added" : "removed"}`;
  }

  return;
};

const INTAKE_SENTENCES: Record<string, string> = {
  "-1": "intake_declined",
  "0": "intake_snoozed",
  "1": "intake_accepted",
  "2": "intake_duplicate",
};

/** The sentence in every `activity_feed` group for an intake row, whose verb is the new status. */
export const getIntakeSentence = (verb: string | undefined) => INTAKE_SENTENCES[verb ?? ""] ?? "intake_updated";
