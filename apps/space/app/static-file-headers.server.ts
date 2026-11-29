/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Security headers for the files react-router-serve answers from disk
// (`/spaces/assets/*` and the other files of build/client: favicons, the web
// manifest, images). Its Express static middleware runs before the request
// handler, so entry.server.tsx never sees those requests, and the server takes
// no options for their headers. Every deployment (Compose, the all-in-one
// image, the Helm chart) runs this same server behind a proxy that passes its
// headers through, so they are added here, in the process, rather than in each
// proxy: Node publishes every incoming request on the
// `http.server.request.start` diagnostics channel before the server's request
// listener runs, and the headers set then are sent with the static response,
// next to the Cache-Control, ETag and Last-Modified the middleware adds.
//
// Only requests for a file that exists in build/client get them. A request
// that reaches the request handler gets the same headers from entry.server.tsx,
// and React Router's Express adapter appends header values, so setting them
// here as well would send each one twice.

import { subscribe } from "node:diagnostics_channel";
import type { IncomingMessage, ServerResponse } from "node:http";
import { readdirSync } from "node:fs";
import { relative, sep } from "node:path";

export const STATIC_FILE_HEADERS = [
  ["X-Content-Type-Options", "nosniff"],
  ["Referrer-Policy", "strict-origin-when-cross-origin"],
] as const;

/** Every file under `directory`, as URL paths relative to it; empty if it does not exist. */
export const listStaticFiles = (directory: string): Set<string> => {
  try {
    return new Set(
      readdirSync(directory, { recursive: true, withFileTypes: true })
        .filter((entry) => entry.isFile())
        .map((entry) => relative(directory, `${entry.parentPath}${sep}${entry.name}`).split(sep).join("/"))
    );
  } catch {
    return new Set();
  }
};

/** Whether a request is one the static middleware answers from `files` under `basePath`. */
export const isStaticFileRequest = (
  method: string | undefined,
  url: string | undefined,
  basePath: string,
  files: ReadonlySet<string>
) => {
  if ((method !== "GET" && method !== "HEAD") || !url) return false;
  const pathname = url.split(/[?#]/, 1)[0];
  if (!pathname.startsWith(basePath)) return false;
  try {
    return files.has(decodeURIComponent(pathname.slice(basePath.length)));
  } catch {
    return false;
  }
};

type RequestStart = { request: IncomingMessage; response: ServerResponse };

/**
 * Adds STATIC_FILE_HEADERS to static file responses of every HTTP server in
 * this process. Does nothing when `clientDirectory` holds no files (the dev
 * server, which serves them through Vite).
 */
export const installStaticFileHeaders = (clientDirectory: string, basePath: string) => {
  const files = listStaticFiles(clientDirectory);
  if (files.size === 0) return false;
  subscribe("http.server.request.start", (message) => {
    const { request, response } = message as RequestStart;
    if (!isStaticFileRequest(request.method, request.url, basePath, files)) return;
    for (const [name, value] of STATIC_FILE_HEADERS) {
      if (!response.hasHeader(name)) response.setHeader(name, value);
    }
  });
  return true;
};
