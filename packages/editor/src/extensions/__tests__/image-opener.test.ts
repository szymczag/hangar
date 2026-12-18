/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ImageDownloadAction } from "@/extensions/custom-image/components/toolbar/download";
import { ImageFullScreenModal } from "@/extensions/custom-image/components/toolbar/full-screen/modal";

// The image toolbar's Download button and the full-screen viewer's Download and "Open in new tab" buttons open the
// image in a new tab with no opener and no referrer, and only for an http, https or blob source.

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const SRC = "https://assets.example.test/image.png";
const DOWNLOAD_SRC = "https://assets.example.test/image.png?download=1";

let root: Root;
let container: HTMLDivElement;
let open: ReturnType<typeof vi.fn>;

beforeEach(() => {
  open = vi.fn();
  vi.spyOn(window, "open").mockImplementation(open as unknown as typeof window.open);
  vi.spyOn(console, "warn").mockImplementation(() => {});
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(() => root.unmount());
  container.remove();
  vi.restoreAllMocks();
});

const renderToolbarDownload = (src: string) => act(() => root.render(createElement(ImageDownloadAction, { src })));

const renderViewer = (src: string, downloadSrc: string) =>
  act(() =>
    root.render(
      createElement(ImageFullScreenModal, {
        aspectRatio: 2,
        downloadSrc,
        isFullScreenEnabled: true,
        isTouchDevice: false,
        src,
        toggleFullScreenMode: () => {},
        width: "300px",
      })
    )
  );

const click = (label: string) => {
  const button = document.querySelector<HTMLButtonElement>(`[aria-label="${label}"]`);
  expect(button).not.toBeNull();
  return act(() => button!.click());
};

describe("image openers", () => {
  it("the toolbar Download button opens the download source without opener or referrer", async () => {
    await renderToolbarDownload(DOWNLOAD_SRC);
    await click("Download image");
    expect(open).toHaveBeenCalledExactlyOnceWith(DOWNLOAD_SRC, "_blank", "noopener,noreferrer");
  });

  it("the viewer's Download button opens the download source without opener or referrer", async () => {
    await renderViewer(SRC, DOWNLOAD_SRC);
    await click("Download image");
    expect(open).toHaveBeenCalledExactlyOnceWith(DOWNLOAD_SRC, "_blank", "noopener,noreferrer");
  });

  it("the viewer's Open in new tab button opens the image source without opener or referrer", async () => {
    await renderViewer(SRC, DOWNLOAD_SRC);
    await click("Open image in new tab");
    expect(open).toHaveBeenCalledExactlyOnceWith(SRC, "_blank", "noopener,noreferrer");
  });

  it("resolves a relative asset path against the page and opens blob sources", async () => {
    await renderToolbarDownload("/api/assets/v2/workspaces/ws/image/");
    await click("Download image");
    expect(open).toHaveBeenLastCalledWith(
      new URL("/api/assets/v2/workspaces/ws/image/", window.location.href).href,
      "_blank",
      "noopener,noreferrer"
    );

    const blob = `blob:${window.location.origin}/11111111-1111-4111-8111-111111111111`;
    await renderViewer(blob, blob);
    await click("Open image in new tab");
    expect(open).toHaveBeenLastCalledWith(blob, "_blank", "noopener,noreferrer");
  });

  it.each([
    "javascript:alert(1)",
    " JavaScript:alert(1)",
    "data:text/html,<p>x</p>",
    "vbscript:x",
    "file:///etc/passwd",
    "",
  ])("opens nothing for the source %j", async (source) => {
    await renderToolbarDownload(source);
    await click("Download image");
    await renderViewer(source, source);
    await click("Download image");
    await click("Open image in new tab");
    expect(open).not.toHaveBeenCalled();
  });
});
