import {
  ArrowUpRight,
  Bell,
  Bot,
  Eye,
  EyeOff,
  KeyRound,
  Plus,
  RotateCcw,
  Send,
  ShieldCheck,
  Trash2,
  UserPlus,
} from "lucide-react";
import { useEffect, useState, type FormEvent, type KeyboardEvent } from "react";
import { apiFetch } from "../api/client";
import type { HubAdminItem, Lang, PageKey, ThemeMode } from "../api/types";
import { ConfirmModal } from "../components/ConfirmModal";
import { DialogModal } from "../components/DialogModal";
import { PageSkeleton } from "../components/Skeleton";
import { SquircleIcon } from "../components/SquircleIcon";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";

interface SettingsPayload {
  app: { name: string; language: Lang; theme: ThemeMode };
  storage: {
    disk_warn_pct?: number;
    temp_warn_c?: number;
    custom_watch_dirs: { name: string; path: string; backup_to_mirror?: boolean }[];
  };
  modules: {
    immich: { enabled: boolean; port: number; ml_enabled?: boolean; memory_limit_mb?: number };
    filebrowser: { enabled: boolean; base_path: string; backend_port: number; webdav_source: string; hide_system_dirs?: boolean };
    samba: { enabled: boolean; shares: { name: string; path: string; description: string }[] };
    mirror_backup: { enabled: boolean; include_pc_data: boolean };
    caddy_https?: boolean;
  };
  notifications?: {
    telegram_bot_token: string;
    telegram_chat_id: string;
    telegram_bot_enabled?: boolean;
    telegram_proxy_url?: string;
    webhook_url: string;
    notify_on_backup_fail: boolean;
    notify_on_backup_success?: boolean;
    notify_on_health_warn: boolean;
    notify_on_security?: boolean;
    daily_summary_enabled?: boolean;
    daily_summary_time?: string;
  };
  custom_apps: { name: string; url: string; description: string; icon: string; proxy_path?: string }[];
}

type SettingsTab = "general" | "modules" | "notifications" | "admins";

