import { RefreshCw } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { apiFetch } from "../api/client";
import type { DiskTopology, DiskVolume, IsolationReport, MountUsage, PhysicalDrive, PreflightAlert, SmartDisk } from "../api/types";
import { ConfirmModal } from "../components/ConfirmModal";
import { DriveTopology } from "../components/DriveTopology";
import { MountModal } from "../components/MountModal";
import { PreflightAlerts } from "../components/PreflightAlerts";
import { PrepareRawDiskModal } from "../components/PrepareRawDiskModal";
import { ProgressBar } from "../components/ProgressBar";
import { PageSkeleton } from "../components/Skeleton";
import { SquircleIcon } from "../components/SquircleIcon";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";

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
}

export function StoragePage({ onNotify }: { onNotify?: (msg: string) => void }) {
  const { lang, t } = useI18n();
  const [data, setData] = useState<StoragePayload | null>(null);
  const [mountTarget, setMountTarget] = useState<DiskVolume | null>(null);
  const [rawTarget, setRawTarget] = useState<PhysicalDrive | null>(null);
  const [pendingRole, setPendingRole] = useState<{ mp: string; role: "live" | "pc" | "backup" } | null>(null);
  const [busyRole, setBusyRole] = useState(false);
  const smartCapId = useId();
  const lvmCapId = useId();

  const load = (refresh = false) => {
    apiFetch<StoragePayload>(`/api/storage/overview${refresh ? "?refresh=true" : ""}`).then(setData).catch(() => undefined);
  };

  useEffect(() => {
    load(false);
  }, []);

  const applyRole = async (mp: string, role: "live" | "pc" | "backup") => {
    setBusyRole(true);
    try {
      const r = await apiFetch<{ message: string }>("/api/storage/assign-role", {
        method: "POST",
        body: JSON.stringify({ mount_path: mp, role }),
      });
      onNotify?.(r.message);
      setPendingRole(null);
      load(true);
    } catch (ex) {
      onNotify?.(ex instanceof Error ? ex.message : "Failed to update storage role");
    } finally {
      setBusyRole(false);
    }
  };

  if (!data) return <PageSkeleton cards={3} rows={4} />;

  return (
    <>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.storage.title}</h1>
          <p className="page-sub">{t.storage.sub}</p>
        </div>
        <button type="button" className="btn btn-sm" onClick={() => load(true)}>
          <RefreshCw size={14} aria-hidden="true" />
          <span>{t.common.refresh}</span>
        </button>
      </div>

      <section className="card">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
            <SquircleIcon kind="os" size={18} />
            <div>
              <h2 className="card-title">{t.storage.topologyTitle}</h2>
              <p className="stat-meta">{t.storage.topologySub}</p>
            </div>
          </div>
          <StatusBadge
            kind={data.isolation.isolated ? "ok" : "warn"}
            label={data.isolation.isolated ? t.wizard.isolatedOk : t.wizard.sameDiskWarn}
          />
        </div>

        {Boolean(data.alerts?.length) && <PreflightAlerts alerts={data.alerts!} />}

        <DriveTopology
          topology={data.topology}
          livePath={data.assigned_roles?.live_path}
          pcPath={data.assigned_roles?.pc_data_path}
          backupPath={data.assigned_roles?.backup_path}
          onAssignRole={(mp, role) => {
            if (role === "live") {
              setPendingRole({ mp, role });
            } else {
              applyRole(mp, role);
            }
          }}
          onRequestMount={(vol) => setMountTarget(vol)}
          onPrepareRaw={(drv) => setRawTarget(drv)}
        />
      </section>

      <section className="card">
        <h2 className="card-title">{t.storage.mounts}</h2>
        <div className="card-grid">
          {data.mounts.map((m) => (
            <div key={m.path} style={{ display: "flex", flexDirection: "column", gap: "0.45rem" }}>
              <div className="card-header">
                <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem", fontWeight: 600 }}>
                  {m.label}
                  {m.role === "os" && <StatusBadge kind="os" label={t.storage.osBadge} />}
                </span>
                <StatusBadge kind={m.mounted ? "ok" : "danger"} label={m.mounted ? t.common.healthy : t.common.offline} pulse />
              </div>
              <ProgressBar pct={m.pct} />
              <div className="stat-meta num">
                <span className="ltr">{m.used_h} / {m.total_h} · Free {m.free_h}</span> · <span className="mono ltr">{m.path}</span>
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className="card">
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
        <section className="accordion" aria-label={t.storage.lvmPools}>
          <details>
            <summary>
              <span>{t.storage.lvmAdvancedTitle}</span>
              <span className="badge badge-neutral ltr">{data.lvm.lvs.length} LVs</span>
            </summary>
            <div style={{ paddingBlockEnd: "0.9rem", display: "flex", flexDirection: "column", gap: "0.65rem" }}>
              <p className="field-hint">{t.storage.lvmExplain}</p>
              <div tabIndex={0} role="region" aria-labelledby={lvmCapId} className="table-wrapper">
                <table className="data-table" id={lvmCapId}>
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
            </div>
          </details>
        </section>
      )}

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

      <ConfirmModal
        open={Boolean(pendingRole)}
        title={t.storage.assignLive}
        message={
          lang === "fa"
            ? `مسیر فضای اصلی و زنده (Immich و CloudData) به ${pendingRole?.mp ?? ""} تغییر کند؟ در صورت جابجایی دیسک فعال، پس از ذخیره استک‌ها را از بخش سرویس‌ها همگام کنید.`
            : `Set primary Live Pool path to ${pendingRole?.mp ?? ""}? Re-sync managed stacks from Services afterwards if moving an active pool.`
        }
        confirmLabel={t.storage.assignLive}
        danger={false}
        busy={busyRole}
        onCancel={() => setPendingRole(null)}
        onConfirm={() => {
          if (pendingRole) applyRole(pendingRole.mp, pendingRole.role);
        }}
      />
    </>
  );
}
