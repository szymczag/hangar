/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { FrameState } from "@/hooks/use-frame-state";
import { SignInFrameGate } from "./sign-in-frame-gate";

vi.mock("@plane/i18n", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@makeplane/propel/components/button", () => ({
  Button: ({ label }: { label: string }) => h("button", { type: "button" }, label),
}));

const CREDENTIALS = h(
  "form",
  null,
  h("input", { type: "email", name: "email" }),
  h("input", { type: "password", name: "password" })
);

const render = (frameState: FrameState) => {
  const router = createMemoryRouter(
    [{ path: "/", element: h(SignInFrameGate, { frameState, children: CREDENTIALS }) }],
    {
      initialEntries: ["/?next_path=/issues/abc"],
    }
  );
  return renderToStaticMarkup(h(RouterProvider, { router }));
};

describe("SignInFrameGate", () => {
  it("renders the sign-in forms in a top-level page", () => {
    const html = render("top");
    expect(html).toContain('type="password"');
    expect(html).not.toContain("auth.sign_in.framed.action");
  });

  it("renders no credential input in a frame, only the open sign-in action", () => {
    const html = render("framed");
    expect(html).not.toMatch(/<input|<form/);
    expect(html).toContain("auth.sign_in.framed.title");
    expect(html).toContain("auth.sign_in.framed.description");
    expect(html.match(/<button/g)).toHaveLength(1);
    expect(html).toContain("auth.sign_in.framed.action");
  });

  it("renders nothing until the frame state is known", () => {
    const html = render("unknown");
    expect(html).not.toMatch(/<input|<form|<button/);
  });
});
