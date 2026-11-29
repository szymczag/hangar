/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useSyncExternalStore } from "react";

/**
 * Whether this document is the top-level page ("top") or inside a frame
 * ("framed"). "unknown" on the server and while the client hydrates the
 * server's HTML, so a component can render nothing sensitive until it knows.
 * After hydration, and on every client-side navigation, the real value is
 * read synchronously. Comparing window references never throws, even for a
 * cross-origin parent.
 */
export type FrameState = "unknown" | "top" | "framed";

const subscribe = () => () => {};
const clientFrameState = (): FrameState => (window.self === window.top ? "top" : "framed");
const serverFrameState = (): FrameState => "unknown";

export const useFrameState = (): FrameState => useSyncExternalStore(subscribe, clientFrameState, serverFrameState);
