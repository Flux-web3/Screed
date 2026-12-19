/**
 * Runs once when the Next.js server starts. A production server refuses to
 * start with unsafe configuration instead of silently using local defaults.
 */
import { productionConfigProblems } from "./lib/config";

export function register(): void {
  if (process.env.NEXT_RUNTIME !== "nodejs") return;
  const problems = productionConfigProblems(process.env);
  if (problems.length) {
    throw new Error(`Refusing to start: unsafe production configuration: ${problems.join("; ")}`);
  }
}
