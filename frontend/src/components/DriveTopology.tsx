import { Cpu, HardDrive, Lock, LogOut, Usb } from "lucide-react";
import type { DiskTopology, DiskVolume, PhysicalDrive } from "../api/types";
import { useI18n } from "../i18n";
import { StatusBadge } from "./StatusBadge";

export function DriveTopology({
  topology,
  livePath,
  pcPath,
  backupPath,
  rolesLocked = false,
  onAssignRole,
  onRequestMount,
  onPrepareRaw,
  onEject,
}: {
  topology: DiskTopology | null | undefined;
  livePath?: string;
  pcPath?: string;
  backupPath?: string;
  rolesLocked?: boolean;
  onAssignRole?: (mountpoint: string, role: "live" | "pc" | "backup") => void;
  onRequestMount?: (vol: DiskVolume) => void;
  onPrepareRaw?: (drive: PhysicalDrive) => void;
  onEject?: (vol: DiskVolume) => void;
}) {
  const { lang, t } = useI18n();
  if (!topology?.drives?.length) return null;

  const isRole = (mp: string | null, expected?: string) => Boolean(mp && expected && mp === expected);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
      {topology.drives.map((d) => (
        <div key={d.name} className="drive-box">
          <div className="card-header" style={{ flexWrap: "wrap" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", flexWrap: "wrap" }}>
              <span
                className="pulse-dot"
                style={{
                  background: d.smart_passed === false ? "var(--danger)" : d.is_raw ? "var(--warn)" : "var(--ok)",
                }}
                aria-hidden="true"
              />
              {d.tran === "usb" ? <Usb size={18} aria-hidden="true" /> : <HardDrive size={18} aria-hidden="true" />}
              <strong className="mono ltr">{d.dev_path}</strong>
              <span className="stat-meta ltr">{d.model} · {d.size_h} · {d.tran.toUpperCase()}</span>
            </div>
            <div className="topbar-group">
              {d.hosts_os && <StatusBadge kind="os" label={t.storage.hostsOsBadge} />}
              {d.is_raw && <StatusBadge kind="warn" label={t.storage.rawDiskBadge} />}
              {!rolesLocked && d.is_raw && !d.hosts_os && onPrepareRaw && (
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
                      {roleLive && <StatusBadge kind="ok" label={lang === "fa" ? "فضای اصلی فعال (Live)" : "Active Live Pool"} />}
                      {rolePc && <StatusBadge kind="info" label={lang === "fa" ? "فضای PC فعال" : "Active PC Pool"} />}
                      {roleBackup && <StatusBadge kind="ok" label={lang === "fa" ? "مقصد بکاپ فعال" : "Active Backup"} />}

                      {v.is_unmounted && onRequestMount && (
                        <button type="button" className="btn btn-sm btn-primary" onClick={() => onRequestMount(v)}>
                          {t.storage.mountSafeBtn}
                        </button>
                      )}

                      {!rolesLocked && onAssignRole && v.mountpoint && !v.is_os && !v.is_swap && (
                        <>
                          {!roleLive && (
                            <button type="button" className="btn btn-sm" onClick={() => onAssignRole(v.mountpoint!, "live")}>
                              {t.storage.assignLive}
                            </button>
                          )}
                          {!rolePc && (
                            <button type="button" className="btn btn-sm" onClick={() => onAssignRole(v.mountpoint!, "pc")}>
                              {t.storage.assignPc}
                            </button>
                          )}
                          {!roleBackup && (
                            <button type="button" className="btn btn-sm" onClick={() => onAssignRole(v.mountpoint!, "backup")}>
                              {t.storage.assignBackup}
                            </button>
                          )}
                          {onEject && !roleLive && (
                            <button type="button" className="btn btn-sm btn-danger" onClick={() => onEject(v)}>
                              <LogOut size={12} aria-hidden="true" /> {t.storage.ejectBtn}
                            </button>
                          )}
                        </>
                      )}

                      {rolesLocked && !v.is_unmounted && !v.is_os && !v.is_swap && (
                        <span className="badge badge-neutral" title={lang === "fa" ? "برای تغییر، قفل ایمنی بالا را باز کنید" : "Unlock role editing above to modify"}>
                          <Lock size={11} aria-hidden="true" />
                          <span>{lang === "fa" ? "محافظت‌شده" : "Locked"}</span>
                        </span>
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
