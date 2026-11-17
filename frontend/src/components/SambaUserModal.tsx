import { Eye, EyeOff } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { apiFetch } from "../api/client";
import type { SambaShareItem } from "../api/types";
import { useI18n } from "../i18n";
import { DialogModal } from "./DialogModal";

export function SambaUserModal({
  open,
  passwordTargetUser,
  existingShares,
  onClose,
  onSaved,
}: {
  open: boolean;
  passwordTargetUser: string | null;
  existingShares: SambaShareItem[];
  onClose: () => void;
  onSaved: (msg: string) => void;
}) {
  const { lang, t } = useI18n();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPass, setShowPass] = useState(false);
  const [createPriv, setCreatePriv] = useState(true);
  const [shareNames, setShareNames] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!open) return;
    setUsername(passwordTargetUser ?? "");
    setPassword("");
    setShowPass(false);
    setCreatePriv(true);
    setShareNames(existingShares.some((s) => s.name === "shared") ? ["shared"] : []);
    setErr("");
  }, [open, passwordTargetUser, existingShares]);

  const toggleShare = (sname: string) => {
    setShareNames((cur) => (cur.includes(sname) ? cur.filter((x) => x !== sname) : [...cur, sname]));
  };

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      if (passwordTargetUser) {
        const res = await apiFetch<{ message: string }>(`/api/shares/users/${encodeURIComponent(passwordTargetUser)}/password`, {
          method: "PUT",
          body: JSON.stringify({ new_password: password }),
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

  return (
    <DialogModal
      open={open}
      title={passwordTargetUser ? `${t.shares.changePassBtn}: ${passwordTargetUser}` : t.shares.newUserBtn}
      onClose={onClose}
      closeLabel={t.common.close}
    >
      <form onSubmit={onSubmit} style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
        {!passwordTargetUser && (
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

        <div className="field">
          <label htmlFor="smb-p">{t.auth.password}</label>
          <span id="smb-p-hint" className="field-hint">{t.auth.minLen}</span>
          <div className="pass-wrap">
            <input
              id="smb-p"
              type={showPass ? "text" : "password"}
              className="input"
              required
              minLength={6}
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

        {!passwordTargetUser && (
          <fieldset style={{ border: "1px solid var(--border-hairline)", borderRadius: "var(--radius-sm)", padding: "0.75rem" }}>
            <legend style={{ paddingInline: "0.4rem", fontSize: "0.82rem", fontWeight: 600 }}>
              {lang === "fa" ? "دسترسی اولیه به پوشه‌های شبکه" : "Initial Folder Permissions"}
            </legend>
            <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem" }}>
              <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                <input type="checkbox" checked={createPriv} onChange={(e) => setCreatePriv(e.target.checked)} />
                <span>
                  {lang === "fa"
                    ? "ساخت پوشه اختصاصی شخصی فقط برای همین کاربر"
                    : "Create private personal folder & SMB share for this user"}
                </span>
              </label>

              {existingShares.length > 0 && (
                <div style={{ display: "flex", gap: "0.65rem", flexWrap: "wrap", paddingBlockStart: "0.3rem" }}>
                  {existingShares.map((s) => (
                    <label key={s.name} style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem" }}>
                      <input
                        type="checkbox"
                        checked={shareNames.includes(s.name)}
                        onChange={() => toggleShare(s.name)}
                      />
                      <span className="mono">{s.name}</span>
                    </label>
                  ))}
                </div>
              )}
            </div>
          </fieldset>
        )}

        {err && <div className="badge badge-danger">{err}</div>}
        <div className="topbar-group">
          <button type="submit" className="btn btn-primary" disabled={busy}>{t.common.save}</button>
          <button type="button" className="btn" onClick={onClose}>{t.common.cancel}</button>
        </div>
      </form>
    </DialogModal>
  );
}
