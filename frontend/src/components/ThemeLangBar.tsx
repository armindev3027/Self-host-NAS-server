import { Moon, Sun } from "lucide-react";
import { useI18n } from "../i18n";
import { useThemeMode } from "../utils/theme";

export function ThemeLangBar({ showThemeLabel = false }: { showThemeLabel?: boolean }) {
  const { lang, setLang, t } = useI18n();
  const { isDarkNow, toggleTheme } = useThemeMode();

  return (
    <div className="topbar-group">
      <div className="segmented" role="group" aria-label={lang === "fa" ? "زبان" : "Language"}>
        <button type="button" aria-pressed={lang === "en"} onClick={() => setLang("en")}>
          EN
        </button>
        <button type="button" aria-pressed={lang === "fa"} onClick={() => setLang("fa")}>
          فارسی
        </button>
      </div>

      <button
        type="button"
        className="btn btn-sm"
        onClick={toggleTheme}
        aria-label={isDarkNow ? t.common.themeLight : t.common.themeDark}
        title={isDarkNow ? t.common.themeLight : t.common.themeDark}
      >
        {isDarkNow ? <Sun size={15} aria-hidden="true" /> : <Moon size={15} aria-hidden="true" />}
        {showThemeLabel && <span>{isDarkNow ? t.common.themeLight : t.common.themeDark}</span>}
      </button>
    </div>
  );
}
