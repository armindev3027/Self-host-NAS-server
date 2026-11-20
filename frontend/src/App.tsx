import { useEffect, useState } from "react";
import { apiFetch, ApiError } from "./api/client";
import type { AuthState, OverviewResponse, PageKey } from "./api/types";
import { CommandPalette, type PaletteItem } from "./components/CommandPalette";
import { Shell } from "./components/Shell";
import { I18nProvider, useI18n } from "./i18n";
import { BackupsPage } from "./pages/BackupsPage";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ServicesPage } from "./pages/ServicesPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SharesPage } from "./pages/SharesPage";
import { StoragePage } from "./pages/StoragePage";
import { WizardPage } from "./pages/WizardPage";
import { applyDefaultServerTheme } from "./utils/theme";

const VALID_PAGES: PageKey[] = ["overview", "storage", "services", "backups", "shares", "settings"];

function readPageFromHash(): PageKey {
  const h = window.location.hash.replace(/^#/, "") as PageKey;
  return VALID_PAGES.includes(h) ? h : "overview";
}

function HubRoot() {
  const { setLang, t } = useI18n();
  const [auth, setAuth] = useState<AuthState | null>(null);
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [page, setPageState] = useState<PageKey>(readPageFromHash);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [toast, setToast] = useState("");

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
    return <div className="auth-stage">{t.common.loading}</div>;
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
      page={page}
      onNavigate={navigate}
      onOpenPalette={() => setPaletteOpen(true)}
      onLogout={handleLogout}
      showBackups={Boolean(overview?.backup?.enabled ?? true)}
      showShares={true}
      alerts={overview?.alerts ?? []}
    >
      {page === "overview" && (overview ? <OverviewPage data={overview} onRefresh={loadOverview} onNavigate={navigate} /> : <div className="card">{t.common.loading}</div>)}
      {page === "storage" && <StoragePage onNotify={notify} />}
      {page === "services" && <ServicesPage onNotify={notify} />}
      {page === "backups" && <BackupsPage onNotify={notify} />}
      {page === "shares" && <SharesPage onNotify={notify} />}
      {page === "settings" && (
        <SettingsPage
          hubUsername={auth.username}
          onNavigate={navigate}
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
