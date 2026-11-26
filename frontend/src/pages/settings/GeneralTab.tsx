import { Check, Copy, Globe, Palette, Plus, Trash2 } from "lucide-react";
import type { Dispatch, SetStateAction } from "react";
import type { AccentColor, Lang } from "../../api/types";
import { AccentPicker } from "../../components/AccentPicker";
import { ProDisclosure } from "../../components/ProDisclosure";
import { SquircleIcon } from "../../components/SquircleIcon";
import type { Messages } from "../../i18n/en";
import type { NetworkInfoPayload, SettingsPayload } from "./types";

export function GeneralTab({
  active,
  cfg,
  setCfg,
  liveAccent,
  setLiveAccent,
  netInfo,
  copiedNetplan,
  onCopyNetplan,
  lang,
  t,
}: {
  active: boolean;
  cfg: SettingsPayload;
  setCfg: Dispatch<SetStateAction<SettingsPayload | null>>;
  liveAccent: AccentColor;
  setLiveAccent: (next: AccentColor) => void;
  netInfo: NetworkInfoPayload | null;
  copiedNetplan: boolean;
  onCopyNetplan: (yaml: string) => void;
  lang: Lang;
  t: Messages;
}) {
  const mdnsUrl = netInfo ? netInfo.mdns_url || `http://${netInfo.mdns_host}/` : "";

  return (
    <div role="tabpanel" aria-labelledby="set-tab-general" hidden={!active}>
      <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
        <section className="card">
          <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
            <SquircleIcon kind="os" size={18} />
            <div>
              <h2 className="card-title">{t.settings.general}</h2>
              <p className="field-hint">
                {lang === "fa"
                  ? "نام نمایشی هاب، رنگ‌بندی پنل و مشاهده آدرس ثابت شبکه خانگی (.local)."
                  : "Set Hub display name, panel accent palette, and inspect your .local LAN address."}
              </p>
            </div>
          </div>
          <div className="field">
            <label htmlFor="st-name">{t.settings.appName}</label>
            <input
              id="st-name"
              className="input"
              required
              maxLength={48}
              value={cfg.app.name}
              onChange={(e) => setCfg({ ...cfg, app: { ...cfg.app, name: e.target.value } })}
            />
          </div>

          <div className="drive-box" style={{ gap: "0.65rem" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", fontWeight: 600, fontSize: "0.88rem" }}>
              <Palette size={15} style={{ color: "var(--accent)" }} aria-hidden="true" />
              <span>{lang === "fa" ? "رنگ‌بندی و ظاهر پنل" : "Panel Color Palette"}</span>
            </div>
            <AccentPicker
              value={cfg.app.accent ?? liveAccent}
              onChange={(next) => {
                setLiveAccent(next);
                setCfg({ ...cfg, app: { ...cfg.app, accent: next } });
              }}
            />
          </div>

          {netInfo && (
            <div className="drive-box" style={{ gap: "0.55rem" }}>
              <div className="card-header" style={{ flexWrap: "wrap" }}>
                <strong style={{ fontSize: "0.88rem", display: "inline-flex", alignItems: "center", gap: "0.45rem" }}>
                  <Globe size={15} style={{ color: "var(--accent)" }} aria-hidden="true" />
                  <span>{lang === "fa" ? "آدرس دسترسی در شبکه خانگی" : "Home LAN Access Addresses"}</span>
                </strong>
                <div className="topbar-group">
                  <span className="badge badge-info mono ltr">{netInfo.mdns_host}</span>
                  <span className="badge badge-neutral mono ltr">IP: {netInfo.ip}</span>
                </div>
              </div>
              <p className="field-hint">
                {lang === "fa"
                  ? `اگر مودم IP سرور را تغییر داد، همیشه با آدرس ثابت ${mdnsUrl} به پنل دسترسی دارید.`
                  : `You can always reach this hub via ${mdnsUrl} even if router DHCP changes your IP.`}
              </p>
            </div>
          )}
        </section>

        <ProDisclosure
          title={
            lang === "fa"
              ? "گزینه‌های بیشتر (حرفه‌ای): میانبر برنامه‌ها، پوشه‌های تحت نظر و تنظیمات Netplan"
              : "More Options (Pro): App Shortcuts, Watched Folders & Netplan Static IP"
          }
        >
          <section className="card" style={{ boxShadow: "none" }}>
            <div className="card-header">
              <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                <SquircleIcon kind="link" size={18} />
                <h2 className="card-title">{t.settings.customApps}</h2>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() =>
                  setCfg({
                    ...cfg,
                    custom_apps: [...cfg.custom_apps, { name: "", url: "http://", description: "", icon: "link" }],
                  })
                }
              >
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
                    <input
                      className="input"
                      aria-label={t.settings.colAppName}
                      placeholder={t.settings.colAppName}
                      value={app.name}
                      onChange={(e) => {
                        const next = [...cfg.custom_apps];
                        next[idx] = { ...app, name: e.target.value };
                        setCfg({ ...cfg, custom_apps: next });
                      }}
                    />
                    <input
                      dir="ltr"
                      className="input mono"
                      autoComplete="off"
                      autoCorrect="off"
                      autoCapitalize="none"
                      spellCheck={false}
                      aria-label={t.settings.colAppUrl}
                      placeholder="http://..."
                      value={app.url}
                      onChange={(e) => {
                        const next = [...cfg.custom_apps];
                        next[idx] = { ...app, url: e.target.value };
                        setCfg({ ...cfg, custom_apps: next });
                      }}
                    />
                    <input
                      className="input"
                      aria-label={t.settings.colAppDesc}
                      placeholder={t.settings.colAppDesc}
                      value={app.description}
                      onChange={(e) => {
                        const next = [...cfg.custom_apps];
                        next[idx] = { ...app, description: e.target.value };
                        setCfg({ ...cfg, custom_apps: next });
                      }}
                    />
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      aria-label="Remove"
                      onClick={() => setCfg({ ...cfg, custom_apps: cfg.custom_apps.filter((_, i) => i !== idx) })}
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                ))}
              </>
            )}
          </section>

          <section className="card" style={{ boxShadow: "none" }}>
            <div className="card-header">
              <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                <SquircleIcon kind="backup" size={18} />
                <h2 className="card-title">{t.settings.watchDirs}</h2>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() =>
                  setCfg({
                    ...cfg,
                    storage: {
                      ...cfg.storage,
                      custom_watch_dirs: [
                        ...cfg.storage.custom_watch_dirs,
                        { name: "", path: "/mnt/", backup_to_mirror: false },
                      ],
                    },
                  })
                }
              >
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
                    <input
                      className="input"
                      aria-label={t.settings.colWatchLabel}
                      placeholder={t.settings.colWatchLabel}
                      value={w.name}
                      onChange={(e) => {
                        const next = [...cfg.storage.custom_watch_dirs];
                        next[idx] = { ...w, name: e.target.value };
                        setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: next } });
                      }}
                    />
                    <input
                      dir="ltr"
                      className="input mono"
                      autoComplete="off"
                      autoCorrect="off"
                      autoCapitalize="none"
                      spellCheck={false}
                      aria-label={t.settings.colWatchPath}
                      placeholder="/mnt/..."
                      value={w.path}
                      onChange={(e) => {
                        const next = [...cfg.storage.custom_watch_dirs];
                        next[idx] = { ...w, path: e.target.value };
                        setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: next } });
                      }}
                    />
                    <label className="pill-check">
                      <input
                        type="checkbox"
                        aria-label={t.settings.colWatchMirror}
                        checked={Boolean(w.backup_to_mirror)}
                        onChange={(e) => {
                          const next = [...cfg.storage.custom_watch_dirs];
                          next[idx] = { ...w, backup_to_mirror: e.target.checked };
                          setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: next } });
                        }}
                      />
                      <span>{t.settings.colWatchMirror}</span>
                    </label>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      aria-label="Remove"
                      onClick={() =>
                        setCfg({
                          ...cfg,
                          storage: {
                            ...cfg.storage,
                            custom_watch_dirs: cfg.storage.custom_watch_dirs.filter((_, i) => i !== idx),
                          },
                        })
                      }
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                ))}
              </>
            )}
          </section>

          {netInfo && (
            <section className="card" style={{ boxShadow: "none" }}>
              <div className="card-header" style={{ flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                  <SquircleIcon kind="os" size={18} />
                  <div>
                    <h2 className="card-title">
                      {lang === "fa" ? "راهنمای پیشرفته IP استاتیک (Netplan YAML)" : "Static IP Helper (Netplan YAML)"}
                    </h2>
                    <p className="field-hint">
                      {lang === "fa"
                        ? `برای تثبیت دائم آدرس ${netInfo.cidr} در فایل تنظیمات شبکه اوبونتو، متن زیر را کپی کنید.`
                        : `Apply this Netplan config in /etc/netplan/ to lock ${netInfo.cidr}.`}
                    </p>
                  </div>
                </div>
                <button type="button" className="btn btn-sm" onClick={() => onCopyNetplan(netInfo.netplan_yaml)}>
                  {copiedNetplan ? <Check size={13} /> : <Copy size={13} />}
                  <span>{copiedNetplan ? t.common.copied : "Copy Netplan"}</span>
                </button>
              </div>
              <div className="topbar-group">
                <span className="badge badge-info mono ltr">
                  <Globe size={12} aria-hidden="true" /> {netInfo.mdns_host}
                </span>
                <span className="badge badge-neutral mono ltr">IP: {netInfo.cidr}</span>
                <span className="badge badge-neutral mono ltr">GW: {netInfo.gateway}</span>
                <span className="badge badge-neutral mono ltr">IF: {netInfo.interface}</span>
              </div>
              <pre className="log-box" style={{ maxBlockSize: "190px" }}>
                {netInfo.netplan_yaml}
              </pre>
            </section>
          )}
        </ProDisclosure>
      </div>
    </div>
  );
}
