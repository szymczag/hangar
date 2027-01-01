/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { ReactNode } from "react";

const SLOT = "%value%";

type Props = {
  /** Gives the translated sentence with `value` in the place of its variable. */
  text: (value: string) => string;
  /** The styled value shown in that place. */
  children: ReactNode;
};

/** A translated sentence with one styled value, wherever the language puts it. */
export function TextWithValue({ text, children }: Props) {
  const [before, after] = text(SLOT).split(SLOT);

  return (
    <>
      {before}
      {children}
      {after}
    </>
  );
}
