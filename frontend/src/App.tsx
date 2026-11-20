import { useEffect, useState } from "react";
import { apiFetch, ApiError } from "./api/client";
import type { AuthState, OverviewResponse, PageKey } from "./api/types";
import { CommandPalette, type PaletteItem } from "./components/CommandPalette";
import { Shell } from "./components/Shell";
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

const VALID_PAGES: PageKey[] = ["overview", "storage", "services", "backups", "shares", "notifications", "settings"];

function readPageFromHash(): PageKey {
  const h = window.location.hash.replace(/^#/, "") as PageKey;
  return VALID_PAGES.includes(h) ? h : "overview";
}

function HubRoot() {
  const { setLang, t } = useI18n();
  useAccentColor();
  const [auth, setAuth] = useState<AuthState | null>(null);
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
    const st = await apiFetch<AuthState>("/api/auth/state");
    setAuth(st);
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
      setUnreadNotifs(ov.unread_notifications ?? 0);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        refreshAuth();
      }
    }
  };

  useEffect(() => {
    refreshAuth().then((st) => {
      if (st.authenticated && st.wizard_completed) {
        loadOverview();
      }
    });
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
          <div className="skeleton skeleton-title" style={{ inlineSize: "55%" }} />
          <div className="skeleton skeleton-text" style={{ inlineSize: "80%" }} />
          <div className="skeleton skeleton-row" />
          <div className="skeleton skeleton-row" />
        </div>
      </div>
    );
  }

  if (!auth.initialized || !auth.authenticated) {
    return (
      <LoginPage
        initialized={auth.initialized}
        appName={auth.app_name}
        onSuccess={async () => {
          const st = await refreshAuth();
          if (st.wizard_completed) await loadOverview();
        }}
      />
    );
  }

  if (!auth.wizard_completed) {
    return (
      <WizardPage
        onCompleted={async () => {
          await refreshAuth();
          await loadOverview();
          navigate("overview");
        }}
      />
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
      {page === "overview" && (overview ? <OverviewPage data={overview} onRefresh={loadOverview} onNavigate={navigate} onNotify={notify} /> : <PageSkeleton cards={4} rows={3} />)}
      {page === "storage" && <StoragePage onNotify={notify} />}
      {page === "services" && <ServicesPage onNotify={notify} />}
      {page === "backups" && <BackupsPage onNotify={notify} />}
      {page === "shares" && <SharesPage onNotify={notify} />}
      {page === "notifications" && <NotificationsPage onUnreadChange={setUnreadNotifs} onNotify={notify} />}
      {page === "settings" && (
        <SettingsPage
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
