/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { channel } from "node:diagnostics_channel";
import { afterAll, describe, expect, it, vi } from "vitest";
import {
  createStaticFileHeadersListener,
  installStaticFileHeaders,
  isStaticFileRequest,
  listStaticFiles,
} from "./static-file-headers.server";

const directory = mkdtempSync(join(tmpdir(), "space-static-"));
mkdirSync(join(directory, "assets"));
mkdirSync(join(directory, "favicon"));
writeFileSync(join(directory, "assets", "entry.client-abc.js"), "");
writeFileSync(join(directory, "favicon", "icon 1.png"), "");
writeFileSync(join(directory, "site.webmanifest.json"), "");

afterAll(() => rmSync(directory, { recursive: true, force: true }));

describe("listStaticFiles", () => {
  it("lists every file as a URL path relative to the client build", () => {
    expect(listStaticFiles(directory)).toEqual(
      new Set(["assets/entry.client-abc.js", "favicon/icon 1.png", "site.webmanifest.json"])
    );
  });

  it("is empty without a client build", () => {
    expect(listStaticFiles(join(directory, "missing")).size).toBe(0);
  });
});

describe("isStaticFileRequest", () => {
  const files = listStaticFiles(directory);

  it.each([
    ["GET", "/spaces/assets/entry.client-abc.js"],
    ["HEAD", "/spaces/assets/entry.client-abc.js?v=1"],
    ["GET", "/spaces/favicon/icon%201.png"],
    ["GET", "/spaces/site.webmanifest.json#x"],
  ])("%s %s is a static file", (method, url) => {
    expect(isStaticFileRequest(method, url, "/spaces/", files)).toBe(true);
  });

  it.each([
    // Reaches the request handler, which sets the headers itself.
    ["GET", "/spaces/"],
    ["GET", "/spaces/issues/0123456789abcdef"],
    ["GET", "/spaces/issues/0123456789abcdef.data"],
    ["GET", "/spaces/assets/missing.js"],
    ["POST", "/spaces/assets/entry.client-abc.js"],
    ["GET", "/assets/entry.client-abc.js"],
    ["GET", "/spaces/%E0%A4%A"],
    ["GET", undefined],
  ])("%s %s is not", (method, url) => {
    expect(isStaticFileRequest(method, url, "/spaces/", files)).toBe(false);
  });
});

const headerRecorder = () => {
  const headers = new Map<string, string>();
  return {
    headers,
    response: {
      hasHeader: (name: string) => headers.has(name),
      setHeader: (name: string, value: string) => headers.set(name, value),
    },
  };
};

describe("createStaticFileHeadersListener", () => {
  const files = listStaticFiles(directory);

  it("sets both headers on a static file and leaves other requests alone", () => {
    const listener = createStaticFileHeadersListener("/spaces/", files);
    const asset = headerRecorder();
    listener({ request: { method: "GET", url: "/spaces/assets/entry.client-abc.js" }, response: asset.response });
    expect(Object.fromEntries(asset.headers)).toEqual({
      "X-Content-Type-Options": "nosniff",
      "Referrer-Policy": "strict-origin-when-cross-origin",
    });
    const page = headerRecorder();
    listener({ request: { method: "GET", url: "/spaces/" }, response: page.response });
    expect(page.headers.size).toBe(0);
  });

  it("never throws, skips the headers and logs the first error only", () => {
    const log = vi.fn();
    const listener = createStaticFileHeadersListener("/spaces/", files, log);
    const throwing = {
      request: { method: "GET", url: "/spaces/assets/entry.client-abc.js" },
      response: {
        hasHeader: () => false,
        setHeader: () => {
          throw new Error("headers already sent");
        },
      },
    };
    expect(() => listener(throwing)).not.toThrow();
    expect(() => listener(throwing)).not.toThrow();
    expect(() => listener(undefined)).not.toThrow();
    expect(() =>
      listener({
        get request() {
          throw new Error("no request");
        },
      })
    ).not.toThrow();
    expect(log).toHaveBeenCalledTimes(1);
    expect(log.mock.calls[0][0]).toContain("headers already sent");
  });

  it("does not throw when its logger throws", () => {
    const listener = createStaticFileHeadersListener("/spaces/", files, () => {
      throw new Error("log failed");
    });
    expect(() => listener(undefined)).not.toThrow();
  });
});

describe("installStaticFileHeaders", () => {
  it("survives a throwing request on the real channel without an uncaught exception", async () => {
    const uncaught = vi.fn();
    process.on("uncaughtException", uncaught);
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      expect(installStaticFileHeaders(directory, "/channel-test/")).toBe(true);
      channel("http.server.request.start").publish({
        request: { method: "GET", url: "/channel-test/site.webmanifest.json" },
        response: {
          hasHeader: () => {
            throw new Error("broken response");
          },
        },
      });
      // Node reports a subscriber's exception on the next tick.
      await new Promise((resolve) => setImmediate(resolve));
      expect(uncaught).not.toHaveBeenCalled();
      expect(error).toHaveBeenCalledTimes(1);
    } finally {
      process.off("uncaughtException", uncaught);
      error.mockRestore();
    }
  });
});
