import {
  Bell,
  Bot,
  Check,
  Copy,
  Eye,
  EyeOff,
  Globe,
  KeyRound,
  Palette,
  Plus,
  RotateCcw,
  Send,
  ShieldCheck,
  Trash2,
  UserPlus,
} from "lucide-react";
import { useEffect, useId, useState, type FormEvent, type KeyboardEvent } from "react";
import { apiFetch } from "../api/client";
import type { AccentColor, HubAdminItem, Lang, ThemeMode } from "../api/types";
import { AccentPicker } from "../components/AccentPicker";
import { ConfirmModal } from "../components/ConfirmModal";
import { DialogModal } from "../components/DialogModal";
import { ProDisclosure } from "../components/ProDisclosure";
import { PageSkeleton } from "../components/Skeleton";
import { SquircleIcon } from "../components/SquircleIcon";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";
import { copyTextToClipboard } from "../utils/clipboard";
import { useAccentColor } from "../utils/theme";
import { cleanControlChars, isValid24hTime, isValidAppUrl, isValidNasPath, normalizeDigits, RESERVED_HOST_PORTS } from "../utils/validation";

interface SettingsPayload {
  app: { name: string; language: Lang; theme: ThemeMode; accent?: AccentColor };
  storage: {
    backup_path?: string;
    disk_warn_pct?: number;
    temp_warn_c?: number;
    custom_watch_dirs: { name: string; path: string; backup_to_mirror?: boolean }[];
  };
  modules: {
    immich: { enabled: boolean; port: number; ml_enabled?: boolean; memory_limit_mb?: number };
    filebrowser: { enabled: boolean; base_path: string; backend_port: number; webdav_source: string; hide_system_dirs?: boolean };
    samba: { enabled: boolean; shares: { name: string; path: string; description: string }[] };
    mirror_backup: { enabled: boolean; include_pc_data: boolean };
    caddy_https?: boolean;
  };
  notifications?: {
    telegram_bot_token: string;
    telegram_chat_id: string;
    telegram_bot_enabled?: boolean;
    telegram_proxy_url?: string;
    webhook_url: string;
    notify_on_backup_fail: boolean;
    notify_on_backup_success?: boolean;
    notify_on_health_warn: boolean;
    notify_on_security?: boolean;
    daily_summary_enabled?: boolean;
    daily_summary_time?: string;
  };
  custom_apps: { name: string; url: string; description: string; icon: string; proxy_path?: string }[];
}

interface NetworkInfoPayload {
  hostname: string;
  mdns_host: string;
  mdns_url: string;
  ip: string;
  interface: string;
  gateway: string;
  cidr: string;
  netplan_yaml: string;
}

type SettingsTab = "general" | "modules" | "notifications" | "admins";

