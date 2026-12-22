/**
 * Copyright (c) 2026-present Maciej Szymczak and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { describe, expect, it } from "vitest";

import { convertHTMLToMarkdown } from "./root";

const metaData = { file_assets: [], user_mentions: [] };

describe("convertHTMLToMarkdown", () => {
  it("converts a description with a title, marks and a task list", () => {
    const markdown = convertHTMLToMarkdown({
      name: "Plan <draft>",
      description_html:
        '<p>Hello <strong>world</strong></p><ul data-type="taskList"><li data-type="taskItem" data-checked="true"><label><input type="checkbox" checked><span></span></label><div><p>Done</p></div></li></ul>',
      metaData,
    });

    expect(markdown).toContain("# Plan <draft>");
    expect(markdown).toContain("Hello **world**");
    expect(markdown).toContain("* [x]");
    expect(markdown).toContain("Done");
  });

  it("parses lone and reversed surrogates in text and attributes", () => {
    const lone = "\uD800 a \uDC00 b \uDBFF\uD800";
    const description_html = `<p title="${lone.repeat(2_000)}">${lone.repeat(2_000)}</p><p>after</p>`;

    const started = performance.now();
    const markdown = convertHTMLToMarkdown({ description_html, metaData });

    expect(performance.now() - started).toBeLessThan(5_000);
    expect(markdown).toContain(" a ");
    expect(markdown).toContain("after");
  });
});
