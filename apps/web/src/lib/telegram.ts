/**
 * Telegram Mini App helpers (browser side). The Mini App is a mode of the
 * same site: the Telegram script is loaded only on /miniapp entry, and the
 * site works normally without it. Only the raw signed `initData` string is
 * ever sent to the server — never `initDataUnsafe`.
 */

export type ThemeParams = Partial<
  Record<
    | "bg_color"
    | "text_color"
    | "hint_color"
    | "link_color"
    | "button_color"
    | "button_text_color"
    | "secondary_bg_color"
    | "section_bg_color",
    string
  >
>;

type TelegramButton = {
  show: () => void;
  hide: () => void;
  onClick: (handler: () => void) => void;
  offClick: (handler: () => void) => void;
};

export type TelegramWebApp = {
  initData: string;
  initDataUnsafe?: { start_param?: string };
  colorScheme?: "light" | "dark";
  themeParams?: ThemeParams;
  isExpanded?: boolean;
  viewportStableHeight?: number;
  ready: () => void;
  expand?: () => void;
  close?: () => void;
  setHeaderColor?: (color: string) => void;
  setBackgroundColor?: (color: string) => void;
  setBottomBarColor?: (color: string) => void;
  HapticFeedback?: {
    selectionChanged?: () => void;
    notificationOccurred?: (type: "success" | "warning" | "error") => void;
  };
  openLink?: (url: string) => void;
  openTelegramLink?: (url: string) => void;
  onEvent?: (event: string, handler: () => void) => void;
  offEvent?: (event: string, handler: () => void) => void;
  BackButton?: TelegramButton;
  SettingsButton?: TelegramButton;
  MainButton?: Pick<TelegramButton, "onClick" | "offClick"> & {
    setParams?: (params: { text?: string; is_active?: boolean; is_visible?: boolean }) => void;
  };
  enableClosingConfirmation?: () => void;
  disableClosingConfirmation?: () => void;
};

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebApp };
  }
}

export const TELEGRAM_SCRIPT = "https://telegram.org/js/telegram-web-app.js";
export const MINIAPP_FLAG = "screed:miniapp";
/** Sent on `window` once Mini App mode is on. */
export const MINIAPP_READY = "screed:miniapp-ready";

/** The WebApp object when running inside Telegram with signed init data. */
export function telegramWebApp(): TelegramWebApp | null {
  if (typeof window === "undefined") return null;
  const app = window.Telegram?.WebApp;
  return app && typeof app.initData === "string" && app.initData.length > 0 ? app : null;
}

