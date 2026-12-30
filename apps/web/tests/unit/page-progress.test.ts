import { expect, it } from "vitest";

import { opensPage } from "@/components/PageProgress";

const here = {
  href: "https://s.example/jobs?q=a",
  origin: "https://s.example",
  pathname: "/jobs",
  search: "?q=a",
} as Location;

function press(attributes: Record<string, string> | null, more: Partial<MouseEvent> = {}) {
  const link = attributes && {
    href: new URL(attributes.href!, here.href).href,
    target: attributes.target ?? "",
    hasAttribute: (name: string) => name in attributes,
  };
  return {
    button: 0,
    defaultPrevented: false,
    target: { closest: () => link },
    ...more,
  } as unknown as MouseEvent;
}

it("a link to another page of SCREED shows progress", () => {
  expect(opensPage(press({ href: "/saved" }), here)).toBe(true);
  expect(opensPage(press({ href: "/jobs?q=b" }), here)).toBe(true);
});

it("nothing else does", () => {
  expect(opensPage(press(null), here)).toBe(false);
  expect(opensPage(press({ href: "/jobs?q=a#main" }), here)).toBe(false); // on this page
  expect(opensPage(press({ href: "https://other.example/" }), here)).toBe(false);
  expect(opensPage(press({ href: "mailto:a@example.com" }), here)).toBe(false);
  expect(opensPage(press({ href: "/saved", target: "_blank" }), here)).toBe(false);
  expect(opensPage(press({ href: "/file.pdf", download: "" }), here)).toBe(false);
  expect(opensPage(press({ href: "/saved" }, { ctrlKey: true }), here)).toBe(false);
  expect(opensPage(press({ href: "/saved" }, { button: 1 }), here)).toBe(false);
});
