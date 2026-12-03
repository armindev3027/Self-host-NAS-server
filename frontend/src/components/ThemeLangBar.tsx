import { Languages, Moon, Sun } from "lucide-react";
import { useI18n } from "../i18n";
import { useThemeMode } from "../utils/theme";

export function ThemeLangBar({ showThemeLabel = false }: { showThemeLabel?: boolean }) {
  const { lang, setLang, t } = useI18n();
  const { isDarkNow, toggleTheme } = useThemeMode();
  const fa = lang === "fa";
  const switchLabel = fa ? "تغییر زبان به انگلیسی" : "Switch language to Persian";

  return (
    <div className="topbar-group">
      <button type="button" className={`btn ${showThemeLabel ? "" : "toolbar-icon"}`}
        onClick={() => setLang(fa ? "en" : "fa")} aria-label={switchLabel} title={switchLabel}>
        <Languages size={18} aria-hidden="true" />
        {showThemeLabel && <span lang={fa ? "en" : "fa"}>{fa ? "English" : "فارسی"}</span>}
      </button>

      <button
        type="button"
        className={`btn ${showThemeLabel ? "" : "toolbar-icon"}`}
        onClick={toggleTheme}
        aria-label={isDarkNow ? t.common.themeLight : t.common.themeDark}
        title={isDarkNow ? t.common.themeLight : t.common.themeDark}
      >
        {isDarkNow ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
        {showThemeLabel && <span>{isDarkNow ? t.common.themeLight : t.common.themeDark}</span>}
      </button>
    </div>
  );
}
