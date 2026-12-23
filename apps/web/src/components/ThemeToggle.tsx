"use client";

import { useState } from "react";

import { THEME_COOKIE, type Theme } from "@/lib/theme";

import { Icon } from "./Icon";

const OPTIONS = [
  { value: "system", label: "Match device theme", icon: "system" },
  { value: "light", label: "Light theme", icon: "sun" },
  { value: "dark", label: "Dark theme", icon: "moon" },
] as const;

/** Applies at once, and is remembered so the next page is served in the same theme. */
function applyTheme(value: Theme) {
  const root = document.documentElement;
  if (value === "system") delete root.dataset.theme;
  else root.dataset.theme = value;
  const age = value === "system" ? 0 : 31_536_000;
  document.cookie = `${THEME_COOKIE}=${value}; Path=/; Max-Age=${age}; SameSite=Lax`;
}

export function ThemeToggle({ initial }: { initial: Theme }) {
  const [theme, setTheme] = useState<Theme>(initial);
  return (
    <div className="theme-toggle" role="group" aria-label="Theme">
      {OPTIONS.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={theme === option.value}
          aria-label={option.label}
          title={option.label}
          onClick={() => {
            setTheme(option.value);
            applyTheme(option.value);
          }}
        >
          <Icon name={option.icon} small />
        </button>
      ))}
    </div>
  );
}
