/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactElement } from "react";
import { Trans } from "@plane/i18n";
import { IssueLink } from "./issue-link";

type TActivitySentence = {
  activityId: string;
  /** A key that `activity_feed.work_item` has, and `activity_feed.profile` too when the issue can show. */
  name: string;
  /** Name the work item in the sentence. */
  showIssue?: boolean;
  components?: Record<string, ReactElement>;
};

/** What happened to the work item, as one translated sentence. */
export function ActivitySentence({ activityId, name, showIssue = false, components }: TActivitySentence) {
  return (
    <Trans
      i18nKey={`activity_feed.${showIssue ? "profile" : "work_item"}.${name}`}
      components={{ ...components, issue: <IssueLink activityId={activityId} /> }}
    />
  );
}
