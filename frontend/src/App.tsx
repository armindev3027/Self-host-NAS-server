import { AlertTriangle, RefreshCw } from "lucide-react";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { apiFetch, ApiError } from "./api/client";
import type { AuthState, OverviewResponse, PageKey } from "./api/types";
import { CommandPalette, type PaletteItem } from "./components/CommandPalette";
import { Shell } from "./components/Shell";
import { OperationStatus, type OperationHistory } from "./components/OperationStatus";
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
import { PageErrorBoundary } from "./components/PageErrorBoundary";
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
  const [operations, setOperations] = useState<OperationHistory | null>(null);
  const [overviewRefreshing, setOverviewRefreshing] = useState(false);
  const overviewRequest = useRef<AbortController | null>(null);
  const toastTimer = useRef<number | undefined>(undefined);

  const navigate = (next: PageKey) => {
    setPageState(next);
    const targetHash = `#${next}`;
    if (window.location.hash !== targetHash) {
      window.location.hash = targetHash;
    }
  };

  const notify = (msg: string) => {
    window.clearTimeout(toastTimer.current);
    setToast(msg);
    toastTimer.current = window.setTimeout(() => setToast(""), 3200);
  };

  useEffect(() => () => {
    window.clearTimeout(toastTimer.current);
    overviewRequest.current?.abort();
    overviewRequest.current = null;
  }, []);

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
    if (overviewRequest.current) return;
    const request = new AbortController();
    overviewRequest.current = request;
    setOverviewRefreshing(true);
    const timeout = window.setTimeout(() => request.abort(), 12000);
    try {
      const ov = await apiFetch<OverviewResponse>("/api/system/overview", { signal: request.signal });
      if (overviewRequest.current !== request) return;
      setOverview(ov);
      setConnectionError("");
      setUnreadNotifs(ov.unread_notifications ?? 0);
    } catch (e) {
      if (overviewRequest.current !== request) return;
      setConnectionError(request.signal.aborted
        ? (document.documentElement.lang === "fa" ? "سرور به درخواست وضعیت پاسخ نداد." : "The server did not respond to the status request.")
        : e instanceof Error ? e.message : "Connection failed");
      if (e instanceof ApiError && e.status === 401) {
        const state = await refreshAuth().catch(() => undefined);
        if (state && !state.authenticated) setOverview(null);
      }
    } finally {
      window.clearTimeout(timeout);
      if (overviewRequest.current === request) {
        overviewRequest.current = null;
        setOverviewRefreshing(false);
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
    if (!auth?.authenticated || !auth.wizard_completed) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && !e.repeat && !e.isComposing) {
        if (!paletteOpen && document.querySelector("dialog[open]")) return;
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [auth?.authenticated, auth?.wizard_completed, paletteOpen]);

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
    overviewRequest.current?.abort();
    overviewRequest.current = null;
    setOverviewRefreshing(false);
    setOverview(null);
    setConnectionError("");
    setUnreadNotifs(0);
    setOperations(null);
    setPaletteOpen(false);
    setAuth((current) => current && { ...current, authenticated: false, username: "", role: "" });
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
      onOperationChange={setOperations}
    >
      {connectionError && (
        <div className="alert-item alert-warn overview-connection">
          <div role="alert">
            <strong><AlertTriangle size={17} aria-hidden="true" />{lang === "fa" ? "دریافت وضعیت سرور ناموفق بود" : "Could not refresh server status"}</strong>
            <p>{overview && (lang === "fa" ? "آخرین اطلاعات دریافت‌شده نمایش داده می‌شود. " : "Showing the last available data. ")}{connectionError}</p>
          </div>
          <button type="button" className="btn btn-sm" onClick={loadOverview} disabled={overviewRefreshing}>
            <RefreshCw size={14} aria-hidden="true" />{t.common.refresh}
          </button>
        </div>
      )}
      <PageErrorBoundary key={page} fa={lang === "fa"}>
        {page === "overview" && (
          overview ? (
            <OverviewPage owner={auth.role === "owner"} data={overview} stale={Boolean(connectionError)} refreshing={overviewRefreshing} onRefresh={loadOverview} onNavigate={navigate} onNotify={notify} />
          ) : connectionError ? null : (
            <PageSkeleton cards={4} rows={3} />
          )
        )}
        {page === "storage" && <StoragePage onNotify={notify} owner={auth.role === "owner"} />}
        {page === "services" && <ServicesPage onNotify={notify} owner={auth.role === "owner"} operations={operations} onOpenUpdates={() => navigate("about")} />}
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
            onSaved={() => {
              void refreshAuth().catch((error: unknown) => notify(error instanceof Error ? error.message : t.common.refresh));
              void loadOverview();
            }}
            onRerunWizard={() => refreshAuth()}
            onNotify={notify}
          />
        )}
      </PageErrorBoundary>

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
