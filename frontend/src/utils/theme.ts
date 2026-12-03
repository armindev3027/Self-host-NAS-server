import { useEffect, useState } from "react";
import type { AccentColor, ThemeMode } from "../api/types";

const THEME_EVENT = "shnas-theme-change";
const ACCENT_EVENT = "shnas-accent-change";
const ACCENT_LIST: AccentColor[] = ["blue", "red", "emerald", "violet", "amber", "rose"];

export function isValidAccent(val: unknown): val is AccentColor {
  return typeof val === "string" && (ACCENT_LIST as string[]).includes(val);
}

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
  if (mode === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = mode;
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

export function readStoredAccent(fallback: AccentColor = "blue"): AccentColor {
  try {
    const saved = localStorage.getItem("shnas_accent");
    if (isValidAccent(saved)) return saved;
  } catch {
    /* ignore */
  }
  return fallback;
}

export function applyAccentColor(accent: AccentColor, persist = true): void {
  document.documentElement.dataset.accent = accent;
  if (!persist) return;
  try {
    localStorage.setItem("shnas_accent", accent);
  } catch {
    /* ignore */
  }
}

export function applyDefaultServerAccent(serverAccent?: AccentColor): void {
  try {
    if (localStorage.getItem("shnas_accent")) return;
  } catch {
    /* ignore */
  }
  if (isValidAccent(serverAccent)) {
    applyAccentColor(serverAccent, false);
    window.dispatchEvent(new CustomEvent(ACCENT_EVENT, { detail: serverAccent }));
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

  const setThemeMode = (next: ThemeMode) => {
    setTheme(next);
    applyMetaTheme(next, true);
    window.dispatchEvent(new CustomEvent(THEME_EVENT, { detail: next }));
  };

  return { theme, isDarkNow, toggleTheme, setThemeMode };
}

export function useAccentColor() {
  const [accent, setAccentState] = useState<AccentColor>(() => {
    const initial = readStoredAccent("blue");
    if (typeof document !== "undefined") {
      document.documentElement.dataset.accent = initial;
    }
    return initial;
  });

  useEffect(() => {
    applyAccentColor(accent, false);
  }, [accent]);

  useEffect(() => {
    const onCustom = (e: Event) => {
      const detail = (e as CustomEvent<AccentColor>).detail;
      if (isValidAccent(detail)) setAccentState(detail);
    };
    const onStorage = (e: StorageEvent) => {
      if (e.key === "shnas_accent" && isValidAccent(e.newValue)) {
        setAccentState(e.newValue);
        applyAccentColor(e.newValue, false);
      }
    };
    window.addEventListener(ACCENT_EVENT, onCustom);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener(ACCENT_EVENT, onCustom);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  const setAccent = (next: AccentColor) => {
    setAccentState(next);
    applyAccentColor(next, true);
    window.dispatchEvent(new CustomEvent(ACCENT_EVENT, { detail: next }));
  };

  return { accent, setAccent };
}