/** A light tap on the phone when something succeeds or fails. Does nothing on the website. */
export function haptic(kind: "select" | "success" | "error"): void {
  const feedback = telegramWebApp()?.HapticFeedback;
  if (kind === "select") feedback?.selectionChanged?.();
  else feedback?.notificationOccurred?.(kind);
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * Map a Mini App deep-link `start_param` (t.me/<bot>/<app>?startapp=...) to a
 * site route. Telegram allows [A-Za-z0-9_-] only, so a job id is sent as
 * `job_<uuid>` with dashes intact. Unknown values open the dashboard.
 */
export function routeForStartParam(param: string | null | undefined): string {
  if (!param) return "/dashboard";
  if (param.startsWith("prep_")) {
    const id = param.slice(5);
    return UUID.test(id) ? `/prep/${id.toLowerCase()}` : "/prep";
  }
  if (param.startsWith("doc_")) {
    const id = param.slice(4);
    return UUID.test(id) ? `/documents/${id.toLowerCase()}` : "/documents";
  }
  if (param.startsWith("app_")) {
    const id = param.slice(4);
    return UUID.test(id) ? `/applications/${id.toLowerCase()}` : "/applications";
  }
  if (param.startsWith("capture_")) {
    const id = param.slice(8);
    return UUID.test(id) ? `/applications/capture/${id.toLowerCase()}` : "/applications/new";
  }
  if (param.startsWith("job_")) {
    const id = param.slice(4);
    return UUID.test(id) ? `/jobs/${id.toLowerCase()}` : "/dashboard";
  }
  const routes: Record<string, string> = {
    dashboard: "/dashboard",
    matches: "/matches",
    onboarding: "/onboarding",
    jobs: "/jobs",
    saved: "/saved",
    applications: "/applications",
    new_application: "/applications/new",
    capture: "/applications/new",
    calendar: "/applications/calendar",
    interviews: "/applications",
    offers: "/applications/offers",
    profile: "/profile",
    resume: "/profile/resume",
    insights: "/profile/insights",
    prep: "/prep",
    practice: "/prep/practice",
    documents: "/documents",
    alerts: "/notifications",
    preferences: "/preferences",
    telegram: "/telegram",
  };
  return routes[param] ?? "/dashboard";
}

const HEX = /^#(?:[0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$/i;

function luminance(hex: string): number {
  let digits = hex.slice(1);
  if (digits.length === 3) digits = [...digits].map((d) => d + d).join("");
  const channel = (i: number) => {
    const c = parseInt(digits.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(0) + 0.7152 * channel(2) + 0.0722 * channel(4);
}

/** WCAG contrast ratio between two #rgb / #rrggbb colours. */
export function contrastRatio(a: string, b: string): number {
  const [x, y] = [luminance(a), luminance(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}

const AA = 4.5;

/**
 * Apply Telegram theme colours as CSS variables on <html>. Colours are used
 * only when well-formed, and a foreground colour is used only when it keeps
 * WCAG AA contrast (4.5:1) with the background it is drawn on; otherwise
 * SCREED's own accessible colour for that scheme is kept.
 */
export function applyTheme(app: TelegramWebApp, root: HTMLElement): void {
  const theme = app.themeParams ?? {};
  const ok = (value: string | undefined): value is string => Boolean(value && HEX.test(value));
  const set = (name: string, value: string | undefined) => {
    if (ok(value)) root.style.setProperty(name, value);
    else root.style.removeProperty(name);
  };
  // Newer clients say how Telegram's own settings look: sections in one colour on a
  // page in another. Older ones only give a page colour and a secondary one.
  const grouped =
    ok(theme.section_bg_color) &&
    ok(theme.secondary_bg_color) &&
    theme.section_bg_color !== theme.secondary_bg_color;
  const pick = (value: string | undefined) => (ok(value) ? value : undefined);
  const bg = pick(grouped ? theme.secondary_bg_color : theme.bg_color);
  const surface = pick(grouped ? theme.section_bg_color : theme.secondary_bg_color);
  // Text is drawn on both the page and its panels, so it must be readable on each.
  const readable = (fg: string | undefined) =>
    ok(fg) && [bg, surface].every((b) => !b || contrastRatio(fg, b) >= AA) ? fg : undefined;

  set("--tg-bg", bg);
  set("--tg-surface", surface);
  set("--tg-text", readable(theme.text_color));
  set("--tg-hint", readable(theme.hint_color));
  set("--tg-link", readable(theme.link_color));
  const buttonOk =
    ok(theme.button_color) &&
    ok(theme.button_text_color) &&
    contrastRatio(theme.button_color, theme.button_text_color) >= AA;
  set("--tg-button", buttonOk ? theme.button_color : undefined);
  set("--tg-button-text", buttonOk ? theme.button_text_color : undefined);
  // Telegram's own header and bottom bar continue the page's colours.
  if (bg) {
    app.setHeaderColor?.(bg);
    app.setBackgroundColor?.(bg);
  }
  if (surface) app.setBottomBarColor?.(surface);
  if (grouped) root.dataset.tgGrouped = "true";
  else delete root.dataset.tgGrouped;
  root.dataset.colorScheme = app.colorScheme === "dark" ? "dark" : "light";
}
