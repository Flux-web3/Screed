import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { expect, it } from "vitest";

/** A job SCREED just found can have been published weeks ago, or state no date (D-174). */
const CLAIM =
  /\b(new|newest|latest|fresh)( matching)? (jobs?|match(es)?|adverts?|listings?)\b|\bnewly (posted|published)\b/i;
/** Really ordered by the date of publication, undated jobs last. */
const TRUE_CLAIMS = ["Latest jobs"];

const files = readdirSync("src", { recursive: true, encoding: "utf8" })
  .filter((name) => /\.tsx?$/.test(name) && !name.endsWith("schema.ts"))
  .map((name) => join("src", name));

it("never calls a job new because it was only just found", () => {
  const said = files.flatMap((file) =>
    readFileSync(file, "utf8")
      .replace(/\/\*[\s\S]*?\*\/|(^|\s)\/\/.*$/gm, " ")
      .split("\n")
      .map((line) => line.trim())
      .filter((line) => CLAIM.test(line) && !TRUE_CLAIMS.includes(line))
      .map((line) => `${file}: ${line}`),
  );
  expect(files.length).toBeGreaterThan(100);
  expect(said).toEqual([]);
});
