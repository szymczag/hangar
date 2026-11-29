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

import type { EntryContext, HandleDataRequestFunction, RouterContextProvider } from "react-router";
import { createReadableStreamFromReadable } from "@react-router/node";
import { ServerRouter, matchRoutes } from "react-router";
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
import { joinUrlPath } from "@plane/utils";
import { isEmbeddableRoutePath, EMBEDDABLE_ROUTE_PATHS } from "./embeddable-routes";

export const streamTimeout = 5_000;

// The environment the server was started with. `define` in vite.config.ts
// replaces every `process.env` in the bundle, server code included, with the
// VITE_* values known at build time, so the deployment's variables are only
// visible through globalThis. Every @plane/csp call below is given this object
// explicitly for the same reason: its default parameter is `process.env`.
const runtimeEnv = (): Record<string, string | undefined> =>
  (globalThis as { process?: { env?: Record<string, string | undefined> } }).process?.env ?? {};

// A public board can be embedded; by default only by the instance itself.
// HANGAR_SPACE_FRAME_ANCESTORS lists the origins allowed to frame it. The
// value is normalised as @plane/csp's sourceList reads a source list (split on
// whitespace, empty entries dropped), with the quoted keywords lowercased and
// repeats removed, so equivalent spellings give the same policy and the same
// X-Frame-Options.
const frameAncestorSources = (env: Record<string, string | undefined>) => {
  const sources = (env.HANGAR_SPACE_FRAME_ANCESTORS ?? "")
    .split(/\s+/)
    .filter(Boolean)
    .map((source) => (source.startsWith("'") ? source.toLowerCase() : source));
  return sources.length > 0 ? [...new Set(sources)] : ["'self'"];
};

const frameAncestors = (env: Record<string, string | undefined>) => frameAncestorSources(env).join(" ");

// X-Frame-Options, for browsers without frame-ancestors (the others ignore it
// when the policy has frame-ancestors). It can only say "nobody" (DENY) or
// "this origin" (SAMEORIGIN):
// - 'none' alone is DENY on every response;
// - a board route under an enforced policy follows the list: SAMEORIGIN for
//   'self' alone, and no X-Frame-Options for a list naming other origins, which
//   only frame-ancestors can express;
// - every other response, and a board under a report-only policy (which
//   browsers do not enforce), is SAMEORIGIN, so the sign-in page, not-found
//   and error pages are never framed by another site.
const frameOptions = (env: Record<string, string | undefined>, embeddable: boolean) => {
  const sources = frameAncestorSources(env);
  if (sources.length === 1 && sources[0] === "'none'") return "DENY";
  const reportOnly = policyHeaderName(env) === "Content-Security-Policy-Report-Only";
  if (embeddable && !reportOnly && !(sources.length === 1 && sources[0] === "'self'")) return undefined;
  return "SAMEORIGIN";
};

// The headers the web and admin images send on every response
// (packages/csp/bin/nginx-headers.mjs), with X-Frame-Options as above because
// a board may be embedded. Set here rather than in a route's `headers` export:
// React Router keeps only the deepest matching route's `headers`, so a child
// route's export would drop them. Responses that never reach this entry go
// without them: a redirect thrown or returned by a server loader or action
// (space has none today; its redirects run in client loaders), 204 and 304
// responses, React Router's last-resort 500 and `/__manifest`. The all-in-one
// image removes Strict-Transport-Security in front of space, as it does for
// web and admin (apps/proxy/Caddyfile.aio.ce).
const setSecurityHeaders = (headers: Headers, env: Record<string, string | undefined>, embeddable: boolean) => {
  headers.set("X-Content-Type-Options", "nosniff");
  headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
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

// The basename react-router.config.ts gives the router; `define` makes this
// the value the app was built with, as there.
const basename = joinUrlPath(process.env.VITE_SPACE_BASE_PATH ?? "", "/") ?? "/";
const embeddableDataRoutes = Object.values(EMBEDDABLE_ROUTE_PATHS).map((path) => ({ path }));

// handleDataRequest gets no matches, so the request URL (`<path>.data`, or
// `_root.data` for the index) is matched against the same paths, with the
// router's basename. A data response that is not a success is not a board.
const isEmbeddableData = (request: Request, response: Response) => {
  if (response.status !== 200) return false;
  const pathname = new URL(request.url).pathname.replace(/\.data$/, "");
  return (matchRoutes(embeddableDataRoutes, pathname, basename) ?? []).length > 0;
};

// Client-side navigations fetch loader data from `<path>.data`.
export const handleDataRequest: HandleDataRequestFunction = (response, { request }) => {
  setSecurityHeaders(response.headers, runtimeEnv(), isEmbeddableData(request, response));
  return response;
};

const contentSecurityPolicy = (nonce: string, env: Record<string, string | undefined>) =>
  buildContentSecurityPolicy({
    ...runtimeSourcesFromEnv(env),
    scriptSources: [`'nonce-${nonce}'`],
    styleElementSources: RUNTIME_STYLE_ELEMENTS.map(hashSource),
    frameAncestors: frameAncestors(env),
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
  setSecurityHeaders(responseHeaders, env, isEmbeddableDocument(routerContext));
  responseHeaders.set(policyHeaderName(env), contentSecurityPolicy(nonce, env));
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
