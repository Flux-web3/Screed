// Fails when the committed generated API types differ from a fresh generation.
import { readFileSync, rmSync } from "node:fs";

const [committed, fresh] = process.argv.slice(2);
const same = readFileSync(committed, "utf8") === readFileSync(fresh, "utf8");
rmSync(fresh, { force: true });
if (!same) {
  console.error(`${committed} is stale: run "npm run api:types" after updating openapi.json`);
  process.exit(1);
}
console.log(`${committed} matches openapi.json`);
