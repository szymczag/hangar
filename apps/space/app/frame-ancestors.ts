/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// HANGAR_SPACE_FRAME_ANCESTORS: who may embed a published board. The value
// ends up in a response header, so it is parsed against a closed grammar and
// rebuilt from the tokens that pass; nothing of the raw string is copied into
// a header. Accepted, separated by ASCII whitespace:
//
// - 'self' (the instance itself) or 'none' (nobody, and then alone);
// - an https origin, scheme://host[:port], whose host may start with a "*."
//   wildcard label followed by at least two more labels.
//
// Anything else (a path, another scheme, a quote, a semicolon or comma that
// would start another directive or header value, a control or non-ASCII
// character) makes the whole value invalid, and the default 'self' applies:
// a typo then narrows who may frame a board instead of widening it.
// entry.server.tsx logs a warning naming the rejected tokens.

export const DEFAULT_FRAME_ANCESTORS = ["'self'"] as const;

// CSP's ASCII whitespace. JavaScript's \s would also split on non-ASCII
// spaces, which have no place in the value and are rejected inside a token.
const SEPARATORS = /[\t\n\f\r ]+/;

const KEYWORD = /^'(?:self|none)'$/;

// Printable ASCII without the space. Checked before lowercasing: Unicode case
// mapping turns some non-ASCII characters into ASCII letters (U+212A KELVIN
// SIGN becomes "k"), which would let a host the operator never typed through.
const PRINTABLE_ASCII = /^[\x21-\x7e]+$/;

const LABEL = "[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?";
const HTTPS_ORIGIN = new RegExp(
  `^https://(?:\\*\\.${LABEL}(?:\\.${LABEL})+|${LABEL}(?:\\.${LABEL})*)(?::([0-9]{1,5}))?$`
);

const isValidPort = (port: string | undefined) => port === undefined || (Number(port) >= 1 && Number(port) <= 65535);

const normaliseSource = (token: string): string | undefined => {
  if (!PRINTABLE_ASCII.test(token)) return undefined;
  // Keywords, scheme and host are case-insensitive; no other part is allowed.
  const source = token.toLowerCase();
  if (KEYWORD.test(source)) return source;
  const origin = HTTPS_ORIGIN.exec(source);
  return origin && isValidPort(origin[1]) ? source : undefined;
};

export type FrameAncestors = {
  /** The normalised list, or the default when the value is empty or invalid. */
  sources: readonly string[];
  /** The tokens that made the value invalid; empty when it was accepted. */
  rejected: readonly string[];
};

export const parseFrameAncestors = (value: string | undefined): FrameAncestors => {
  const tokens = (value ?? "").split(SEPARATORS).filter(Boolean);
  if (tokens.length === 0) return { sources: DEFAULT_FRAME_ANCESTORS, rejected: [] };
  // A Set keeps the first spelling's order and drops repeats.
  const accepted = new Set<string>();
  const rejected: string[] = [];
  for (const token of tokens) {
    const source = normaliseSource(token);
    if (source === undefined) rejected.push(token);
    else accepted.add(source);
  }
  // 'none' is only valid as the whole list.
  if (rejected.length === 0 && accepted.has("'none'") && accepted.size > 1) rejected.push("'none'");
  return rejected.length > 0 ? { sources: DEFAULT_FRAME_ANCESTORS, rejected } : { sources: [...accepted], rejected };
};

const isOnly = (sources: readonly string[], keyword: string) => sources.length === 1 && sources[0] === keyword;

/**
 * The policy's frame-ancestors. A board follows the configured list; every
 * other page (sign-in, not found, errors) may be framed by this instance only,
 * or by nobody when the list is 'none'.
 */
export const frameAncestorsFor = (sources: readonly string[], embeddable: boolean) => {
  if (embeddable) return sources.join(" ");
  return isOnly(sources, "'none'") ? "'none'" : "'self'";
};

/**
 * X-Frame-Options, for browsers without frame-ancestors (the others ignore it
 * when the policy has frame-ancestors). It can only say "nobody" (DENY) or
 * "this origin" (SAMEORIGIN):
 * - 'none' alone is DENY on every response;
 * - a board under an enforced policy follows the list: SAMEORIGIN for 'self'
 *   alone, and no X-Frame-Options for a list naming other origins, which only
 *   frame-ancestors can express;
 * - every other response, and a board under a report-only policy (which
 *   browsers do not enforce), is SAMEORIGIN.
 */
export const frameOptionsFor = (sources: readonly string[], embeddable: boolean, reportOnly: boolean) => {
  if (isOnly(sources, "'none'")) return "DENY";
  if (embeddable && !reportOnly && !isOnly(sources, "'self'")) return undefined;
  return "SAMEORIGIN";
};

/** At most this many rejected tokens are listed in a log line. */
export const MAX_DESCRIBED_TOKENS = 10;

/** Rejected tokens as they may appear in a log line: quoted, ASCII-escaped, bounded. */
export const describeRejected = (rejected: readonly string[]) => {
  const listed = rejected
    .slice(0, MAX_DESCRIBED_TOKENS)
    .map((token) =>
      JSON.stringify(token.length > 64 ? `${token.slice(0, 64)}...` : token).replace(
        /[^\x20-\x7e]/gu,
        (character) => `\\u{${(character.codePointAt(0) ?? 0).toString(16)}}`
      )
    )
    .join(", ");
  const more = rejected.length - MAX_DESCRIBED_TOKENS;
  return more > 0 ? `${listed} and ${more} more` : listed;
};
