// Copyright (c) 2026-present Maciej Szymczak and contributors
// SPDX-License-Identifier: AGPL-3.0-only

/**
 * Checks on the built published-boards app, run after `react-router build`
 * (CI runs them after the Trusted Types bundle check). Space is the one
 * frontend rendered on the server, so its Content-Security-Policy is a
 * per-request nonce rather than build-time hashes; these read what the built
 * server actually sends.
 *
 * - Propel's variants need Tailwind 4.2 utilities (`inset-e-4`, ...); Tailwind
 *   drops a class it does not know without a warning (see the God Mode test).
 * - Every inline script in the served HTML carries that response's nonce, no
 *   inline style can be refused, and the page renders through
 *   `TranslationProvider` on the server (entry.server.tsx waits for i18n), so
 *   the client's first render, after entry.client.tsx waits for the same, matches it.
 * - Base UI's PrehydrationScript, the one inline script Propel can emit during
 *   server rendering, takes the nonce from `CSPProvider`, which providers.tsx
 *   mounts with the request's nonce.
 * - Every page and data response sends the baseline the web and admin images
 *   send (X-Content-Type-Options, Referrer-Policy, Strict-Transport-Security,
 *   X-Frame-Options SAMEORIGIN, or following frame-ancestors on a board
 *   route), whichever route matched: a
 *   route's own `headers` export replaces its parent's, so they are set by
 *   entry.server.tsx, not by root.tsx.
 *
 *   pnpm turbo run build --filter=space && pnpm test:space-build
 */

import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { createServer } from "node:net";
import test from "node:test";

import { builtCss, missingVariantClasses } from "../../../scripts/propel/built-css.mjs";

const SPACE = new URL("../", import.meta.url);

test("every utility in the Propel variants has a rule in the built space CSS", () => {
  assert.deepEqual(
    missingVariantClasses("space"),
    [],
    "Tailwind generated no rule for these classes; is the catalog too old?"
  );
});

test("the toast's logical insets are in the built space CSS", () => {
  const css = builtCss("space");
  for (const utility of ["inset-e-4", "inset-e-0", "inset-s-0", "inset-e-2"]) {
    assert.match(css, new RegExp(`\\.${utility}\\{inset-inline-(end|start):`), utility);
  }
});

const attribute = (tag, name) => new RegExp(`\\s${name}="([^"]*)"`, "i").exec(tag)?.[1];

async function render(path, init) {
  const { createRequestHandler } = await import("react-router");
  const build = await import(new URL("build/server/index.js", SPACE).href);
  const handler = createRequestHandler(build, "production");
  const base = (build.basename ?? "/").replace(/\/$/, "");
  const response = await handler(new Request(`http://localhost${base}${path}`, init));
  return { response, html: await response.text() };
}

const nonceOf = (policy) => /'nonce-([^']+)'/.exec(policy)?.[1];

test("a published board's HTML carries the response's nonce on every inline script", async () => {
  const { response, html } = await render("/issues/0123456789abcdef0123456789abcdef");
  assert.equal(response.status, 200);
  const policy = response.headers.get("content-security-policy");
  assert.ok(policy, "space sends an enforced policy");
  assert.doesNotMatch(policy, /unsafe-inline|unsafe-eval/);
  assert.match(policy, /style-src-attr 'none'/);
  const nonce = nonceOf(policy);
  assert.ok(nonce, "the policy allows scripts by nonce");

  const scripts = [...html.matchAll(/<script\b[^>]*>/gi)].map(([tag]) => tag);
  const inline = scripts.filter((tag) => attribute(tag, "src") === undefined);
  assert.ok(inline.length > 0, "React Router inlines its context and the hydration entry");
  for (const tag of inline) assert.equal(attribute(tag, "nonce"), nonce, tag);
  for (const external of scripts.filter((tag) => attribute(tag, "src") !== undefined)) {
    // External scripts are allowed by 'self': this origin only.
    assert.match(attribute(external, "src"), /^\/(?!\/)/, external);
  }

  // style-src-elem allows only 'self' and the hashes of RUNTIME_STYLE_ELEMENTS.
  const allowedStyles = new Set([...policy.matchAll(/'sha256-([^']+)'/g)].map(([, hash]) => hash));
  for (const [, body] of html.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style\b[^>]*>/gi)) {
    assert.ok(allowedStyles.has(createHash("sha256").update(body, "utf8").digest("base64")), body);
  }
  // style-src-attr 'none' and script-src-attr 'none': nothing inline on an element.
  assert.doesNotMatch(html, /<[^>]+\sstyle\s*=/i);
  assert.doesNotMatch(html, /<[^>]+\son[a-z]+\s*=/i);

  // The providers rendered on the server: the instance loader sits inside
  // TranslationProvider, which renders nothing until i18n is ready.
  const body = html.slice(html.indexOf("<body"));
  assert.match(body, /<img src="[^"]*\/assets\/logo-loader-[^"]+\.png" alt="Hangar"/);
});

