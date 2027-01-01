/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";
import { toIntlLocale } from "@plane/utils";

export { toIntlLocale };

/** The app language the person picked, as a locale for `Intl` date formatting. */
export function useIntlLocale() {
  const { currentLocale } = useTranslation();
  return toIntlLocale(currentLocale);
}
