import { useEffect, useState, type Dispatch, type SetStateAction } from "react";
import { apiFetch } from "../../api/client";
import type { Lang } from "../../api/types";
import { ProDisclosure } from "../../components/ProDisclosure";
import { SquircleIcon } from "../../components/SquircleIcon";
import { StatusBadge } from "../../components/StatusBadge";
import type { Messages } from "../../i18n/en";
import type { SettingsPayload } from "./types";

type DockerAppAvailability = { immich: boolean; filebrowser: boolean };

export function ModulesTab({
  active,
  owner,
  originalModules,
  cfg,
  setCfg,
  lang,
  t,
}: {
  active: boolean;
  owner: boolean;
  originalModules: SettingsPayload["modules"] | null;
  cfg: SettingsPayload;
  setCfg: Dispatch<SetStateAction<SettingsPayload | null>>;
  lang: Lang;
  t: Messages;
}) {
  const [availability, setAvailability] = useState<DockerAppAvailability | "error" | null>(null);
  const [checkCount, setCheckCount] = useState(0);
  const immichNeedsCheck = !originalModules?.immich.enabled;
  const filebrowserNeedsCheck = !originalModules?.filebrowser.enabled;
  const checkNeeded = active && owner && (immichNeedsCheck || filebrowserNeedsCheck);

  useEffect(() => {
    if (!checkNeeded) return;
    const controller = new AbortController();
    setAvailability(null);
    apiFetch<DockerAppAvailability>("/api/settings/docker-app-availability", {
      cache: "no-store",
      signal: controller.signal,
    }).then(result => {
      if (!controller.signal.aborted) setAvailability(result);
    }).catch(() => {
      if (!controller.signal.aborted) setAvailability("error");
    });
    return () => controller.abort();
  }, [checkNeeded, checkCount]);

  const ready = availability === "error" ? null : availability;
  const immichBlocked = immichNeedsCheck && ready?.immich !== true;
  const filebrowserBlocked = filebrowserNeedsCheck && ready?.filebrowser !== true;
  const dockerStatus = availability === null ? t.settings.dockerChecking
    : availability === "error" ? t.settings.dockerCheckFailed
      : immichBlocked || filebrowserBlocked ? t.settings.composeAppsHint : t.settings.dockerAppsReady;

  return (
    <div role="tabpanel" aria-labelledby="set-tab-modules" hidden={!active}>
      <section className="card">
        <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
          <SquircleIcon kind="os" size={18} />
          <div>
            <h2 className="card-title">{t.settings.modules}</h2>
            <p className="field-hint">
              {lang === "fa"
                ? "سرویس‌های اصلی NAS را اینجا روشن یا خاموش کنید. قبل از غیرفعال‌سازی سرویس‌های در حال کار، تاثیر آن نمایش داده شده و تایید دو مرحله‌ای گرفته می‌شود."
                : "Enable or disable core NAS modules. Disabling any active service shows impact warnings and requires two-step confirmation."}
            </p>
            {checkNeeded && (
              <>
                <p className="field-hint" role="status">{dockerStatus}</p>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={availability === null}
                  onClick={() => {
                    setAvailability(null);
                    setCheckCount(count => count + 1);
                  }}
                >
                  {t.settings.dockerRecheck}
                </button>
              </>
            )}
          </div>
        </div>
        <div className="card-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))" }}>
          <label className="drive-box" style={{ flexDirection: "row", gap: "0.65rem", alignItems: "flex-start", cursor: immichBlocked && !cfg.modules.immich.enabled ? "not-allowed" : "pointer" }}>
            <input
              type="checkbox"
              style={{ marginBlockStart: "0.25rem", flexShrink: 0 }}
              checked={cfg.modules.immich.enabled}
              disabled={immichBlocked && !cfg.modules.immich.enabled}
              onChange={(e) =>
                setCfg({ ...cfg, modules: { ...cfg.modules, immich: { ...cfg.modules.immich, enabled: e.target.checked } } })
              }
            />
            <span style={{ display: "flex", flexDirection: "column", gap: "0.25rem", width: "100%" }}>
              <span className="card-header" style={{ width: "100%" }}>
                <strong className="ltr">Immich (:{cfg.modules.immich.port})</strong>
                <StatusBadge
                  kind={cfg.modules.immich.enabled ? "ok" : "neutral"}
                  label={cfg.modules.immich.enabled ? t.common.enabled : t.common.disabled}
                />
              </span>
              <span className="field-hint">{t.settings.modImmichDesc}</span>
              <span className="field-hint" style={{ color: "var(--warn)" }}>
                {lang === "fa"
                  ? "نکته خاموش کردن: بکاپ خودکار عکس‌های گوشی قطع می‌شود (عکس‌ها پاک نمی‌شوند)."
                  : "On disable: Stops mobile photo backup until re-enabled (stored photos remain safe)."}
              </span>
            </span>
          </label>
          <label className="drive-box" style={{ flexDirection: "row", gap: "0.65rem", alignItems: "flex-start", cursor: filebrowserBlocked && !cfg.modules.filebrowser.enabled ? "not-allowed" : "pointer" }}>
            <input
              type="checkbox"
              style={{ marginBlockStart: "0.25rem", flexShrink: 0 }}
              checked={cfg.modules.filebrowser.enabled}
              disabled={filebrowserBlocked && !cfg.modules.filebrowser.enabled}
              onChange={(e) =>
                setCfg({
                  ...cfg,
                  modules: { ...cfg.modules, filebrowser: { ...cfg.modules.filebrowser, enabled: e.target.checked } },
                })
              }
            />
            <span style={{ display: "flex", flexDirection: "column", gap: "0.25rem", width: "100%" }}>
              <span className="card-header" style={{ width: "100%" }}>
                <strong className="ltr">FileBrowser ({cfg.modules.filebrowser.base_path})</strong>
                <StatusBadge
                  kind={cfg.modules.filebrowser.enabled ? "ok" : "neutral"}
                  label={cfg.modules.filebrowser.enabled ? t.common.enabled : t.common.disabled}
                />
              </span>
              <span className="field-hint">{t.settings.modFbDesc}</span>
              <span className="field-hint" style={{ color: "var(--warn)" }}>
                {lang === "fa"
                  ? "نکته خاموش کردن: دسترسی مرور فایل با مرورگر وب و WebDAV بسته می‌شود."
                  : "On disable: Closes browser file manager (/files) and WebDAV endpoint."}
              </span>
            </span>
          </label>
          <label className="drive-box" style={{ flexDirection: "row", gap: "0.65rem", alignItems: "flex-start", cursor: "pointer" }}>
            <input
              type="checkbox"
              style={{ marginBlockStart: "0.25rem", flexShrink: 0 }}
              checked={cfg.modules.samba.enabled}
              onChange={(e) =>
                setCfg({ ...cfg, modules: { ...cfg.modules, samba: { ...cfg.modules.samba, enabled: e.target.checked } } })
              }
            />
            <span style={{ display: "flex", flexDirection: "column", gap: "0.25rem", width: "100%" }}>
              <span className="card-header" style={{ width: "100%" }}>
                <strong className="ltr">Samba</strong>
                <StatusBadge
                  kind={cfg.modules.samba.enabled ? "ok" : "neutral"}
                  label={cfg.modules.samba.enabled ? t.common.enabled : t.common.disabled}
                />
              </span>
              <span className="field-hint">{t.settings.modSambaDesc}</span>
              <span className="field-hint" style={{ color: "var(--warn)" }}>
                {lang === "fa"
                  ? "نکته خاموش کردن: درایوهای شبکه در This PC ویندوز از دسترس خارج می‌شوند."
                  : "On disable: Disconnects all Windows & macOS SMB shared folders."}
              </span>
            </span>
          </label>
          <label
            className="drive-box"
            style={{
              flexDirection: "row",
              gap: "0.65rem",
              alignItems: "flex-start",
              cursor: cfg.storage.backup_path || cfg.modules.mirror_backup.enabled ? "pointer" : "not-allowed",
              opacity: cfg.storage.backup_path || cfg.modules.mirror_backup.enabled ? 1 : 0.65,
            }}
          >
            <input
              type="checkbox"
              style={{ marginBlockStart: "0.25rem", flexShrink: 0 }}
              disabled={!cfg.storage.backup_path && !cfg.modules.mirror_backup.enabled}
              checked={cfg.modules.mirror_backup.enabled}
              onChange={(e) =>
                setCfg({
                  ...cfg,
                  modules: {
                    ...cfg.modules,
                    mirror_backup: { ...cfg.modules.mirror_backup, enabled: e.target.checked },
                  },
                })
              }
            />
            <span style={{ display: "flex", flexDirection: "column", gap: "0.25rem", width: "100%" }}>
              <span className="card-header" style={{ width: "100%" }}>
                <strong className="ltr">Mirror Backup</strong>
                <StatusBadge
                  kind={cfg.modules.mirror_backup.enabled ? "ok" : "neutral"}
                  label={cfg.modules.mirror_backup.enabled ? t.common.enabled : t.common.disabled}
                />
              </span>
              <span className="field-hint">{t.settings.modMirrorDesc}</span>
              <span className="field-hint" style={{ color: cfg.storage.backup_path ? "var(--warn)" : "var(--text-muted)" }}>
                {cfg.storage.backup_path
                  ? lang === "fa"
                    ? "نکته خاموش کردن: کپی خودکار روی هارد دوم متوقف می‌شود و فقط اسنپ‌شات محلی فعال می‌ماند."
                    : "On disable: Stops scheduled mirroring to the secondary HDD."
                  : lang === "fa"
                    ? "برای فعال‌سازی ابتدا در صفحه «ذخیره‌سازی و SMART» یک هارد دوم به عنوان مقصد بکاپ تعریف کنید."
                    : "Assign a Backup Drive under Storage & SMART first before enabling Mirror Backup."}
              </span>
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
            onChange={(e) =>
              setCfg({
                ...cfg,
                modules: {
                  ...cfg.modules,
                  mirror_backup: { ...cfg.modules.mirror_backup, include_pc_data: e.target.checked },
                },
              })
            }
          />
          <span style={{ display: "flex", flexDirection: "column", gap: "0.15rem" }}>
            <span style={{ display: "flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap" }}>
              <strong>{t.settings.modIncludePcTitle}</strong>
              <span className="badge badge-neutral">{t.settings.modIncludePcSub}</span>
            </span>
            <span className="field-hint">{t.settings.modIncludePcDesc}</span>
          </span>
        </label>
        <ProDisclosure
          title={
            lang === "fa"
              ? "گزینه‌های بیشتر: محدودیت رم Immich، HTTPS و آستانه هشدارها"
              : "More Options: Immich RAM Tuning, HTTPS & Alert Thresholds"
          }
        >
          <div className="card-grid">
            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <input
                type="checkbox"
                checked={cfg.modules.immich.ml_enabled ?? true}
                onChange={(e) =>
                  setCfg({
                    ...cfg,
                    modules: { ...cfg.modules, immich: { ...cfg.modules.immich, ml_enabled: e.target.checked } },
                  })
                }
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
                onChange={(e) =>
                  setCfg({
                    ...cfg,
                    modules: {
                      ...cfg.modules,
                      immich: { ...cfg.modules.immich, memory_limit_mb: Number(e.target.value) || 0 },
                    },
                  })
                }
              />
            </div>
            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <input
                type="checkbox"
                checked={cfg.modules.caddy_https ?? false}
                onChange={(e) =>
                  setCfg({ ...cfg, modules: { ...cfg.modules, caddy_https: e.target.checked } })
                }
              />
              <span style={{ fontSize: "0.84rem" }}>{t.settings.caddyHttpsLabel}</span>
            </label>
            <label className="field">
              {lang === "fa" ? "شبکه‌های مجاز برای پنل و مرورگر فایل" : "Allowed dashboard and file browser networks"}
              <textarea className="input mono" dir="ltr" rows={3}
                value={cfg.app.trusted_networks?.join("\n") ?? ""}
                onChange={event => {
                  const trusted_networks = event.target.value.split("\n");
                  setCfg({ ...cfg, app: { ...cfg.app, trusted_networks } });
                }} />
              <span className="field-hint">{lang === "fa" ? "هر محدوده را در یک خط وارد کنید، مانند ‎192.168.1.0/24‎. شبکهٔ اتصال فعلی باید در فهرست باشد." : "Enter a CIDR per line, such as 192.168.1.0/24. Include the network of your current connection."}</span>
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
                onChange={(e) =>
                  setCfg({
                    ...cfg,
                    storage: { ...cfg.storage, disk_warn_pct: Number(e.target.value) || 85 },
                  })
                }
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
                onChange={(e) =>
                  setCfg({
                    ...cfg,
                    storage: { ...cfg.storage, temp_warn_c: Number(e.target.value) || 52 },
                  })
                }
              />
            </div>
          </div>
        </ProDisclosure>
      </section>
    </div>
  );
}
