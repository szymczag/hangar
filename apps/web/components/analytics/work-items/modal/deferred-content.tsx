/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ComponentProps } from "react";
import { DeferredModuleError, deferModule, useDeferredModule } from "@plane/blocks/deferred-module";
import { Spinner } from "@plane/blocks/spinner";
import type { WorkItemsModalMainContent } from "./content";

const deferredContent = deferModule(() => import("./content"));

/** The dialog's content with its charts, loaded when the dialog opens (FORK.md row 328). */
export function DeferredWorkItemsModalMainContent(props: ComponentProps<typeof WorkItemsModalMainContent>) {
  const { module: content, hasFailed } = useDeferredModule(deferredContent);

  if (content) return <content.WorkItemsModalMainContent {...props} />;
  if (hasFailed) return <DeferredModuleError />;
  return (
    <div className="flex h-full items-center justify-center">
      <Spinner />
    </div>
  );
}
