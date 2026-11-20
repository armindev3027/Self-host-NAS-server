import type { AccentColor } from "../api/types";
import { useI18n } from "../i18n";

export const ACCENT_SWATCHES: { key: AccentColor; color: string; fa: string; en: string }[] = [
  { key: "blue", color: "#0a84ff", fa: "آبی کلاسیک", en: "Cobalt Blue" },
  { key: "red", color: "#e11d48", fa: "قرمز یاقوتی", en: "Crimson Red" },
  { key: "emerald", color: "#059669", fa: "سبز زمردی", en: "Emerald" },
  { key: "violet", color: "#7c3aed", fa: "بنفش کهکشانی", en: "Violet" },
  { key: "amber", color: "#d97706", fa: "نارنجی کهربایی", en: "Amber" },
  { key: "rose", color: "#db2777", fa: "رزگلد", en: "Rose" },
];

export function AccentPicker({
  value,
  onChange,
}: {
  value: AccentColor;
  onChange: (next: AccentColor) => void;
}) {
  const { lang } = useI18n();
  return (
    <div className="swatch-grid" role="group" aria-label={lang === "fa" ? "رنگ‌بندی پنل" : "Accent Color"}>
      {ACCENT_SWATCHES.map((sw) => (
        <button
          key={sw.key}
          type="button"
          className="swatch-btn"
          aria-pressed={value === sw.key}
          onClick={() => onChange(sw.key)}
        >
          <span className="swatch-dot" style={{ background: sw.color }} aria-hidden="true" />
          <span>{lang === "fa" ? sw.fa : sw.en}</span>
        </button>
      ))}
    </div>
  );
}