test("the sign-in page's server HTML holds no credential input", async () => {
  // The forms render only once the client knows it is not framed
  // (components/account/sign-in-frame-gate.tsx), so neither the server render
  // nor the hydration pass can put a password field inside another site's frame.
  const { response, html } = await render("/?next_path=/issues/0123456789abcdef0123456789abcdef");
  assert.equal(response.status, 200);
  assert.doesNotMatch(html, /<input\b/i);
});

test("the password reset pages are served, with no credential input or link in the server HTML", async () => {
  // A space reset link opens /accounts/reset-password/ (FORK.md row 228). Two
  // static segments outrank the project route's two dynamic ones, so neither
  // page is matched as an embeddable board.
  const token = "cz1k2a-4b3c1f0e9d8c7b6a5f4e";
  const reset = await render(`/accounts/reset-password/?uidb64=MQ&token=${token}&email=a%40example.com`);
  assert.equal(reset.response.status, 200);
  assert.doesNotMatch(reset.html, /<input\b/i);
  assert.ok(!reset.html.includes(token), "the server HTML does not repeat the link's token");
  const forgot = await render("/accounts/forgot-password?email=a%40example.com");
  assert.equal(forgot.response.status, 200);
  assert.doesNotMatch(forgot.html, /<input\b/i);
});

test("the reset page sends only the origin as referrer; every other header is the baseline", async () => {
  const { response } = await render("/accounts/reset-password/?uidb64=MQ&token=cz1k2a-4b3c");
  // Only the origin, and never no-referrer, which makes the form's POST carry
  // `Origin: null` and fail the API's CSRF check.
  assert.equal(response.headers.get("referrer-policy"), "strict-origin");
  for (const [name, value] of Object.entries(BASELINE))
    if (name !== "referrer-policy") assert.equal(response.headers.get(name), value, name);
  assertBaseline((await render("/accounts/forgot-password")).response, "/accounts/forgot-password");
});

test("each response gets a nonce of its own", async () => {
  const first = nonceOf((await render("/")).response.headers.get("content-security-policy"));
  const second = nonceOf((await render("/")).response.headers.get("content-security-policy"));
  assert.ok(first && second);
  assert.notEqual(first, second);
});

// The baseline packages/csp/bin/nginx-headers.mjs gives web and admin. A board
// may be framed by the origins in HANGAR_SPACE_FRAME_ANCESTORS ('self' by
// default), so its X-Frame-Options follows that list instead of DENY; every
// other page is SAMEORIGIN (DENY for 'none').
const BASELINE = {
  "x-content-type-options": "nosniff",
  "referrer-policy": "strict-origin-when-cross-origin",
  "strict-transport-security": "max-age=31536000; includeSubDomains",
  "x-xss-protection": "0",
  "x-frame-options": "SAMEORIGIN",
};

const assertBaseline = (response, label) => {
  for (const [name, value] of Object.entries(BASELINE))
    assert.equal(response.headers.get(name), value, `${label}: ${name}`);
  assert.equal(response.headers.get("x-dns-prefetch-control"), null, `${label}: x-dns-prefetch-control`);
};

test("every page sends the web and admin security baseline, whichever route matched", async () => {
  const paths = ["/", "/issues/0123456789abcdef0123456789abcdef", "/workspace/project", "/no/such/page/here"];
  const responses = await Promise.all(paths.map(async (path) => (await render(path)).response));
  responses.forEach((response, index) => {
    assert.match(response.headers.get("content-type") ?? "", /^text\/html/, paths[index]);
    assertBaseline(response, paths[index]);
  });
  const { response: head } = await render("/", { method: "HEAD" });
  assertBaseline(head, "HEAD /");
});

