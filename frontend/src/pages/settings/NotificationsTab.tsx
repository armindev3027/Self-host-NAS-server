import { Bell, Bot, Send } from "lucide-react";
import type { Dispatch, SetStateAction } from "react";
import type { Lang } from "../../api/types";
import { ProDisclosure } from "../../components/ProDisclosure";
import { SquircleIcon } from "../../components/SquircleIcon";
import type { Messages } from "../../i18n/en";
import type { NotificationsForm, SettingsPayload } from "./types";

export function NotificationsTab({
  active,
  owner,
  cfg,
  setCfg,
  notif,
  testingNotif,
  onSendTestAlert,
  lang,
  t,
}: {
  active: boolean;
  owner: boolean;
  cfg: SettingsPayload;
  setCfg: Dispatch<SetStateAction<SettingsPayload | null>>;
  notif: NotificationsForm;
  testingNotif: boolean;
  onSendTestAlert: () => void;
  lang: Lang;
  t: Messages;
}) {
  return (
    <div role="tabpanel" aria-labelledby="set-tab-notifications" hidden={!active}>
      <section className="card">
        <div className="card-header" style={{ flexWrap: "wrap" }}>
          <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
            <SquircleIcon kind="backup" size={18} />
            <div>
              <h2 className="card-title">{t.settings.notificationsTitle}</h2>
              <p className="field-hint">{t.settings.notificationsHint}</p>
            </div>
          </div>
          <button type="button" className="btn btn-sm" disabled={!owner || testingNotif} onClick={onSendTestAlert}>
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

        <ProDisclosure
          title={
            lang === "fa"
              ? "گزینه‌های بیشتر: پروکسی تلگرام و Webhook سفارشی"
              : "More Options: Telegram Proxy & Custom Webhook"
          }
        >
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
  );
}
