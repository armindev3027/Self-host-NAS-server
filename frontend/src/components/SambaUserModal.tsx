import { Eye, EyeOff, UserPlus } from "lucide-react";
import { useEffect, useId, useState, type FormEvent } from "react";
import { apiFetch } from "../api/client";
import type { SambaShareItem, SambaUserItem } from "../api/types";
import { useI18n } from "../i18n";
import { DialogModal } from "./DialogModal";
import { StatusBadge } from "./StatusBadge";

export type SambaUserModalMode = "create" | "password" | "access";

export function SambaUserModal({
  open,
  mode,
  targetUser,
  existingShares,
  onClose,
  onSaved,
}: {
  open: boolean;
  mode: SambaUserModalMode;
  targetUser: SambaUserItem | null;
  existingShares: SambaShareItem[];
  onClose: () => void;
  onSaved: (msg: string) => void;
}) {
  const { lang, t } = useI18n();
  const formId = useId();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPass, setShowPass] = useState(false);
  const [createPriv, setCreatePriv] = useState(true);
  const [syncFb, setSyncFb] = useState(false);
  const [resetWeb2fa, setResetWeb2fa] = useState(false);
  const [shareNames, setShareNames] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!open) return;
    setUsername(targetUser?.username ?? "");
    setPassword("");
    setShowPass(false);
    setCreatePriv(true);
    setSyncFb(false);
    setResetWeb2fa(false);
    if (mode === "access" && targetUser) {
      setShareNames(targetUser.allowed_shares.map((s) => s.name));
    } else {
      setShareNames(existingShares.some((s) => s.name === "shared") ? ["shared"] : []);
    }
    setErr("");
  }, [open, mode, targetUser, existingShares]);

  const toggleShare = (sname: string) => {
    setShareNames((cur) => (cur.includes(sname) ? cur.filter((x) => x !== sname) : [...cur, sname]));
  };

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || !open) return;
    setBusy(true);
    setErr("");
    try {
      if (mode === "password" && targetUser) {
        const res = await apiFetch<{ message: string }>(`/api/shares/users/${encodeURIComponent(targetUser.username)}/password`, {
          method: "PUT",
          body: JSON.stringify({ new_password: password, sync_filebrowser: syncFb, confirmed_reset_filebrowser_2fa: resetWeb2fa }),
        });
        onSaved(res.message);
      } else if (mode === "access" && targetUser) {
        const res = await apiFetch<{ message: string }>(`/api/shares/users/${encodeURIComponent(targetUser.username)}/access`, {
          method: "PUT",
          body: JSON.stringify({ share_names: shareNames }),
        });
        onSaved(res.message);
      } else {
        const res = await apiFetch<{ message: string }>("/api/shares/users", {
          method: "POST",
          body: JSON.stringify({
            username: username.trim(),
            password,
            create_private_share: createPriv,
            share_names: shareNames,
            sync_filebrowser: syncFb,
            confirmed_reset_filebrowser_2fa: resetWeb2fa,
          }),
        });
        onSaved(res.message);
      }
      onClose();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Operation failed");
    } finally {
      setBusy(false);
    }
  };

  const modalTitle =
    mode === "password"
      ? `${t.shares.changePassBtn}: ${targetUser?.username ?? ""}`
      : mode === "access"
        ? `${t.shares.accessModalTitle}: ${targetUser?.username ?? ""}`
        : t.shares.newUserBtn;

  return (
    <DialogModal
      open={open}
      size="md"
      icon={<UserPlus size={18} />}
      title={modalTitle}
      onClose={onClose}
      busy={busy}
      error={err}
      closeLabel={t.common.close}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose} disabled={busy}>{t.common.cancel}</button>
          <button type="submit" form={formId} className="btn btn-primary" disabled={busy || syncFb && !resetWeb2fa}>{busy ? t.common.loading : t.common.save}</button>
        </>
      }
    >
      <form id={formId} onSubmit={onSubmit}>
        <fieldset className="dialog-fields" disabled={busy}>
          {mode === "create" && (
            <div className="field">
              <label htmlFor="smb-u">{t.auth.username}</label>
              <span id="smb-u-hint" className="field-hint ltr">2–25 lowercase letters, digits, _ or -</span>
              <input
                id="smb-u"
                dir="ltr"
                className="input mono"
                required
                pattern="[a-z][a-z0-9_\-]{1,24}"
                autoComplete="off"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                aria-describedby="smb-u-hint"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
              <span className="error-msg">Start with a lowercase letter (2–25 chars, e.g. sara).</span>
            </div>
          )}

          {(mode === "create" || mode === "password") && (
            <div className="field">
              <label htmlFor="smb-p">{t.auth.password}</label>
              <span id="smb-p-hint" className="field-hint">{t.auth.minLen}</span>
              <div className="pass-wrap">
                <input
                  id="smb-p"
                  type={showPass ? "text" : "password"}
                  className="input"
                  required
                  minLength={12}
                  autoComplete="new-password"
                  aria-describedby="smb-p-hint"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
                <button
                  type="button"
                  className="pass-eye"
                  aria-pressed={showPass}
                  aria-label={showPass ? "Hide password" : "Show password"}
                  onClick={() => setShowPass((v) => !v)}
                >
                  {showPass ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
                </button>
              </div>
            </div>
          )}



          {(mode === "create" || mode === "access") && (
            <fieldset style={{ border: "1px solid var(--border-hairline)", borderRadius: "var(--radius-sm)", padding: "0.75rem" }}>
              <legend style={{ paddingInline: "0.4rem", fontSize: "0.82rem", fontWeight: 600 }}>
                {mode === "access"
                  ? lang === "fa"
                    ? "انتخاب پوشه‌ها"
                    : "Select Folders"
                  : lang === "fa"
                    ? "انتخاب پوشه‌های مجاز در شبکه"
                    : "Allowed Network Folders"}
              </legend>
              {mode === "access" && <p className="field-hint" style={{ marginBlockEnd: "0.6rem" }}>{t.shares.accessModalHint}</p>}
              <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
                {mode === "create" && (
                  <label style={{ display: "flex", alignItems: "center", gap: "0.5rem", paddingBlockEnd: "0.35rem", borderBottom: "1px solid var(--border-hairline)" }}>
                    <input type="checkbox" checked={createPriv} onChange={(e) => setCreatePriv(e.target.checked)} />
                    <span>
                      {lang === "fa"
                        ? "ساخت پوشه اختصاصی شخصی فقط برای همین کاربر"
                        : "Create private personal folder & SMB share for this user"}
                    </span>
                  </label>
                )}

                {existingShares.length > 0 && (
                  <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem" }}>
                    {existingShares.map((s) => (
                      <label
                        key={s.name}
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          gap: "0.5rem",
                          padding: "0.4rem 0.55rem",
                          borderRadius: "var(--radius-sm)",
                          background: shareNames.includes(s.name) ? "var(--accent-soft)" : "var(--bg-subtle)",
                        }}
                      >
                        <span style={{ display: "flex", alignItems: "center", gap: "0.5rem", minWidth: 0 }}>
                          <input
                            type="checkbox"
                            checked={shareNames.includes(s.name)}
                            onChange={() => toggleShare(s.name)}
                          />
                          <span style={{ display: "flex", flexDirection: "column", minWidth: 0 }}>
                            <strong className="mono ltr" style={{ fontSize: "0.84rem" }}>{s.name}</strong>
                            <span className="field-hint ltr" style={{ fontSize: "0.72rem" }}>
                              {s.description || s.path}
                            </span>
                          </span>
                        </span>
                        <StatusBadge kind={s.read_only ? "warn" : "info"} label={s.read_only ? t.shares.readOnly : t.shares.readWrite} />
                      </label>
                    ))}
                  </div>
                )}
              </div>
            </fieldset>
          )}

          {(mode === "create" || mode === "password") && (
            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <input type="checkbox" checked={syncFb} onChange={(e) => setSyncFb(e.target.checked)} />
              <span style={{ fontSize: "0.84rem" }}>{t.shares.syncFbLabel}</span>
            </label>
          )}

          {syncFb && (mode === "create" || mode === "password") && <label>
            <input type="checkbox" checked={resetWeb2fa} onChange={e => setResetWeb2fa(e.target.checked)} />
            {lang === "fa" ? "تأیید می‌کنم بازیابی حساب مالک، ورود دومرحله‌ای FileBrowser را بازنشانی می‌کند؛ برای تغییر معمول رمز از تنظیمات FileBrowser استفاده می‌کنم." : "I confirm owner account recovery resets FileBrowser two-factor authentication. For an ordinary password change, use FileBrowser Settings."}
          </label>}

        </fieldset>
      </form>
    </DialogModal>
  );
}
