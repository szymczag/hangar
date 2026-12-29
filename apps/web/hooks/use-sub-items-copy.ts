/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { useTranslation } from "@plane/i18n";
import { setToast } from "@plane/blocks/toast";
import type { TIssue } from "@plane/types";
import type { TCopySubItemsOption } from "@/components/issues/issue-modal/components/copy-sub-items";
import { offersSubItemsCopy, subItemsCopyPayload } from "@/helpers/work-item-copy";
import type { TWorkItemCreateResponse } from "@/helpers/work-item-property-values";
import { useIssueDetail } from "@/hooks/store/use-issue-detail";

/** "Make a copy" in the create dialog: whether the source's sub-work items come along. */
export const useSubItemsCopy = (data: Partial<TIssue> | undefined) => {
  // Kept here because submitting removes it from `data`, and a second try after
  // a failed save still has to name it.
  const [issueId, setIssueId] = useState(data?.sourceIssueId);
  const [isEnabled, setIsEnabled] = useState(true);
  const { t } = useTranslation();
  const {
    issue: { getIssueById },
  } = useIssueDetail();

  const projectId = data?.project_id;
  const count = (issueId && getIssueById(issueId)?.sub_issues_count) || 0;
  const source = { issueId, projectId, count };
  const option: TCopySubItemsOption | undefined = offersSubItemsCopy(source, projectId)
    ? { projectId, count, isEnabled, onChange: setIsEnabled }
    : undefined;

  return {
    option,
    getPayload: (targetProjectId: string | null | undefined) => subItemsCopyPayload(source, targetProjectId, isEnabled),
    /** After a save. With "Create more" the next work item is a new one, not another copy. */
    finish: (response: TWorkItemCreateResponse, createsMore: boolean) => {
      if (createsMore) setIssueId(undefined);
      const skipped = response.skipped_assignees ?? 0;
      if (skipped > 0)
        setToast({
          type: "warning",
          title: t("warning"),
          message: t("work_item_copy.sub_items.skipped_assignees", { count: skipped }),
        });
    },
  };
};