export function SettingsPage({
  hubUsername,
  requestedTab,
  onSaved,
  onRerunWizard,
  onNotify,
}: {
  hubUsername?: string;
  requestedTab?: { tab: SettingsTab; seq: number };
  onSaved: () => void;
  onRerunWizard: () => void;
  onNotify: (msg: string) => void;
}) {
  const { lang, t } = useI18n();
  const { accent: liveAccent, setAccent: setLiveAccent } = useAccentColor();
  const resetFormId = useId();
  const [tab, setTab] = useState<SettingsTab>(requestedTab?.tab ?? "general");

  useEffect(() => {
    if (requestedTab && requestedTab.seq > 0) {
      setTab(requestedTab.tab);
    }
  }, [requestedTab]);
  const [cfg, setCfg] = useState<SettingsPayload | null>(null);
  const [origModules, setOrigModules] = useState<{
    immich: boolean;
    filebrowser: boolean;
    samba: boolean;
    mirror_backup: boolean;
  } | null>(null);
  const [disableWarnings, setDisableWarnings] = useState<string[] | null>(null);
  const [savingCfg, setSavingCfg] = useState(false);
  const [admins, setAdmins] = useState<HubAdminItem[]>([]);
  const [curPass, setCurPass] = useState("");
  const [newPass, setNewPass] = useState("");
  const [showCurPass, setShowCurPass] = useState(false);
  const [showNewPass, setShowNewPass] = useState(false);

  const [newAdminUser, setNewAdminUser] = useState("");
  const [newAdminPass, setNewAdminPass] = useState("");
  const [resetTarget, setResetTarget] = useState<string | null>(null);
  const [resetPassVal, setResetPassVal] = useState("");
  const [removeTarget, setRemoveTarget] = useState<string | null>(null);

  const [wizardConfirm, setWizardConfirm] = useState(false);
  const [testingNotif, setTestingNotif] = useState(false);
  const [netInfo, setNetInfo] = useState<NetworkInfoPayload | null>(null);
  const [copiedNetplan, setCopiedNetplan] = useState(false);

  const loadAll = async () => {
    const [cfgRes, admRes, netRes] = await Promise.all([
      apiFetch<SettingsPayload>("/api/settings/config"),
      apiFetch<{ current_user: string; admins: HubAdminItem[] }>("/api/auth/admins").catch(() => ({
        current_user: hubUsername ?? "",
        admins: [],
      })),
      apiFetch<NetworkInfoPayload>("/api/system/network-info").catch(() => null),
    ]);
    setCfg(cfgRes);
    setOrigModules({
      immich: cfgRes.modules.immich.enabled,
      filebrowser: cfgRes.modules.filebrowser.enabled,
      samba: cfgRes.modules.samba.enabled,
      mirror_backup: cfgRes.modules.mirror_backup.enabled,
    });
    setAdmins(admRes.admins);
    setNetInfo(netRes);
  };

  useEffect(() => {
    loadAll().catch(() => undefined);
  }, []);

  if (!cfg) return <PageSkeleton cards={2} rows={4} />;

  const notif = {
    telegram_bot_token: cfg.notifications?.telegram_bot_token ?? "",
    telegram_chat_id: cfg.notifications?.telegram_chat_id ?? "",
    telegram_bot_enabled: cfg.notifications?.telegram_bot_enabled ?? false,
    telegram_proxy_url: cfg.notifications?.telegram_proxy_url ?? "",
    webhook_url: cfg.notifications?.webhook_url ?? "",
    notify_on_backup_fail: cfg.notifications?.notify_on_backup_fail ?? true,
    notify_on_backup_success: cfg.notifications?.notify_on_backup_success ?? false,
    notify_on_health_warn: cfg.notifications?.notify_on_health_warn ?? true,
    notify_on_security: cfg.notifications?.notify_on_security ?? true,
    daily_summary_enabled: cfg.notifications?.daily_summary_enabled ?? false,
    daily_summary_time: cfg.notifications?.daily_summary_time ?? "22:30",
  };

  const commitConfigSave = async () => {
    setSavingCfg(true);
    try {
      await apiFetch("/api/settings/config", {
        method: "PUT",
        body: JSON.stringify({
          app_name: cleanControlChars(cfg.app.name).trim(),
          language: cfg.app.language,
          theme: cfg.app.theme,
          accent: cfg.app.accent ?? liveAccent,
          immich_enabled: cfg.modules.immich.enabled,
          immich_port: Number(cfg.modules.immich.port),
          immich_ml_enabled: cfg.modules.immich.ml_enabled ?? true,
          immich_memory_limit_mb: Number(cfg.modules.immich.memory_limit_mb ?? 0),
          filebrowser_enabled: cfg.modules.filebrowser.enabled,
          filebrowser_base_path: cleanControlChars(cfg.modules.filebrowser.base_path).trim() || "/files",
          filebrowser_port: Number(cfg.modules.filebrowser.backend_port),
          filebrowser_webdav_source: cleanControlChars(cfg.modules.filebrowser.webdav_source).trim() || "CloudData",
          filebrowser_hide_system_dirs: cfg.modules.filebrowser.hide_system_dirs ?? true,
          samba_enabled: cfg.modules.samba.enabled,
          samba_shares: cfg.modules.samba.shares,
          mirror_enabled: cfg.modules.mirror_backup.enabled,
          mirror_include_pc_data: cfg.modules.mirror_backup.include_pc_data,
          caddy_https: cfg.modules.caddy_https ?? false,
          disk_warn_pct: Number(cfg.storage.disk_warn_pct ?? 85),
          temp_warn_c: Number(cfg.storage.temp_warn_c ?? 52),
          notifications: {
            ...notif,
            telegram_chat_id: normalizeDigits(cleanControlChars(notif.telegram_chat_id)).trim(),
            telegram_bot_token: cleanControlChars(notif.telegram_bot_token).trim(),
            telegram_proxy_url: cleanControlChars(notif.telegram_proxy_url).trim(),
            webhook_url: cleanControlChars(notif.webhook_url).trim(),
            daily_summary_time: normalizeDigits(cleanControlChars(notif.daily_summary_time)).trim(),
          },
          custom_watch_dirs: cfg.storage.custom_watch_dirs.filter((w) => w.name.trim() && w.path.trim()),
          custom_apps: cfg.custom_apps.filter((a) => a.name.trim() && a.url.trim()),
          reconcile_stacks: true,
        }),
      });
      setOrigModules({
        immich: cfg.modules.immich.enabled,
        filebrowser: cfg.modules.filebrowser.enabled,
        samba: cfg.modules.samba.enabled,
        mirror_backup: cfg.modules.mirror_backup.enabled,
      });
      setDisableWarnings(null);
      onNotify(t.common.save);
      onSaved();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to save settings");
    } finally {
      setSavingCfg(false);
    }
  };

  const saveConfig = async (e: FormEvent) => {
    e.preventDefault();
    if (!cleanControlChars(cfg.app.name).trim()) {
      onNotify(lang === "fa" ? "عنوان هاب نمی‌تواند خالی باشد." : "Hub display name is required.");
      return;
    }
    if (RESERVED_HOST_PORTS.has(Number(cfg.modules.immich.port)) || RESERVED_HOST_PORTS.has(Number(cfg.modules.filebrowser.backend_port))) {
      onNotify(lang === "fa" ? "پورت‌های ۲۲، ۸۰، ۴۴۳، ۴۴۵ و ۸۰۹۰ رزرو سیستم هستند و قابل استفاده نیستند." : "Host reserved ports (22, 80, 443, 445, 8090) cannot be selected.");
      return;
    }
    for (const w of cfg.storage.custom_watch_dirs) {
      if ((w.name.trim() || w.path.trim()) && !isValidNasPath(w.path)) {
        onNotify(lang === "fa" ? `مسیر پوشه دلخواه باید زیر /mnt/ یا /srv/ باشد: ${w.path}` : `Watched path must be under /mnt/ or /srv/: ${w.path}`);
        return;
      }
    }
    for (const a of cfg.custom_apps) {
      if (a.name.trim() && !isValidAppUrl(a.url)) {
        onNotify(lang === "fa" ? `آدرس میانبر برنامه نامعتبر است: ${a.url}` : `Invalid app URL: ${a.url}`);
        return;
      }
    }
    const cleanTime = normalizeDigits(cleanControlChars(notif.daily_summary_time)).trim();
    if (!isValid24hTime(cleanTime)) {
      onNotify(lang === "fa" ? "فرمت ساعت گزارش روزانه باید HH:MM باشد (مثال 22:30)." : "Daily summary time must be HH:MM (00:00–23:59).");
      return;
    }
    const hook = cleanControlChars(notif.webhook_url).trim();
    if (hook && !/^https?:\/\/\S+$/.test(hook)) {
      onNotify(lang === "fa" ? "آدرس Webhook باید با http:// یا https:// شروع شود." : "Webhook URL must start with http:// or https://");
      return;
    }
    const proxy = cleanControlChars(notif.telegram_proxy_url).trim();
    if (proxy && !/^(https?|socks5h?):\/\/\S+$/.test(proxy)) {
      onNotify(lang === "fa" ? "آدرس پروکسی باید با http://، https:// یا socks5:// شروع شود." : "Proxy must start with http://, https://, or socks5://");
      return;
    }

    const warnings: string[] = [];
    if (origModules?.immich && !cfg.modules.immich.enabled) {
      warnings.push(
        lang === "fa"
          ? "گالری عکس Immich (:2283) خاموش شده و بکاپ خودکار عکس‌های گوشی متوقف می‌شود (عکس‌های ذخیره‌شده پاک نمی‌شوند)."
          : "Immich (:2283) will stop and mobile photo sync will pause (stored photos remain safe on disk).",
      );
    }
    if (origModules?.filebrowser && !cfg.modules.filebrowser.enabled) {
      warnings.push(
        lang === "fa"
          ? "مدیریت فایل وب (/files) و دسترسی WebDAV از کار می‌افتند (فایل‌های شما روی دیسک حفظ می‌شوند)."
          : "FileBrowser (/files) and WebDAV web access will stop (files on disk remain untouched).",
      );
    }
    if (origModules?.samba && !cfg.modules.samba.enabled) {
      warnings.push(
        lang === "fa"
          ? "پوشه‌های شبکه ویندوز و مک (Samba :445) برای همه کاربران قطع خواهند شد."
          : "All Windows & macOS SMB shared drives (:445) will disconnect immediately.",
      );
    }
    if (origModules?.mirror_backup && !cfg.modules.mirror_backup.enabled) {
      warnings.push(
        lang === "fa"
          ? "زمان‌بندی بکاپ خودکار آینه‌ای به هارد دوم و سطل بازیافت ۳۰ روزه متوقف می‌شود."
          : "Scheduled disk-to-disk mirror backups and retention pruning will stop.",
      );
    }
    if (warnings.length > 0) {
      setDisableWarnings(warnings);
      return;
    }
    await commitConfigSave();
  };

  const sendTestAlert = async () => {
    setTestingNotif(true);
    try {
      const r = await apiFetch<{ message: string }>("/api/settings/test-notification", { method: "POST" });
      onNotify(r.message);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to send test alert");
    } finally {
      setTestingNotif(false);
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

  const addAdmin = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/auth/admins", {
        method: "POST",
        body: JSON.stringify({ username: newAdminUser.trim(), password: newAdminPass }),
      });
      setNewAdminUser("");
      setNewAdminPass("");
      onNotify("Admin created");
      await loadAll();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to add admin");
    }
  };

  const submitResetAdminPass = async (e: FormEvent) => {
    e.preventDefault();
    if (!resetTarget) return;
    try {
      await apiFetch(`/api/auth/admins/${encodeURIComponent(resetTarget)}/password`, {
        method: "PUT",
        body: JSON.stringify({ new_password: resetPassVal }),
      });
      setResetTarget(null);
      setResetPassVal("");
      onNotify("Admin password updated");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Password update failed");
    }
  };

  const confirmRemoveAdmin = async () => {
    if (!removeTarget) return;
    try {
      await apiFetch(`/api/auth/admins/${encodeURIComponent(removeTarget)}`, { method: "DELETE" });
      setRemoveTarget(null);
      onNotify("Admin removed");
      await loadAll();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to remove admin");
    }
  };

  const resetWizard = async () => {
    await apiFetch("/api/settings/reset-wizard", { method: "POST" });
    setWizardConfirm(false);
    onRerunWizard();
  };

  const tabs: { key: SettingsTab; label: string }[] = [
    { key: "general", label: t.settings.tabGeneral },
    { key: "modules", label: t.settings.tabModules },
    { key: "notifications", label: t.settings.tabNotifications },
    { key: "admins", label: t.settings.tabAdmins },
  ];

  const onTabKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const idx = tabs.findIndex((tb) => tb.key === tab);
    if (idx < 0) return;
    let nextIdx = -1;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % tabs.length;
    else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = tabs.length - 1;
    if (nextIdx >= 0) {
      e.preventDefault();
      setTab(tabs[nextIdx].key);
      const btn = e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')[nextIdx];
      btn?.focus();
      btn?.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  };

  return (
    <>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.settings.title}</h1>
          <p className="page-sub">{t.settings.sub}</p>
        </div>
        <div className="topbar-group">
          <button type="button" className="btn btn-sm" onClick={() => setWizardConfirm(true)}>
            <RotateCcw size={14} aria-hidden="true" /> {t.settings.rerunWizard}
          </button>
        </div>
      </div>

      <div role="tablist" aria-label={t.settings.title} className="tablist" onKeyDown={onTabKeyDown}>
        {tabs.map((tb) => (
          <button
            key={tb.key}
            type="button"
            role="tab"
            id={`set-tab-${tb.key}`}
            aria-selected={tab === tb.key}
            onClick={(e) => {
              setTab(tb.key);
              e.currentTarget.scrollIntoView({ block: "nearest", inline: "nearest" });
            }}
          >
            {tb.label}
          </button>
        ))}
      </div>

      {/* Tabs 1-3 share one Config Save Form cleanly */}
      {tab !== "admins" && (
        <form onSubmit={saveConfig} style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
          {/* TAB 1: General, Appearance, Shortcuts & Watched Folders */}
          <div role="tabpanel" aria-labelledby="set-tab-general" hidden={tab !== "general"}>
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
                  <input id="st-name" className="input" required maxLength={48} value={cfg.app.name} onChange={(e) => setCfg({ ...cfg, app: { ...cfg.app, name: e.target.value } })} />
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
                        ? `اگر مودم IP سرور را تغییر داد، همیشه با آدرس ثابت http://${netInfo.mdns_host}/ به پنل دسترسی دارید.`
                        : `You can always reach this hub via http://${netInfo.mdns_host}/ even if router DHCP changes your IP.`}
                    </p>
                  </div>
                )}
              </section>

              <ProDisclosure title={lang === "fa" ? "گزینه‌های بیشتر (حرفه‌ای): میانبر برنامه‌ها، پوشه‌های تحت نظر و تنظیمات Netplan" : "More Options (Pro): App Shortcuts, Watched Folders & Netplan Static IP"}>
                <section className="card" style={{ boxShadow: "none" }}>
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
                      <div className="form-grid-row form-grid-header" style={{ gridTemplateColumns: "1fr 1.4fr 1fr auto" }}>
                        <span className="field-hint">{t.settings.colAppName}</span>
                        <span className="field-hint">{t.settings.colAppUrl}</span>
                        <span className="field-hint">{t.settings.colAppDesc}</span>
                        <span style={{ width: "2rem" }} aria-hidden="true" />
                      </div>
                      {cfg.custom_apps.map((app, idx) => (
                        <div key={idx} className="form-grid-row" style={{ gridTemplateColumns: "1fr 1.4fr 1fr auto" }}>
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

                <section className="card" style={{ boxShadow: "none" }}>
                  <div className="card-header">
                    <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                      <SquircleIcon kind="backup" size={18} />
                      <h2 className="card-title">{t.settings.watchDirs}</h2>
                    </div>
                    <button type="button" className="btn btn-sm" onClick={() => setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: [...cfg.storage.custom_watch_dirs, { name: "", path: "/mnt/", backup_to_mirror: false }] } })}>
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
                          <input className="input" aria-label={t.settings.colWatchLabel} placeholder={t.settings.colWatchLabel} value={w.name} onChange={(e) => { const next = [...cfg.storage.custom_watch_dirs]; next[idx] = { ...w, name: e.target.value }; setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: next } }); }} />
                          <input dir="ltr" className="input mono" autoComplete="off" autoCorrect="off" autoCapitalize="none" spellCheck={false} aria-label={t.settings.colWatchPath} placeholder="/mnt/..." value={w.path} onChange={(e) => { const next = [...cfg.storage.custom_watch_dirs]; next[idx] = { ...w, path: e.target.value }; setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: next } }); }} />
                          <label className="pill-check">
                            <input type="checkbox" aria-label={t.settings.colWatchMirror} checked={Boolean(w.backup_to_mirror)} onChange={(e) => { const next = [...cfg.storage.custom_watch_dirs]; next[idx] = { ...w, backup_to_mirror: e.target.checked }; setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: next } }); }} />
                            <span>{t.settings.colWatchMirror}</span>
                          </label>
                          <button type="button" className="btn btn-danger btn-sm" aria-label="Remove" onClick={() => setCfg({ ...cfg, storage: { ...cfg.storage, custom_watch_dirs: cfg.storage.custom_watch_dirs.filter((_, i) => i !== idx) } })}>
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
                          <h2 className="card-title">{lang === "fa" ? "راهنمای پیشرفته IP استاتیک (Netplan YAML)" : "Static IP Helper (Netplan YAML)"}</h2>
                          <p className="field-hint">
                            {lang === "fa"
                              ? `برای تثبیت دائم آدرس ${netInfo.cidr} در فایل تنظیمات شبکه اوبونتو، متن زیر را کپی کنید.`
                              : `Apply this Netplan config in /etc/netplan/ to lock ${netInfo.cidr}.`}
                          </p>
                        </div>
                      </div>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => {
                          copyTextToClipboard(netInfo.netplan_yaml).then((ok) => {
                            if (!ok) return;
                            setCopiedNetplan(true);
                            window.setTimeout(() => setCopiedNetplan(false), 1800);
                          });
                        }}
                      >
                        {copiedNetplan ? <Check size={13} /> : <Copy size={13} />}
                        <span>{copiedNetplan ? t.common.copied : "Copy Netplan"}</span>
                      </button>
                    </div>
                    <div className="topbar-group">
                      <span className="badge badge-info mono ltr"><Globe size={12} aria-hidden="true" /> {netInfo.mdns_host}</span>
                      <span className="badge badge-neutral mono ltr">IP: {netInfo.cidr}</span>
                      <span className="badge badge-neutral mono ltr">GW: {netInfo.gateway}</span>
                      <span className="badge badge-neutral mono ltr">IF: {netInfo.interface}</span>
                    </div>
                    <pre className="log-box" style={{ maxBlockSize: "190px" }}>{netInfo.netplan_yaml}</pre>
                  </section>
                )}
              </ProDisclosure>
            </div>
          </div>

          {/* TAB 2: Modules & Resource Thresholds */}
          <div role="tabpanel" aria-labelledby="set-tab-modules" hidden={tab !== "modules"}>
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
                </div>
              </div>
              <div className="card-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))" }}>
                <label className="drive-box" style={{ flexDirection: "row", gap: "0.65rem", alignItems: "flex-start", cursor: "pointer" }}>
                  <input type="checkbox" style={{ marginBlockStart: "0.25rem", flexShrink: 0 }} checked={cfg.modules.immich.enabled} onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, immich: { ...cfg.modules.immich, enabled: e.target.checked } } })} />
                  <span style={{ display: "flex", flexDirection: "column", gap: "0.25rem", width: "100%" }}>
                    <span className="card-header" style={{ width: "100%" }}>
                      <strong className="ltr">Immich (:{cfg.modules.immich.port})</strong>
                      <StatusBadge kind={cfg.modules.immich.enabled ? "ok" : "neutral"} label={cfg.modules.immich.enabled ? t.common.enabled : t.common.disabled} />
                    </span>
                    <span className="field-hint">{t.settings.modImmichDesc}</span>
                    <span className="field-hint" style={{ color: "var(--warn)" }}>
                      {lang === "fa"
                        ? "نکته خاموش کردن: بکاپ خودکار عکس‌های گوشی قطع می‌شود (عکس‌ها پاک نمی‌شوند)."
                        : "On disable: Stops mobile photo backup until re-enabled (stored photos remain safe)."}
                    </span>
                  </span>
                </label>
                <label className="drive-box" style={{ flexDirection: "row", gap: "0.65rem", alignItems: "flex-start", cursor: "pointer" }}>
                  <input type="checkbox" style={{ marginBlockStart: "0.25rem", flexShrink: 0 }} checked={cfg.modules.filebrowser.enabled} onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, filebrowser: { ...cfg.modules.filebrowser, enabled: e.target.checked } } })} />
                  <span style={{ display: "flex", flexDirection: "column", gap: "0.25rem", width: "100%" }}>
                    <span className="card-header" style={{ width: "100%" }}>
                      <strong className="ltr">FileBrowser ({cfg.modules.filebrowser.base_path})</strong>
                      <StatusBadge kind={cfg.modules.filebrowser.enabled ? "ok" : "neutral"} label={cfg.modules.filebrowser.enabled ? t.common.enabled : t.common.disabled} />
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
                  <input type="checkbox" style={{ marginBlockStart: "0.25rem", flexShrink: 0 }} checked={cfg.modules.samba.enabled} onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, samba: { ...cfg.modules.samba, enabled: e.target.checked } } })} />
                  <span style={{ display: "flex", flexDirection: "column", gap: "0.25rem", width: "100%" }}>
                    <span className="card-header" style={{ width: "100%" }}>
                      <strong className="ltr">Samba</strong>
                      <StatusBadge kind={cfg.modules.samba.enabled ? "ok" : "neutral"} label={cfg.modules.samba.enabled ? t.common.enabled : t.common.disabled} />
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
                    onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, mirror_backup: { ...cfg.modules.mirror_backup, enabled: e.target.checked } } })}
                  />
                  <span style={{ display: "flex", flexDirection: "column", gap: "0.25rem", width: "100%" }}>
                    <span className="card-header" style={{ width: "100%" }}>
                      <strong className="ltr">Mirror Backup</strong>
                      <StatusBadge kind={cfg.modules.mirror_backup.enabled ? "ok" : "neutral"} label={cfg.modules.mirror_backup.enabled ? t.common.enabled : t.common.disabled} />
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
              <ProDisclosure title={lang === "fa" ? "گزینه‌های بیشتر: محدودیت رم Immich، HTTPS و آستانه هشدارها" : "More Options: Immich RAM Tuning, HTTPS & Alert Thresholds"}>
                <div className="card-grid">
                  <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <input
                      type="checkbox"
                      checked={cfg.modules.immich.ml_enabled ?? true}
                      onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, immich: { ...cfg.modules.immich, ml_enabled: e.target.checked } } })}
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
                      onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, immich: { ...cfg.modules.immich, memory_limit_mb: Number(e.target.value) || 0 } } })}
                    />
                  </div>
                  <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <input
                      type="checkbox"
                      checked={cfg.modules.caddy_https ?? false}
                      onChange={(e) => setCfg({ ...cfg, modules: { ...cfg.modules, caddy_https: e.target.checked } })}
                    />
                    <span style={{ fontSize: "0.84rem" }}>{t.settings.caddyHttpsLabel}</span>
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
                      onChange={(e) => setCfg({ ...cfg, storage: { ...cfg.storage, disk_warn_pct: Number(e.target.value) || 85 } })}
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
                      onChange={(e) => setCfg({ ...cfg, storage: { ...cfg.storage, temp_warn_c: Number(e.target.value) || 52 } })}
                    />
                  </div>
                </div>
              </ProDisclosure>
            </section>
          </div>

          {/* TAB 3: Proactive Notifications & Two-Way Telegram Bot */}
          <div role="tabpanel" aria-labelledby="set-tab-notifications" hidden={tab !== "notifications"}>
            <section className="card">
              <div className="card-header" style={{ flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                  <SquircleIcon kind="backup" size={18} />
                  <div>
                    <h2 className="card-title">{t.settings.notificationsTitle}</h2>
                    <p className="field-hint">{t.settings.notificationsHint}</p>
                  </div>
                </div>
                <button type="button" className="btn btn-sm" disabled={testingNotif} onClick={sendTestAlert}>
                  <Bell size={13} aria-hidden="true" /> <Send size={13} aria-hidden="true" /> {t.settings.sendTestBtn}
                </button>
              </div>

              <div className="card-grid">
                <div className="field">
                  <label htmlFor="st-tg-tok">{t.settings.tgTokenLabel}</label>
                  <input
                    id="st-tg-tok"
                    dir="ltr"
                    type="password"
                    autoComplete="off"
                    className="input mono"
                    value={notif.telegram_bot_token}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, telegram_bot_token: e.target.value } })}
                  />
                </div>
                <div className="field">
                  <label htmlFor="st-tg-chat">{t.settings.tgChatLabel}</label>
                  <input
                    id="st-tg-chat"
                    dir="ltr"
                    className="input mono"
                    value={notif.telegram_chat_id}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, telegram_chat_id: e.target.value } })}
                  />
                </div>
              </div>

              <ProDisclosure title={lang === "fa" ? "گزینه‌های بیشتر: پروکسی تلگرام و Webhook سفارشی" : "More Options: Telegram Proxy & Custom Webhook"}>
                <div className="card-grid">
                  <div className="field">
                    <label htmlFor="st-tg-proxy">{t.settings.tgProxyLabel}</label>
                    <input
                      id="st-tg-proxy"
                      dir="ltr"
                      className="input mono"
                      placeholder="http://127.0.0.1:2081"
                      value={notif.telegram_proxy_url}
                      onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, telegram_proxy_url: e.target.value } })}
                    />
                    <span className="field-hint">{t.settings.tgProxyHint}</span>
                  </div>
                  <div className="field">
                    <label htmlFor="st-hook">{t.settings.webhookLabel}</label>
                    <input
                      id="st-hook"
                      dir="ltr"
                      className="input mono"
                      placeholder="https://..."
                      value={notif.webhook_url}
                      onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, webhook_url: e.target.value } })}
                    />
                  </div>
                </div>
              </ProDisclosure>

              <div className="drive-box" style={{ gap: "0.65rem" }}>
                <label style={{ display: "flex", alignItems: "flex-start", gap: "0.6rem", cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    style={{ marginBlockStart: "0.2rem" }}
                    checked={notif.telegram_bot_enabled}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, telegram_bot_enabled: e.target.checked } })}
                  />
                  <span style={{ display: "flex", flexDirection: "column", gap: "0.15rem" }}>
                    <span style={{ display: "flex", alignItems: "center", gap: "0.4rem", fontWeight: 600, fontSize: "0.86rem" }}>
                      <Bot size={15} aria-hidden="true" />
                      <span>{t.settings.tgBotEnabledLabel}</span>
                    </span>
                    <span className="field-hint">{t.settings.tgBotEnabledHint}</span>
                  </span>
                </label>

                <div className="card-grid" style={{ alignItems: "center" }}>
                  <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <input
                      type="checkbox"
                      checked={notif.daily_summary_enabled}
                      onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, daily_summary_enabled: e.target.checked } })}
                    />
                    <span style={{ fontSize: "0.84rem" }}>{t.settings.dailySummaryLabel}</span>
                  </label>
                  <div className="field">
                    <label htmlFor="st-digest-time">{t.settings.dailySummaryTimeLabel}</label>
                    <input
                      id="st-digest-time"
                      dir="ltr"
                      className="input mono"
                      placeholder="22:30"
                      value={notif.daily_summary_time}
                      onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, daily_summary_time: e.target.value } })}
                    />
                  </div>
                </div>
              </div>

              <div style={{ display: "flex", gap: "0.65rem", flexWrap: "wrap" }}>
                <label className={`pill-check ${notif.notify_on_backup_fail ? "active" : ""}`}>
                  <input
                    type="checkbox"
                    checked={notif.notify_on_backup_fail}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, notify_on_backup_fail: e.target.checked } })}
                  />
                  <span>{t.settings.notifyBackupFail}</span>
                </label>
                <label className={`pill-check ${notif.notify_on_backup_success ? "active" : ""}`}>
                  <input
                    type="checkbox"
                    checked={notif.notify_on_backup_success}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, notify_on_backup_success: e.target.checked } })}
                  />
                  <span>{t.settings.notifyBackupSuccess}</span>
                </label>
                <label className={`pill-check ${notif.notify_on_security ? "active" : ""}`}>
                  <input
                    type="checkbox"
                    checked={notif.notify_on_security}
                    onChange={(e) => setCfg({ ...cfg, notifications: { ...notif, notify_on_security: e.target.checked } })}
                  />
                  <span>{t.settings.notifySecurity}</span>
                </label>
              </div>
            </section>
          </div>

          <div className="card" style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem" }}>
            <span className="field-hint">{t.settings.saveBannerHint}</span>
            <button type="submit" className="btn btn-primary">{t.common.save}</button>
          </div>
        </form>
      )}

      {/* TAB 4: Multi-Admin Management & Password Security */}
      <div role="tabpanel" aria-labelledby="set-tab-admins" hidden={tab !== "admins"}>
        <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
          <section className="card">
            <div className="card-header" style={{ flexWrap: "wrap" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                <SquircleIcon kind="lock" size={18} />
                <div>
                  <h2 className="card-title">{t.settings.adminsTitle}</h2>
                  <p className="field-hint">{t.settings.adminsHint}</p>
                </div>
              </div>
              {hubUsername && (
                <StatusBadge kind="os" label={`${t.settings.signedInAs}: ${hubUsername}`} />
              )}
            </div>

            {admins.length > 0 && (
              <div tabIndex={0} role="region" aria-label={t.settings.adminsTitle} className="table-wrapper">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th scope="col">{t.settings.colAdminUser}</th>
                      <th scope="col">{t.settings.colAdminRole}</th>
                      <th scope="col">{t.settings.colLastLogin}</th>
                      <th scope="col">{t.services.colActions}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {admins.map((adm) => (
                      <tr key={adm.username}>
                        <td>
                          <span className="mono ltr">{adm.username}</span>
                          {adm.is_current && (
                            <span className="badge badge-ok" style={{ marginInlineStart: "0.45rem" }}>
                              {lang === "fa" ? "نشست فعلی" : "Current"}
                            </span>
                          )}
                        </td>
                        <td>
                          <StatusBadge
                            kind={adm.role === "owner" ? "os" : "info"}
                            label={adm.role === "owner" ? t.settings.roleOwner : t.settings.roleAdmin}
                          />
                        </td>
                        <td className="stat-meta mono ltr">
                          {adm.last_login ? `${adm.last_login}${adm.last_ip ? ` · ${adm.last_ip}` : ""}` : "—"}
                        </td>
                        <td>
                          <div className="topbar-group">
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => {
                                setResetTarget(adm.username);
                                setResetPassVal("");
                              }}
                            >
                              <KeyRound size={13} aria-hidden="true" /> {t.settings.resetPassBtn}
                            </button>
                            {adm.role !== "owner" && !adm.is_current && (
                              <button
                                type="button"
                                className="btn btn-danger btn-sm"
                                onClick={() => setRemoveTarget(adm.username)}
                              >
                                <Trash2 size={13} aria-hidden="true" /> {t.shares.revokeUserBtn}
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <form onSubmit={addAdmin} style={{ borderBlockStart: "1px solid var(--border-hairline)", paddingBlockStart: "0.85rem", display: "flex", flexDirection: "column", gap: "0.65rem" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", fontWeight: 600, fontSize: "0.86rem" }}>
                <UserPlus size={15} aria-hidden="true" />
                <span>{t.settings.addAdminTitle}</span>
              </div>
              <div className="form-grid-row" style={{ gridTemplateColumns: "1fr 1fr auto" }}>
                <input
                  className="input mono"
                  dir="ltr"
                  required
                  minLength={2}
                  maxLength={32}
                  pattern="[A-Za-z0-9_\-]+"
                  placeholder={t.auth.username}
                  aria-label={t.auth.username}
                  value={newAdminUser}
                  onChange={(e) => setNewAdminUser(e.target.value)}
                />
                <input
                  type="password"
                  className="input"
                  required
                  minLength={3}
                  placeholder={t.auth.password}
                  aria-label={t.auth.password}
                  value={newAdminPass}
                  onChange={(e) => setNewAdminPass(e.target.value)}
                />
                <button type="submit" className="btn btn-primary">{t.settings.addAdminBtn}</button>
              </div>
            </form>
          </section>

          <form className="card" onSubmit={changePassword}>
            <div className="card-header" style={{ flexWrap: "wrap" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                <ShieldCheck size={18} aria-hidden="true" style={{ color: "var(--accent)" }} />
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
                  <input id="st-np" type={showNewPass ? "text" : "password"} className="input" required minLength={3} autoComplete="new-password" aria-describedby="st-np-hint" value={newPass} onChange={(e) => setNewPass(e.target.value)} />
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
        </div>
      </div>

      <DialogModal
        open={Boolean(resetTarget)}
        size="sm"
        icon={<KeyRound size={18} />}
        title={`${t.settings.resetPassBtn}: ${resetTarget ?? ""}`}
        onClose={() => setResetTarget(null)}
        closeLabel={t.common.close}
        footer={
          <>
            <button type="button" className="btn" onClick={() => setResetTarget(null)}>{t.common.cancel}</button>
            <button type="submit" form={resetFormId} className="btn btn-primary">{t.common.save}</button>
          </>
        }
      >
        <form id={resetFormId} onSubmit={submitResetAdminPass} style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
          <div className="field">
            <label htmlFor="adm-reset-pw">{t.settings.newPass}</label>
            <input
              id="adm-reset-pw"
              type="password"
              className="input"
              required
              minLength={3}
              value={resetPassVal}
              onChange={(e) => setResetPassVal(e.target.value)}
            />
            <span className="field-hint">{t.auth.minLen}</span>
          </div>
        </form>
      </DialogModal>

      <ConfirmModal
        open={Boolean(disableWarnings)}
        title={lang === "fa" ? "تایید خاموش کردن ماژول‌های NAS" : "Confirm Disabling Active Modules"}
        message={
          lang === "fa"
            ? "شما در حال غیرفعال کردن سرویس‌های فعال زیر هستید. قبل از اعمال، به پیامدهای آن دقت کنید:"
            : "You are about to disable active NAS modules. Review the impact before applying:"
        }
        bullets={disableWarnings ?? undefined}
        confirmLabel={t.common.save}
        danger
        requireSecondStep
        busy={savingCfg}
        onCancel={() => setDisableWarnings(null)}
        onConfirm={commitConfigSave}
      />

      <ConfirmModal
        open={Boolean(removeTarget)}
        title={t.settings.removeAdminConfirmTitle}
        message={`${t.settings.removeAdminConfirmMsg} (${removeTarget ?? ""})`}
        confirmLabel={t.shares.revokeUserBtn}
        danger
        requireSecondStep
        onCancel={() => setRemoveTarget(null)}
        onConfirm={confirmRemoveAdmin}
      />

      <ConfirmModal
        open={wizardConfirm}
        title={t.settings.rerunWizardConfirmTitle}
        message={t.settings.rerunWizardConfirmMsg}
        confirmLabel={t.settings.rerunWizard}
        danger={false}
        onCancel={() => setWizardConfirm(false)}
        onConfirm={resetWizard}
      />
    </>
  );
}
