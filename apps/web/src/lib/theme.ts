/** The visitor's theme choice. Kept in a cookie so the server renders it without a flash. */
export const THEME_COOKIE = "screed_theme";
export type Theme = "system" | "light" | "dark";

export function parseTheme(value: string | undefined): Theme {
  return value === "light" || value === "dark" ? value : "system";
}
