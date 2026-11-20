import {
  Activity,
  AlertTriangle,
  Bell,
  HardDrive,
  LayoutGrid,
  LogOut,
  Menu,
  Search,
  ServerCog,
  Settings,
  ShieldCheck,
  Users,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import type { PageKey, SystemAlert } from "../api/types";
import { useI18n } from "../i18n";
import { ThemeLangBar } from "./ThemeLangBar";

export function Shell({
  appName,
  page,
  onNavigate,
  onOpenPalette,
  onLogout,
  showBackups,
  showShares,
  alerts = [],
  children,
}: {
  appName: string;
  page: PageKey;
  onNavigate: (p: PageKey) => void;
  onOpenPalette: () => void;
  onLogout: () => void;
  showBackups: boolean;
  showShares: boolean;
  alerts?: SystemAlert[];
  children: ReactNode;
}) {
  const { lang, t } = useI18n();
  const [mobileNav, setMobileNav] = useState(false);
  const [alertsOpen, setAlertsOpen] = useState(false);

  useEffect(() => {
    if (!mobileNav) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileNav(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mobileNav]);

  const navItems: { key: PageKey; label: string; icon: typeof LayoutGrid; show: boolean }[] = [
    { key: "overview", label: t.nav.overview, icon: LayoutGrid, show: true },
    { key: "storage", label: t.nav.storage, icon: HardDrive, show: true },
    { key: "services", label: t.nav.services, icon: Activity, show: true },
    { key: "backups", label: t.nav.backups, icon: ShieldCheck, show: showBackups },
    { key: "shares", label: t.nav.shares, icon: Users, show: showShares },
    { key: "settings", label: t.nav.settings, icon: Settings, show: true },
  ];

  return (
    <div className="app-shell">
      <a href="#hub-main" className="skip-link visually-hidden">{t.skipToContent}</a>
      {mobileNav && (
        <button
          type="button"
          className="mobile-backdrop"
          aria-label={t.common.close}
          onClick={() => setMobileNav(false)}
        />
      )}

      <aside className={`sidebar ${mobileNav ? "mobile-open" : ""}`}>
        <div className="brand-row">
          <div className="brand-mark" aria-hidden="true">
            <ServerCog size={18} />
          </div>
          <div>
            <div className="brand-title">{appName}</div>
            <div className="brand-sub">{t.brandSub}</div>
          </div>
        </div>

        <nav aria-label="Primary">
          <ul className="nav-list">
            {navItems.filter((n) => n.show).map((item) => {
              const Icon = item.icon;
              return (
                <li key={item.key}>
                  <button
                    type="button"
                    className="nav-btn"
                    aria-current={page === item.key ? "page" : undefined}
                    onClick={() => {
                      onNavigate(item.key);
                      setMobileNav(false);
                    }}
                  >
                    <Icon size={17} aria-hidden="true" />
                    <span>{item.label}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>

        <div style={{ marginBlockStart: "auto", paddingTop: "0.75rem", borderBlockStart: "1px solid var(--border-hairline)" }}>
          <button type="button" className="nav-btn" onClick={onLogout}>
            <LogOut size={16} aria-hidden="true" />
            <span>{t.common.signOut}</span>
          </button>
        </div>
      </aside>

      <div className="main-pane">
        <header className="topbar">
          <div className="topbar-group">
            <button
              type="button"
              className="btn btn-sm mobile-menu-btn"
              onClick={() => setMobileNav((v) => !v)}
              aria-expanded={mobileNav}
              aria-label="Menu"
            >
              <Menu size={16} aria-hidden="true" />
            </button>
            <button type="button" className="btn btn-sm" onClick={onOpenPalette}>
              <Search size={14} aria-hidden="true" />
              <span>{t.common.quickJump}</span>
              <kbd className="mono" style={{ fontSize: "0.72rem", opacity: 0.7 }}>Ctrl K</kbd>
            </button>
          </div>

          <div className="topbar-group">
            {alerts.length > 0 && (
              <button
                type="button"
                className="btn btn-sm"
                aria-expanded={alertsOpen}
                onClick={() => setAlertsOpen((v) => !v)}
                style={{ color: alerts.some((a) => a.severity === "error") ? "var(--danger)" : "var(--warn)" }}
              >
                <Bell size={14} aria-hidden="true" />
                <span>{alerts.length} {t.alerts.issuesBadge}</span>
              </button>
            )}
            <ThemeLangBar showThemeLabel />
          </div>
        </header>

        <main id="hub-main" tabIndex={-1} className="content-wrap">
          {alertsOpen && alerts.length > 0 && (
            <section className="card" aria-label={t.alerts.centerTitle}>
              <div className="card-header">
                <h2 className="card-title">{t.alerts.centerTitle}</h2>
                <button type="button" className="btn btn-sm" onClick={() => setAlertsOpen(false)}>{t.common.close}</button>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem" }}>
                {alerts.map((al) => (
                  <button
                    key={al.code}
                    type="button"
                    className={`alert-item alert-${al.severity}`}
                    style={{ textAlign: "start", cursor: "pointer" }}
                    onClick={() => {
                      onNavigate(al.page);
                      setAlertsOpen(false);
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", fontWeight: 600, fontSize: "0.86rem" }}>
                      <AlertTriangle size={15} aria-hidden="true" />
                      <span>{lang === "fa" ? al.title_fa : al.title_en}</span>
                    </div>
                    <span className="field-hint" style={{ color: "var(--text-primary)" }}>
                      {lang === "fa" ? al.detail_fa : al.detail_en}
                    </span>
                  </button>
                ))}
              </div>
            </section>
          )}
          {children}
        </main>
      </div>
    </div>
  );
}
