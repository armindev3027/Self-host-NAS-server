import { Plus, RotateCcw, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { apiFetch } from "../api/client";
import type { Lang, ThemeMode } from "../api/types";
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
  onSaved,
  onRerunWizard,
  onNotify,
}: {
  onSaved: () => void;
  onRerunWizard: () => void;
  onNotify: (msg: string) => void;
}) {
  const { t } = useI18n();
  const [cfg, setCfg] = useState<SettingsPayload | null>(null);
  const [curPass, setCurPass] = useState("");
  const [newPass, setNewPass] = useState("");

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
          <div className="card-grid">
            <label style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
              <input type="checkbox" checked={cfg.modules.immich.enabled} onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, immich: { ...cfg.modules.immich, enabled: e.target.checked } } })} />
              <span>Immich (:{cfg.modules.immich.port})</span>
            </label>
            <label style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
              <input type="checkbox" checked={cfg.modules.filebrowser.enabled} onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, filebrowser: { ...cfg.modules.filebrowser, enabled: e.target.checked } } })} />
              <span>FileBrowser ({cfg.modules.filebrowser.base_path})</span>
            </label>
            <label style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
              <input type="checkbox" checked={cfg.modules.samba.enabled} onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, samba: { ...cfg.modules.samba, enabled: e.target.checked } } })} />
              <span>Samba</span>
            </label>
            <label style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
              <input type="checkbox" checked={cfg.modules.mirror_backup.enabled} onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, mirror_backup: { ...cfg.modules.mirror_backup, enabled: e.target.checked } } })} />
              <span>Mirror Backup</span>
            </label>
            <label style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
              <input type="checkbox" checked={cfg.modules.mirror_backup.include_pc_data} onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, mirror_backup: { ...cfg.modules.mirror_backup, include_pc_data: e.target.checked } } })} />
              <span>{t.wizard.includePc}</span>
            </label>
          </div>
        </section>

        <section className="card">
          <div className="card-header">
            <h2 className="card-title">{t.settings.customApps}</h2>
            <button type="button" className="btn btn-sm" onClick={() => setCfg({ ...cfg, custom_apps: [...cfg.custom_apps, { name: "", url: "http://", description: "", icon: "link" }] })}>
              <Plus size={14} /> {t.settings.addRow}
            </button>
          </div>
          {cfg.custom_apps.map((app, idx) => (
            <div key={idx} style={{ display: "grid", gridTemplateColumns: "1fr 1.4fr 1fr auto", gap: "0.5rem" }}>
              <input className="input" placeholder="Name" value={app.name} onChange={(e) => { const next = [...cfg.custom_apps]; next[idx] = { ...app, name: e.target.value }; setCfg({ ...cfg, custom_apps: next }); }} />
              <input dir="ltr" className="input mono" placeholder="http://..." value={app.url} onChange={(e) => { const next = [...cfg.custom_apps]; next[idx] = { ...app, url: e.target.value }; setCfg({ ...cfg, custom_apps: next }); }} />
              <input className="input" placeholder="Description" value={app.description} onChange={(e) => { const next = [...cfg.custom_apps]; next[idx] = { ...app, description: e.target.value }; setCfg({ ...cfg, custom_apps: next }); }} />
              <button type="button" className="btn btn-danger btn-sm" aria-label="Remove" onClick={() => setCfg({ ...cfg, custom_apps: cfg.custom_apps.filter((_, i) => i !== idx) })}>
                <Trash2 size={14} />
              </button>
            </div>
          ))}
        </section>

        <section className="card">
          <div className="card-header">
            <h2 className="card-title">{t.settings.watchDirs}</h2>
            <button type="button" className="btn btn-sm" onClick={() => setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: [...cfg.storage.custom_watch_dirs, { name: "", path: "/mnt/" }] } })}>
              <Plus size={14} /> {t.settings.addRow}
            </button>
          </div>
          {cfg.storage.custom_watch_dirs.map((w, idx) => (
            <div key={idx} style={{ display: "grid", gridTemplateColumns: "1fr 2fr auto", gap: "0.5rem" }}>
              <input className="input" placeholder="Label" value={w.name} onChange={(e) => { const next = [...cfg.storage.custom_watch_dirs]; next[idx] = { ...w, name: e.target.value }; setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: next } }); }} />
              <input dir="ltr" className="input mono" placeholder="/mnt/..." value={w.path} onChange={(e) => { const next = [...cfg.storage.custom_watch_dirs]; next[idx] = { ...w, path: e.target.value }; setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: next } }); }} />
              <button type="button" className="btn btn-danger btn-sm" aria-label="Remove" onClick={() => setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: cfg.storage.custom_watch_dirs.filter((_, i) => i !== idx) } })}>
                <Trash2 size={14} />
              </button>
            </div>
          ))}
        </section>

        <div>
          <button type="submit" className="btn btn-primary">{t.common.save}</button>
        </div>
      </form>

      <form className="card" onSubmit={changePassword}>
        <h2 className="card-title">{t.settings.security}</h2>
        <div className="card-grid">
          <div className="field">
            <label htmlFor="st-cp">{t.settings.curPass}</label>
            <input id="st-cp" type="password" className="input" required value={curPass} onChange={(e) => setCurPass(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="st-np">{t.settings.newPass}</label>
            <input id="st-np" type="password" className="input" required minLength={6} value={newPass} onChange={(e) => setNewPass(e.target.value)} />
          </div>
        </div>
        <div>
          <button type="submit" className="btn">{t.settings.changePass}</button>
        </div>
      </form>
    </>
  );
}
