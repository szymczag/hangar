/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { Banner } from "@makeplane/propel/components/banner";
import { useTranslation } from "@plane/i18n";

/**
 * Says that the password was reset. The space reset endpoint sends a reset
 * that succeeded to the sign-in page with `success=True`.
 */
export function PasswordResetNotice() {
  const searchParams = useSearchParams();
  const { t } = useTranslation();
  const [isDismissed, setIsDismissed] = useState(false);

  if (isDismissed || searchParams.get("success") !== "True") return null;
  return (
    <Banner
      placement="inline"
      variant="info"
      role="status"
      description={t("auth.reset_password.success")}
      dismissLabel={t("close")}
      onDismiss={() => setIsDismissed(true)}
    />
  );
}
