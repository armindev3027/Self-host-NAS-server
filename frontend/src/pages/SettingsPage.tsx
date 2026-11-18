import { ArrowUpRight, Eye, EyeOff, Plus, RotateCcw, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { apiFetch } from "../api/client";
import type { Lang, PageKey, ThemeMode } from "../api/types";
import { SquircleIcon } from "../components/SquircleIcon";
import { useI18n } from "../i18n";

interface SettingsPayload {
  app: { name: string; language: Lang; theme: ThemeMode };
  storage: { custom_watch_dirs: { name: string; path: string }[] };
  modules: {
    immich: { enabled: boolean; port: number };
    filebrowser: { enabled: boolean; base_path: string; backend_port: number; webdav_source: string };
    samba: { enabled: boolean; shares: { name: string; path: string; description: string }[] };
    mirror_backup: { enabled: boolean; include_pc_data: boolean };
  };
  custom_apps: { name: string; url: string; description: string; icon: string }[];
}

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
  const { t } = useI18n();
  const [cfg, setCfg] = useState<SettingsPayload | null>(null);
  const [curPass, setCurPass] = useState("");
  const [newPass, setNewPass] = useState("");
  const [showCurPass, setShowCurPass] = useState(false);
  const [showNewPass, setShowNewPass] = useState(false);

  useEffect(() => {
    apiFetch<SettingsPayload>("/api/settings/config").then(setCfg).catch(() => undefined);
  }, []);

  if (!cfg) return <div className="card">{t.common.loading}</div>;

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
          filebrowser_enabled: cfg.modules.filebrowser.enabled,
          filebrowser_base_path: cfg.modules.filebrowser.base_path,
          filebrowser_port: Number(cfg.modules.filebrowser.backend_port),
          filebrowser_webdav_source: cfg.modules.filebrowser.webdav_source,
          samba_enabled: cfg.modules.samba.enabled,
          samba_shares: cfg.modules.samba.shares,
          mirror_enabled: cfg.modules.mirror_backup.enabled,
          mirror_include_pc_data: cfg.modules.mirror_backup.include_pc_data,
          custom_watch_dirs: cfg.storage.custom_watch_dirs.filter((w) => w.name && w.path),
          custom_apps: cfg.custom_apps.filter((a) => a.name && a.url),
        }),
      });
      onNotify("Settings saved");
      onSaved();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to save settings");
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

  const resetWizard = async () => {
    await apiFetch("/api/settings/reset-wizard", { method: "POST" });
    onRerunWizard();
  };

  return (
    <>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.settings.title}</h1>
          <p className="page-sub">{t.settings.sub}</p>
        </div>
        <button type="button" className="btn btn-sm" onClick={resetWizard}>
          <RotateCcw size={14} aria-hidden="true" /> {t.settings.rerunWizard}
        </button>
      </div>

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

      <form onSubmit={saveConfig} style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
        <section className="card">
          <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
            <SquircleIcon kind="os" size={18} />
            <h2 className="card-title">{t.settings.general} & {t.settings.modules}</h2>
          </div>
          <div className="field">
            <label htmlFor="st-name">{t.settings.appName}</label>
            <input id="st-name" className="input" value={cfg.app.name} onChange={(e) => setCfg({ ...cfg, app: { ...cfg.app, name: e.target.value } })} />
          </div>
          <div className="card-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))" }}>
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
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1.4fr 1fr auto", gap: "0.5rem" }}>
                <span className="field-hint">{t.settings.colAppName}</span>
                <span className="field-hint">{t.settings.colAppUrl}</span>
                <span className="field-hint">{t.settings.colAppDesc}</span>
                <span style={{ width: "2rem" }} aria-hidden="true" />
              </div>
              {cfg.custom_apps.map((app, idx) => (
                <div key={idx} style={{ display: "grid", gridTemplateColumns: "1fr 1.4fr 1fr auto", gap: "0.5rem" }}>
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
            <button type="button" className="btn btn-sm" onClick={() => setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: [...cfg.storage.custom_watch_dirs, { name: "", path: "/mnt/" }] } })}>
              <Plus size={14} aria-hidden="true" /> {t.settings.addRow}
            </button>
          </div>
          <p className="field-hint">{t.settings.watchDirsHint}</p>
          {cfg.storage.custom_watch_dirs.length === 0 ? (
            <p className="field-hint">{t.settings.noWatchDirs}</p>
          ) : (
            <>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 2fr auto", gap: "0.5rem" }}>
                <span className="field-hint">{t.settings.colWatchLabel}</span>
                <span className="field-hint">{t.settings.colWatchPath}</span>
                <span style={{ width: "2rem" }} aria-hidden="true" />
              </div>
              {cfg.storage.custom_watch_dirs.map((w, idx) => (
                <div key={idx} style={{ display: "grid", gridTemplateColumns: "1fr 2fr auto", gap: "0.5rem" }}>
                  <input className="input" aria-label={t.settings.colWatchLabel} placeholder={t.settings.colWatchLabel} value={w.name} onChange={(e) => { const next = [...cfg.storage.custom_watch_dirs]; next[idx] = { ...w, name: e.target.value }; setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: next } }); }} />
                  <input dir="ltr" className="input mono" autoComplete="off" autoCorrect="off" autoCapitalize="none" spellCheck={false} aria-label={t.settings.colWatchPath} placeholder="/mnt/..." value={w.path} onChange={(e) => { const next = [...cfg.storage.custom_watch_dirs]; next[idx] = { ...w, path: e.target.value }; setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: next } }); }} />
                  <button type="button" className="btn btn-danger btn-sm" aria-label="Remove" onClick={() => setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: cfg.storage.custom_watch_dirs.filter((_, i) => i !== idx) } })}>
                    <Trash2 size={14} />
                  </button>
                </div>
              ))}
            </>
          )}
        </section>

        <div className="card" style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem" }}>
          <span className="field-hint">{t.settings.saveBannerHint}</span>
          <button type="submit" className="btn btn-primary">{t.common.save}</button>
        </div>
      </form>

      <form className="card" onSubmit={changePassword}>
        <div className="card-header" style={{ flexWrap: "wrap" }}>
          <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
            <SquircleIcon kind="lock" size={18} />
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
    </>
  );
}
