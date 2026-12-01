/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// React Router's default Node server entry, plus the Content-Security-Policy
// and the other security headers. Space renders on the server with per-request
// loader data inlined into the page, so its inline scripts cannot be allowed by
// a build-time hash; each response gets a fresh nonce that React Router puts on
// every script it emits.

import { randomBytes } from "node:crypto";
import { PassThrough } from "node:stream";
import { fileURLToPath } from "node:url";

import type { EntryContext, HandleDataRequestFunction, RouterContextProvider } from "react-router";
import { createReadableStreamFromReadable } from "@react-router/node";
import { ServerRouter } from "react-router";
import { isbot } from "isbot";
import type { RenderToPipeableStreamOptions } from "react-dom/server";
import { renderToPipeableStream } from "react-dom/server";
import {
  RUNTIME_STYLE_ELEMENTS,
  buildContentSecurityPolicy,
  hashSource,
  policyHeaderName,
  runtimeSourcesFromEnv,
  trustedTypesHeaderName,
  trustedTypesModeFromEnv,
  trustedTypesReportPolicy,
} from "@plane/csp";
import { initPromise } from "@plane/i18n";
import { referrerPolicyFor } from "./auth-routes";
import { isEmbeddableRoutePath } from "./embeddable-routes";
import type { FrameAncestors } from "./frame-ancestors";
import { describeRejected, frameAncestorsFor, frameOptionsFor, parseFrameAncestors } from "./frame-ancestors";
import { installAccessLogRedaction } from "./access-log-redaction.server";
import { installStaticFileHeaders } from "./static-file-headers.server";

export const streamTimeout = 5_000;

// The environment the server was started with. `define` in vite.config.ts
// replaces every `process.env` in the bundle, server code included, with the
// VITE_* values known at build time, so the deployment's variables are only
// visible through globalThis. Every @plane/csp call below is given this object
// explicitly for the same reason: its default parameter is `process.env`.
const runtimeEnv = (): Record<string, string | undefined> =>
  (globalThis as { process?: { env?: Record<string, string | undefined> } }).process?.env ?? {};

// A public board can be embedded; by default only by the instance itself.
// HANGAR_SPACE_FRAME_ANCESTORS lists the origins allowed to frame it, parsed
// by app/frame-ancestors.ts: whitespace-separated 'self', 'none' or https
// origins, keywords lowercased and repeats removed, so equivalent spellings
// give the same policy and the same X-Frame-Options. An invalid value is
// replaced by 'self' as a whole and logged once per distinct value, at startup
// for the value the server starts with.
// Each response reads the list two or three times, so the parse of the last
// raw value is kept; the environment does not change in production.
const warnedFrameAncestors = new Set<string>();
let lastFrameAncestors: { value: string | undefined; parsed: FrameAncestors } | undefined;

const parsedFrameAncestors = (value: string | undefined) => {
  if (lastFrameAncestors === undefined || lastFrameAncestors.value !== value)
    lastFrameAncestors = { value, parsed: parseFrameAncestors(value) };
  return lastFrameAncestors.parsed;
};

const frameAncestorSources = (env: Record<string, string | undefined>) => {
  const value = env.HANGAR_SPACE_FRAME_ANCESTORS;
  const { sources, rejected } = parsedFrameAncestors(value);
  if (rejected.length > 0 && value !== undefined && !warnedFrameAncestors.has(value)) {
    warnedFrameAncestors.add(value);
    console.warn(
      `[space] HANGAR_SPACE_FRAME_ANCESTORS is invalid and is ignored; published boards may be framed by this instance only ('self'). Rejected: ${describeRejected(rejected)}. Allowed: 'self', 'none' (alone), or https://host[:port] origins separated by spaces.`
    );
  }
  return sources;
};

frameAncestorSources(runtimeEnv());

// X-Frame-Options per route class (frameOptionsFor): DENY everywhere for
// 'none', otherwise SAMEORIGIN, except on a board under an enforced policy
// whose list names other origins, which only frame-ancestors can express.
// The sign-in page, not-found and error pages are never framed by another site.
const frameOptions = (env: Record<string, string | undefined>, embeddable: boolean) =>
  frameOptionsFor(
    frameAncestorSources(env),
    embeddable,
    policyHeaderName(env) === "Content-Security-Policy-Report-Only"
  );

// Static files under the base path are answered by react-router-serve before
// this entry runs; app/static-file-headers.server.ts gives them
// X-Content-Type-Options and Referrer-Policy. The server bundle is
// build/server/index.js, so the client build is ../client from it.
installStaticFileHeaders(fileURLToPath(new URL("../client/", import.meta.url)), import.meta.env.BASE_URL);

// react-router-serve's access log (morgan "tiny") prints each request's URL; it
// gets the path only, without the query, and nothing after a reset-password
// segment (app/access-log-redaction.server.ts).
installAccessLogRedaction();

