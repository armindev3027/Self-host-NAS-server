import { lazy, Suspense, useEffect, useState } from "react";
import { apiFetch, ApiError } from "./api/client";
import type { AuthState, OverviewResponse, PageKey } from "./api/types";
import { CommandPalette, type PaletteItem } from "./components/CommandPalette";
import { Shell } from "./components/Shell";
import { OperationStatus } from "./components/OperationStatus";
import { I18nProvider, useI18n } from "./i18n";
import { BackupsPage } from "./pages/BackupsPage";
import { LoginPage } from "./pages/LoginPage";
import { NotificationsPage } from "./pages/NotificationsPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ServicesPage } from "./pages/ServicesPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SharesPage } from "./pages/SharesPage";
import { StoragePage } from "./pages/StoragePage";
import { WizardPage } from "./pages/WizardPage";
import { PageSkeleton } from "./components/Skeleton";
import { applyDefaultServerAccent, applyDefaultServerTheme, useAccentColor } from "./utils/theme";

const AboutPage = lazy(() => import("./pages/AboutPage").then(module => ({ default: module.AboutPage })));

const VALID_PAGES: PageKey[] = ["overview", "storage", "services", "backups", "shares", "notifications", "settings", "about"];

function readPageFromHash(): PageKey {
  const h = window.location.hash.replace(/^#/, "") as PageKey;
  return VALID_PAGES.includes(h) ? h : "overview";
}

function HubRoot() {
  const { lang, setLang, t } = useI18n();
  useAccentColor();
  const [auth, setAuth] = useState<AuthState | null>(null);
  const [connectionError, setConnectionError] = useState("");
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [page, setPageState] = useState<PageKey>(readPageFromHash);
  const [settingsTabReq, setSettingsTabReq] = useState<{ tab: "general" | "modules" | "notifications" | "admins"; seq: number }>({
    tab: "general",
    seq: 0,
  });
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [toast, setToast] = useState("");
  const [unreadNotifs, setUnreadNotifs] = useState(0);

  const navigate = (next: PageKey) => {
    setPageState(next);
    const targetHash = `#${next}`;
    if (window.location.hash !== targetHash) {
      window.location.hash = targetHash;
    }
  };

  const notify = (msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast(""), 3200);
  };

  const refreshAuth = async () => {
    const st = await apiFetch<AuthState>("/api/auth/state", { signal: AbortSignal.timeout(12000) });
    setAuth(st);
    setConnectionError("");
    applyDefaultServerTheme(st.default_theme);
    applyDefaultServerAccent(st.default_accent);
    try {
      if (!localStorage.getItem("shnas_lang") && (st.default_language === "en" || st.default_language === "fa")) {
        setLang(st.default_language);
      }
    } catch {
      /* ignore */
    }
    return st;
  };

  const loadOverview = async () => {
    try {
      const ov = await apiFetch<OverviewResponse>("/api/system/overview");
      setOverview(ov);
      setConnectionError("");
      setUnreadNotifs(ov.unread_notifications ?? 0);
    } catch (e) {
      setConnectionError(e instanceof Error ? e.message : "Connection failed");
      if (e instanceof ApiError && e.status === 401) {
        refreshAuth().catch(() => undefined);
      }
    }
  };

  useEffect(() => {
    refreshAuth().then((st) => {
      if (st.authenticated && st.wizard_completed) {
        loadOverview();
      }
    }).catch((e) => setConnectionError(e instanceof Error ? e.message : "Connection failed"));
  }, []);

  useEffect(() => {
    if (!auth?.authenticated || !auth?.wizard_completed) return;
    const ms = page === "overview" ? 5000 : 12000;
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        loadOverview();
      }
    }, ms);
    return () => window.clearInterval(id);
  }, [auth?.authenticated, auth?.wizard_completed, page]);

  useEffect(() => {
    const onHash = () => setPageState(readPageFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (!auth) return;
    const navLabel = t.nav[page] ?? "";
    document.title = navLabel ? `${navLabel} | ${auth.app_name}` : auth.app_name;
  }, [page, auth, t]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  if (!auth) {
    return (
      <div className="auth-stage">
        <div className="auth-card" style={{ gap: "0.85rem" }}>
          {connectionError ? (
            <div role="alert" style={{ display: "flex", flexDirection: "column", gap: "0.65rem" }}>
              <span>{connectionError}</span>
              <button type="button" className="btn btn-sm" onClick={() => window.location.reload()}>{t.common.refresh}</button>
            </div>
          ) : (
            <>
              <div className="skeleton skeleton-title" style={{ inlineSize: "55%" }} />
              <div className="skeleton skeleton-text" style={{ inlineSize: "80%" }} />
              <div className="skeleton skeleton-row" />
              <div className="skeleton skeleton-row" />
            </>
          )}
        </div>
      </div>
    );
  }

  if (!auth.initialized || !auth.authenticated) {
    return (
      <LoginPage
        initialized={auth.initialized}
        setupTokenRequired={Boolean(auth.setup_token_required)}
        appName={auth.app_name}
        onSuccess={async () => {
          const st = await refreshAuth();
          if (st.wizard_completed) await loadOverview();
        }}
      />
    );
  }

  if (!auth.wizard_completed) {
    if (auth.role !== "owner") return <section className="card"><p>{lang === "fa" ? "مالک اصلی باید راه‌اندازی اولیه را کامل کند. حساب شما اجازه تغییر دیسک و نصب سرویس‌ها را ندارد." : "The owner needs to complete setup. This account cannot assign disks or install services."}</p><button type="button" className="btn" onClick={() => { void apiFetch("/api/auth/logout", { method: "POST" }).then(refreshAuth).catch(e => setConnectionError(e.message)); }}>{lang === "fa" ? "خروج" : "Sign out"}</button></section>;
    return (
      <><OperationStatus owner={auth.role === "owner"} /><WizardPage
        owner={auth.role === "owner"}
        onCompleted={async (queued, message) => {
          const state = await refreshAuth();
          if (!state.wizard_completed) return false;
          navigate(queued || message ? "services" : "overview");
          if (queued) notify(lang === "fa" ? "تنظیمات ذخیره شد. پیشرفت نصب برنامه‌ها در صفحهٔ سرویس‌ها نمایش داده می‌شود." : "Settings saved. Follow application deployment on the Services page.");
          else if (message) notify(message);
          void loadOverview();
          return true;
        }}
      /></>
    );
  }

  const paletteItems: PaletteItem[] = [
    { id: "p-ov", label: t.nav.overview, page: "overview" },
    { id: "p-st", label: t.nav.storage, page: "storage" },
    { id: "p-sv", label: t.nav.services, page: "services" },
    { id: "p-bk", label: t.nav.backups, page: "backups" },
    { id: "p-sh", label: t.nav.shares, page: "shares" },
    { id: "p-nf", label: t.nav.notifications, page: "notifications" },
    { id: "p-cf", label: t.nav.settings, page: "settings" },
    { id: "p-ab", label: t.nav.about, page: "about" },
    ...(overview?.apps.map((a) => ({ id: a.id, label: `${t.common.open}: ${a.name}`, href: a.url })) ?? []),
  ];

  const handleLogout = async () => {
    await apiFetch("/api/auth/logout", { method: "POST" });
    setOverview(null);
    await refreshAuth();
  };

  return (
    <Shell
      appName={auth.app_name}
      version={overview?.installed_version}
      username={auth.username}
      userRole={auth.role}
      page={page}
      onNavigate={navigate}
      onOpenUserAccount={() => {
        setSettingsTabReq((prev) => ({ tab: "admins", seq: prev.seq + 1 }));
        navigate("settings");
      }}
      onOpenPalette={() => setPaletteOpen(true)}
      onLogout={handleLogout}
      showBackups={true}
      showShares={true}
      alerts={overview?.alerts ?? []}
      unreadNotifs={unreadNotifs}
    >
      {connectionError && <div role="alert" className="card">{connectionError} — {t.common.refresh}</div>}
      <OperationStatus owner={auth.role === "owner"} />
      {page === "overview" && (
        overview ? (
          <OverviewPage owner={auth.role === "owner"} data={overview} stale={Boolean(connectionError)} onRefresh={loadOverview} onNavigate={navigate} onNotify={notify} />
        ) : connectionError ? (
          <div role="alert" className="card">
            <p>{connectionError}</p>
            <button type="button" className="btn btn-sm" onClick={loadOverview}>{t.common.refresh}</button>
          </div>
        ) : (
          <PageSkeleton cards={4} rows={3} />
        )
      )}
      {page === "storage" && <StoragePage onNotify={notify} owner={auth.role === "owner"} />}
      {page === "services" && <ServicesPage onNotify={notify} owner={auth.role === "owner"} onOpenUpdates={() => navigate("about")} />}
      {page === "about" && <Suspense fallback={<PageSkeleton cards={2} rows={1} />}>
        <AboutPage appName={auth.app_name} version={overview?.installed_version} owner={auth.role === "owner"} />
      </Suspense>}
      {page === "backups" && <BackupsPage onNotify={notify} owner={auth.role === "owner"} />}
      {page === "shares" && <SharesPage onNotify={notify} owner={auth.role === "owner"} />}
      {page === "notifications" && <NotificationsPage onUnreadChange={setUnreadNotifs} onNotify={notify} />}
      {page === "settings" && (
        <SettingsPage
          owner={auth.role === "owner"}
          hubUsername={auth.username}
          requestedTab={settingsTabReq}
          onSaved={() => { refreshAuth(); loadOverview(); }}
          onRerunWizard={() => refreshAuth()}
          onNotify={notify}
        />
      )}

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} items={paletteItems} onSelectPage={navigate} />
      {toast && <div role="status" aria-live="polite" className="toast-region">{toast}</div>}
    </Shell>
  );
}

export function App() {
  return (
    <I18nProvider>
      <HubRoot />
    </I18nProvider>
  );
}
