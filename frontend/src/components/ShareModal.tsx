import { useEffect, useState, type FormEvent } from "react";
import { apiFetch } from "../api/client";
import type { SambaShareItem, SambaUserItem } from "../api/types";
import { useI18n } from "../i18n";
import { DialogModal } from "./DialogModal";

export function ShareModal({
  open,
  editing,
  allUsers,
  defaultBasePath,
  onClose,
  onSaved,
}: {
  open: boolean;
  editing: SambaShareItem | null;
  allUsers: SambaUserItem[];
  defaultBasePath: string;
  onClose: () => void;
  onSaved: (msg: string) => void;
}) {
  const { lang, t } = useI18n();
  const [name, setName] = useState("");
  const [path, setPath] = useState("");
  const [comment, setComment] = useState("");
  const [validUsers, setValidUsers] = useState<string[]>([]);
  const [readOnly, setReadOnly] = useState(false);
  const [guestOk, setGuestOk] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!open) return;
    if (editing) {
      setName(editing.name);
      setPath(editing.path);
      setComment(editing.description);
      setValidUsers(editing.valid_users);
      setReadOnly(editing.read_only);
      setGuestOk(editing.guest_ok);
    } else {
      setName("");
      setPath(defaultBasePath);
      setComment("");
      setValidUsers(allUsers.length ? [allUsers[0].username] : []);
      setReadOnly(false);
      setGuestOk(false);
    }
    setErr("");
  }, [open, editing, defaultBasePath, allUsers]);

  const toggleUser = (uname: string) => {
    setValidUsers((cur) => (cur.includes(uname) ? cur.filter((x) => x !== uname) : [...cur, uname]));
  };

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const res = await apiFetch<{ message: string }>("/api/shares/share", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          path: path.trim(),
          comment: comment.trim(),
          valid_users: guestOk ? [] : validUsers,
          read_only: readOnly,
          guest_ok: guestOk,
          create_dir: true,
        }),
      });
      onSaved(res.message);
      onClose();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Failed to save share");
    } finally {
      setBusy(false);
    }
  };

  return (
    <DialogModal
      open={open}
      title={editing ? `${t.shares.editShareBtn}: ${editing.name}` : t.shares.newShareBtn}
      onClose={onClose}
      closeLabel={t.common.close}
    >
      <form onSubmit={onSubmit} style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
        <div className="field">
          <label htmlFor="sh-name">{lang === "fa" ? "نام پوشه در شبکه" : "Network Share Name"}</label>
          <span id="sh-name-hint" className="field-hint ltr">A-Z, a-z, 0-9, _ or - (no spaces)</span>
          <input
            id="sh-name"
            dir="ltr"
            className="input mono"
            required
            readOnly={Boolean(editing)}
            pattern="[A-Za-z0-9][A-Za-z0-9_\-]{0,31}"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-describedby="sh-name-hint"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <span className="error-msg">Use letters, digits, dashes, or underscores (no spaces).</span>
        </div>

        <div className="field">
          <label htmlFor="sh-path">{lang === "fa" ? "مسیر پوشه روی هارد" : "Folder Path on Disk"}</label>
          <span id="sh-path-hint" className="field-hint ltr">/mnt/...</span>
          <input
            id="sh-path"
            dir="ltr"
            className="input mono"
            required
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-describedby="sh-path-hint"
            value={path}
            onChange={(e) => setPath(e.target.value)}
          />
        </div>

        <div className="field">
          <label htmlFor="sh-desc">{lang === "fa" ? "توضیحات (اختیاری)" : "Description"}</label>
          <input id="sh-desc" className="input" value={comment} onChange={(e) => setComment(e.target.value)} />
        </div>

        <fieldset style={{ border: "1px solid var(--border-hairline)", borderRadius: "var(--radius-sm)", padding: "0.75rem" }}>
          <legend style={{ paddingInline: "0.4rem", fontSize: "0.82rem", fontWeight: 600 }}>
            {lang === "fa" ? "دسترسی کاربران و نوع مجوز" : "User Access & Permissions"}
          </legend>

          <div style={{ display: "flex", flexDirection: "column", gap: "0.55rem" }}>
            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <input type="checkbox" checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} />
              <span>{t.shares.readOnly} ({lang === "fa" ? "کاربر فقط بتواند ببیند و دانلود کند، نه حذف/تغییر" : "prevent edits/deletes"})</span>
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <input type="checkbox" checked={guestOk} onChange={(e) => setGuestOk(e.target.checked)} />
              <span>{t.shares.guestAllowed} ({lang === "fa" ? "باز برای همه دستگاه‌های شبکه بدون رمز" : "open to LAN guests"})</span>
            </label>

            {!guestOk && allUsers.length > 0 && (
              <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", paddingBlockStart: "0.3rem" }}>
                {allUsers.map((u) => (
                  <label key={u.username} style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem" }}>
                    <input
                      type="checkbox"
                      checked={validUsers.includes(u.username)}
                      onChange={() => toggleUser(u.username)}
                    />
                    <span className="mono">{u.username}</span>
                  </label>
                ))}
              </div>
            )}
          </div>
        </fieldset>

        {err && <div className="badge badge-danger">{err}</div>}
        <div className="topbar-group">
          <button type="submit" className="btn btn-primary" disabled={busy}>{t.common.save}</button>
          <button type="button" className="btn" onClick={onClose}>{t.common.cancel}</button>
        </div>
      </form>
    </DialogModal>
  );
}