// The headers the web and admin images send on every response
// (packages/csp/bin/nginx-headers.mjs), with X-Frame-Options as above because
// a board may be embedded. Set here rather than in a route's `headers` export:
// React Router keeps only the deepest matching route's `headers`, so a child
// route's export would drop them. Responses that never reach this entry go
// without them: a redirect thrown or returned by a server loader or action
// (space has none today; its redirects run in client loaders), 204 and 304
// responses, React Router's last-resort 500 and `/__manifest`. The all-in-one
// image removes Strict-Transport-Security in front of space, as it does for
// web and admin (apps/proxy/Caddyfile.aio.ce). Static files get
// X-Content-Type-Options and Referrer-Policy from static-file-headers.server.ts.
// Referrer-Policy is strict-origin-when-cross-origin, and strict-origin on the
// password reset page (app/auth-routes.ts), whose address carried a reset link.
const setSecurityHeaders = (
  headers: Headers,
  env: Record<string, string | undefined>,
  embeddable: boolean,
  matchedPath?: string
) => {
  headers.set("X-Content-Type-Options", "nosniff");
  headers.set("Referrer-Policy", referrerPolicyFor(matchedPath));
  headers.set("Strict-Transport-Security", "max-age=31536000; includeSubDomains");
  headers.set("X-XSS-Protection", "0");
  const options = frameOptions(env, embeddable);
  if (options) headers.set("X-Frame-Options", options);
  else headers.delete("X-Frame-Options");
};

// A document is a board when the deepest route React Router matched is one of
// EMBEDDABLE_ROUTE_PATHS and nothing threw: a board route that ends in an error
// boundary renders an error page, which is not embeddable.
const isEmbeddableDocument = ({ staticHandlerContext: { matches, errors } }: EntryContext) =>
  !errors && isEmbeddableRoutePath(matches.at(-1)?.route.path);

// The path of the deepest route React Router matched, for the Referrer-Policy.
const matchedRoutePath = ({ staticHandlerContext: { matches } }: EntryContext) => matches.at(-1)?.route.path;

// Client-side navigations fetch loader data from `<path>.data`. A turbo-stream
// response is never rendered as a page, so X-Frame-Options does nothing there;
// it is sent as on a page that is not a board (SAMEORIGIN, DENY for 'none')
// rather than matching the URL a second time beside the router.
export const handleDataRequest: HandleDataRequestFunction = (response) => {
  setSecurityHeaders(response.headers, runtimeEnv(), false);
  return response;
};

// One policy per document. Its frame-ancestors is the configured list on a
// board and 'self' (or 'none') on every other page, so a list of embedding
// origins never lets another site frame the sign-in page.
const contentSecurityPolicy = (nonce: string, env: Record<string, string | undefined>, embeddable: boolean) =>
  buildContentSecurityPolicy({
    ...runtimeSourcesFromEnv(env),
    scriptSources: [`'nonce-${nonce}'`],
    styleElementSources: RUNTIME_STYLE_ELEMENTS.map(hashSource),
    frameAncestors: frameAncestorsFor(frameAncestorSources(env), embeddable),
  });

export default async function handleRequest(
  request: Request,
  responseStatusCode: number,
  responseHeaders: Headers,
  routerContext: EntryContext,
  _loadContext: RouterContextProvider
) {
  // The page renders with translations loaded, as entry.client.tsx waits for
  // them before hydrating; otherwise TranslationProvider renders nothing on
  // the server and the client's first render no longer matches the HTML.
  await initPromise.catch(() => {});
  const env = runtimeEnv();
  const nonce = randomBytes(16).toString("base64");
  const embeddable = isEmbeddableDocument(routerContext);
  setSecurityHeaders(responseHeaders, env, embeddable, matchedRoutePath(routerContext));
  responseHeaders.set(policyHeaderName(env), contentSecurityPolicy(nonce, env, embeddable));
  // Trusted Types: its own policy, report-only unless HANGAR_CSP_TRUSTED_TYPES
  // is enforce, appended so it sits beside the main policy instead of
  // replacing it. root.tsx tells the page the same mode.
  const trustedTypesMode = trustedTypesModeFromEnv(env);
  const trustedTypes = trustedTypesReportPolicy({
    reportUri: runtimeSourcesFromEnv(env).reportUri,
    mode: trustedTypesMode,
  });
  if (trustedTypes) responseHeaders.append(trustedTypesHeaderName(trustedTypesMode), trustedTypes);

  // https://httpwg.org/specs/rfc9110.html#HEAD
  if (request.method.toUpperCase() === "HEAD") {
    return new Response(null, {
      status: responseStatusCode,
      headers: responseHeaders,
    });
  }

  return new Promise((resolve, reject) => {
    let shellRendered = false;
    const userAgent = request.headers.get("user-agent");

    // Ensure requests from bots and SPA Mode renders wait for all content to load before responding
    const readyOption: keyof RenderToPipeableStreamOptions =
      (userAgent && isbot(userAgent)) || routerContext.isSpaMode ? "onAllReady" : "onShellReady";

    // Abort the rendering stream after the `streamTimeout` so it has time to
    // flush down the rejected boundaries
    let timeoutId: ReturnType<typeof setTimeout> | undefined = setTimeout(() => abort(), streamTimeout + 1000);

    const { pipe, abort } = renderToPipeableStream(
      <ServerRouter context={routerContext} url={request.url} nonce={nonce} />,
      {
        nonce,
        [readyOption]() {
          shellRendered = true;
          const body = new PassThrough({
            final(callback) {
              // Clear the timeout to prevent retaining the closure and memory leak
              clearTimeout(timeoutId);
              timeoutId = undefined;
              callback();
            },
          });
          const stream = createReadableStreamFromReadable(body);

          responseHeaders.set("Content-Type", "text/html");

          pipe(body);

          resolve(
            new Response(stream, {
              headers: responseHeaders,
              status: responseStatusCode,
            })
          );
        },
        onShellError(error: unknown) {
          reject(error);
        },
        onError(error: unknown) {
          responseStatusCode = 500;
          // Log streaming rendering errors from inside the shell. Don't log
          // errors encountered during initial shell rendering since they'll
          // reject and get logged in handleDocumentRequest.
          if (shellRendered) {
            console.error(error);
          }
        },
      }
    );
  });
}
