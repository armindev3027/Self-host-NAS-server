import {
  Activity,
  AlertTriangle,
  Bell,
  HardDrive,
  Info,
  LayoutGrid,
  LogOut,
  Menu,
  Search,
  ServerCog,
  Settings,
  ShieldCheck,
  User,
  Users,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import type { PageKey, SystemAlert } from "../api/types";
import { useI18n } from "../i18n";
import { ConfirmModal } from "./ConfirmModal";
import { ThemeLangBar } from "./ThemeLangBar";

export function Shell({
  appName,
  version,
  username,
  userRole,
  page,
  onNavigate,
  onOpenUserAccount,
  onOpenPalette,
  onLogout,
  showBackups,
  showShares,
  alerts = [],
  unreadNotifs = 0,
  children,
}: {
  appName: string;
  version?: string | null;
  username?: string;
  userRole?: "owner" | "admin" | "";
  page: PageKey;
  onNavigate: (p: PageKey) => void;
  onOpenUserAccount?: () => void;
  onOpenPalette: () => void;
  onLogout: () => void;
  showBackups: boolean;
  showShares: boolean;
  alerts?: SystemAlert[];
  unreadNotifs?: number;
  children: ReactNode;
}) {
  const { lang, t } = useI18n();
  const [mobileNav, setMobileNav] = useState(false);
  const [alertsOpen, setAlertsOpen] = useState(false);
  const [logoutConfirmOpen, setLogoutConfirmOpen] = useState(false);

  useEffect(() => {
    if (!mobileNav) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileNav(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mobileNav]);

  const navItems: { key: PageKey; label: string; icon: typeof LayoutGrid; show: boolean; badge?: number }[] = [
    { key: "overview", label: t.nav.overview, icon: LayoutGrid, show: true },
    { key: "storage", label: t.nav.storage, icon: HardDrive, show: true },
    { key: "services", label: t.nav.services, icon: Activity, show: true },
    { key: "backups", label: t.nav.backups, icon: ShieldCheck, show: showBackups },
    { key: "shares", label: t.nav.shares, icon: Users, show: showShares },
    { key: "notifications", label: t.nav.notifications, icon: Bell, show: true, badge: unreadNotifs },
    { key: "settings", label: t.nav.settings, icon: Settings, show: true },
    { key: "about", label: t.nav.about, icon: Info, show: true },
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
            <div className="brand-caption">
              <span className="brand-sub">{t.brandSub}</span>
              {version && <button type="button" className="version-pill mono ltr"
                aria-label={`${t.about.installedVersion} ${version} · ${t.nav.about}`}
                onClick={() => { onNavigate("about"); setMobileNav(false); }}>v{version}</button>}
            </div>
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
                    <span style={{ flex: 1 }}>{item.label}</span>
                    {Boolean(item.badge && item.badge > 0) && (
                      <span className="badge badge-danger" style={{ padding: "0.08rem 0.42rem", fontSize: "0.7rem" }}>
                        {item.badge}
                      </span>
                    )}
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>

        <div className="sidebar-footer">
          <button
            type="button"
            className="user-profile-btn"
            onClick={() => {
              setMobileNav(false);
              if (onOpenUserAccount) onOpenUserAccount();
              else onNavigate("settings");
            }}
            title={lang === "fa" ? "مدیریت حساب کاربری و ادمین‌ها" : "Manage Account & Admins"}
          >
            <span className="user-avatar" aria-hidden="true">
              {username ? username.slice(0, 1) : <User size={14} />}
            </span>
            <span style={{ display: "flex", flexDirection: "column", minWidth: 0, flex: 1 }}>
              <strong className="mono ltr" style={{ fontSize: "0.82rem", lineHeight: 1.2, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {username || "Admin"}
              </strong>
              <span style={{ fontSize: "0.68rem", lineHeight: 1.2, color: "var(--text-muted)" }}>
                {userRole === "owner"
                  ? lang === "fa" ? "مالک اصلی" : "Owner"
                  : lang === "fa" ? "مدیر سیستم" : "Admin"}
              </span>
            </span>
          </button>

          <button
            type="button"
            className="sidebar-logout-btn"
            onClick={() => setLogoutConfirmOpen(true)}
            aria-label={t.common.signOut}
            title={t.common.signOut}
          >
            <LogOut size={16} aria-hidden="true" />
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
              aria-label={t.common.menu}
            >
              <Menu size={16} aria-hidden="true" />
            </button>
            <button type="button" className="btn btn-sm" onClick={onOpenPalette}>
              <Search size={14} aria-hidden="true" />
              <span>{t.common.quickJump}</span>
              <kbd className="mono hide-mobile" style={{ fontSize: "0.72rem", opacity: 0.7 }}>Ctrl K</kbd>
            </button>
          </div>

          <div className="topbar-group">
            <button
              type="button"
              className="btn btn-sm"
              aria-label={t.nav.notifications}
              onClick={() => onNavigate("notifications")}
              style={{ color: unreadNotifs > 0 ? "var(--accent)" : undefined }}
            >
              <Bell size={14} aria-hidden="true" />
              {unreadNotifs > 0 && (
                <span className="badge badge-danger" style={{ padding: "0.05rem 0.4rem", fontSize: "0.7rem" }}>
                  {unreadNotifs}
                </span>
              )}
            </button>
            {alerts.length > 0 && (
              <button
                type="button"
                className="btn btn-sm"
                aria-expanded={alertsOpen}
                onClick={() => setAlertsOpen((v) => !v)}
                style={{ color: alerts.some((a) => a.severity === "error") ? "var(--danger)" : "var(--warn)" }}
              >
                <AlertTriangle size={14} aria-hidden="true" />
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

      <ConfirmModal
        open={logoutConfirmOpen}
        title={lang === "fa" ? "خروج از حساب کاربری" : "Sign Out"}
        message={
          lang === "fa"
            ? `آیا می‌خواهید از حساب «${username || "Admin"}» خارج شوید؟`
            : `Sign out of account '${username || "Admin"}'?`
        }
        confirmLabel={t.common.signOut}
        danger
        requireSecondStep={false}
        onCancel={() => setLogoutConfirmOpen(false)}
        onConfirm={() => {
          setLogoutConfirmOpen(false);
          onLogout();
        }}
      />
    </div>
  );
}