test("data requests send the same baseline", async () => {
  const { response } = await render("/issues/0123456789abcdef0123456789abcdef.data");
  assert.equal(response.status, 200);
  assertBaseline(response, ".data");
});

const BOARD = "/issues/0123456789abcdef0123456789abcdef";
const LIST = "'self' https://intranet.example";

// Runs fn with these variables in the server's environment, restoring them
// afterwards. Renders read the environment per request, so callers render one
// at a time.
async function withEnv(vars, fn) {
  const previous = Object.fromEntries(Object.keys(vars).map((name) => [name, process.env[name]]));
  Object.assign(process.env, vars);
  try {
    return await fn();
  } finally {
    for (const [name, value] of Object.entries(previous)) {
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    }
  }
}

// [HANGAR_SPACE_FRAME_ANCESTORS, path, X-Frame-Options, frame-ancestors sent]
async function assertFrameOptions(cases, extraEnv = {}) {
  for (const [ancestors, path, expected, policy] of cases) {
    // oxlint-disable-next-line no-await-in-loop -- each render reads the variables set for it
    await withEnv({ HANGAR_SPACE_FRAME_ANCESTORS: ancestors, ...extraEnv }, async () => {
      const { response } = await render(path);
      const label = `${JSON.stringify(ancestors)} ${path}`;
      assert.equal(response.headers.get("x-frame-options"), expected, label);
      if (policy) {
        const header =
          response.headers.get("content-security-policy") ??
          response.headers.get("content-security-policy-report-only");
        assert.equal(/frame-ancestors ([^;]+)/.exec(header)?.[1], policy, label);
      }
    });
  }
}

test("a board follows HANGAR_SPACE_FRAME_ANCESTORS", async () => {
  await assertFrameOptions([
    ["'none'", BOARD, "DENY", "'none'"],
    ["'self'", BOARD, "SAMEORIGIN", "'self'"],
    [LIST, BOARD, null, LIST],
    [LIST, "/workspace/project", null, LIST],
  ]);
});

test("pages that are not boards may be framed by this instance only, whatever the list", async () => {
  // Their policy's frame-ancestors is 'self' ('none' for 'none'), so the list
  // a board is embedded under never lets another site frame the sign-in page.
  await assertFrameOptions([
    [LIST, "/", "SAMEORIGIN", "'self'"],
    [LIST, "/no/such/page/here", "SAMEORIGIN", "'self'"],
    [LIST, "/accounts/reset-password/", "SAMEORIGIN", "'self'"],
    [LIST, "/accounts/forgot-password", "SAMEORIGIN", "'self'"],
    ["'none'", "/accounts/reset-password/", "DENY", "'none'"],
    [LIST, "/issues/0123456789abcdef0123456789abcdef/extra", "SAMEORIGIN", "'self'"],
    ["https://intranet.example", "/", "SAMEORIGIN", "'self'"],
    ["'self'", "/", "SAMEORIGIN", "'self'"],
    ["'none'", "/", "DENY", "'none'"],
  ]);
});

test("each document sends one policy", async () => {
  await withEnv({ HANGAR_SPACE_FRAME_ANCESTORS: LIST }, async () => {
    for (const path of ["/", BOARD]) {
      // oxlint-disable-next-line no-await-in-loop -- each render reads the variables set for it
      const { response } = await render(path);
      const policies = response.headers.get("content-security-policy").split(/,\s*(?=default-src)/);
      assert.equal(policies.length, 1, path);
      assert.equal(policies[0].match(/frame-ancestors/g).length, 1, path);
    }
  });
});

test("a board that ends in an error boundary is not embeddable", async () => {
  // No route has an action, so a POST is refused with 405 and rendered by the
  // root error boundary through the server entry.
  await withEnv({ HANGAR_SPACE_FRAME_ANCESTORS: LIST }, async () => {
    const { response } = await render(BOARD, { method: "POST", body: new URLSearchParams({ a: "b" }) });
    assert.equal(response.status, 405);
    assertBaseline(response, "POST board");
    assert.match(response.headers.get("content-security-policy"), /frame-ancestors 'self';/);
  });
});

test("under a report-only policy a board keeps SAMEORIGIN unless the list is 'none'", async () => {
  await assertFrameOptions(
    [
      [LIST, BOARD, "SAMEORIGIN", LIST],
      [LIST, "/", "SAMEORIGIN", "'self'"],
      ["'none'", BOARD, "DENY", "'none'"],
    ],
    { HANGAR_CSP_REPORT_ONLY: "true" }
  );
});

