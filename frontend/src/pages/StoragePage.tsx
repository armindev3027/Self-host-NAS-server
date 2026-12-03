import { AlertTriangle, Copy, HardDrive, Lock, RefreshCw, Settings2, ShieldCheck, Unlock, Usb } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { apiFetch } from "../api/client";
import type { DiskTopology, DiskVolume, IsolationReport, MountUsage, PhysicalDrive, PreflightAlert, SmartDisk } from "../api/types";
import { ConfirmModal } from "../components/ConfirmModal";
import { DialogModal } from "../components/DialogModal";
import { DriveTopology } from "../components/DriveTopology";
import { ManagementHeader, ManagementNotice, ManagementSection } from "../components/ManagementLayout";
import { MountModal } from "../components/MountModal";
import { PreflightAlerts } from "../components/PreflightAlerts";
import { PrepareRawDiskModal } from "../components/PrepareRawDiskModal";
import { ProgressBar } from "../components/ProgressBar";
import { PageSkeleton } from "../components/Skeleton";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";
import { StoragePlanPreview } from "../components/StoragePlanPreview";
import { VerifiedTransfer } from "../components/VerifiedTransfer";

interface StoragePayload {
  mounts: MountUsage[];
  smart: SmartDisk[];
  lvm: { lvs: Record<string, string>[]; vgs: Record<string, string>[] };
  isolation: IsolationReport;
  topology?: DiskTopology;
  alerts?: PreflightAlert[];
  assigned_roles?: {
    live_path: string;
    pc_data_path: string;
    backup_path: string;
    archive_path: string;
    single_disk_mode: boolean;
  };
  live_pool_data?: {
    has_data: boolean;
    has_cloud: boolean;
    has_immich: boolean;
    live_path: string;
  };
  identity_review?: {
    version: string | null;
    disks: { role: string; path: string; identity: { uuid: string; mount: string; fstype: string } | null }[];
  };
}

