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

export const FullScreenPeekView = observer(function FullScreenPeekView(props: Props) {
  const { anchor, handleClose, issueDetails } = props;
  // i18n
  const { t } = useTranslation();
  // the editor's code
  const { module: content, hasFailed } = useDeferredModule(peekContent);

  return (
    <div className="grid h-full w-full grid-cols-10 divide-x divide-subtle-1 overflow-hidden">
      <div className="col-span-7 flex h-full w-full flex-col overflow-hidden">
        <div className="w-full p-5">
          <PeekOverviewHeader handleClose={handleClose} issueDetails={issueDetails} />
        </div>
        {issueDetails && content ? (
          <div className="h-full w-full overflow-y-auto px-6">
            {/* issue title and description */}
            <div className="w-full">
              <content.PeekOverviewIssueDetails anchor={anchor} issueDetails={issueDetails} />
            </div>
            {/* divider */}
            <div className="my-5 h-[1] w-full border-t border-subtle" />
            {/* issue activity/comments */}
            <div className="w-full pb-5">
              <content.PeekOverviewIssueActivity anchor={anchor} issueDetails={issueDetails} />
            </div>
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
      <div className="col-span-3 h-full w-full overflow-y-auto">
        {/* issue properties */}
        <div className="w-full px-6 py-5">
          {issueDetails ? (
            <PeekOverviewIssueProperties issueDetails={issueDetails} />
          ) : (
            <Loader className="mt-11 space-y-4">
              <Loader.Item height="30px" />
              <Loader.Item height="30px" />
              <Loader.Item height="30px" />
              <Loader.Item height="30px" />
            </Loader>
          )}
        </div>
      </div>
    </div>
  );
});