test("HANGAR_SPACE_FRAME_ANCESTORS is normalised before it is mapped", async () => {
  await assertFrameOptions([
    ["  'SELF'  ", BOARD, "SAMEORIGIN", "'self'"],
    ["'self'\t 'Self'", BOARD, "SAMEORIGIN", "'self'"],
    [" 'NONE' ", BOARD, "DENY", "'none'"],
    ["'none'  'none'", "/", "DENY", "'none'"],
    ["   ", BOARD, "SAMEORIGIN", "'self'"],
    ["'SELF'   https://intranet.example", BOARD, null, LIST],
    ["'self' HTTPS://Intranet.Example", BOARD, null, LIST],
  ]);
});

// Values that are not a list of 'self', 'none' (alone) or https origins.
const INVALID_FRAME_ANCESTORS = [
  "'self'; script-src *",
  "https://intranet.example;report-uri https://elsewhere.example",
  "https://intranet.example, https://elsewhere.example",
  "'self'\r\nSet-Cookie: injected=1",
  // A NUL cannot reach the environment; a vertical tab is not CSP whitespace.
  "'self' https://intranet.example\u000b",
  "'unsafe-inline'",
  '"self"',
  "http://intranet.example",
  "https://intranet.example/embed",
  "*",
  "'none' https://intranet.example",
];

test("an invalid HANGAR_SPACE_FRAME_ANCESTORS is replaced by 'self' and logged", async () => {
  const warnings = [];
  const warn = console.warn;
  console.warn = (...args) => warnings.push(args.join(" "));
  try {
    for (const ancestors of INVALID_FRAME_ANCESTORS) {
      // oxlint-disable-next-line no-await-in-loop -- each render reads the variables set for it
      await withEnv({ HANGAR_SPACE_FRAME_ANCESTORS: ancestors }, async () => {
        for (const path of [BOARD, "/", `${BOARD}.data`]) {
          // oxlint-disable-next-line no-await-in-loop -- as above
          const { response } = await render(path);
          const label = `${JSON.stringify(ancestors)} ${path}`;
          assert.equal(response.headers.get("x-frame-options"), "SAMEORIGIN", label);
          assert.equal(response.headers.get("set-cookie"), null, label);
          const policy = response.headers.get("content-security-policy");
          if (!path.endsWith(".data")) {
            assert.equal(/frame-ancestors ([^;]+)/.exec(policy)?.[1], "'self'", label);
            assert.doesNotMatch(policy, /intranet|elsewhere|unsafe-inline|script-src \*|injected/, label);
          }
          for (const [name, value] of response.headers) {
            assert.doesNotMatch(value, /[\r\n]/, `${label}: ${name}`);
            assert.ok(!value.includes("\u0000"), `${label}: ${name}`);
          }
        }
      });
    }
  } finally {
    console.warn = warn;
  }
  const logged = warnings.filter((line) => line.includes("HANGAR_SPACE_FRAME_ANCESTORS is invalid"));
  assert.equal(logged.length, INVALID_FRAME_ANCESTORS.length, "one warning per distinct value");
  for (const line of logged) assert.doesNotMatch(line, /[^\x20-\x7e]/, line);
});

test("data requests send SAMEORIGIN, or DENY for 'none', and keep the single-fetch headers", async () => {
  // X-Frame-Options does nothing on a turbo-stream response, so a board's data
  // gets the value of a page that is not a board.
  await assertFrameOptions([
    [LIST, `${BOARD}.data`, "SAMEORIGIN"],
    [LIST, "/workspace/project.data", "SAMEORIGIN"],
    [LIST, "/_root.data", "SAMEORIGIN"],
    [LIST, "/_.data", "SAMEORIGIN"],
    [LIST, "/no/such/page.data", "SAMEORIGIN"],
    ["'self'", `${BOARD}.data`, "SAMEORIGIN"],
    ["'none'", `${BOARD}.data`, "DENY"],
  ]);
  await withEnv({ HANGAR_SPACE_FRAME_ANCESTORS: LIST }, async () => {
    const { response } = await render(`${BOARD}.data`);
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("content-type"), "text/x-script");
    assert.equal(response.headers.get("x-remix-response"), "yes");
    assert.equal(response.headers.get("x-content-type-options"), "nosniff");
    assert.equal(response.headers.get("referrer-policy"), "strict-origin-when-cross-origin");
  });
});

