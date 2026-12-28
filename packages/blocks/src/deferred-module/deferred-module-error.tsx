/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { Button } from "@makeplane/propel/components/button";
import { useTranslation } from "@plane/i18n";

/** Shown in place of a part of the page whose code did not load, for example after an upgrade. */
export function DeferredModuleError() {
  const { t } = useTranslation();

  return (
    <div role="alert" className="flex flex-col items-start gap-3 p-4 text-body-sm-regular text-secondary">
      {t("page_part_not_loaded")}
      <Button
        type="button"
        variant="secondary"
        size="sm"
        stretch="auto"
        label={t("refresh")}
        onClick={(event) => {
          // The missing part can sit inside a link, as the active cycle's chart does.
          event.preventDefault();
          window.location.reload();
        }}
      />
    </div>
  );
}
