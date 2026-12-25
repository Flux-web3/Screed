/**
 * Reads the text in a screenshot on the visitor's own device. The recogniser and its
 * English data are served by this site (scripts/copy-ocr.mjs) and loaded only when a
 * picture is chosen; the picture itself is never sent anywhere.
 */
export const PICTURE_TYPES = ["image/png", "image/jpeg", "image/webp"];
export const MAX_PICTURE = 10 * 1024 * 1024;

export async function readPicture(
  file: Blob,
  onProgress: (percent: number) => void = () => {},
): Promise<string> {
  const { createWorker } = await import("tesseract.js");
  const worker = await createWorker("eng", 1, {
    workerPath: "/ocr/worker.min.js",
    corePath: "/ocr",
    langPath: "/ocr",
    workerBlobURL: false,
    cacheMethod: "none",
    logger: ({ status, progress }) => {
      if (status === "recognizing text") onProgress(Math.round(progress * 100));
    },
  });
  try {
    return (await worker.recognize(file)).data.text.trim();
  } finally {
    await worker.terminate();
  }
}