export function SettingsPage({
  hubUsername,
  onNavigate,
  onSaved,
  onRerunWizard,
  onNotify,
}: {
  hubUsername?: string;
  onNavigate?: (p: PageKey) => void;
  onSaved: () => void;
  onRerunWizard: () => void;
  onNotify: (msg: string) => void;
}) {
  const { lang, t } = useI18n();
  const [tab, setTab] = useState<SettingsTab>("general");
  const [cfg, setCfg] = useState<SettingsPayload | null>(null);
  const [admins, setAdmins] = useState<HubAdminItem[]>([]);
  const [curPass, setCurPass] = useState("");
  const [newPass, setNewPass] = useState("");
  const [showCurPass, setShowCurPass] = useState(false);
  const [showNewPass, setShowNewPass] = useState(false);

  const [newAdminUser, setNewAdminUser] = useState("");
  const [newAdminPass, setNewAdminPass] = useState("");
  const [resetTarget, setResetTarget] = useState<string | null>(null);
  const [resetPassVal, setResetPassVal] = useState("");
  const [removeTarget, setRemoveTarget] = useState<string | null>(null);

  const [wizardConfirm, setWizardConfirm] = useState(false);
  const [testingNotif, setTestingNotif] = useState(false);

  const loadAll = async () => {
    const [cfgRes, admRes] = await Promise.all([
      apiFetch<SettingsPayload>("/api/settings/config"),
      apiFetch<{ current_user: string; admins: HubAdminItem[] }>("/api/auth/admins").catch(() => ({
        current_user: hubUsername ?? "",
        admins: [],
      })),
    ]);
    setCfg(cfgRes);
    setAdmins(admRes.admins);
  };

  useEffect(() => {
    loadAll().catch(() => undefined);
  }, []);

  if (!cfg) return <PageSkeleton cards={2} rows={4} />;

  const notif = {
    telegram_bot_token: cfg.notifications?.telegram_bot_token ?? "",
    telegram_chat_id: cfg.notifications?.telegram_chat_id ?? "",
    telegram_bot_enabled: cfg.notifications?.telegram_bot_enabled ?? false,
    telegram_proxy_url: cfg.notifications?.telegram_proxy_url ?? "",
    webhook_url: cfg.notifications?.webhook_url ?? "",
    notify_on_backup_fail: cfg.notifications?.notify_on_backup_fail ?? true,
    notify_on_backup_success: cfg.notifications?.notify_on_backup_success ?? false,
    notify_on_health_warn: cfg.notifications?.notify_on_health_warn ?? true,
    notify_on_security: cfg.notifications?.notify_on_security ?? true,
    daily_summary_enabled: cfg.notifications?.daily_summary_enabled ?? false,
    daily_summary_time: cfg.notifications?.daily_summary_time ?? "22:30",
  };

  const saveConfig = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/settings/config", {
        method: "PUT",
        body: JSON.stringify({
          app_name: cfg.app.name,
          language: cfg.app.language,
          theme: cfg.app.theme,
          immich_enabled: cfg.modules.immich.enabled,
          immich_port: Number(cfg.modules.immich.port),
          immich_ml_enabled: cfg.modules.immich.ml_enabled ?? true,
          immich_memory_limit_mb: Number(cfg.modules.immich.memory_limit_mb ?? 0),
          filebrowser_enabled: cfg.modules.filebrowser.enabled,
          filebrowser_base_path: cfg.modules.filebrowser.base_path,
          filebrowser_port: Number(cfg.modules.filebrowser.backend_port),
          filebrowser_webdav_source: cfg.modules.filebrowser.webdav_source,
          filebrowser_hide_system_dirs: cfg.modules.filebrowser.hide_system_dirs ?? true,
          samba_enabled: cfg.modules.samba.enabled,
          samba_shares: cfg.modules.samba.shares,
          mirror_enabled: cfg.modules.mirror_backup.enabled,
          mirror_include_pc_data: cfg.modules.mirror_backup.include_pc_data,
          caddy_https: cfg.modules.caddy_https ?? false,
          disk_warn_pct: Number(cfg.storage.disk_warn_pct ?? 85),
          temp_warn_c: Number(cfg.storage.temp_warn_c ?? 52),
          notifications: notif,
          custom_watch_dirs: cfg.storage.custom_watch_dirs.filter((w) => w.name && w.path),
          custom_apps: cfg.custom_apps.filter((a) => a.name && a.url),
        }),
      });
      onNotify(t.common.save);
      onSaved();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to save settings");
    }
  };

  const sendTestAlert = async () => {
    setTestingNotif(true);
    try {
      const r = await apiFetch<{ message: string }>("/api/settings/test-notification", { method: "POST" });
      onNotify(r.message);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to send test alert");
    } finally {
      setTestingNotif(false);
    }
  };

  const changePassword = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/auth/password", {
        method: "POST",
        body: JSON.stringify({ current_password: curPass, new_password: newPass }),
      });
      setCurPass("");
      setNewPass("");
      onNotify("Password updated");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Password change failed");
    }
  };

  const addAdmin = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/auth/admins", {
        method: "POST",
        body: JSON.stringify({ username: newAdminUser.trim(), password: newAdminPass }),
      });
      setNewAdminUser("");
      setNewAdminPass("");
      onNotify("Admin created");
      await loadAll();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to add admin");
    }
  };

  const submitResetAdminPass = async (e: FormEvent) => {
    e.preventDefault();
    if (!resetTarget) return;
    try {
      await apiFetch(`/api/auth/admins/${encodeURIComponent(resetTarget)}/password`, {
        method: "PUT",
        body: JSON.stringify({ new_password: resetPassVal }),
      });
      setResetTarget(null);
      setResetPassVal("");
      onNotify("Admin password updated");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Password update failed");
    }
  };

  const confirmRemoveAdmin = async () => {
    if (!removeTarget) return;
    try {
      await apiFetch(`/api/auth/admins/${encodeURIComponent(removeTarget)}`, { method: "DELETE" });
      setRemoveTarget(null);
      onNotify("Admin removed");
      await loadAll();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to remove admin");
    }
  };

  const resetWizard = async () => {
    await apiFetch("/api/settings/reset-wizard", { method: "POST" });
    setWizardConfirm(false);
    onRerunWizard();
  };

  const tabs: { key: SettingsTab; label: string }[] = [
    { key: "general", label: t.settings.tabGeneral },
    { key: "modules", label: t.settings.tabModules },
    { key: "notifications", label: t.settings.tabNotifications },
    { key: "admins", label: t.settings.tabAdmins },
  ];

  const onTabKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const idx = tabs.findIndex((tb) => tb.key === tab);
    if (idx < 0) return;
    let nextIdx = -1;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % tabs.length;
    else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = tabs.length - 1;
    if (nextIdx >= 0) {
      e.preventDefault();
      setTab(tabs[nextIdx].key);
      const btn = e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')[nextIdx];
      btn?.focus();
      btn?.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  };

  return (
    <>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.settings.title}</h1>
          <p className="page-sub">{t.settings.sub}</p>
        </div>
        <div className="topbar-group">
          {hubUsername && (
            <span className="badge badge-os">
              {t.settings.signedInAs}: <code className="mono ltr">{hubUsername}</code>
            </span>
          )}
          <button type="button" className="btn btn-sm" onClick={() => setWizardConfirm(true)}>
            <RotateCcw size={14} aria-hidden="true" /> {t.settings.rerunWizard}
          </button>
        </div>
      </div>

      <div role="tablist" aria-label={t.settings.title} className="tablist" onKeyDown={onTabKeyDown}>
        {tabs.map((tb) => (
          <button
            key={tb.key}
            type="button"
            role="tab"
            id={`set-tab-${tb.key}`}
            aria-selected={tab === tb.key}
            onClick={(e) => {
              setTab(tb.key);
              e.currentTarget.scrollIntoView({ block: "nearest", inline: "nearest" });
            }}
          >
            {tb.label}
          </button>
        ))}
      </div>

      {/* Tabs 1-3 share one Config Save Form cleanly */}
      {tab !== "admins" && (
        <form onSubmit={saveConfig} style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
          {/* TAB 1: General, Shortcuts & Watched Folders */}
          <div role="tabpanel" aria-labelledby="set-tab-general" hidden={tab !== "general"}>
            <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
              {onNavigate && (
                <section className="card" style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.85rem" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", minWidth: 0, flex: "1 1 320px" }}>
                    <SquircleIcon kind="samba" size={18} />
                    <div style={{ display: "flex", flexDirection: "column", gap: "0.2rem" }}>
                      <h2 className="card-title">{t.settings.usersShortcutTitle}</h2>
                      <p className="field-hint" style={{ color: "var(--text-secondary)" }}>{t.settings.usersShortcutDesc}</p>
                    </div>
                  </div>
                  <button type="button" className="btn btn-sm" onClick={() => onNavigate("shares")}>
                    <span>{t.settings.openUsersPage}</span>
                    <ArrowUpRight size={14} aria-hidden="true" />
                  </button>
                </section>
              )}

              <section className="card">
                <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                  <SquircleIcon kind="os" size={18} />
                  <h2 className="card-title">{t.settings.general}</h2>
                </div>
                <div className="field">
                  <label htmlFor="st-name">{t.settings.appName}</label>
                  <input id="st-name" className="input" value={cfg.app.name} onChange={(e) => setCfg({ ...cfg, app: { ...cfg.app, name: e.target.value } })} />
                </div>
              </section>

              <section className="card">
                <div className="card-header">
                  <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                    <SquircleIcon kind="link" size={18} />
                    <h2 className="card-title">{t.settings.customApps}</h2>
                  </div>
                  <button type="button" className="btn btn-sm" onClick={() => setCfg({ ...cfg, custom_apps: [...cfg.custom_apps, { name: "", url: "http://", description: "", icon: "link" }] })}>
                    <Plus size={14} aria-hidden="true" /> {t.settings.addRow}
                  </button>
                </div>
                <p className="field-hint">{t.settings.customAppsHint}</p>
                {cfg.custom_apps.length === 0 ? (
                  <p className="field-hint">{t.settings.noCustomApps}</p>
                ) : (
                  <>
                    <div className="form-grid-row form-grid-header" style={{ gridTemplateColumns: "1fr 1.4fr 1fr auto" }}>
                      <span className="field-hint">{t.settings.colAppName}</span>
                      <span className="field-hint">{t.settings.colAppUrl}</span>
                      <span className="field-hint">{t.settings.colAppDesc}</span>
                      <span style={{ width: "2rem" }} aria-hidden="true" />
                    </div>
                    {cfg.custom_apps.map((app, idx) => (
                      <div key={idx} className="form-grid-row" style={{ gridTemplateColumns: "1fr 1.4fr 1fr auto" }}>
                        <input className="input" aria-label={t.settings.colAppName} placeholder={t.settings.colAppName} value={app.name} onChange={(e) => { const next = [...cfg.custom_apps]; next[idx] = { ...app, name: e.target.value }; setCfg({ ...cfg, custom_apps: next }); }} />
                        <input dir="ltr" className="input mono" autoComplete="off" autoCorrect="off" autoCapitalize="none" spellCheck={false} aria-label={t.settings.colAppUrl} placeholder="http://..." value={app.url} onChange={(e) => { const next = [...cfg.custom_apps]; next[idx] = { ...app, url: e.target.value }; setCfg({ ...cfg, custom_apps: next }); }} />
                        <input className="input" aria-label={t.settings.colAppDesc} placeholder={t.settings.colAppDesc} value={app.description} onChange={(e) => { const next = [...cfg.custom_apps]; next[idx] = { ...app, description: e.target.value }; setCfg({ ...cfg, custom_apps: next }); }} />
                        <button type="button" className="btn btn-danger btn-sm" aria-label="Remove" onClick={() => setCfg({ ...cfg, custom_apps: cfg.custom_apps.filter((_, i) => i !== idx) })}>
                          <Trash2 size={14} />
                        </button>
                      </div>
                    ))}
                  </>
                )}
              </section>

              <section className="card">
                <div className="card-header">
                  <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                    <SquircleIcon kind="backup" size={18} />
                    <h2 className="card-title">{t.settings.watchDirs}</h2>
                  </div>
                  <button type="button" className="btn btn-sm" onClick={() => setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: [...cfg.storage.custom_watch_dirs, { name: "", path: "/mnt/", backup_to_mirror: false }] } })}>
                    <Plus size={14} aria-hidden="true" /> {t.settings.addRow}
                  </button>
                </div>
                <p className="field-hint">{t.settings.watchDirsHint}</p>
                {cfg.storage.custom_watch_dirs.length === 0 ? (
                  <p className="field-hint">{t.settings.noWatchDirs}</p>
                ) : (
                  <>
                    <div className="form-grid-row form-grid-header" style={{ gridTemplateColumns: "1fr 1.8fr auto auto" }}>
                      <span className="field-hint">{t.settings.colWatchLabel}</span>
                      <span className="field-hint">{t.settings.colWatchPath}</span>
                      <span className="field-hint">{t.settings.colWatchMirror}</span>
                      <span style={{ width: "2rem" }} aria-hidden="true" />
                    </div>
                    {cfg.storage.custom_watch_dirs.map((w, idx) => (
                      <div key={idx} className="form-grid-row" style={{ gridTemplateColumns: "1fr 1.8fr auto auto" }}>
                        <input className="input" aria-label={t.settings.colWatchLabel} placeholder={t.settings.colWatchLabel} value={w.name} onChange={(e) => { const next = [...cfg.storage.custom_watch_dirs]; next[idx] = { ...w, name: e.target.value }; setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: next } }); }} />
                        <input dir="ltr" className="input mono" autoComplete="off" autoCorrect="off" autoCapitalize="none" spellCheck={false} aria-label={t.settings.colWatchPath} placeholder="/mnt/..." value={w.path} onChange={(e) => { const next = [...cfg.storage.custom_watch_dirs]; next[idx] = { ...w, path: e.target.value }; setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: next } }); }} />
                        <label className="pill-check">
                          <input type="checkbox" aria-label={t.settings.colWatchMirror} checked={Boolean(w.backup_to_mirror)} onChange={(e) => { const next = [...cfg.storage.custom_watch_dirs]; next[idx] = { ...w, backup_to_mirror: e.target.checked }; setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: next } }); }} />
                          <span>{t.settings.colWatchMirror}</span>
                        </label>
                        <button type="button" className="btn btn-danger btn-sm" aria-label="Remove" onClick={() => setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: cfg.storage.custom_watch_dirs.filter((_, i) => i !== idx) } })}>
                          <Trash2 size={14} />
                        </button>
                      </div>
                    ))}
                  </>
                )}
              </section>
            </div>
          </div>

          {/* TAB 2: Modules & Resource Thresholds */}
          <div role="tabpanel" aria-labelledby="set-tab-modules" hidden={tab !== "modules"}>
            <section className="card">
              <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                <SquircleIcon kind="os" size={18} />
                <h2 className="card-title">{t.settings.modules}</h2>
              </div>
              <div className="card-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))" }}>
                <label className="drive-box" style={{ flexDirection: "row", gap: "0.65rem", alignItems: "flex-start", cursor: "pointer" }}>
                  <input type="checkbox" style={{ marginBlockStart: "0.25rem", flexShrink: 0 }} checked={cfg.modules.immich.enabled} onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, immich: { ...cfg.modules.immich, enabled: e.target.checked } } })} />
                  <span style={{ display: "flex", flexDirection: "column", gap: "0.15rem" }}>
                    <strong className="ltr">Immich (:{cfg.modules.immich.port})</strong>
                    <span className="field-hint">{t.settings.modImmichDesc}</span>
                  </span>
                </label>
                <label className="drive-box" style={{ flexDirection: "row", gap: "0.65rem", alignItems: "flex-start", cursor: "pointer" }}>
                  <input type="checkbox" style={{ marginBlockStart: "0.25rem", flexShrink: 0 }} checked={cfg.modules.filebrowser.enabled} onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, filebrowser: { ...cfg.modules.filebrowser, enabled: e.target.checked } } })} />
                  <span style={{ display: "flex", flexDirection: "column", gap: "0.15rem" }}>
                    <strong className="ltr">FileBrowser ({cfg.modules.filebrowser.base_path})</strong>
                    <span className="field-hint">{t.settings.modFbDesc}</span>
                  </span>
                </label>
                <label className="drive-box" style={{ flexDirection: "row", gap: "0.65rem", alignItems: "flex-start", cursor: "pointer" }}>
                  <input type="checkbox" style={{ marginBlockStart: "0.25rem", flexShrink: 0 }} checked={cfg.modules.samba.enabled} onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, samba: { ...cfg.modules.samba, enabled: e.target.checked } } })} />
                  <span style={{ display: "flex", flexDirection: "column", gap: "0.15rem" }}>
                    <strong className="ltr">Samba</strong>
                    <span className="field-hint">{t.settings.modSambaDesc}</span>
                  </span>
                </label>
                <label className="drive-box" style={{ flexDirection: "row", gap: "0.65rem", alignItems: "flex-start", cursor: "pointer" }}>
                  <input type="checkbox" style={{ marginBlockStart: "0.25rem", flexShrink: 0 }} checked={cfg.modules.mirror_backup.enabled} onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, mirror_backup: { ...cfg.modules.mirror_backup, enabled: e.target.checked } } })} />
                  <span style={{ display: "flex", flexDirection: "column", gap: "0.15rem" }}>
                    <strong className="ltr">Mirror Backup</strong>
                    <span className="field-hint">{t.settings.modMirrorDesc}</span>
                  </span>
                </label>
              </div>
              <label
                className="drive-box"
                style={{
                  flexDirection: "row",
                  gap: "0.65rem",
                  alignItems: "center",
                  cursor: cfg.modules.mirror_backup.enabled ? "pointer" : "not-allowed",
                  opacity: cfg.modules.mirror_backup.enabled ? 1 : 0.55,
                }}
              >
                <input
                  type="checkbox"
                  style={{ flexShrink: 0 }}
                  disabled={!cfg.modules.mirror_backup.enabled}
                  checked={cfg.modules.mirror_backup.include_pc_data}
                  onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, mirror_backup: { ...cfg.modules.mirror_backup, include_pc_data: e.target.checked } } })}
                />
                <span style={{ display: "flex", flexDirection: "column", gap: "0.15rem" }}>
                  <span style={{ display: "flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap" }}>
                    <strong>{t.settings.modIncludePcTitle}</strong>
                    <span className="badge badge-neutral">{t.settings.modIncludePcSub}</span>
                  </span>
                  <span className="field-hint">{t.settings.modIncludePcDesc}</span>
                </span>
              </label>
              <div className="card-grid">
                <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                  <input
                    type="checkbox"
                    checked={cfg.modules.immich.ml_enabled ?? true}
                    onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, immich: { ...cfg.modules.immich, ml_enabled: e.target.checked } } })}
                  />
                  <span style={{ fontSize: "0.84rem" }}>{t.settings.immichMlEnabled}</span>
                </label>
                <div className="field">
                  <label htmlFor="st-im-mem">{t.settings.immichMemLimit}</label>
                  <input
                    id="st-im-mem"
                    type="number"
                    dir="ltr"
                    min={0}
                    max={65536}
                    step={256}
                    className="input mono"
                    value={cfg.modules.immich.memory_limit_mb ?? 0}
                    onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, immich: { ...cfg.modules.immich, memory_limit_mb: Number(e.target.value) || 0 } } })}
                  />
                </div>
                <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                  <input
                    type="checkbox"
                    checked={cfg.modules.caddy_https ?? false}
                    onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, caddy_https: e.target.checked } })}
                  />
                  <span style={{ fontSize: "0.84rem" }}>{t.settings.caddyHttpsLabel}</span>
                </label>
                <div className="field">
                  <label htmlFor="st-dwarn">{t.settings.diskWarnLabel}</label>
                  <input
                    id="st-dwarn"
                    type="number"
                    min={50}
                    max={98}
                    dir="ltr"
                    className="input mono"
                    value={cfg.storage.disk_warn_pct ?? 85}
                    onChange={(e) => setCfg({ ...cfg, storage: { ...cfg.storage, disk_warn_pct: Number(e.target.value) || 85 } })}
                  />
                </div>
                <div className="field">
                  <label htmlFor="st-twarn">{t.settings.tempWarnLabel}</label>
                  <input
                    id="st-twarn"
                    type="number"
                    min={40}
                    max={75}
                    dir="ltr"
                    className="input mono"
                    value={cfg.storage.temp_warn_c ?? 52}
                    onChange={(e) => setCfg({ ...cfg, storage: { ...cfg.storage, temp_warn_c: Number(e.target.value) || 52 } })}
                  />
                </div>
              </div>
            </section>
          </div>

          {/* TAB 3: Proactive Notifications & Two-Way Telegram Bot */}
          <div role="tabpanel" aria-labelledby="set-tab-notifications" hidden={tab !== "notifications"}>
            <section className="card">
              <div className="card-header" style={{ flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                  <SquircleIcon kind="backup" size={18} />
                  <div>
                    <h2 className="card-title">{t.settings.notificationsTitle}</h2>
                    <p className="field-hint">{t.settings.notificationsHint}</p>
                  </div>
                </div>
                <button type="button" className="btn btn-sm" disabled={testingNotif} onClick={sendTestAlert}>
                  <Bell size={13} aria-hidden="true" /> <Send size={13} aria-hidden="true" /> {t.settings.sendTestBtn}
                </button>
              </div>

              <div className="card-grid">
                <div className="field">
                  <label htmlFor="st-tg-tok">{t.settings.tgTokenLabel}</label>
                  <input
                    id="st-tg-tok"
                    dir="ltr"
                    type="password"
                    autoComplete="off"
                    className="input mono"
                    value={notif.telegram_bot_token}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, telegram_bot_token: e.target.value } })}
                  />
                </div>
                <div className="field">
                  <label htmlFor="st-tg-chat">{t.settings.tgChatLabel}</label>
                  <input
                    id="st-tg-chat"
                    dir="ltr"
                    className="input mono"
                    value={notif.telegram_chat_id}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, telegram_chat_id: e.target.value } })}
                  />
                </div>
                <div className="field">
                  <label htmlFor="st-tg-proxy">{t.settings.tgProxyLabel}</label>
                  <input
                    id="st-tg-proxy"
                    dir="ltr"
                    className="input mono"
                    placeholder="http://127.0.0.1:2081"
                    value={notif.telegram_proxy_url}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, telegram_proxy_url: e.target.value } })}
                  />
                  <span className="field-hint">{t.settings.tgProxyHint}</span>
                </div>
                <div className="field">
                  <label htmlFor="st-hook">{t.settings.webhookLabel}</label>
                  <input
                    id="st-hook"
                    dir="ltr"
                    className="input mono"
                    placeholder="https://..."
                    value={notif.webhook_url}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, webhook_url: e.target.value } })}
                  />
                </div>
              </div>

              <div className="drive-box" style={{ gap: "0.65rem" }}>
                <label style={{ display: "flex", alignItems: "flex-start", gap: "0.6rem", cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    style={{ marginBlockStart: "0.2rem" }}
                    checked={notif.telegram_bot_enabled}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, telegram_bot_enabled: e.target.checked } })}
                  />
                  <span style={{ display: "flex", flexDirection: "column", gap: "0.15rem" }}>
                    <span style={{ display: "flex", alignItems: "center", gap: "0.4rem", fontWeight: 600, fontSize: "0.86rem" }}>
                      <Bot size={15} aria-hidden="true" />
                      <span>{t.settings.tgBotEnabledLabel}</span>
                    </span>
                    <span className="field-hint">{t.settings.tgBotEnabledHint}</span>
                  </span>
                </label>

                <div className="card-grid" style={{ alignItems: "center" }}>
                  <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <input
                      type="checkbox"
                      checked={notif.daily_summary_enabled}
                      onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, daily_summary_enabled: e.target.checked } })}
                    />
                    <span style={{ fontSize: "0.84rem" }}>{t.settings.dailySummaryLabel}</span>
                  </label>
                  <div className="field">
                    <label htmlFor="st-digest-time">{t.settings.dailySummaryTimeLabel}</label>
                    <input
                      id="st-digest-time"
                      dir="ltr"
                      className="input mono"
                      placeholder="22:30"
                      value={notif.daily_summary_time}
                      onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, daily_summary_time: e.target.value } })}
                    />
                  </div>
                </div>
              </div>

              <div style={{ display: "flex", gap: "0.65rem", flexWrap: "wrap" }}>
                <label className={`pill-check ${notif.notify_on_backup_fail ? "active" : ""}`}>
                  <input
                    type="checkbox"
                    checked={notif.notify_on_backup_fail}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, notify_on_backup_fail: e.target.checked } })}
                  />
                  <span>{t.settings.notifyBackupFail}</span>
                </label>
                <label className={`pill-check ${notif.notify_on_backup_success ? "active" : ""}`}>
                  <input
                    type="checkbox"
                    checked={notif.notify_on_backup_success}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, notify_on_backup_success: e.target.checked } })}
                  />
                  <span>{t.settings.notifyBackupSuccess}</span>
                </label>
                <label className={`pill-check ${notif.notify_on_security ? "active" : ""}`}>
                  <input
                    type="checkbox"
                    checked={notif.notify_on_security}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, notify_on_security: e.target.checked } })}
                  />
                  <span>{t.settings.notifySecurity}</span>
                </label>
              </div>
            </section>
          </div>

          <div className="card" style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem" }}>
            <span className="field-hint">{t.settings.saveBannerHint}</span>
            <button type="submit" className="btn btn-primary">{t.common.save}</button>
          </div>
        </form>
      )}

      {/* TAB 4: Multi-Admin Management & Password Security */}
      <div role="tabpanel" aria-labelledby="set-tab-admins" hidden={tab !== "admins"}>
        <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
          <section className="card">
            <div className="card-header" style={{ flexWrap: "wrap" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                <SquircleIcon kind="lock" size={18} />
                <div>
                  <h2 className="card-title">{t.settings.adminsTitle}</h2>
                  <p className="field-hint">{t.settings.adminsHint}</p>
                </div>
              </div>
              {hubUsername && (
                <StatusBadge kind="os" label={`${t.settings.signedInAs}: ${hubUsername}`} />
              )}
            </div>

            {admins.length > 0 && (
              <div tabIndex={0} role="region" aria-label={t.settings.adminsTitle} className="table-wrapper">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th scope="col">{t.settings.colAdminUser}</th>
                      <th scope="col">{t.settings.colAdminRole}</th>
                      <th scope="col">{t.settings.colLastLogin}</th>
                      <th scope="col">{t.services.colActions}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {admins.map((adm) => (
                      <tr key={adm.username}>
                        <td>
                          <span className="mono ltr">{adm.username}</span>
                          {adm.is_current && (
                            <span className="badge badge-ok" style={{ marginInlineStart: "0.45rem" }}>
                              {lang === "fa" ? "نشست فعلی" : "Current"}
                            </span>
                          )}
                        </td>
                        <td>
                          <StatusBadge
                            kind={adm.role === "owner" ? "os" : "info"}
                            label={adm.role === "owner" ? t.settings.roleOwner : t.settings.roleAdmin}
                          />
                        </td>
                        <td className="stat-meta mono ltr">
                          {adm.last_login ? `${adm.last_login}${adm.last_ip ? ` · ${adm.last_ip}` : ""}` : "—"}
                        </td>
                        <td>
                          <div className="topbar-group">
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => {
                                setResetTarget(adm.username);
                                setResetPassVal("");
                              }}
                            >
                              <KeyRound size={13} aria-hidden="true" /> {t.settings.resetPassBtn}
                            </button>
                            {adm.role !== "owner" && !adm.is_current && (
                              <button
                                type="button"
                                className="btn btn-danger btn-sm"
                                onClick={() => setRemoveTarget(adm.username)}
                              >
                                <Trash2 size={13} aria-hidden="true" /> {t.shares.revokeUserBtn}
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <form onSubmit={addAdmin} style={{ borderBlockStart: "1px solid var(--border-hairline)", paddingBlockStart: "0.85rem", display: "flex", flexDirection: "column", gap: "0.65rem" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", fontWeight: 600, fontSize: "0.86rem" }}>
                <UserPlus size={15} aria-hidden="true" />
                <span>{t.settings.addAdminTitle}</span>
              </div>
              <div className="form-grid-row" style={{ gridTemplateColumns: "1fr 1fr auto" }}>
                <input
                  className="input mono"
                  dir="ltr"
                  required
                  minLength={2}
                  maxLength={32}
                  pattern="[A-Za-z0-9_\-]+"
                  placeholder={t.auth.username}
                  aria-label={t.auth.username}
                  value={newAdminUser}
                  onChange={(e) => setNewAdminUser(e.target.value)}
                />
                <input
                  type="password"
                  className="input"
                  required
                  minLength={6}
                  placeholder={t.auth.password}
                  aria-label={t.auth.password}
                  value={newAdminPass}
                  onChange={(e) => setNewAdminPass(e.target.value)}
                />
                <button type="submit" className="btn btn-primary">{t.settings.addAdminBtn}</button>
              </div>
            </form>
          </section>

          <form className="card" onSubmit={changePassword}>
            <div className="card-header" style={{ flexWrap: "wrap" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                <ShieldCheck size={18} aria-hidden="true" style={{ color: "var(--accent)" }} />
                <h2 className="card-title">{t.settings.security}</h2>
              </div>
              {hubUsername && (
                <span className="badge badge-os">
                  {t.settings.adminAccountBadge}: <code className="mono ltr" style={{ marginInlineStart: "0.3rem" }}>{hubUsername}</code>
                </span>
              )}
            </div>
            <div className="card-grid" style={{ alignItems: "start" }}>
              <div className="field">
                <label htmlFor="st-cp">{t.settings.curPass}</label>
                <span id="st-cp-hint" className="field-hint">{t.settings.curPassHint}</span>
                <div className="pass-wrap">
                  <input id="st-cp" type={showCurPass ? "text" : "password"} className="input" required autoComplete="current-password" aria-describedby="st-cp-hint" value={curPass} onChange={(e) => setCurPass(e.target.value)} />
                  <button
                    type="button"
                    className="pass-eye"
                    aria-pressed={showCurPass}
                    aria-label={showCurPass ? "Hide password" : "Show password"}
                    onClick={() => setShowCurPass((v) => !v)}
                  >
                    {showCurPass ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
                  </button>
                </div>
              </div>
              <div className="field">
                <label htmlFor="st-np">{t.settings.newPass}</label>
                <span id="st-np-hint" className="field-hint">{t.auth.minLen}</span>
                <div className="pass-wrap">
                  <input id="st-np" type={showNewPass ? "text" : "password"} className="input" required minLength={6} autoComplete="new-password" aria-describedby="st-np-hint" value={newPass} onChange={(e) => setNewPass(e.target.value)} />
                  <button
                    type="button"
                    className="pass-eye"
                    aria-pressed={showNewPass}
                    aria-label={showNewPass ? "Hide password" : "Show password"}
                    onClick={() => setShowNewPass((v) => !v)}
                  >
                    {showNewPass ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
                  </button>
                </div>
              </div>
            </div>
            <div>
              <button type="submit" className="btn">{t.settings.changePass}</button>
            </div>
          </form>
        </div>
      </div>

      <DialogModal
        open={Boolean(resetTarget)}
        title={`${t.settings.resetPassBtn}: ${resetTarget ?? ""}`}
        onClose={() => setResetTarget(null)}
        closeLabel={t.common.close}
      >
        <form onSubmit={submitResetAdminPass} style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
          <div className="field">
            <label htmlFor="adm-reset-pw">{t.settings.newPass}</label>
            <input
              id="adm-reset-pw"
              type="password"
              className="input"
              required
              minLength={6}
              value={resetPassVal}
              onChange={(e) => setResetPassVal(e.target.value)}
            />
            <span className="field-hint">{t.auth.minLen}</span>
          </div>
          <div className="topbar-group">
            <button type="submit" className="btn btn-primary">{t.common.save}</button>
            <button type="button" className="btn" onClick={() => setResetTarget(null)}>{t.common.cancel}</button>
          </div>
        </form>
      </DialogModal>

      <ConfirmModal
        open={Boolean(removeTarget)}
        title={t.settings.removeAdminConfirmTitle}
        message={`${t.settings.removeAdminConfirmMsg} (${removeTarget ?? ""})`}
        confirmLabel={t.shares.revokeUserBtn}
        danger
        onCancel={() => setRemoveTarget(null)}
        onConfirm={confirmRemoveAdmin}
      />

      <ConfirmModal
        open={wizardConfirm}
        title={t.settings.rerunWizardConfirmTitle}
        message={t.settings.rerunWizardConfirmMsg}
        confirmLabel={t.settings.rerunWizard}
        danger={false}
        onCancel={() => setWizardConfirm(false)}
        onConfirm={resetWizard}
      />
    </>
  );
}
