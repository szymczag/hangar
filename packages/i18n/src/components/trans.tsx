/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { cloneElement } from "react";
import type { ReactElement, ReactNode } from "react";
import { Trans as I18nextTrans, useTranslation } from "react-i18next";

// i18next-icu leaves tags alone and react-i18next replaces them. It would wrap an element that has
// children in a new component type on every render, which remounts it. A slot has none of its own.
function Slot({ element, children }: { element: ReactElement; children?: ReactNode }) {
  return children ? cloneElement(element, undefined, children) : element;
}

type TTransProps = {
  i18nKey: string;
  /** The element for each tag in the text, by name. Names of void HTML elements, such as "link", do not work. */
  components: Record<string, ReactElement>;
};

/**
 * A whole sentence with elements in it, so that each language can put them where it needs to.
 *
 * `<value/>` renders `components.value` as it is, `<issue>a work item</issue>` passes it the
 * translated text as children. Pass names and other data as components, never as text in the key.
 */
export function Trans({ i18nKey, components }: TTransProps) {
  const { t, i18n } = useTranslation();
  const slots = Object.fromEntries(
    Object.entries(components).map(([name, element]) => [name, <Slot key={name} element={element} />])
  );
  return <I18nextTrans i18nKey={i18nKey} t={t} i18n={i18n} components={slots} />;
}
