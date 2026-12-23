"use client";

import { useSyncExternalStore } from "react";

import { THEME_COOKIE, parseTheme, type Theme } from "@/lib/theme";

import { Icon } from "./Icon";

const OPTIONS = [
  { value: "system", label: "Match device theme", icon: "system" },
  { value: "light", label: "Light theme", icon: "sun" },
  { value: "dark", label: "Dark theme", icon: "moon" },
] as const;

const CHANGED = "screed:theme";
const subscribe = (onChange: () => void) => {
  window.addEventListener(CHANGED, onChange);
  return () => window.removeEventListener(CHANGED, onChange);
};
const current = () => parseTheme(document.documentElement.dataset.theme);

/** Applies at once, and is remembered so the next page is served in the same theme. */
function applyTheme(value: Theme) {
  const root = document.documentElement;
  if (value === "system") delete root.dataset.theme;
  else root.dataset.theme = value;
  const age = value === "system" ? 0 : 31_536_000;
  document.cookie = `${THEME_COOKIE}=${value}; Path=/; Max-Age=${age}; SameSite=Lax`;
  window.dispatchEvent(new Event(CHANGED));
}

/** The page itself holds the choice, so two switches on one screen always agree. */
export function ThemeToggle({ initial }: { initial: Theme }) {
  const theme = useSyncExternalStore(subscribe, current, () => initial);
  return (
    <div className="theme-toggle" role="group" aria-label="Theme">
      {OPTIONS.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={theme === option.value}
          aria-label={option.label}
          title={option.label}
          onClick={() => applyTheme(option.value)}
        >
          <Icon name={option.icon} small />
        </button>
      ))}
    </div>
  );
}
