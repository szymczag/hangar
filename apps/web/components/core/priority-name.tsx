/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { ISSUE_PRIORITIES } from "@plane/constants";
import { useTranslation } from "@plane/i18n";
import { capitalizeFirstLetter, toIntlLocale } from "@plane/utils";

/** A priority from the API in the app language, in lower case to stand inside a sentence. */
export function PriorityName({ value, capitalized = false }: { value: string; capitalized?: boolean }) {
  const { t, currentLocale } = useTranslation();
  if (!ISSUE_PRIORITIES.some(({ key }) => key === value))
    return <>{capitalized ? capitalizeFirstLetter(value) : value}</>;
  return <>{capitalized ? t(value) : t(value).toLocaleLowerCase(toIntlLocale(currentLocale))}</>;
}