export function StoragePage({ onNotify, owner = false }: { onNotify?: (msg: string) => void; owner?: boolean }) {
  const { lang, t } = useI18n();
  const fa = lang === "fa";
  const [data, setData] = useState<StoragePayload | null>(null);
  const [loadError, setLoadError] = useState("");
  const [editUnlocked, setEditUnlocked] = useState(false);
  const [mountTarget, setMountTarget] = useState<DiskVolume | null>(null);
  const [rawTarget, setRawTarget] = useState<PhysicalDrive | null>(null);
  const [ejectTarget, setEjectTarget] = useState<DiskVolume | null>(null);
  const [ejectBusy, setEjectBusy] = useState(false);
  const [pendingRole, setPendingRole] = useState<{ mp: string; role: "live" | "pc" | "backup" } | null>(null);
  const [pendingPcBackupConfirm, setPendingPcBackupConfirm] = useState<{ mp: string; role: "pc" | "backup" } | null>(null);
  const [busyRole, setBusyRole] = useState(false);
  const [dialogError, setDialogError] = useState("");
  const [identityConfirmation, setIdentityConfirmation] = useState<string | null>(null);
  const smartCapId = useId();
  const lvmCapId = useId();

  const load = (refresh = false) => {
    apiFetch<StoragePayload>(`/api/storage/overview${refresh ? "?refresh=true" : ""}`)
      .then((d) => {
        setLoadError("");
        setData(d);
      })
      .catch((e) => setLoadError(e instanceof Error ? e.message : "Failed to load storage status"));
  };

  useEffect(() => {
    load(false);
  }, []);

  const anyModalOpen = Boolean(mountTarget || rawTarget || ejectTarget || pendingRole || pendingPcBackupConfirm || identityConfirmation);
  useEffect(() => {
    if (anyModalOpen) return;
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        load(false);
      }
    }, 12000);
    return () => window.clearInterval(id);
  }, [anyModalOpen]);

  const applyRole = async (mp: string, role: "live" | "pc" | "backup", migrateExisting = false) => {
    if (busyRole) return;
    setBusyRole(true);
    setDialogError("");
    try {
      const r = await apiFetch<{ message: string }>("/api/storage/assign-role", {
        method: "POST",
        body: JSON.stringify({ mount_path: mp, role, migrate_existing: migrateExisting }),
      });
      onNotify?.(r.message);
      setPendingRole(null);
      setPendingPcBackupConfirm(null);
      load(true);
    } catch (ex) {
      const message = ex instanceof Error ? ex.message : (lang === "fa" ? "تغییر نقش دیسک ناموفق بود." : "Failed to update storage role.");
      if (pendingRole || pendingPcBackupConfirm) setDialogError(message);
      else onNotify?.(message);
    } finally {
      setBusyRole(false);
    }
  };

  const executeEject = async () => {
    if (!ejectTarget?.mountpoint || ejectBusy) return;
    setEjectBusy(true);
    setDialogError("");
    try {
      const r = await apiFetch<{ message: string }>("/api/storage/unmount-partition", {
        method: "POST",
        body: JSON.stringify({ mountpoint: ejectTarget.mountpoint }),
      });
      onNotify?.(r.message);
      setEjectTarget(null);
      load(true);
    } catch (ex) {
      setDialogError(ex instanceof Error ? ex.message : (lang === "fa" ? "جداسازی پارتیشن ناموفق بود." : "Failed to eject partition."));
    } finally {
      setEjectBusy(false);
    }
  };

  const confirmIdentities = async () => {
    if (!identityConfirmation || busyRole) return;
    setBusyRole(true);
    setDialogError("");
    try {
      await apiFetch("/api/storage/confirm-identities", {
        method: "POST",
        body: JSON.stringify({ version: identityConfirmation }),
      });
      onNotify?.(lang === "fa" ? "شناسهٔ دیسک‌ها ثبت شد. وضعیت سرویس‌ها را بررسی کنید." : "Disk identities saved. Review service status.");
      setIdentityConfirmation(null);
      load(true);
    } catch (error) {
      setDialogError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusyRole(false);
    }
  };

  if (!data) {
    return loadError ? (
      <div role="alert" className="card">
        <p>{loadError}</p>
        <button type="button" className="btn btn-sm" onClick={() => load(true)}>{t.common.refresh}</button>
      </div>
    ) : (
      <PageSkeleton cards={3} rows={4} />
    );
  }

  const unmountedVolumes = (data.topology?.volumes ?? []).filter((v) => v.is_unmounted && !v.is_os && !v.is_swap);
  const allDrivesHealthy = data.smart.length > 0 && data.smart.every(d => d.passed === true) && data.mounts.every(m => m.mounted) && !(data.alerts ?? []).some(alert => alert.severity === "error");

  const roleLabels: Record<string, string> = {
    os: fa ? "سیستم‌عامل" : "Operating system",
    live: fa ? "فضای اصلی" : "Main storage",
    pc_data: fa ? "اشتراک کامپیوتر" : "PC share",
    backup: fa ? "بکاپ و آرشیو" : "Backup and archive",
  };
  const mountedCount = data.mounts.filter(mount => mount.mounted).length;
  const count = new Intl.NumberFormat(fa ? "fa-IR" : "en");

  return (
    <div className="management-page">
      <ManagementHeader title={fa ? "ذخیره‌سازی" : "Storage"} icon={HardDrive}
        description={fa ? "فضای آزاد و وضعیت اتصال دیسک‌ها" : "Free space and drive connections"}
        actions={<button type="button" className="btn" onClick={() => load(true)}>
          <RefreshCw size={16} aria-hidden="true" />
          <span>{t.common.refresh}</span>
        </button>} />

      {loadError && <ManagementNotice title={fa ? "وضعیت دیسک‌ها به‌روز نشد" : "Could not refresh drives"}
        message={fa ? "آخرین اطلاعات دریافت‌شده نمایش داده می‌شود." : "Showing the last available information."} detail={loadError} />}

      {Boolean(data.identity_review?.disks.length) && (
        <section className="card" aria-labelledby="storage-identity-title">
          <h2 id="storage-identity-title">{lang === "fa" ? "تأیید دیسک‌های قبلی" : "Confirm existing disks"}</h2>
          <p>{fa ? "پیش از تأیید، هر شناسه را با دیسک اصلی تطبیق دهید." : "Match each identifier to its original disk before confirming."}</p>
          <ul>{data.identity_review?.disks.map(disk => (
            <li key={disk.role}><span className="mono ltr">{disk.path}</span>{" · "}{disk.identity ? <span className="mono ltr">{disk.identity.fstype} UUID {disk.identity.uuid}</span> : (lang === "fa" ? "دیسک در دسترس نیست" : "Disk unavailable")}</li>
          ))}</ul>
          {owner && <button type="button" className="btn btn-primary" disabled={!data.identity_review?.version || busyRole} onClick={() => {
            setDialogError("");
            setIdentityConfirmation(data.identity_review?.version ?? null);
          }}>{lang === "fa" ? "بررسی و تأیید دیسک‌ها" : "Review and confirm disks"}</button>}
          <ConfirmModal open={Boolean(identityConfirmation)} requireSecondStep busy={busyRole} error={dialogError}
            title={lang === "fa" ? "تأیید دیسک‌های اصلی" : "Confirm the original disks"}
            message={lang === "fa" ? "تأیید کنید شناسه‌های نمایش‌داده‌شده متعلق به دیسک‌های اصلی این نصب هستند." : "Confirm that the displayed identities belong to this installation’s original disks."}
            bullets={data.identity_review?.disks.map(disk => [disk.path, disk.identity?.uuid].filter(Boolean).join(" · "))}
            confirmLabel={lang === "fa" ? "ثبت شناسه‌ها" : "Save identities"}
            onConfirm={() => void confirmIdentities()} onCancel={() => { if (!busyRole) setIdentityConfirmation(null); }} />
        </section>
      )}
      {Boolean(data.alerts?.length) && <PreflightAlerts alerts={data.alerts!} />}

      <section className="card">
        <div className="card-header">
          <h2 className="card-title">{fa ? "فضاهای ذخیره‌سازی" : "Storage spaces"}</h2>
          <StatusBadge kind={allDrivesHealthy ? "ok" : "warn"}
            label={allDrivesHealthy ? t.common.healthy : (fa ? "سلامت تأیید نشده" : "Health unconfirmed")} />
        </div>

        <p className="field-hint">{fa
          ? `${count.format(mountedCount)} از ${count.format(data.mounts.length)} فضا متصل است`
          : `${count.format(mountedCount)} of ${count.format(data.mounts.length)} spaces connected`}</p>
        {!data.mounts.length && <p className="overview-empty">{fa ? "فضایی برای نمایش ثبت نشده است." : "No storage spaces to display."}</p>}
        <div className="management-grid">
          {data.mounts.map((m) => (
            <article key={`${m.role}:${m.path}`} className="drive-box management-tile">
              <div className="card-header">
                <h3>{roleLabels[m.role] ?? m.label}</h3>
                <StatusBadge kind={m.mounted ? "ok" : "warn"}
                  label={m.mounted ? (fa ? "متصل" : "Connected") : (fa ? "قطع" : "Disconnected")} />
              </div>
              {m.mounted && m.total > 0 && <>
                <p className="storage-free"><strong><bdi>{m.free_h}</bdi></strong> {fa ? "فضای آزاد" : "free"}</p>
                <ProgressBar pct={m.pct} label={roleLabels[m.role] ?? m.label} />
                <p className="field-hint">{fa ? "مصرف‌شده" : "Used"} <bdi>{m.used_h} / {m.total_h}</bdi></p>
              </>}
              <details className="technical-detail">
                <summary>{fa ? "مسیر دیسک" : "Mount path"}</summary>
                <code className="mono ltr">{m.path}</code>
              </details>
            </article>
          ))}
        </div>

        {unmountedVolumes.length > 0 && (
          <div className="alert-item alert-info">
            <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", fontWeight: 600 }}>
              <Usb size={16} aria-hidden="true" />
              <span>
                {lang === "fa"
                  ? "دیسک‌های آمادهٔ اتصال"
                  : "Drives available to mount"}
              </span>
            </div>
            <div className="vol-list">
              {unmountedVolumes.map((uv) => (
                <div key={uv.dev_path} className="vol-item">
                  <span className="mono ltr" style={{ fontSize: "0.84rem" }}>
                    {uv.label || uv.dev_path} · {uv.fstype || "?"} · {uv.size_h}
                  </span>
                  <button type="button" className="btn btn-sm btn-primary" onClick={() => setMountTarget(uv)} style={{ display: owner ? undefined : "none" }}>
                    {t.storage.mountSafeBtn}
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      {owner && <>
        <ManagementSection title={fa ? "کپی فایل‌ها" : "Copy files"} icon={Copy}>
          <VerifiedTransfer owner={owner} />
        </ManagementSection>
        <ManagementSection title={fa ? "فضای برنامه‌ها و حفاظت فایل‌ها" : "Application storage and file protection"} icon={ShieldCheck}>
          <StoragePlanPreview path={data.assigned_roles?.live_path || ""} owner={owner} />
        </ManagementSection>
      </>}
      <ManagementSection title={fa ? "مدیریت دیسک‌ها و سلامت فنی" : "Drive management and health"} icon={Settings2}>
        {data.assigned_roles?.backup_path && !data.isolation.single_disk_ok && (
          <StatusBadge kind={data.isolation.isolated ? "ok" : "warn"}
            label={data.isolation.isolated ? t.wizard.isolatedOk : t.wizard.sameDiskWarn} />
        )}
        <section className="card" style={{ boxShadow: "none" }}>
          <div className="card-header" style={{ flexWrap: "wrap", gap: "0.75rem" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
              <HardDrive size={18} style={{ color: "var(--accent)" }} aria-hidden="true" />
              <div>
                <h2 className="card-title">{t.storage.topologyTitle}</h2>
              </div>
            </div>
            <button
              type="button"
              className={editUnlocked ? "btn btn-sm btn-danger" : "btn btn-sm btn-primary"}
              disabled={!owner}
              onClick={() => setEditUnlocked((v) => !v)}
            >
              {editUnlocked ? <Lock size={14} aria-hidden="true" /> : <Unlock size={14} aria-hidden="true" />}
              <span>
                {editUnlocked
                  ? lang === "fa"
                    ? "قفل تغییرات"
                    : "Lock changes"
                  : lang === "fa"
                    ? "باز کردن قفل تغییرات"
                    : "Unlock changes"}
              </span>
            </button>
          </div>

          {editUnlocked && (
            <div className="alert-item alert-info">
              <strong style={{ fontSize: "0.84rem", display: "inline-flex", alignItems: "center", gap: "0.4rem" }}>
                <ShieldCheck size={15} aria-hidden="true" />
                {fa ? "تغییر نقش دیسک فعال است" : "Drive role changes enabled"}
              </strong>
              <span className="field-hint" style={{ color: "var(--text-primary)" }}>
                {lang === "fa"
                  ? "پیش از جدا کردن کابل، «جداسازی امن» را انتخاب کنید."
                  : "Use Safe eject before unplugging a drive."}
              </span>
            </div>
          )}

          {!owner && (
            <p role="status" className="field-hint">
              {lang === "fa"
                ? "تغییر نقش دیسک‌ها، آماده‌سازی دیسک خام و مانت پارتیشن فقط توسط مالک اصلی انجام می‌شود."
                : "Disk role changes, raw drive preparation, and partition mounting are restricted to the owner account."}
            </p>
          )}
          <DriveTopology
            topology={data.topology}
            livePath={data.assigned_roles?.live_path}
            pcPath={data.assigned_roles?.pc_data_path}
            backupPath={data.assigned_roles?.backup_path}
            rolesLocked={!editUnlocked || !owner}
            onAssignRole={(mp, role) => {
              if (role === "live" && mp !== data.assigned_roles?.live_path) {
                setDialogError("");
                setPendingRole({ mp, role });
              } else if (role === "pc" || role === "backup") {
                setDialogError("");
                setPendingPcBackupConfirm({ mp, role });
              }
            }}
            onRequestMount={owner ? (vol) => setMountTarget(vol) : undefined}
            onPrepareRaw={owner ? (drv) => setRawTarget(drv) : undefined}
            onEject={owner ? (vol) => {
              setDialogError("");
              setEjectTarget(vol);
            } : undefined}
          />
        </section>

        <section className="card" style={{ boxShadow: "none" }}>
          <h2 id={smartCapId} className="card-title">{t.storage.physicalDrives}</h2>
          <div tabIndex={0} role="region" aria-labelledby={smartCapId} className="table-wrapper">
            <table className="data-table">
              <caption className="visually-hidden">{t.storage.physicalDrives}</caption>
              <thead>
                <tr>
                  <th scope="col">{t.storage.colDevice}</th>
                  <th scope="col">{t.storage.colModel}</th>
                  <th scope="col">{t.storage.colCapacity}</th>
                  <th scope="col">{t.storage.temp}</th>
                  <th scope="col">{t.storage.hours}</th>
                  <th scope="col">{t.storage.badSectors}</th>
                  <th scope="col">SMART</th>
                </tr>
              </thead>
              <tbody>
                {data.smart.map((d) => (
                  <tr key={d.device}>
                    <th scope="row"><span className="mono ltr">{d.device}</span></th>
                    <td><span className="ltr">{d.model}</span></td>
                    <td className="num"><span className="ltr">{d.size_h}</span></td>
                    <td className="num"><span className="ltr">{d.temp_c != null ? `${d.temp_c}°C` : "—"}</span></td>
                    <td className="num"><span className="ltr">{d.power_hours != null ? `${d.power_hours}h` : "—"}</span></td>
                    <td className="num">{d.reallocated + d.pending + d.uncorrectable}</td>
                    <td>
                      <StatusBadge
                        kind={d.passed === true ? "ok" : d.passed === false ? "danger" : "neutral"}
                        label={d.passed === true ? "PASSED" : d.passed === false ? "WARN" : "N/A"}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        {data.lvm.lvs.length > 0 && (
          <section className="card" style={{ boxShadow: "none" }} aria-label={t.storage.lvmPools}>
            <div className="card-header">
              <h2 id={lvmCapId} className="card-title">{t.storage.lvmPools}</h2>
              <span className="badge badge-neutral ltr">{data.lvm.lvs.length} LVs</span>
            </div>
            <p className="field-hint">{t.storage.lvmExplain}</p>
            <div tabIndex={0} role="region" aria-labelledby={lvmCapId} className="table-wrapper">
              <table className="data-table">
                <thead>
                  <tr>
                    <th scope="col">{t.storage.colVolume}</th>
                    <th scope="col">{t.storage.colVg}</th>
                    <th scope="col">{t.storage.colSize}</th>
                    <th scope="col">{t.storage.colAttr}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.lvm.lvs.map((lv) => (
                    <tr key={`${lv.vg_name}-${lv.lv_name}`}>
                      <th scope="row" className="mono ltr">{lv.lv_name}</th>
                      <td className="mono ltr">{lv.vg_name}</td>
                      <td className="num"><span className="ltr">{lv.lv_size}</span></td>
                      <td><span className="mono ltr">{lv.lv_attr}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </ManagementSection>

      <MountModal
        volume={mountTarget}
        onClose={() => setMountTarget(null)}
        onMounted={(_, msg) => {
          onNotify?.(msg);
          load(true);
        }}
      />

      <PrepareRawDiskModal
        drive={rawTarget}
        onClose={() => setRawTarget(null)}
        onPrepared={(_, msg) => {
          onNotify?.(msg);
          load(true);
        }}
      />

      <DialogModal
        open={Boolean(pendingRole)}
        size="md"
        icon={<AlertTriangle size={18} />}
        title={data.live_pool_data?.has_data ? t.storage.migrateTitle : t.storage.assignLive}
        subtitle={lang === "fa" ? "انتخاب نحوه انتقال اطلاعات فضای اصلی" : "Live Pool Migration"}
        busy={busyRole}
        error={dialogError}
        onClose={() => !busyRole && setPendingRole(null)}
        closeLabel={t.common.close}
        footer={
          <button type="button" className="btn" disabled={busyRole} onClick={() => setPendingRole(null)}>
            {t.common.cancel}
          </button>
        }
      >
        <div style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
          <div className="alert-item alert-warn" style={{ flexDirection: "row", alignItems: "flex-start", gap: "0.6rem" }}>
            <AlertTriangle size={18} style={{ flexShrink: 0, marginBlockStart: "0.1rem", color: "var(--warn)" }} aria-hidden="true" />
            <div style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
              <strong className="mono ltr" style={{ fontSize: "0.84rem" }}>
                {data.assigned_roles?.live_path || "—"} → {pendingRole?.mp ?? ""}
              </strong>
              <p className="field-hint" style={{ color: "var(--text-primary)" }}>{t.storage.migrateDesc}</p>
            </div>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
            {data.live_pool_data?.has_data ? (
              <>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busyRole}
                  onClick={() => pendingRole && applyRole(pendingRole.mp, "backup", false)}
                >
                  {t.storage.migrateOptionBackup}
                </button>
                <button
                  type="button"
                  className="btn"
                  disabled={busyRole}
                  onClick={() => pendingRole && applyRole(pendingRole.mp, "live", true)}
                >
                  {busyRole ? t.common.loading : t.storage.migrateOptionMove}
                </button>
              </>
            ) : (
              <button
                type="button"
                className="btn btn-primary"
                disabled={busyRole}
                onClick={() => pendingRole && applyRole(pendingRole.mp, "live", false)}
              >
                {busyRole ? t.common.loading : t.storage.assignLive}
              </button>
            )}
          </div>
        </div>
      </DialogModal>

      <ConfirmModal
        open={Boolean(pendingPcBackupConfirm)}
        title={
          pendingPcBackupConfirm?.role === "backup"
            ? lang === "fa" ? "تایید تغییر مقصد بکاپ خودکار" : "Confirm Backup Drive Change"
            : lang === "fa" ? "تایید تغییر مسیر فضای کامپیوتر (PC Pool)" : "Confirm PC Pool Change"
        }
        message={
          pendingPcBackupConfirm?.role === "backup"
            ? lang === "fa"
              ? `مسیر ${pendingPcBackupConfirm?.mp ?? ""} به عنوان هارد دوم بکاپ آینه‌ای تنظیم می‌شود.`
              : `Assigns ${pendingPcBackupConfirm?.mp ?? ""} as the mirror backup destination.`
            : lang === "fa"
              ? `مسیر ${pendingPcBackupConfirm?.mp ?? ""} به عنوان فضای شبکه اختصاصی PC تنظیم می‌شود.`
              : `Assigns ${pendingPcBackupConfirm?.mp ?? ""} as the dedicated PC network pool.`
        }
        bullets={
          lang === "fa"
            ? [
                "فایل‌های فعلی داخل این پارتیشن فرمت یا پاک نمی‌شوند.",
                pendingPcBackupConfirm?.role === "backup"
                  ? "بکاپ آینه‌ای خودکار ۵ بار در روز به پوشه Server_Backups در این مسیر ذخیره خواهد شد."
                  : "اشتراک شبکه Samba و مسیرهای سیستمی به این پارتیشن هدایت می‌شوند.",
              ]
            : undefined
        }
        confirmLabel={t.common.save}
        danger={true}
        requireSecondStep={true}
        busy={busyRole}
        error={dialogError}
        onCancel={() => setPendingPcBackupConfirm(null)}
        onConfirm={() => {
          if (pendingPcBackupConfirm) {
            applyRole(pendingPcBackupConfirm.mp, pendingPcBackupConfirm.role, false);
          }
        }}
      />

      <ConfirmModal
        open={Boolean(ejectTarget)}
        title={`${t.storage.ejectConfirmTitle}: ${ejectTarget?.mountpoint ?? ""}`}
        message={t.storage.ejectConfirmMsg}
        bullets={
          lang === "fa"
            ? [
                "اگر در حال کپی فایل روی این درایو هستید ابتدا صبر کنید کامل شود.",
                "در صورت نیاز به جدا کردن کابل هارد/فلش، پس از دریافت پیام موفقیت کابل را بکشید.",
              ]
            : [
                "Ensure no file transfers or Samba copies are currently writing to this volume.",
                "Unplug the drive cable only after receiving the success confirmation.",
              ]
        }
        confirmLabel={t.storage.ejectBtn}
        danger
        requireSecondStep
        busy={ejectBusy}
        error={dialogError}
        onCancel={() => setEjectTarget(null)}
        onConfirm={executeEject}
      />
    </div>
  );
}
