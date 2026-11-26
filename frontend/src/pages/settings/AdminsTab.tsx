import { Eye, EyeOff, KeyRound, ShieldCheck, Trash2, UserPlus } from "lucide-react";
import type { FormEvent } from "react";
import type { HubAdminItem, Lang } from "../../api/types";
import { SquircleIcon } from "../../components/SquircleIcon";
import { StatusBadge } from "../../components/StatusBadge";
import type { Messages } from "../../i18n/en";

export function AdminsTab({
  active,
  owner,
  hubUsername,
  admins,
  newAdminUser,
  setNewAdminUser,
  newAdminPass,
  setNewAdminPass,
  onAddAdmin,
  onStartResetAdmin,
  onRemoveAdmin,
  curPass,
  setCurPass,
  newPass,
  setNewPass,
  showCurPass,
  setShowCurPass,
  showNewPass,
  setShowNewPass,
  onChangePassword,
  lang,
  t,
}: {
  active: boolean;
  owner: boolean;
  hubUsername?: string;
  admins: HubAdminItem[];
  newAdminUser: string;
  setNewAdminUser: (v: string) => void;
  newAdminPass: string;
  setNewAdminPass: (v: string) => void;
  onAddAdmin: (e: FormEvent) => void;
  onStartResetAdmin: (username: string) => void;
  onRemoveAdmin: (username: string) => void;
  curPass: string;
  setCurPass: (v: string) => void;
  newPass: string;
  setNewPass: (v: string) => void;
  showCurPass: boolean;
  setShowCurPass: (fn: (v: boolean) => boolean) => void;
  showNewPass: boolean;
  setShowNewPass: (fn: (v: boolean) => boolean) => void;
  onChangePassword: (e: FormEvent) => void;
  lang: Lang;
  t: Messages;
}) {
  return (
    <div role="tabpanel" aria-labelledby="set-tab-admins" hidden={!active}>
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
            {hubUsername && <StatusBadge kind="os" label={`${t.settings.signedInAs}: ${hubUsername}`} />}
          </div>

          {!owner && (
            <p role="status" className="field-hint">
              {lang === "fa"
                ? "افزودن، حذف یا بازنشانی رمز مدیران دیگر فقط با مالک اصلی است؛ اینجا می‌توانید رمز حساب خودتان را تغییر دهید."
                : "Creating, removing, or resetting other admins requires the owner account. You can change your own password below."}
            </p>
          )}

          {admins.length > 0 && (
            <div tabIndex={0} role="region" aria-label={t.settings.adminsTitle} className="table-wrapper">
              <table className="data-table">
                <thead>
                  <tr>
                    <th scope="col">{t.settings.colAdminUser}</th>
                    <th scope="col">{t.settings.colAdminRole}</th>
                    <th scope="col">{t.settings.colLastLogin}</th>
                    {owner && <th scope="col">{t.services.colActions}</th>}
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
                      {owner && (
                        <td>
                          <div className="topbar-group">
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => onStartResetAdmin(adm.username)}
                            >
                              <KeyRound size={13} aria-hidden="true" /> {t.settings.resetPassBtn}
                            </button>
                            {adm.role !== "owner" && !adm.is_current && (
                              <button
                                type="button"
                                className="btn btn-danger btn-sm"
                                onClick={() => onRemoveAdmin(adm.username)}
                              >
                                <Trash2 size={13} aria-hidden="true" /> {t.shares.revokeUserBtn}
                              </button>
                            )}
                          </div>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {owner && (
            <form
              onSubmit={onAddAdmin}
              style={{
                borderBlockStart: "1px solid var(--border-hairline)",
                paddingBlockStart: "0.85rem",
                display: "flex",
                flexDirection: "column",
                gap: "0.65rem",
              }}
            >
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
                  minLength={12}
                  placeholder={t.auth.password}
                  aria-label={t.auth.password}
                  value={newAdminPass}
                  onChange={(e) => setNewAdminPass(e.target.value)}
                />
                <button type="submit" className="btn btn-primary">
                  {t.settings.addAdminBtn}
                </button>
              </div>
            </form>
          )}
        </section>

        <form className="card" onSubmit={onChangePassword}>
          <div className="card-header" style={{ flexWrap: "wrap" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
              <ShieldCheck size={18} aria-hidden="true" style={{ color: "var(--accent)" }} />
              <h2 className="card-title">{t.settings.security}</h2>
            </div>
            {hubUsername && (
              <span className="badge badge-os">
                {t.settings.adminAccountBadge}:{" "}
                <code className="mono ltr" style={{ marginInlineStart: "0.3rem" }}>
                  {hubUsername}
                </code>
              </span>
            )}
          </div>
          <div className="card-grid" style={{ alignItems: "start" }}>
            <div className="field">
              <label htmlFor="st-cp">{t.settings.curPass}</label>
              <span id="st-cp-hint" className="field-hint">
                {t.settings.curPassHint}
              </span>
              <div className="pass-wrap">
                <input
                  id="st-cp"
                  type={showCurPass ? "text" : "password"}
                  className="input"
                  required
                  autoComplete="current-password"
                  aria-describedby="st-cp-hint"
                  value={curPass}
                  onChange={(e) => setCurPass(e.target.value)}
                />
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
              <span id="st-np-hint" className="field-hint">
                {t.auth.minLen}
              </span>
              <div className="pass-wrap">
                <input
                  id="st-np"
                  type={showNewPass ? "text" : "password"}
                  className="input"
                  required
                  minLength={12}
                  autoComplete="new-password"
                  aria-describedby="st-np-hint"
                  value={newPass}
                  onChange={(e) => setNewPass(e.target.value)}
                />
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
            <button type="submit" className="btn">
              {t.settings.changePass}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
