import { KeyRound, RotateCcw } from "lucide-react";
import { useEffect, useId, useState, type FormEvent, type KeyboardEvent } from "react";
import { apiFetch } from "../api/client";
import type { HubAdminItem } from "../api/types";
import { ConfirmModal } from "../components/ConfirmModal";
import { DialogModal } from "../components/DialogModal";
import { PageSkeleton } from "../components/Skeleton";
import { useI18n } from "../i18n";
import { copyTextToClipboard } from "../utils/clipboard";
import { useAccentColor } from "../utils/theme";
import {
  cleanControlChars,
  isValid24hTime,
  isValidAppUrl,
  isValidNasPath,
  normalizeDigits,
  RESERVED_HOST_PORTS,
} from "../utils/validation";
import { AdminsTab } from "./settings/AdminsTab";
import { GeneralTab } from "./settings/GeneralTab";
import { ModulesTab } from "./settings/ModulesTab";
import { NotificationsTab } from "./settings/NotificationsTab";
import {
  hasModuleRuntimeChanges,
  type NetworkInfoPayload,
  type NotificationsForm,
  type SettingsPayload,
  type SettingsTab,
} from "./settings/types";

export function SettingsPage({
  owner = false,
  hubUsername,
  requestedTab,
  onSaved,
  onRerunWizard,
  onNotify,
}: {
  owner?: boolean;
  hubUsername?: string;
  requestedTab?: { tab: SettingsTab; seq: number };
  onSaved: () => void;
  onRerunWizard: () => Promise<unknown>;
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
  const [loadError, setLoadError] = useState("");
  const [origModules, setOrigModules] = useState<{
    immich: boolean;
    filebrowser: boolean;
    samba: boolean;
    mirror_backup: boolean;
  } | null>(null);
  const [origRuntimeModules, setOrigRuntimeModules] = useState<SettingsPayload["modules"] | null>(null);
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
  const [dialogBusy, setDialogBusy] = useState(false);
  const [dialogError, setDialogError] = useState("");
  const [testingNotif, setTestingNotif] = useState(false);
  const [netInfo, setNetInfo] = useState<NetworkInfoPayload | null>(null);
  const [copiedNetplan, setCopiedNetplan] = useState(false);

  const loadAll = async () => {
    try {
      setLoadError("");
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
      setOrigRuntimeModules(JSON.parse(JSON.stringify(cfgRes.modules)) as SettingsPayload["modules"]);
      setAdmins(admRes.admins);
      setNetInfo(netRes);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "Failed to load settings");
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  if (!cfg) {
    return loadError ? (
      <div role="alert" className="card">
        <p>{loadError}</p>
        <button type="button" className="btn btn-sm" onClick={() => void loadAll()}>
          {t.common.refresh}
        </button>
      </div>
    ) : (
      <PageSkeleton cards={2} rows={4} />
    );
  }

  const notif: NotificationsForm = {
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
    if (savingCfg) return;
    setSavingCfg(true);
    setDialogError("");
    try {
      const shouldReconcile = origRuntimeModules ? hasModuleRuntimeChanges(origRuntimeModules, cfg.modules) : false;
      const result = await apiFetch<{ caddy_applied?: boolean; caddy?: string }>("/api/settings/config", {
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
          trusted_networks: cfg.app.trusted_networks?.flatMap(line => line.split(",")).map(entry => entry.trim()).filter(Boolean),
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
          reconcile_stacks: shouldReconcile,
        }),
      });
      setOrigModules({
        immich: cfg.modules.immich.enabled,
        filebrowser: cfg.modules.filebrowser.enabled,
        samba: cfg.modules.samba.enabled,
        mirror_backup: cfg.modules.mirror_backup.enabled,
      });
      setOrigRuntimeModules(JSON.parse(JSON.stringify(cfg.modules)) as SettingsPayload["modules"]);
      setDisableWarnings(null);
      onNotify(result.caddy_applied === false ? (result.caddy || "Proxy changes were not applied") : t.common.save);
      onSaved();
    } catch (err) {
      const message = err instanceof Error ? err.message : (lang === "fa" ? "ذخیرهٔ تنظیمات ناموفق بود." : "Failed to save settings.");
      if (disableWarnings) setDialogError(message);
      else onNotify(message);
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
    if (
      RESERVED_HOST_PORTS.has(Number(cfg.modules.immich.port)) ||
      RESERVED_HOST_PORTS.has(Number(cfg.modules.filebrowser.backend_port))
    ) {
      onNotify(
        lang === "fa"
          ? "پورت‌های ۲۲، ۸۰، ۴۴۳، ۴۴۵ و ۸۰۹۰ رزرو سیستم هستند و قابل استفاده نیستند."
          : "Host reserved ports (22, 80, 443, 445, 8090) cannot be selected.",
      );
      return;
    }
    for (const w of cfg.storage.custom_watch_dirs) {
      if ((w.name.trim() || w.path.trim()) && !isValidNasPath(w.path)) {
        onNotify(
          lang === "fa" ? `مسیر پوشه دلخواه باید زیر /mnt/ یا /srv/ باشد: ${w.path}` : `Watched path must be under /mnt/ or /srv/: ${w.path}`,
        );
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
      onNotify(
        lang === "fa" ? "فرمت ساعت گزارش روزانه باید HH:MM باشد (مثال 22:30)." : "Daily summary time must be HH:MM (00:00–23:59).",
      );
      return;
    }
    const hook = cleanControlChars(notif.webhook_url).trim();
    if (hook && !/^https?:\/\/\S+$/.test(hook)) {
      onNotify(lang === "fa" ? "آدرس Webhook باید با http:// یا https:// شروع شود." : "Webhook URL must start with http:// or https://");
      return;
    }
    const proxy = cleanControlChars(notif.telegram_proxy_url).trim();
    if (proxy && !/^(https?|socks5h?):\/\/\S+$/.test(proxy)) {
      onNotify(
        lang === "fa" ? "آدرس پروکسی باید با http://، https:// یا socks5:// شروع شود." : "Proxy must start with http://, https://, or socks5://",
      );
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
      setDialogError("");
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
    if (!resetTarget || dialogBusy) return;
    setDialogBusy(true);
    setDialogError("");
    try {
      await apiFetch(`/api/auth/admins/${encodeURIComponent(resetTarget)}/password`, {
        method: "PUT",
        body: JSON.stringify({ new_password: resetPassVal }),
      });
      setResetTarget(null);
      setResetPassVal("");
      onNotify(lang === "fa" ? "رمز مدیر تغییر کرد." : "Admin password updated.");
    } catch (err) {
      setDialogError(err instanceof Error ? err.message : (lang === "fa" ? "تغییر رمز ناموفق بود." : "Password update failed."));
    } finally {
      setDialogBusy(false);
    }
  };

  const confirmRemoveAdmin = async () => {
    if (!removeTarget || dialogBusy) return;
    setDialogBusy(true);
    setDialogError("");
    try {
      await apiFetch(`/api/auth/admins/${encodeURIComponent(removeTarget)}`, { method: "DELETE" });
      setRemoveTarget(null);
      onNotify(lang === "fa" ? "دسترسی مدیر لغو شد." : "Admin access revoked.");
      await loadAll();
    } catch (err) {
      setDialogError(err instanceof Error ? err.message : (lang === "fa" ? "لغو دسترسی ناموفق بود." : "Could not revoke admin access."));
    } finally {
      setDialogBusy(false);
    }
  };

  const resetWizard = async () => {
    if (dialogBusy) return;
    setDialogBusy(true);
    setDialogError("");
    try {
      await apiFetch("/api/settings/reset-wizard", { method: "POST" });
      await onRerunWizard();
      setWizardConfirm(false);
    } catch (err) {
      setDialogError(err instanceof Error ? err.message : (lang === "fa" ? "اجرای دوبارهٔ راه‌اندازی ناموفق بود." : "Could not restart setup."));
    } finally {
      setDialogBusy(false);
    }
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
        {owner && (
          <div className="topbar-group">
            <button type="button" className="btn btn-sm" onClick={() => {
              setDialogError("");
              setWizardConfirm(true);
            }}>
              <RotateCcw size={14} aria-hidden="true" /> {t.settings.rerunWizard}
            </button>
          </div>
        )}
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
          {!owner && (
            <p role="status">
              {lang === "fa"
                ? "تنظیمات سرور برای شما فقط قابل مشاهده است؛ تغییر آن‌ها با مالک اصلی است. رمز حساب خودتان را از بخش حساب‌ها تغییر دهید."
                : "Host settings are read-only for this account. The owner can change them. Your own password is available under Accounts."}
            </p>
          )}
          <fieldset
            disabled={!owner}
            style={{ border: 0, margin: 0, padding: 0, minWidth: 0, display: "flex", flexDirection: "column", gap: "1rem" }}
          >
            <GeneralTab
              active={tab === "general"}
              cfg={cfg}
              setCfg={setCfg}
              liveAccent={liveAccent}
              setLiveAccent={setLiveAccent}
              netInfo={netInfo}
              copiedNetplan={copiedNetplan}
              onCopyNetplan={(yaml) => {
                copyTextToClipboard(yaml).then((ok) => {
                  if (!ok) return;
                  setCopiedNetplan(true);
                  window.setTimeout(() => setCopiedNetplan(false), 1800);
                });
              }}
              lang={lang}
              t={t}
            />
            <ModulesTab
              active={tab === "modules"}
              owner={owner}
              originalModules={origRuntimeModules}
              cfg={cfg}
              setCfg={setCfg}
              lang={lang}
              t={t}
            />
            <NotificationsTab
              active={tab === "notifications"}
              owner={owner}
              cfg={cfg}
              setCfg={setCfg}
              notif={notif}
              testingNotif={testingNotif}
              onSendTestAlert={sendTestAlert}
              lang={lang}
              t={t}
            />
            {owner && (
              <div
                className="card"
                style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem" }}
              >
                <span className="field-hint">{t.settings.saveBannerHint}</span>
                <button type="submit" className="btn btn-primary" disabled={savingCfg}>
                  {savingCfg ? t.common.loading : t.common.save}
                </button>
              </div>
            )}
          </fieldset>
        </form>
      )}

      <AdminsTab
        active={tab === "admins"}
        owner={owner}
        hubUsername={hubUsername}
        admins={admins}
        newAdminUser={newAdminUser}
        setNewAdminUser={setNewAdminUser}
        newAdminPass={newAdminPass}
        setNewAdminPass={setNewAdminPass}
        onAddAdmin={addAdmin}
        onStartResetAdmin={(u) => {
          setDialogError("");
          setResetTarget(u);
          setResetPassVal("");
        }}
        onRemoveAdmin={(u) => {
          setDialogError("");
          setRemoveTarget(u);
        }}
        curPass={curPass}
        setCurPass={setCurPass}
        newPass={newPass}
        setNewPass={setNewPass}
        showCurPass={showCurPass}
        setShowCurPass={setShowCurPass}
        showNewPass={showNewPass}
        setShowNewPass={setShowNewPass}
        onChangePassword={changePassword}
        lang={lang}
        t={t}
      />

      <DialogModal
        open={Boolean(resetTarget)}
        size="sm"
        icon={<KeyRound size={18} />}
        title={`${t.settings.resetPassBtn}: ${resetTarget ?? ""}`}
        onClose={() => {
          setResetTarget(null);
          setResetPassVal("");
        }}
        busy={dialogBusy}
        error={dialogError}
        closeLabel={t.common.close}
        footer={
          <>
            <button type="button" className="btn" disabled={dialogBusy} onClick={() => {
              setResetTarget(null);
              setResetPassVal("");
            }}>
              {t.common.cancel}
            </button>
            <button type="submit" form={resetFormId} className="btn btn-primary" disabled={dialogBusy}>
              {dialogBusy ? t.common.loading : t.common.save}
            </button>
          </>
        }
      >
        <form id={resetFormId} onSubmit={submitResetAdminPass} style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
          <div className="field">
            <label htmlFor="adm-reset-pw">{t.settings.newPass}</label>
            <input
              id="adm-reset-pw"
              type="password"
              autoComplete="new-password"
              disabled={dialogBusy}
              className="input"
              required
              minLength={12}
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
        error={dialogError}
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
        busy={dialogBusy}
        error={dialogError}
        onCancel={() => setRemoveTarget(null)}
        onConfirm={confirmRemoveAdmin}
      />

      <ConfirmModal
        open={wizardConfirm}
        title={t.settings.rerunWizardConfirmTitle}
        message={t.settings.rerunWizardConfirmMsg}
        confirmLabel={t.settings.rerunWizard}
        danger={false}
        busy={dialogBusy}
        error={dialogError}
        onCancel={() => setWizardConfirm(false)}
        onConfirm={resetWizard}
      />
    </>
  );
}
