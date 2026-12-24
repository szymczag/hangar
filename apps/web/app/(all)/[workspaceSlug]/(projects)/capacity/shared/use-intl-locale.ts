/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useTranslation } from "@plane/i18n";

/**
 * The BCP 47 tag `Intl` should format with, for an app language code.
 *
 * The app stores Ukrainian as "ua", which `Intl` does not know: it would fall
 * back to the runtime default. Every other app code is already a valid tag.
 */
export function toIntlLocale(language: string | undefined) {
  return language === "ua" ? "uk" : language;
}

/** The app language the person picked, as a locale for `Intl` date formatting. */
export function useIntlLocale() {
  const { currentLocale } = useTranslation();
  return toIntlLocale(currentLocale);
}
