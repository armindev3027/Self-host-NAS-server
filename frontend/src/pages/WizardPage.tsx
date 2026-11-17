import { HardDrive, Layers, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { apiFetch } from "../api/client";
import type { CandidateMount, IsolationReport } from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import { ThemeLangBar } from "../components/ThemeLangBar";
import { useI18n } from "../i18n";
import { useThemeMode } from "../utils/theme";

interface WizardStatePayload {
  config: {
    app: { name: string; language: "en" | "fa"; theme: "system" | "dark" | "light" };
    storage: { live_path: string; pc_data_path: string; backup_path: string; archive_path: string };
    modules: {
      immich: { enabled: boolean; port: number };
      filebrowser: { enabled: boolean; backend_port: number };
      samba: { enabled: boolean };
      mirror_backup: { enabled: boolean; include_pc_data: boolean; schedule_mode: "5x" | "1x"; single_time: string };
    };
  };
  candidate_mounts: CandidateMount[];
  isolation: IsolationReport;
}

export function WizardPage({ onCompleted }: { onCompleted: () => void }) {
  const { lang, t } = useI18n();
  const { theme } = useThemeMode();
  const [step, setStep] = useState(1);
  const [mounts, setMounts] = useState<CandidateMount[]>([]);
  const [isolation, setIsolation] = useState<IsolationReport | null>(null);
  const [appName, setAppName] = useState("Self-Host NAS");
  const [livePath, setLivePath] = useState("/mnt/disk1");
  const [pcPath, setPcPath] = useState("");
  const [backupPath, setBackupPath] = useState("");
  const [immichOn, setImmichOn] = useState(true);
  const [fbOn, setFbOn] = useState(true);
  const [sambaOn, setSambaOn] = useState(true);
  const [mirrorOn, setMirrorOn] = useState(true);
  const [includePc, setIncludePc] = useState(false);
  const [schedMode, setSchedMode] = useState<"5x" | "1x">("5x");
  const [singleTime, setSingleTime] = useState("02:00");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    apiFetch<WizardStatePayload>("/api/wizard/state").then((data) => {
      setMounts(data.candidate_mounts);
      setIsolation(data.isolation);
      setAppName(data.config.app.name);
      setLivePath(data.config.storage.live_path);
      setPcPath(data.config.storage.pc_data_path);
      setBackupPath(data.config.storage.backup_path);
      setImmichOn(data.config.modules.immich.enabled);
      setFbOn(data.config.modules.filebrowser.enabled);
      setSambaOn(data.config.modules.samba.enabled);
      setMirrorOn(data.config.modules.mirror_backup.enabled);
      setIncludePc(data.config.modules.mirror_backup.include_pc_data);
      setSchedMode(data.config.modules.mirror_backup.schedule_mode);
      setSingleTime(data.config.modules.mirror_backup.single_time);
    }).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!livePath) return;
    apiFetch<{ isolation: IsolationReport }>("/api/wizard/validate-storage", {
      method: "POST",
      body: JSON.stringify({ live_path: livePath, pc_data_path: pcPath, backup_path: backupPath }),
    }).then((r) => setIsolation(r.isolation)).catch(() => undefined);
  }, [livePath, pcPath, backupPath]);

  const applySetup = async () => {
    setBusy(true);
    setErr("");
    try {
      await apiFetch("/api/wizard/apply", {
        method: "POST",
        body: JSON.stringify({
          app_name: appName,
          language: lang,
          theme,
          live_path: livePath,
          pc_data_path: pcPath,
          backup_path: backupPath,
          enable_immich: immichOn,
          enable_filebrowser: fbOn,
          enable_samba: sambaOn,
          enable_mirror_backup: mirrorOn && Boolean(backupPath),
          include_pc_data_in_backup: includePc,
          schedule_mode: schedMode,
          single_time: singleTime,
        }),
      });
      onCompleted();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save wizard configuration");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-stage">
      <div className="auth-card" style={{ maxInlineSize: "680px" }}>
        <div className="card-header">
          <div>
            <h1 style={{ fontSize: "1.25rem", fontWeight: 700 }}>{t.wizard.title}</h1>
            <p className="page-sub">{t.wizard.sub}</p>
          </div>
          <ThemeLangBar />
        </div>

        <div className="segmented" style={{ inlineSize: "100%", justifyContent: "space-between" }}>
          <button type="button" style={{ flex: 1 }} aria-pressed={step === 1} onClick={() => setStep(1)}>{t.wizard.step1}</button>
          <button type="button" style={{ flex: 1 }} aria-pressed={step === 2} onClick={() => setStep(2)}>{t.wizard.step2}</button>
          <button type="button" style={{ flex: 1 }} aria-pressed={step === 3} onClick={() => setStep(3)}>{t.wizard.step3}</button>
        </div>

        {step === 1 && (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
            <div className="field">
              <label htmlFor="wiz-name">{t.settings.appName}</label>
              <input id="wiz-name" className="input" value={appName} onChange={(e) => setAppName(e.target.value)} />
            </div>

            <div className="field">
              <label htmlFor="wiz-live">{t.wizard.livePath}</label>
              <select id="wiz-live" className="select" value={livePath} onChange={(e) => setLivePath(e.target.value)}>
                {mounts.map((m) => (
                  <option key={m.target} value={m.target}>
                    {`\u2066${m.target} — ${m.size_h} (${m.avail_h} free · ${m.physical_disks.join(", ")})\u2069`}
                  </option>
                ))}
                {!mounts.some((m) => m.target === livePath) && <option value={livePath}>{livePath}</option>}
              </select>
            </div>

            <div className="field">
              <label htmlFor="wiz-pc">{t.wizard.pcPath}</label>
              <select id="wiz-pc" className="select" value={pcPath} onChange={(e) => setPcPath(e.target.value)}>
                <option value="">{t.wizard.noneOption}</option>
                {mounts.map((m) => (
                  <option key={m.target} value={m.target}>
                    {`\u2066${m.target} — ${m.size_h} (${m.avail_h} free · ${m.physical_disks.join(", ")})\u2069`}
                  </option>
                ))}
                {pcPath && !mounts.some((m) => m.target === pcPath) && <option value={pcPath}>{pcPath}</option>}
              </select>
            </div>

            <div className="field">
              <label htmlFor="wiz-bk">{t.wizard.backupPath}</label>
              <select id="wiz-bk" className="select" value={backupPath} onChange={(e) => setBackupPath(e.target.value)}>
                <option value="">{t.wizard.noneOption}</option>
                {mounts.map((m) => (
                  <option key={m.target} value={m.target}>
                    {`\u2066${m.target} — ${m.size_h} (${m.avail_h} free · ${m.physical_disks.join(", ")})\u2069`}
                  </option>
                ))}
                {backupPath && !mounts.some((m) => m.target === backupPath) && <option value={backupPath}>{backupPath}</option>}
              </select>
            </div>

            {backupPath && isolation && (
              <div style={{ padding: "0.75rem", borderRadius: "var(--radius-sm)", background: isolation.isolated ? "var(--ok-soft)" : "var(--warn-soft)" }}>
                <StatusBadge kind={isolation.isolated ? "ok" : "warn"} label={isolation.isolated ? t.wizard.isolatedOk : t.wizard.sameDiskWarn} />
              </div>
            )}
          </div>
        )}

        {step === 2 && (
          <div className="card-grid">
            {[
              { id: "m-im", icon: HardDrive, checked: immichOn, set: setImmichOn, title: t.wizard.immichTitle, desc: t.wizard.immichDesc },
              { id: "m-fb", icon: Layers, checked: fbOn, set: setFbOn, title: t.wizard.fbTitle, desc: t.wizard.fbDesc },
              { id: "m-smb", icon: HardDrive, checked: sambaOn, set: setSambaOn, title: t.wizard.sambaTitle, desc: t.wizard.sambaDesc },
              { id: "m-bk", icon: ShieldCheck, checked: mirrorOn, set: setMirrorOn, title: t.wizard.mirrorTitle, desc: t.wizard.mirrorDesc },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <label key={item.id} htmlFor={item.id} className="card" style={{ cursor: "pointer", padding: "0.9rem" }}>
                  <div className="card-header">
                    <span style={{ display: "inline-flex", alignItems: "center", gap: "0.5rem", fontWeight: 600 }}>
                      <Icon size={16} aria-hidden="true" />
                      {item.title}
                    </span>
                    <input id={item.id} type="checkbox" checked={item.checked} onChange={(e) => item.set(e.target.checked)} />
                  </div>
                  <span className="field-hint">{item.desc}</span>
                </label>
              );
            })}
          </div>
        )}

        {step === 3 && (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
            {mirrorOn && backupPath && (
              <>
                <div className="field">
                  <label>{t.backups.schedule}</label>
                  <div className="segmented">
                    <button type="button" aria-pressed={schedMode === "5x"} onClick={() => setSchedMode("5x")}>{t.backups.mode5x}</button>
                    <button type="button" aria-pressed={schedMode === "1x"} onClick={() => setSchedMode("1x")}>{t.backups.mode1x}</button>
                  </div>
                </div>
                {schedMode === "1x" && (
                  <div className="field">
                    <label htmlFor="wiz-time">Time (HH:MM)</label>
                    <input id="wiz-time" dir="ltr" className="input mono" value={singleTime} onChange={(e) => setSingleTime(e.target.value)} />
                  </div>
                )}
                {pcPath && (
                  <label htmlFor="wiz-inc-pc" style={{ display: "flex", alignItems: "center", gap: "0.5rem", fontSize: "0.86rem" }}>
                    <input id="wiz-inc-pc" type="checkbox" checked={includePc} onChange={(e) => setIncludePc(e.target.checked)} />
                    <span>{t.wizard.includePc}</span>
                  </label>
                )}
              </>
            )}

            <div className="card" style={{ background: "var(--bg-subtle)", boxShadow: "none" }}>
              <div className="mono" style={{ fontSize: "0.8rem", display: "grid", gap: "0.3rem" }}>
                <div>Live: {livePath}</div>
                <div>PC-Data: {pcPath || "—"}</div>
                <div>Backup HDD: {backupPath || "—"}</div>
                <div>Modules: {[immichOn && "Immich", fbOn && "Files", sambaOn && "Samba", mirrorOn && backupPath && "Mirror"].filter(Boolean).join(", ")}</div>
              </div>
            </div>
          </div>
        )}

        {err && <div className="badge badge-danger">{err}</div>}

        <div className="card-header">
          {step > 1 ? (
            <button type="button" className="btn" onClick={() => setStep((s) => s - 1)}>{t.wizard.back}</button>
          ) : <span />}
          {step < 3 ? (
            <button type="button" className="btn btn-primary" onClick={() => setStep((s) => s + 1)}>{t.wizard.next}</button>
          ) : (
            <button type="button" className="btn btn-primary" disabled={busy} onClick={applySetup}>
              {busy ? t.common.loading : t.wizard.finish}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
