import { Cpu, HardDrive, Layers, Rocket, ShieldCheck, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { ApiError, apiFetch } from "../api/client";
import type {
  CandidateMount,
  DiskTopology,
  DiskVolume,
  HardwareProfile,
  IsolationReport,
  PhysicalDrive,
  PreflightAlert,
  StorageRecommendation,
} from "../api/types";
import { DriveTopology } from "../components/DriveTopology";
import { ConfirmModal } from "../components/ConfirmModal";
import { MountModal } from "../components/MountModal";
import { PreflightAlerts } from "../components/PreflightAlerts";
import { PrepareRawDiskModal } from "../components/PrepareRawDiskModal";
import { ProDisclosure } from "../components/ProDisclosure";
import { SquircleIcon } from "../components/SquircleIcon";
import { StatusBadge } from "../components/StatusBadge";
import { ThemeLangBar } from "../components/ThemeLangBar";
import { StoragePlanPreview, type StoragePlan } from "../components/StoragePlanPreview";
import { useI18n } from "../i18n";
import { useThemeMode } from "../utils/theme";

interface WizardStatePayload {
  config: {
    app: { name: string; language: "en" | "fa"; theme: "system" | "dark" | "light"; wizard_completed?: boolean };
    storage: { live_path: string; pc_data_path: string; backup_path: string; archive_path: string; single_disk_mode?: boolean };
    modules: {
      immich: { enabled: boolean; port: number; ml_enabled?: boolean; memory_limit_mb?: number };
      filebrowser: { enabled: boolean; backend_port: number };
      samba: { enabled: boolean };
      mirror_backup: { enabled: boolean; include_pc_data: boolean; schedule_mode: "5x" | "1x"; single_time: string };
    };
  };
  candidate_mounts: CandidateMount[];
  isolation: IsolationReport;
  topology?: DiskTopology;
  alerts?: PreflightAlert[];
  hardware?: HardwareProfile;
  storage_recommendation?: StorageRecommendation;
}

export function WizardPage({ onCompleted, owner = false }: {
  onCompleted: (queued?: boolean, message?: string) => Promise<boolean>;
  owner?: boolean;
}) {
  const { lang, t } = useI18n();
  const { theme } = useThemeMode();
  const [step, setStep] = useState(1);
  const [mounts, setMounts] = useState<CandidateMount[]>([]);
  const [topology, setTopology] = useState<DiskTopology | null>(null);
  const [alerts, setAlerts] = useState<PreflightAlert[]>([]);
  const [hw, setHw] = useState<HardwareProfile | null>(null);
  const [rec, setRec] = useState<StorageRecommendation | null>(null);
  const [mountTarget, setMountTarget] = useState<DiskVolume | null>(null);
  const [rawTarget, setRawTarget] = useState<PhysicalDrive | null>(null);

  const [appName, setAppName] = useState("Self-Host NAS");
  const [livePath, setLivePath] = useState("");
  const [pcPath, setPcPath] = useState("");
  const [backupPath, setBackupPath] = useState("");
  const [immichOn, setImmichOn] = useState(true);
  const [immichMlOn, setImmichMlOn] = useState(true);
  const [fbOn, setFbOn] = useState(true);
  const [sambaOn, setSambaOn] = useState(true);
  const [mirrorOn, setMirrorOn] = useState(true);
  const [includePc, setIncludePc] = useState(false);
  const [schedMode, setSchedMode] = useState<"5x" | "1x">("5x");
  const [singleTime, setSingleTime] = useState("02:00");
  const [syncAdminLan, setSyncAdminLan] = useState(false);
  const [adminLanPass, setAdminLanPass] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [preview, setPreview] = useState<StoragePlan | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const composeBlocked = hw?.docker_ready === false;
  const canApply = owner && !busy && !uncertain && preview?.selected?.eligible && preview.selected.path === livePath;
  const composeMessage = lang === "fa"
    ? "برای نصب Immich و FileBrowser، ‏Docker و Compose باید آماده باشند. می‌توانید این دو را بعداً فعال کنید."
    : "Immich and FileBrowser require ready Docker and Compose. You can enable these apps after setup.";

  const loadWizardState = () => {
    setErr("");
    apiFetch<WizardStatePayload>("/api/wizard/state", { signal: AbortSignal.timeout(30000) })
      .then((data) => {
        setErr("");
        setMounts(data.candidate_mounts);
        setTopology(data.topology ?? null);
        setAlerts(data.alerts ?? []);
        setHw(data.hardware ?? null);
        setRec(data.storage_recommendation ?? null);
        setAppName(data.config.app.name);

        const r = data.storage_recommendation;
        const firstRun = !data.config.app.wizard_completed;
        const mountTargets = new Set(data.candidate_mounts.map((m) => m.target));
        const cfgLive = data.config.storage.live_path;
        const cfgBk = data.config.storage.backup_path;

        const initLive = firstRun
          ? (r?.recommended_live_path || (mountTargets.has(cfgLive) ? cfgLive : r?.single_disk_candidate || cfgLive || "/srv/selfhost-nas"))
          : (cfgLive || r?.recommended_live_path || "/srv/selfhost-nas");
        const initBk = firstRun
          ? (r?.recommended_backup_path ?? (mountTargets.has(cfgBk) ? cfgBk : ""))
          : cfgBk;

        setLivePath(initLive);
        setPcPath(data.config.storage.pc_data_path);
        setBackupPath(initBk);

        setImmichOn(firstRun && data.hardware ? data.hardware.docker_ready && data.hardware.immich_recommended : data.config.modules.immich.enabled);
        setImmichMlOn(
          firstRun && data.hardware
            ? data.hardware.ml_recommended
            : data.config.modules.immich.ml_enabled ?? true,
        );
        setFbOn(firstRun && data.hardware?.docker_ready === false ? false : data.config.modules.filebrowser.enabled);
        setSambaOn(data.config.modules.samba.enabled);
        setMirrorOn(firstRun ? Boolean(initBk) : data.config.modules.mirror_backup.enabled);
        setIncludePc(data.config.modules.mirror_backup.include_pc_data);
        setSchedMode(data.config.modules.mirror_backup.schedule_mode);
        setSingleTime(data.config.modules.mirror_backup.single_time);
      })
      .catch((e) => setErr(e instanceof Error ? e.message : "Failed to load setup wizard state"));
  };

  useEffect(() => {
    loadWizardState();
  }, []);

  useEffect(() => {
    if (!livePath) return;
    apiFetch<{ topology: DiskTopology; alerts: PreflightAlert[] }>("/api/wizard/validate-storage", {
      method: "POST",
      body: JSON.stringify({ live_path: livePath, pc_data_path: pcPath, backup_path: backupPath }),
    })
      .then((r) => {
        if (r.topology) setTopology(r.topology);
        if (r.alerts) setAlerts(r.alerts);
      })
      .catch(() => undefined);
  }, [livePath, pcPath, backupPath]);

  const applySetup = async () => {
    if (!preview?.selected?.eligible || preview.selected.path !== livePath) {
      setErr(lang === "fa" ? "ابتدا پیش‌نمایش فضای انتخابی را بررسی کنید." : "Check the selected storage proposal first.");
      return;
    }
    setBusy(true);
    setErr("");
    try {
      const res = await apiFetch<{ ok: boolean; deploy_queued?: boolean; deploy_message?: string }>("/api/wizard/apply", {
        method: "POST",
        signal: AbortSignal.timeout(90000),
        body: JSON.stringify({
          first_run_only: true,
          plan_version: preview.version,
          app_name: appName,
          language: lang,
          theme,
          live_path: livePath,
          pc_data_path: pcPath,
          backup_path: backupPath,
          backup_root: preview.recommended_backup_path === backupPath ? preview.recommended_backup_root : "",
          single_disk_mode: livePath.startsWith("/srv/"),
          enable_immich: immichOn,
          immich_ml_enabled: immichMlOn,
          immich_memory_limit_mb: hw?.recommended_immich_mem_mb ?? 0,
          enable_filebrowser: fbOn,
          enable_samba: sambaOn,
          enable_mirror_backup: mirrorOn && Boolean(backupPath),
          include_pc_data_in_backup: includePc,
          schedule_mode: schedMode,
          single_time: singleTime,
          deploy_stacks: immichOn || fbOn,
          sync_admin_to_lan: syncAdminLan && adminLanPass.length >= 12,
          admin_lan_password: adminLanPass,
        }),
      });
      if (!(await onCompleted(res.deploy_queued, res.deploy_message))) setUncertain(true);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save wizard configuration");
      if (!(e instanceof ApiError) || e.status === 0 || e.status === 409 || e.status >= 500) {
        setUncertain(true);
      }
    } finally {
      setConfirm(false);
      setBusy(false);
    }
  };

  const checkSetupStatus = async () => {
    setBusy(true);
    try {
      if (await onCompleted()) return;
      const history = await apiFetch<{ busy: boolean }>("/api/operations", { signal: AbortSignal.timeout(10000) });
      if (!history.busy) setUncertain(false);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const assignRole = (mp: string, role: "live" | "pc" | "backup") => {
    if (role === "live") setLivePath(mp);
    else if (role === "pc") setPcPath(mp);
    else setBackupPath(mp);
  };

  return (
    <div className="auth-stage">
      <div className="auth-card" style={{ maxInlineSize: "840px" }}>
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
            <SquircleIcon kind="os" size={20} />
            <div>
              <h1 style={{ fontSize: "1.22rem", fontWeight: 700 }}>{t.wizard.title}</h1>
              <p className="page-sub">{t.wizard.sub}</p>
            </div>
          </div>
          <ThemeLangBar />
        </div>

        <nav aria-label="Setup steps">
          <ol className="progress-tracker">
            <li aria-current={step === 1 ? "step" : undefined}>
              <button type="button" onClick={() => setStep(1)}>{t.wizard.step1}</button>
            </li>
            <li aria-current={step === 2 ? "step" : undefined}>
              <button type="button" onClick={() => setStep(2)}>{t.wizard.step2}</button>
            </li>
            <li aria-current={step === 3 ? "step" : undefined}>
              <button type="button" onClick={() => setStep(3)}>{t.wizard.step3}</button>
            </li>
          </ol>
        </nav>

        <StoragePlanPreview path={livePath} owner={owner} onSelect={setLivePath} onPlan={setPreview} enableImmich={immichOn} enableFilebrowser={fbOn} enableSamba={sambaOn} />

        {step === 1 && (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.95rem" }}>
            <section className="hero-banner" style={{ padding: "1rem 1.15rem" }}>
              <div style={{ display: "flex", flexDirection: "column", gap: "0.4rem", flex: "1 1 320px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                  <Sparkles size={17} style={{ color: "var(--accent)" }} aria-hidden="true" />
                  <strong style={{ fontSize: "0.96rem" }}>
                    {lang === "fa" ? rec?.plan_title_fa || t.wizard.smartPlanTitle : rec?.plan_title_en || t.wizard.smartPlanTitle}
                  </strong>
                  <StatusBadge
                    kind={backupPath ? "ok" : "info"}
                    label={backupPath ? t.wizard.isolatedOk : t.common.singleDiskBadge}
                  />
                </div>
                <p className="field-hint" style={{ color: "var(--text-primary)" }}>
                  {lang === "fa" ? rec?.plan_desc_fa || "" : rec?.plan_desc_en || ""}
                </p>
                <div style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap", marginBlockStart: "0.2rem" }}>
                  <span className="badge badge-neutral mono ltr">Live: {livePath || "—"}</span>
                  <span className="badge badge-neutral mono ltr">
                    Backup: {backupPath || (lang === "fa" ? "حالت تک‌دیسک (بدون بکاپ)" : "Single-Disk (Optional)")}
                  </span>
                </div>
              </div>

              {livePath && (
                <button type="button" className="btn btn-primary" disabled={!canApply} onClick={() => setConfirm(true)}>
                  <Rocket size={15} aria-hidden="true" />
                  <span>{busy ? t.common.loading : t.wizard.quickLaunchBtn}</span>
                </button>
              )}
            </section>

            {hw && (
              <div className="alert-item alert-info">
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: "0.45rem", fontWeight: 600, color: "var(--info)" }}>
                    <Cpu size={16} aria-hidden="true" />
                    <span>{t.wizard.hwProfileTitle}</span>
                  </span>
                  <div className="topbar-group">
                    <StatusBadge kind={hw.tier === "minimal" ? "warn" : "ok"} label={`${hw.ram_total_h} RAM · ${hw.cpu_cores}C (${hw.tier})`} />
                    <span className="badge badge-neutral ltr">Swap: {hw.swap_total_h}</span>
                  </div>
                </div>
                <span className="field-hint" style={{ color: "var(--text-primary)" }}>
                  {lang === "fa" ? hw.summary_fa : hw.summary_en}
                </span>
              </div>
            )}
            {composeBlocked && <p className="field-hint">{composeMessage}</p>}

            <div className="field">
              <label htmlFor="wiz-name">{t.settings.appName}</label>
              <input id="wiz-name" className="input" value={appName} onChange={(e) => setAppName(e.target.value)} />
            </div>

            <ProDisclosure title={t.wizard.manualDisksTitle} defaultOpen={!livePath}>
              <div className="card-grid">
                <div className="field">
                  <label htmlFor="wiz-live">{t.wizard.livePath}</label>
                  <select id="wiz-live" dir={livePath ? "ltr" : undefined} className="select" value={livePath} onChange={(e) => setLivePath(e.target.value)}>
                    {mounts.map((m) => (
                      <option key={m.target} value={m.target}>
                        {`\u2066${m.target} — ${m.size_h} (${m.avail_h} free · ${m.physical_disks.join(", ")})\u2069`}
                      </option>
                    ))}
                    {rec?.single_disk_candidate && !mounts.some((m) => m.target === rec.single_disk_candidate) && (
                      <option value={rec.single_disk_candidate}>
                        {`${rec.single_disk_candidate} — ${t.wizard.singleDiskOption}`}
                      </option>
                    )}
                    {livePath && !mounts.some((m) => m.target === livePath) && livePath !== rec?.single_disk_candidate && (
                      <option value={livePath}>{livePath}</option>
                    )}
                  </select>
                </div>

                <div className="field">
                  <label htmlFor="wiz-pc">{t.wizard.pcPath}</label>
                  <select id="wiz-pc" dir={pcPath ? "ltr" : undefined} className="select" value={pcPath} onChange={(e) => setPcPath(e.target.value)}>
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
                  <select
                    id="wiz-bk"
                    dir={backupPath ? "ltr" : undefined}
                    className="select"
                    value={backupPath}
                    onChange={(e) => {
                      const val = e.target.value;
                      setBackupPath(val);
                      setMirrorOn(Boolean(val));
                    }}
                  >
                    <option value="">{t.wizard.noneOption}</option>
                    {mounts.map((m) => (
                      <option key={m.target} value={m.target}>
                        {`\u2066${m.target} — ${m.size_h} (${m.avail_h} free · ${m.physical_disks.join(", ")})\u2069`}
                      </option>
                    ))}
                    {backupPath && !mounts.some((m) => m.target === backupPath) && <option value={backupPath}>{backupPath}</option>}
                  </select>
                </div>
              </div>

              <PreflightAlerts alerts={[...alerts, ...(hw?.advisories ?? [])]} />

              <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem" }}>
                <span style={{ fontSize: "0.84rem", fontWeight: 600 }}>{t.storage.topologyTitle}</span>
                <DriveTopology
                  topology={topology}
                  livePath={livePath}
                  pcPath={pcPath}
                  backupPath={backupPath}
                  onAssignRole={assignRole}
                  onRequestMount={(vol) => setMountTarget(vol)}
                  onPrepareRaw={(drv) => setRawTarget(drv)}
                />
              </div>
            </ProDisclosure>
          </div>
        )}

        {step === 2 && (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.85rem" }}>
            <div className="card-grid">
              {[
                { id: "m-im", icon: HardDrive, checked: immichOn, set: setImmichOn, title: t.wizard.immichTitle, desc: composeBlocked ? composeMessage : t.wizard.immichDesc, kind: "immich" as const, disabled: composeBlocked },
                { id: "m-fb", icon: Layers, checked: fbOn, set: setFbOn, title: t.wizard.fbTitle, desc: composeBlocked ? composeMessage : t.wizard.fbDesc, kind: "files" as const, disabled: composeBlocked },
                { id: "m-smb", icon: HardDrive, checked: sambaOn, set: setSambaOn, title: t.wizard.sambaTitle, desc: t.wizard.sambaDesc, kind: "samba" as const },
                { id: "m-bk", icon: ShieldCheck, checked: mirrorOn && Boolean(backupPath), set: setMirrorOn, title: t.wizard.mirrorTitle, desc: backupPath ? t.wizard.mirrorDesc : (lang === "fa" ? "در حالت تک‌دیسک نیاز نیست (با اتصال هارد دوم فعال می‌شود)." : "Not needed in Single-Disk mode (plug in a 2nd drive later to enable)."), kind: "backup" as const, disabled: !backupPath },
              ].map((item) => (
                <label key={item.id} htmlFor={item.id} className="card card-interactive" style={{ cursor: item.disabled ? "not-allowed" : "pointer", opacity: item.disabled ? 0.6 : 1, padding: "0.95rem" }}>
                  <div className="card-header">
                    <span style={{ display: "inline-flex", alignItems: "center", gap: "0.6rem", fontWeight: 600 }}>
                      <SquircleIcon kind={item.kind} size={17} />
                      {item.title}
                    </span>
                    <input id={item.id} type="checkbox" disabled={item.disabled} checked={item.checked} onChange={(e) => item.set(e.target.checked)} />
                  </div>
                  <span className="field-hint">{item.desc}</span>
                </label>
              ))}
            </div>

            {immichOn && (
              <ProDisclosure title={lang === "fa" ? "گزینه‌های بیشتر: تنظیمات هوش مصنوعی و رم Immich" : "More Options: Immich AI & RAM Tuning"}>
                <label className="drive-box" style={{ flexDirection: "row", gap: "0.65rem", alignItems: "flex-start", cursor: "pointer" }}>
                  <input type="checkbox" style={{ marginBlockStart: "0.25rem", flexShrink: 0 }} checked={immichMlOn} onChange={(e) => setImmichMlOn(e.target.checked)} />
                  <span style={{ display: "flex", flexDirection: "column", gap: "0.15rem" }}>
                    <strong style={{ fontSize: "0.86rem" }}>{t.wizard.immichMlToggle}</strong>
                    <span className="field-hint">{t.wizard.immichMlHint}</span>
                  </span>
                </label>
              </ProDisclosure>
            )}

            <div className="alert-item alert-info">
              <strong style={{ fontSize: "0.84rem", color: "var(--info)" }}>{t.shares.goalImmichTitle}</strong>
              <span className="field-hint" style={{ color: "var(--text-primary)" }}>{t.shares.goalImmichDesc}</span>
            </div>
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

            {(sambaOn || fbOn) && (
              <div className="drive-box" style={{ gap: "0.55rem" }}>
                <label htmlFor="wiz-sync-lan" style={{ display: "flex", alignItems: "flex-start", gap: "0.55rem", cursor: "pointer" }}>
                  <input id="wiz-sync-lan" type="checkbox" style={{ marginBlockStart: "0.2rem" }} checked={syncAdminLan} onChange={(e) => setSyncAdminLan(e.target.checked)} />
                  <span style={{ display: "flex", flexDirection: "column", gap: "0.15rem" }}>
                    <strong style={{ fontSize: "0.86rem" }}>{t.wizard.syncAdminLanLabel}</strong>
                    <span className="field-hint">{t.wizard.syncAdminLanHint}</span>
                  </span>
                </label>
                {syncAdminLan && (
                  <div className="field">
                    <label htmlFor="wiz-lan-pw">{t.auth.password}</label>
                    <input
                      id="wiz-lan-pw"
                      type="password"
                      className="input"
                      minLength={12}
                      placeholder={t.auth.minLen}
                      value={adminLanPass}
                      onChange={(e) => setAdminLanPass(e.target.value)}
                    />
                  </div>
                )}
              </div>
            )}

            <div className="card" style={{ background: "var(--bg-subtle)", boxShadow: "none" }}>
              <div className="mono ltr" style={{ fontSize: "0.82rem", display: "grid", gap: "0.35rem" }}>
                <div>Live: {livePath}</div>
                <div>PC-Data: {pcPath || "—"}</div>
                <div>Backup HDD: {backupPath || "—"}</div>
                <div>Modules: {[immichOn && "Immich", fbOn && "Files", sambaOn && "Samba", mirrorOn && backupPath && "Mirror"].filter(Boolean).join(", ")}</div>
              </div>
            </div>
          </div>
        )}

        {err && <div role="alert" className="badge badge-danger">{err}</div>}
        {err && !hw && <button type="button" className="btn btn-sm" onClick={loadWizardState}>
          {lang === "fa" ? "بارگیری دوباره گزینه‌های راه‌اندازی" : "Reload setup options"}
        </button>}
        {uncertain && <div>
          <p role="status">{lang === "fa" ? "نتیجهٔ راه‌اندازی را پیش از ارسال دوباره بررسی کنید." : "Check the setup outcome before submitting again."}</p>
          <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void checkSetupStatus()}>
            {lang === "fa" ? "بررسی وضعیت راه‌اندازی" : "Check setup status"}
          </button>
        </div>}

        <div className="card-header">
          {step > 1 ? (
            <button type="button" className="btn" onClick={() => setStep((s) => s - 1)}>{t.wizard.back}</button>
          ) : <span />}
          {step < 3 ? (
            <button type="button" className="btn btn-primary" onClick={() => setStep((s) => s + 1)}>{t.wizard.next}</button>
          ) : (
            <button type="button" className="btn btn-primary" disabled={!canApply} onClick={() => setConfirm(true)}>
              {busy ? t.common.loading : t.wizard.finish}
            </button>
          )}
        </div>
      </div>

      <ConfirmModal
        open={confirm}
        title={lang === "fa" ? "تأیید راه‌اندازی اولیه" : "Confirm first setup"}
        message={lang === "fa" ? "فضای ذخیره‌سازی و سرویس‌های انتخاب‌شده اعمال می‌شوند." : "The selected storage and services will be applied."}
        bullets={[livePath, [immichOn && "Immich", fbOn && "FileBrowser", sambaOn && "Samba", mirrorOn && backupPath && (lang === "fa" ? "بکاپ آینه‌ای" : "Mirror backup")].filter(Boolean).join(", "),
          lang === "fa" ? "پس از تأیید، ذخیرهٔ تنظیمات و راه‌اندازی سرویس‌ها در سرور ادامه دارد." : "After confirmation, the server saves the settings and starts the selected services."].filter(Boolean)}
        danger={false}
        confirmLabel={t.wizard.finish}
        busy={busy}
        onConfirm={() => void applySetup()}
        onCancel={() => { if (!busy) setConfirm(false); }}
      />

      <MountModal
        volume={mountTarget}
        onClose={() => setMountTarget(null)}
        onMounted={(target) => {
          loadWizardState();
          if (!backupPath && target) setBackupPath(target);
        }}
      />

      <PrepareRawDiskModal
        drive={rawTarget}
        onClose={() => setRawTarget(null)}
        onPrepared={(target) => {
          loadWizardState();
          if (!backupPath && target) setBackupPath(target);
        }}
      />
    </div>
  );
}