// The files react-router-serve answers from disk never reach entry.server.tsx;
// app/static-file-headers.server.ts adds the two headers that apply to them,
// in the server every deployment runs, without touching the cache headers.
const freePort = () =>
  new Promise((resolve, reject) => {
    const server = createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });

async function withServe(fn) {
  const port = await freePort();
  const serve = spawn(
    process.execPath,
    [
      new URL("node_modules/@react-router/serve/bin.cjs", SPACE).pathname,
      new URL("build/server/index.js", SPACE).pathname,
    ],
    { cwd: new URL(".", SPACE), env: { ...process.env, PORT: String(port), HOST: "127.0.0.1" }, stdio: "pipe" }
  );
  let output = "";
  try {
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error(`react-router-serve did not start: ${output}`)), 30_000);
      const onData = (chunk) => {
        output += chunk;
        if (output.includes("[react-router-serve]")) {
          clearTimeout(timer);
          resolve();
        }
      };
      serve.stdout.on("data", onData);
      serve.stderr.on("data", onData);
      serve.once("exit", (code) => {
        clearTimeout(timer);
        reject(new Error(`react-router-serve exited with ${code}: ${output}`));
      });
    });
    return await fn(`http://127.0.0.1:${port}`, () => output);
  } finally {
    serve.kill("SIGTERM");
  }
}

test("static files from react-router-serve send nosniff and Referrer-Policy, keeping their cache headers", async () => {
  const build = await import(new URL("build/server/index.js", SPACE).href);
  const base = build.basename ?? "/";
  const asset = readdirSync(new URL("build/client/assets/", SPACE)).find((name) => name.endsWith(".js"));
  assert.ok(asset, "the client build has JavaScript assets");
  await withServe(async (origin) => {
    for (const method of ["GET", "HEAD"]) {
      // oxlint-disable-next-line no-await-in-loop -- one server, sequential requests
      const response = await fetch(`${origin}${base}assets/${asset}`, { method });
      assert.equal(response.status, 200, method);
      assert.equal(response.headers.get("x-content-type-options"), "nosniff", method);
      assert.equal(response.headers.get("referrer-policy"), "strict-origin-when-cross-origin", method);
      assert.equal(response.headers.get("cache-control"), "public, max-age=31536000, immutable", method);
      // oxlint-disable-next-line no-await-in-loop -- as above
      await response.arrayBuffer();
    }
    // Other files of the client build, served without the immutable cache.
    const manifest = await fetch(`${origin}${base}site.webmanifest.json`);
    assert.equal(manifest.status, 200);
    assert.equal(manifest.headers.get("x-content-type-options"), "nosniff");
    assert.equal(manifest.headers.get("referrer-policy"), "strict-origin-when-cross-origin");
    assert.equal(manifest.headers.get("cache-control"), "public, max-age=0");
    await manifest.arrayBuffer();
    // Pages and data still get each header once, from the entry.
    for (const path of ["", "issues/0123456789abcdef0123456789abcdef", "no/such/page", "assets/missing.js"]) {
      // oxlint-disable-next-line no-await-in-loop -- as above
      const page = await fetch(`${origin}${base}${path}`);
      assert.equal(page.headers.get("x-content-type-options"), "nosniff", path);
      assert.equal(page.headers.get("referrer-policy"), "strict-origin-when-cross-origin", path);
      assert.ok(page.headers.get("content-security-policy"), path);
      // oxlint-disable-next-line no-await-in-loop -- as above
      await page.arrayBuffer();
    }
  });
});

test("providers.tsx hands the request's nonce to Base UI through CSPProvider", () => {
  const source = readFileSync(new URL("app/providers.tsx", SPACE), "utf8");
  assert.match(source, /import \{ CSPProvider \} from "@makeplane\/propel\/components\/csp-provider";/);
  assert.match(source, /const nonce = useContext\(UNSAFE_FrameworkContext\)\?\.nonce;/);
  assert.match(source, /<CSPProvider nonce=\{nonce\}>/);
});

