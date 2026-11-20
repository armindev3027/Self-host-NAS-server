import { Cpu, HardDrive, Usb } from "lucide-react";
import type { DiskTopology, DiskVolume, PhysicalDrive } from "../api/types";
import { useI18n } from "../i18n";
import { StatusBadge } from "./StatusBadge";

export function DriveTopology({
  topology,
  livePath,
  pcPath,
  backupPath,
  onAssignRole,
  onRequestMount,
  onPrepareRaw,
}: {
  topology: DiskTopology | null | undefined;
  livePath?: string;
  pcPath?: string;
  backupPath?: string;
  onAssignRole?: (mountpoint: string, role: "live" | "pc" | "backup") => void;
  onRequestMount?: (vol: DiskVolume) => void;
  onPrepareRaw?: (drive: PhysicalDrive) => void;
}) {
  const { t } = useI18n();
  if (!topology?.drives?.length) return null;

  const isRole = (mp: string | null, expected?: string) => Boolean(mp && expected && mp === expected);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
      {topology.drives.map((d) => (
        <div key={d.name} className="drive-box">
          <div className="card-header" style={{ flexWrap: "wrap" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", flexWrap: "wrap" }}>
              {d.tran === "usb" ? <Usb size={18} aria-hidden="true" /> : <HardDrive size={18} aria-hidden="true" />}
              <strong className="mono ltr">{d.dev_path}</strong>
              <span className="stat-meta ltr">{d.model} · {d.size_h} · {d.tran.toUpperCase()}</span>
            </div>
            <div className="topbar-group">
              {d.hosts_os && <StatusBadge kind="os" label={t.storage.hostsOsBadge} />}
              {d.is_raw && <StatusBadge kind="warn" label={t.storage.rawDiskBadge} />}
              {d.is_raw && !d.hosts_os && onPrepareRaw && (
                <button type="button" className="btn btn-sm btn-primary" onClick={() => onPrepareRaw(d)}>
                  {t.storage.rawPrepareBtn}
                </button>
              )}
              {d.temp_c != null && <span className="badge badge-neutral ltr">{d.temp_c}°C</span>}
              {d.smart_passed != null && (
                <StatusBadge kind={d.smart_passed ? "ok" : "danger"} label={d.smart_passed ? "SMART OK" : "SMART WARN"} />
              )}
            </div>
          </div>

          {d.volumes.length > 0 && (
            <div className="vol-list">
              {d.volumes.map((v) => {
                const roleLive = isRole(v.mountpoint, livePath);
                const rolePc = isRole(v.mountpoint, pcPath);
                const roleBackup = isRole(v.mountpoint, backupPath);

                return (
                  <div key={v.dev_path} className="vol-item">
                    <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap" }}>
                      {v.is_os && <Cpu size={14} style={{ color: "var(--accent)" }} aria-hidden="true" />}
                      <strong className={v.label ? "ltr" : "mono ltr"} style={{ fontSize: "0.84rem" }}>
                        {v.label || v.mountpoint || v.dev_path}
                      </strong>
                      {v.type === "lvm" && (
                        <span className="badge badge-info">{t.storage.flexibleLvmBadge}</span>
                      )}
                      <span className="stat-meta ltr">{v.size_h}</span>
                      {v.fstype && (
                        <span className={`badge ${v.is_windows_fs ? "badge-warn" : v.is_linux_native ? "badge-neutral" : "badge-info"} ltr`}>
                          {v.fstype}
                        </span>
                      )}
                      {v.mountpoint && <code className="mono ltr" style={{ fontSize: "0.78rem", color: "var(--accent)" }}>{v.mountpoint}</code>}
                      {(v.label || v.mountpoint) && (
                        <code className="mono ltr stat-meta" style={{ fontSize: "0.72rem" }}>{v.dev_path}</code>
                      )}
                    </div>

                    <div className="topbar-group">
                      {v.is_os && <StatusBadge kind="os" label={t.storage.osBadge} />}
                      {v.is_windows_fs && !v.is_os && <StatusBadge kind="warn" label={t.storage.winFsBadge} />}
                      {v.is_unmounted && <StatusBadge kind="info" label={t.storage.unmountedBadge} />}
                      {roleLive && <StatusBadge kind="ok" label={t.storage.assignLive} />}
                      {rolePc && <StatusBadge kind="info" label={t.storage.assignPc} />}
                      {roleBackup && <StatusBadge kind="ok" label={t.storage.assignBackup} />}

                      {v.is_unmounted && onRequestMount && (
                        <button type="button" className="btn btn-sm btn-primary" onClick={() => onRequestMount(v)}>
                          {t.storage.mountSafeBtn}
                        </button>
                      )}

                      {onAssignRole && v.mountpoint && !v.is_os && !v.is_swap && (
                        <>
                          <button type="button" className="btn btn-sm" onClick={() => onAssignRole(v.mountpoint!, "live")}>
                            {t.storage.assignLive}
                          </button>
                          <button type="button" className="btn btn-sm" onClick={() => onAssignRole(v.mountpoint!, "pc")}>
                            {t.storage.assignPc}
                          </button>
                          <button type="button" className="btn btn-sm" onClick={() => onAssignRole(v.mountpoint!, "backup")}>
                            {t.storage.assignBackup}
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
