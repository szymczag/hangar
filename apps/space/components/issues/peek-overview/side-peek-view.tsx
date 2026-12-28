/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { observer } from "mobx-react";
// plane imports
import { DeferredModuleError, useDeferredModule } from "@plane/blocks/deferred-module";
import { Loader } from "@plane/blocks/skeleton";
import { useTranslation } from "@plane/i18n";
// store hooks
import { usePublish } from "@/hooks/store/publish";
// types
import type { IIssue } from "@/types/issue";
// local imports
import { peekContent } from "./deferred-content";
import { PeekOverviewHeader } from "./header";
import { PeekOverviewIssueProperties } from "./issue-properties";

type Props = {
  anchor: string;
  handleClose: () => void;
  issueDetails: IIssue | undefined;
};

export const SidePeekView = observer(function SidePeekView(props: Props) {
  const { anchor, handleClose, issueDetails } = props;
  // i18n
  const { t } = useTranslation();
  // the editor's code
  const { module: content, hasFailed } = useDeferredModule(peekContent);
  // store hooks
  const { canComment } = usePublish(anchor);

  return (
    <div className="flex size-full flex-col overflow-hidden">
      <div className="w-full p-5">
        <PeekOverviewHeader handleClose={handleClose} issueDetails={issueDetails} />
      </div>
      {issueDetails && content ? (
        <div className="size-full overflow-y-auto px-6">
          {/* issue title and description */}
          <div className="w-full">
            <content.PeekOverviewIssueDetails anchor={anchor} issueDetails={issueDetails} />
          </div>
          {/* issue properties */}
          <div className="mt-6 w-full">
            <PeekOverviewIssueProperties issueDetails={issueDetails} />
          </div>
          {/* divider */}
          <div className="my-5 h-[1] w-full border-t border-subtle" />
          {/* issue activity/comments */}
          {canComment && (
            <div className="w-full pb-5">
              <content.PeekOverviewIssueActivity anchor={anchor} issueDetails={issueDetails} />
            </div>
          )}
        </div>
      ) : hasFailed ? (
        <DeferredModuleError />
      ) : (
        <Loader className="px-6">
          <span className="sr-only">{t("loading")}</span>
          <Loader.Item height="30px" />
          <div className="mt-3 space-y-2">
            <Loader.Item height="20px" width="70%" />
            <Loader.Item height="20px" width="60%" />
            <Loader.Item height="20px" width="60%" />
          </div>
        </Loader>
      )}
    </div>
  );
});
