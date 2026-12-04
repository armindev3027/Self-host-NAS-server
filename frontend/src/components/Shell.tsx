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
  SlidersHorizontal,
  User,
  Users,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { PageKey, SystemAlert } from "../api/types";
import { useI18n } from "../i18n";
import { ConfirmModal } from "./ConfirmModal";
import { DialogModal } from "./DialogModal";
import { OperationStatus, type OperationHistory } from "./OperationStatus";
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
  onOperationChange,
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
  onLogout: () => Promise<void>;
  showBackups: boolean;
  showShares: boolean;
  alerts?: SystemAlert[];
  unreadNotifs?: number;
  onOperationChange: (history: OperationHistory | null) => void;
  children: ReactNode;
}) {
  const { lang, t } = useI18n();
  const [mobileNav, setMobileNav] = useState(false);
  const [alertsOpen, setAlertsOpen] = useState(false);
  const [logoutConfirmOpen, setLogoutConfirmOpen] = useState(false);
  const [logoutBusy, setLogoutBusy] = useState(false);
  const [logoutError, setLogoutError] = useState("");
  const [preferencesOpen, setPreferencesOpen] = useState(false);
  const mainRef = useRef<HTMLElement>(null);
  const alertsButtonRef = useRef<HTMLButtonElement>(null);
  const alertCount = new Intl.NumberFormat(lang).format(alerts.length);
  const alertLabel = lang === "fa" ? `${alertCount} ${t.alerts.issuesBadge}` : `${alertCount} ${alerts.length === 1 ? "alert" : t.alerts.issuesBadge}`;

  useEffect(() => {
    if (!mobileNav) return;
    const desktop = window.matchMedia("(min-width: 861px)");
    const onResize = () => {
      if (desktop.matches) setMobileNav(false);
    };
    desktop.addEventListener("change", onResize);
    onResize();
    return () => desktop.removeEventListener("change", onResize);
  }, [mobileNav]);

  const focusMain = () => mainRef.current?.focus();
  const selectFromSidebar = (select: () => void) => {
    select();
    if (mobileNav) {
      setMobileNav(false);
      requestAnimationFrame(focusMain);
    }
  };

  const submitLogout = async () => {
    if (logoutBusy) return;
    setLogoutBusy(true);
    setLogoutError("");
    try {
      await onLogout();
      setLogoutConfirmOpen(false);
    } catch (error) {
      setLogoutError(error instanceof Error ? error.message : (lang === "fa" ? "خروج از حساب ناموفق بود." : "Could not sign out."));
    } finally {
      setLogoutBusy(false);
    }
  };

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

  const sidebarControls = (
    <>
      <nav id="hub-navigation" aria-label={lang === "fa" ? "پیمایش اصلی" : "Primary"}>
        <ul className="nav-list">
          {navItems.filter((n) => n.show).map((item) => {
            const Icon = item.icon;
            return (
              <li key={item.key}>
                <button
                  type="button"
                  className="nav-btn"
                  aria-current={page === item.key ? "page" : undefined}
                  onClick={() => selectFromSidebar(() => onNavigate(item.key))}
                >
                  <Icon size={17} aria-hidden="true" />
                  <span style={{ flex: 1 }}>{item.label}</span>
                  {Boolean(item.badge && item.badge > 0) && (
                    <span className="unread-count">
                      {new Intl.NumberFormat(lang).format(item.badge ?? 0)}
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
          onClick={() => selectFromSidebar(() => {
            if (onOpenUserAccount) onOpenUserAccount();
            else onNavigate("settings");
          })}
          title={lang === "fa" ? "مدیریت حساب کاربری و ادمین‌ها" : "Manage Account & Admins"}
        >
          <span className="user-avatar" aria-hidden="true">
            {username ? username.slice(0, 1) : <User size={14} />}
          </span>
          <span style={{ display: "flex", flexDirection: "column", minWidth: 0, flex: 1 }}>
            <strong className="mono" style={{ fontSize: "0.82rem", lineHeight: 1.2, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              <bdi>{username || "Admin"}</bdi>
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
          onClick={() => {
            setLogoutError("");
            setLogoutConfirmOpen(true);
          }}
          aria-label={t.common.signOut}
          title={t.common.signOut}
        >
          <LogOut size={16} aria-hidden="true" />
        </button>
      </div>
    </>
  );

  return (
    <div className="app-shell">
      {mobileNav ? (
        <DialogModal
          open
          size="drawer"
          title={appName}
          subtitle={t.brandSub}
          icon={<ServerCog size={18} />}
          closeLabel={t.common.close}
          dismissOnBackdrop
          onClose={() => setMobileNav(false)}
        >
          {sidebarControls}
        </DialogModal>
      ) : (
        <aside className="sidebar">
          <div className="brand-row">
            <div className="brand-mark" aria-hidden="true"><ServerCog size={18} /></div>
            <div>
              <div className="brand-title">{appName}</div>
              <div className="brand-caption">
                <span className="brand-sub">{t.brandSub}</span>
                {version && <button type="button" className="version-pill mono ltr"
                  aria-label={`${t.about.installedVersion} ${version} · ${t.nav.about}`}
                  onClick={() => onNavigate("about")}>v{version}</button>}
              </div>
            </div>
          </div>
          {sidebarControls}
        </aside>
      )}
      <div className="main-pane">
        <a
          href="#hub-main"
          className="skip-link visually-hidden"
          onClick={(event) => {
            event.preventDefault();
            focusMain();
          }}
        >{t.skipToContent}</a>
        <header className="topbar">
          <div className="topbar-group toolbar-controls">
            <button
              type="button"
              className="btn toolbar-icon mobile-menu-btn"
              onClick={() => setMobileNav(true)}
              aria-expanded={mobileNav}
              aria-controls="hub-navigation"
              aria-haspopup="dialog"
              aria-label={t.common.menu}
            >
              <Menu size={18} aria-hidden="true" />
            </button>
            <button type="button" className="btn toolbar-search topbar-search-btn" onClick={onOpenPalette} aria-label={t.common.quickJump} aria-haspopup="dialog" aria-keyshortcuts="Control+K Meta+K">
              <Search size={18} aria-hidden="true" />
              <span className="hide-mobile">{t.common.quickJump}</span>
              <kbd className="mono ltr hide-mobile" aria-hidden="true">Ctrl K</kbd>
            </button>
          </div>

          <div className="topbar-group toolbar-controls">
            <button
              type="button"
              className="btn toolbar-icon"
              aria-label={unreadNotifs > 0 ? `${t.nav.notifications} · ${unreadNotifs}` : t.nav.notifications}
              title={t.nav.notifications}
              onClick={() => onNavigate("notifications")}
              style={{ color: unreadNotifs > 0 ? "var(--accent)" : undefined }}
            >
              <Bell size={18} aria-hidden="true" />
              {unreadNotifs > 0 && (
                <span className="toolbar-count unread-count" aria-hidden="true">
                  <bdi>{unreadNotifs > 9 ? `${new Intl.NumberFormat(lang).format(9)}+` : new Intl.NumberFormat(lang).format(unreadNotifs)}</bdi>
                </span>
              )}
            </button>
            <OperationStatus owner={userRole === "owner"} toolbar onChange={onOperationChange} />
            {alerts.length > 0 && (
              <button
                type="button"
                className="btn toolbar-icon"
                ref={alertsButtonRef}
                aria-expanded={alertsOpen}
                aria-controls={alertsOpen ? "hub-alerts" : undefined}
                aria-label={alertLabel}
                title={alertLabel}
                onClick={() => setAlertsOpen((v) => !v)}
                style={{ color: alerts.some((a) => a.severity === "error") ? "var(--danger)" : "var(--warn)" }}
              >
                <AlertTriangle size={18} aria-hidden="true" />
                <span className="toolbar-dot is-warning" aria-hidden="true" />
              </button>
            )}
            <div className="hide-mobile"><ThemeLangBar /></div>
            <button type="button" className="btn toolbar-icon toolbar-preferences" aria-haspopup="dialog"
              aria-expanded={preferencesOpen} aria-label={lang === "fa" ? "زبان و ظاهر" : "Language and appearance"}
              onClick={() => setPreferencesOpen(true)}>
              <SlidersHorizontal size={18} aria-hidden="true" />
            </button>
          </div>
        </header>

        <main id="hub-main" ref={mainRef} tabIndex={-1} className="content-wrap">
          {alertsOpen && alerts.length > 0 && (
            <section id="hub-alerts" className="card" aria-label={t.alerts.centerTitle}>
              <div className="card-header">
                <h2 className="card-title">{t.alerts.centerTitle}</h2>
                <button type="button" className="btn btn-sm" onClick={() => {
                  setAlertsOpen(false);
                  alertsButtonRef.current?.focus();
                }}>{t.common.close}</button>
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
                      requestAnimationFrame(focusMain);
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

      <DialogModal open={preferencesOpen} title={lang === "fa" ? "زبان و ظاهر" : "Language and appearance"}
        size="sm" icon={<SlidersHorizontal size={18} />} closeLabel={t.common.close}
        dismissOnBackdrop onClose={() => setPreferencesOpen(false)}>
        <div className="management-actions"><ThemeLangBar showThemeLabel /></div>
      </DialogModal>

      <ConfirmModal
        open={logoutConfirmOpen}
        title={lang === "fa" ? "خروج از حساب کاربری" : "Sign Out"}
        message={
          lang === "fa"
            ? `آیا می‌خواهید از حساب «${username || "Admin"}» خارج شوید؟`
            : `Sign out of account '${username || "Admin"}'?`
        }
        confirmLabel={t.common.signOut}
        danger={false}
        requireSecondStep={false}
        busy={logoutBusy}
        error={logoutError}
        onCancel={() => setLogoutConfirmOpen(false)}
        onConfirm={submitLogout}
      />
    </div>
  );
}
