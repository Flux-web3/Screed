import { describe, expect, it } from "vitest";

import type { DocContent } from "@/lib/api/types";
import { downloadHref, lineOrigin, move, toInput } from "@/lib/documents";
import { routeForStartParam } from "@/lib/telegram";

const src = { kind: "experience", id: "e1", field: "achievements" };

describe("document helpers", () => {
  it("names where every line came from", () => {
    const base = { text: "Built X", original: "Built X", placeholder: false };
    expect(lineOrigin({ ...base, source: src }).label).toBe("From your experience");
    expect(lineOrigin({ ...base, source: src, text: "Built X fast" }).label).toBe(
      "From your experience, edited by you",
    );
    expect(lineOrigin({ ...base, source: null, original: null }).label).toBe("Supplied by you");
    expect(lineOrigin({ ...base, source: src, placeholder: true }).tone).toBe("warn");
  });

  it("moves items within bounds only", () => {
    expect(move(["a", "b", "c"], 2, -1)).toEqual(["a", "c", "b"]);
    const items = ["a", "b"];
    expect(move(items, 0, -1)).toBe(items);
    expect(move(items, 1, 1)).toBe(items);
  });

  it("sends only editable fields, never sources or originals", () => {
    const content = {
      kind: "resume",
      header: { name: "Ada", headline: null, links: [] },
      sections: [
        {
          key: "experience",
          title: "Experience",
          included: true,
          entries: [
            {
              id: "en1",
              heading: "Engineer",
              meta: null,
              source: src,
              included: true,
              lines: [
                {
                  id: "l1",
                  text: "Built X",
                  source: src,
                  original: "Built X",
                  included: false,
                  placeholder: false,
                },
              ],
            },
          ],
        },
      ],
    } as unknown as DocContent;
    const body = toInput(content);
    expect(body.sections[0]!.entries[0]!.lines[0]).toEqual({
      id: "l1",
      text: "Built X",
      included: false,
    });
    expect(JSON.stringify(body)).not.toContain("achievements");
  });

  it("builds the download path through the proxy", () => {
    expect(downloadHref("d", "v", "docx")).toBe(
      "/api/proxy/me/documents/d/versions/v/export?format=docx",
    );
  });
});

describe("Mini App start parameters for documents", () => {
  const id = "00000000-0000-4000-9a00-000000000001";
  it("routes a document and the list", () => {
    expect(routeForStartParam(`doc_${id}`)).toBe(`/documents/${id}`);
    expect(routeForStartParam("documents")).toBe("/documents");
    expect(routeForStartParam("doc_not-a-uuid")).not.toBe("/documents/not-a-uuid");
  });
});
