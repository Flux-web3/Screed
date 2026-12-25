/**
 * Puts the text recognition used for screenshots under /ocr, from the installed npm
 * packages, so a picture is read on the visitor's own device and nothing is fetched
 * from another site. Runs before `next dev` and `next build`; the output is not committed.
 */
import { copyFileSync, mkdirSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const target = join(dirname(fileURLToPath(import.meta.url)), "..", "public", "ocr");
const core = dirname(require.resolve("tesseract.js-core/package.json"));
const library = dirname(require.resolve("tesseract.js/package.json"));
const english = dirname(require.resolve("@tesseract.js-data/eng/package.json"));

rmSync(target, { recursive: true, force: true });
mkdirSync(target, { recursive: true });
copyFileSync(join(library, "dist", "worker.min.js"), join(target, "worker.min.js"));
// The worker picks one of these by what the browser supports.
for (const variant of ["", "-simd", "-relaxedsimd"]) {
  const file = `tesseract-core${variant}-lstm.wasm.js`;
  copyFileSync(join(core, file), join(target, file));
}
const data = "eng.traineddata.gz";
copyFileSync(join(english, "4.0.0_best_int", data), join(target, data));
