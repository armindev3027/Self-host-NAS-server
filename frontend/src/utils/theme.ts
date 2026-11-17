import { useEffect, useState } from "react";
import type { ThemeMode } from "../api/types";

const THEME_EVENT = "shnas-theme-change";

export function readStoredTheme(fallback: ThemeMode = "system"): ThemeMode {
  try {
    const saved = localStorage.getItem("color-scheme");
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    /* ignore */
  }
  return fallback;
}

export function applyMetaTheme(mode: ThemeMode, persist = true): void {
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (meta) {
    meta.setAttribute("content", mode === "system" ? "light dark" : mode);
  }
  if (!persist) return;
  try {
    if (mode === "system") localStorage.removeItem("color-scheme");
    else localStorage.setItem("color-scheme", mode);
  } catch {
    /* ignore */
  }
}

export function applyDefaultServerTheme(serverTheme?: ThemeMode): void {
  try {
    if (localStorage.getItem("color-scheme")) return;
  } catch {
    /* ignore */
  }
  if (serverTheme === "light" || serverTheme === "dark") {
    applyMetaTheme(serverTheme, false);
    window.dispatchEvent(new CustomEvent(THEME_EVENT, { detail: serverTheme }));
  }
}

export function useThemeMode() {
  const [theme, setTheme] = useState<ThemeMode>(() => {
    const metaContent = document.querySelector('meta[name="color-scheme"]')?.getAttribute("content");
    if (metaContent === "light" || metaContent === "dark") return metaContent;
    return readStoredTheme("system");
  });

  useEffect(() => {
    const onCustom = (e: Event) => {
      const detail = (e as CustomEvent<ThemeMode>).detail;
      if (detail) setTheme(detail);
    };
    const onStorage = (e: StorageEvent) => {
      if (e.key === "color-scheme") {
        const next: ThemeMode = e.newValue === "light" || e.newValue === "dark" ? e.newValue : "system";
        setTheme(next);
        applyMetaTheme(next, false);
      }
    };
    window.addEventListener(THEME_EVENT, onCustom);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener(THEME_EVENT, onCustom);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  const systemDark = typeof window !== "undefined" && window.matchMedia("(prefers-color-scheme: dark)").matches;
  const isDarkNow = theme === "dark" || (theme === "system" && systemDark);

  const toggleTheme = () => {
    const target: ThemeMode = isDarkNow ? "light" : "dark";
    const matchesSystem = (target === "dark") === systemDark;
    const next: ThemeMode = matchesSystem ? "system" : target;
    setTheme(next);
    applyMetaTheme(next, true);
    window.dispatchEvent(new CustomEvent(THEME_EVENT, { detail: next }));
  };

  return { theme, isDarkNow, toggleTheme };
}