test("Base UI's PrehydrationScript takes its nonce from Propel's CSPProvider", async () => {
  // Propel's own Tabs, so the indicator and the provider share Propel's single
  // @base-ui/react copy, as they do in the app. No Propel or blocks component
  // passes renderBeforeHydration today; the indicator is told to here so the
  // script is rendered at all.
  const { createElement: h } = await import("react");
  const { renderToString } = await import("react-dom/server");
  const { CSPProvider } = await import("@makeplane/propel/components/csp-provider");
  const { Tab, Tabs, TabsIndicator, TabsList } = await import("@makeplane/propel/components/tabs");
  const tabs = h(
    Tabs,
    { defaultValue: "a" },
    h(TabsList, null, h(Tab, { value: "a", label: "A" }), h(TabsIndicator, { renderBeforeHydration: true }))
  );
  const html = renderToString(h(CSPProvider, { nonce: "request-nonce" }, tabs));
  const scripts = [...html.matchAll(/<script\b[^>]*>/gi)].map(([tag]) => tag);
  assert.ok(scripts.length > 0, "the indicator renders its prehydration script on the server");
  for (const tag of scripts) assert.equal(attribute(tag, "nonce"), "request-nonce", tag);
});

test("react-router-serve's access log carries no query and no reset link", async () => {
  // morgan("tiny") prints `:method :url`; app/access-log-redaction.server.ts
  // cuts the URL to its path once the response has finished.
  const build = await import(new URL("build/server/index.js", SPACE).href);
  const base = build.basename ?? "/";
  const token = "cz1k2a-4b3c1f0e9d8c7b6a5f4e";
  await withServe(async (origin, output) => {
    const page = await fetch(`${origin}${base}accounts/reset-password/?uidb64=MQ&token=${token}&email=a%40example.com`);
    assert.equal(page.status, 200);
    await page.arrayBuffer();
    const signIn = await fetch(`${origin}${base}?next_path=%2Fissues%2Fsecret-anchor`);
    await signIn.arrayBuffer();
    // morgan writes its line just after the response; wait for both lines.
    const deadline = Date.now() + 10_000;
    const logged = (line) => output().includes(line);
    while (!(logged(`GET ${base}accounts/reset-password/ 200`) && logged(`GET ${base} 200`))) {
      assert.ok(Date.now() < deadline, `no access log lines in: ${output()}`);
      // oxlint-disable-next-line no-await-in-loop -- polling the child's output
      await new Promise((resolve) => setImmediate(resolve));
    }
    assert.ok(!output().includes(token), output());
    assert.ok(!output().includes("uidb64"), output());
    assert.ok(!output().includes("secret-anchor"), output());
    assert.ok(!output().includes("?"), output());
  });
});

test("react-router-serve's access log carries no reset link for a request the client aborts", async () => {
  // A request that ends with the connection, before the response finishes,
  // is logged on the socket's close; morgan prints `-` for its status.
  const { connect } = await import("node:net");
  const build = await import(new URL("build/server/index.js", SPACE).href);
  const base = build.basename ?? "/";
  await withServe(async (origin, output) => {
    const { hostname, port } = new URL(origin);
    const tokens = [];
    const abortedLine = new RegExp(`GET ${base}accounts/reset-password/ - `);
    // The abort races the render; repeat until one request ended unanswered.
    for (let attempt = 0; attempt < 20 && !abortedLine.test(output()); attempt++) {
      const token = `cz1k2a-abort${attempt}f0e9d8c7b6a5f4e`;
      tokens.push(token);
      // oxlint-disable-next-line no-await-in-loop -- one aborted request at a time
      await new Promise((resolve, reject) => {
        const socket = connect(Number(port), hostname, () => {
          socket.write(
            `GET ${base}accounts/reset-password/?uidb64=MQ&token=${token} HTTP/1.1\r\nHost: ${hostname}\r\n\r\n`,
            () => {
              socket.resetAndDestroy();
              resolve();
            }
          );
        });
        socket.once("error", reject);
      });
      const deadline = Date.now() + 3_000;
      while (
        !output().includes(`token=${token}`) &&
        output().split(`${base}accounts/reset-password/`).length - 1 <= attempt
      ) {
        if (Date.now() > deadline) break;
        // oxlint-disable-next-line no-await-in-loop -- polling the child's output
        await new Promise((resolve) => setTimeout(resolve, 20));
      }
    }
    assert.match(output(), abortedLine, `no aborted request was logged: ${output()}`);
    for (const token of tokens) assert.ok(!output().includes(token), output());
    assert.ok(!output().includes("uidb64"), output());
  });
});
