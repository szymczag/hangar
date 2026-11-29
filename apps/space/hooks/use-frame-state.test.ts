/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { useFrameState } from "./use-frame-state";

function Probe() {
  return h("span", null, useFrameState());
}

describe("useFrameState", () => {
  it("is unknown when rendered on the server", () => {
    expect(renderToStaticMarkup(h(Probe))).toBe("<span>unknown</span>");
  });
});
