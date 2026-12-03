import { AlertTriangle, CheckCircle2, FolderPlus, Info } from "lucide-react";
import { useEffect, useId, useState, type FormEvent } from "react";
import { apiFetch } from "../api/client";
import type { SambaShareItem, SambaUserItem, ShareLocationOption } from "../api/types";
import { useI18n } from "../i18n";
import { DialogModal } from "./DialogModal";
import { StatusBadge } from "./StatusBadge";

type LocationChoice = "cloud" | "pc" | "archive" | "custom";

function normSlash(p: string): string {
  return p.trim().replace(/\\/g, "/").replace(/\/+$/, "");
}

function isUnderRoot(target: string, root: string): boolean {
  const t = normSlash(target).toLowerCase();
  const r = normSlash(root).toLowerCase();
  return Boolean(t && r && (t === r || t.startsWith(r + "/")));
}

export function ShareModal({
  open,
  editing,
  allUsers,
  shareLocations,
  defaultBasePath,
  onClose,
  onSaved,
}: {
  open: boolean;
  editing: SambaShareItem | null;
  allUsers: SambaUserItem[];
  shareLocations: ShareLocationOption[];
  defaultBasePath: string;
  onClose: () => void;
  onSaved: (msg: string) => void;
}) {
  const { lang, t } = useI18n();
  const formId = useId();
  const [name, setName] = useState("");
  const [locChoice, setLocChoice] = useState<LocationChoice>("cloud");
  const [customPath, setCustomPath] = useState("");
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
      setLocChoice("custom");
      setCustomPath(editing.path);
      setComment(editing.description);
      setValidUsers(editing.valid_users);
      setReadOnly(editing.read_only);
      setGuestOk(editing.guest_ok);
    } else {
      setName("");
      const pref = shareLocations.find((l) => l.recommended) ?? shareLocations[0];
      setLocChoice(pref ? pref.key : "custom");
      setCustomPath(defaultBasePath);
      setComment("");
      setValidUsers(allUsers.length ? [allUsers[0].username] : []);
      setReadOnly(false);
      setGuestOk(false);
    }
    setErr("");
  }, [open, editing, defaultBasePath, allUsers, shareLocations]);

  const selectedLoc = shareLocations.find((l) => l.key === locChoice);
  const folderSlug = name.trim() || "NewShare";
  const resolvedPath =
    editing || locChoice === "custom" || !selectedLoc
      ? customPath.trim()
      : `${selectedLoc.base_path.replace(/\/+$/, "")}/${folderSlug}`;

  const matchedWebLoc = shareLocations.find((l) => l.web_visible && isUnderRoot(resolvedPath, l.base_path));
  const normLow = normSlash(resolvedPath).toLowerCase();
  const isProtectedDir =
    normLow.endsWith("/lost+found") ||
    normLow.includes("/lost+found/") ||
    normLow.includes("/immich") ||
    normLow.includes("/appdata") ||
    normLow.includes("/server_backups");

  const cloudLoc = shareLocations.find((l) => l.key === "cloud");

  const locTitle = (key: ShareLocationOption["key"]) => {
    if (key === "cloud") return lang === "fa" ? "فضای ابری و اشتراکی اصلی (CloudData)" : "Main Cloud Pool (CloudData)";
    if (key === "pc") return lang === "fa" ? "فضای اختصاصی کامپیوتر (PC-Data)" : "PC Network Pool (PC-Data)";
    return lang === "fa" ? "هارد دوم — آرشیو و فایل‌های حجیم (HDD2)" : "Secondary Archive Disk (HDD2)";
  };

  const toggleUser = (uname: string) => {
    setValidUsers((cur) => (cur.includes(uname) ? cur.filter((x) => x !== uname) : [...cur, uname]));
  };

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || !open) return;
    setBusy(true);
    setErr("");
    try {
      const res = await apiFetch<{ message: string }>("/api/shares/share", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          path: resolvedPath,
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
      size="md"
      icon={<FolderPlus size={18} />}
      title={editing ? `${t.shares.editShareBtn}: ${editing.name}` : t.shares.newShareBtn}
      onClose={onClose}
      busy={busy}
      error={err}
      closeLabel={t.common.close}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose} disabled={busy}>{t.common.cancel}</button>
          <button type="submit" form={formId} className="btn btn-primary" disabled={busy}>{busy ? t.common.loading : t.common.save}</button>
        </>
      }
    >
      <form id={formId} onSubmit={onSubmit}>
        <fieldset className="dialog-fields" disabled={busy}>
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

          {!editing && shareLocations.length > 0 && (
            <fieldset style={{ border: "1px solid var(--border-hairline)", borderRadius: "var(--radius-sm)", padding: "0.65rem" }}>
              <legend style={{ paddingInline: "0.4rem", fontSize: "0.82rem", fontWeight: 600 }}>
                {lang === "fa" ? "کجا ذخیره شود؟ (پیشنهاد هوشمند سیستم)" : "Where should it live? (Smart Placement)"}
              </legend>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(235px, 1fr))", gap: "0.45rem" }}>
                {shareLocations.map((loc) => {
                  const selected = locChoice === loc.key;
                  return (
                    <label
                      key={loc.key}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "flex-start",
                        gap: "0.5rem",
                        padding: "0.5rem 0.65rem",
                        borderRadius: "var(--radius-sm)",
                        border: `1px solid ${selected ? "var(--accent)" : "var(--border-hairline)"}`,
                        background: selected ? "var(--accent-soft)" : "var(--bg-subtle)",
                        cursor: "pointer",
                        textAlign: "start",
                      }}
                    >
                      <span style={{ display: "flex", alignItems: "flex-start", gap: "0.45rem", minWidth: 0 }}>
                        <input
                          type="radio"
                          name="sh-loc"
                          style={{ marginBlockStart: "0.2rem", flexShrink: 0 }}
                          checked={selected}
                          onChange={() => setLocChoice(loc.key)}
                        />
                        <span style={{ display: "flex", flexDirection: "column", gap: "0.18rem", minWidth: 0 }}>
                          <span style={{ display: "flex", alignItems: "center", gap: "0.35rem", flexWrap: "wrap" }}>
                            <strong style={{ fontSize: "0.8rem" }}>{locTitle(loc.key)}</strong>
                            {loc.recommended && (
                              <span className="badge badge-ok">{lang === "fa" ? "پیش‌فرض" : "Recommended"}</span>
                            )}
                          </span>
                          <code className="mono ltr field-hint" style={{ fontSize: "0.7rem", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                            {loc.base_path.replace(/\/+$/, "")}/{folderSlug}
                          </code>
                          <span style={{ display: "flex", gap: "0.3rem", flexWrap: "wrap" }}>
                            {loc.web_visible && <span className="badge badge-info">{t.shares.webVisibleBadge}</span>}
                            <span className={`badge ${loc.auto_backed_up ? "badge-ok" : "badge-neutral"}`}>
                              {loc.auto_backed_up
                                ? t.shares.mirroredBadge
                                : lang === "fa"
                                  ? "بدون آینه"
                                  : "No Mirror"}
                            </span>
                          </span>
                        </span>
                      </span>
                      <span className="stat-meta ltr" style={{ whiteSpace: "nowrap", fontSize: "0.72rem" }}>{loc.free_h}</span>
                    </label>
                  );
                })}

                <label
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: "0.45rem",
                    padding: "0.5rem 0.65rem",
                    borderRadius: "var(--radius-sm)",
                    border: `1px solid ${locChoice === "custom" ? "var(--accent)" : "var(--border-hairline)"}`,
                    background: locChoice === "custom" ? "var(--accent-soft)" : "var(--bg-subtle)",
                    cursor: "pointer",
                    textAlign: "start",
                  }}
                >
                  <input
                    type="radio"
                    name="sh-loc"
                    style={{ flexShrink: 0 }}
                    checked={locChoice === "custom"}
                    onChange={() => setLocChoice("custom")}
                  />
                  <span style={{ display: "flex", flexDirection: "column", gap: "0.1rem" }}>
                    <span style={{ fontSize: "0.8rem", fontWeight: 600 }}>
                      {lang === "fa" ? "مسیر سفارشی / دستی" : "Custom / Manual Path"}
                    </span>
                    <span className="field-hint" style={{ fontSize: "0.7rem" }}>
                      {lang === "fa" ? "تعیین دستی مسیر دلخواه روی دیسک" : "Enter any custom mount path"}
                    </span>
                  </span>
                </label>
              </div>
            </fieldset>
          )}

          {(editing || locChoice === "custom" || shareLocations.length === 0) && (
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
                value={customPath}
                onChange={(e) => setCustomPath(e.target.value)}
              />
            </div>
          )}

          {/* Live System Decision Guidance */}
          {resolvedPath && isProtectedDir && !readOnly && (
            <div className="alert-item alert-warn">
              <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", fontWeight: 600, fontSize: "0.82rem" }}>
                <AlertTriangle size={15} aria-hidden="true" />
                <span>{lang === "fa" ? "مسیر سیستمی حساس (بکاپ یا گالری Immich)" : "Protected System / Backup Path"}</span>
              </div>
              <span className="field-hint" style={{ color: "var(--text-primary)" }}>
                {lang === "fa"
                  ? "دادن دسترسی نوشتن/حذف به این مسیر ممکن است عکس‌ها یا بکاپ سرور را خراب کند. یا تیک «فقط خواندنی» را بزنید یا مسیر CloudData را انتخاب کنید."
                  : "Granting Read/Write access here risks corrupting Immich uploads or backups. Enable Read-Only or move to CloudData."}
              </span>
              <div className="topbar-group">
                <button type="button" className="btn btn-sm" onClick={() => setReadOnly(true)}>
                  {lang === "fa" ? "تبدیل به فقط خواندنی (امن)" : "Switch to Read-Only"}
                </button>
                {!editing && cloudLoc && (
                  <button type="button" className="btn btn-sm btn-primary" onClick={() => setLocChoice(cloudLoc.key)}>
                    {lang === "fa" ? "انتخاب مسیر پیشنهادی CloudData" : "Use Recommended CloudData"}
                  </button>
                )}
              </div>
            </div>
          )}

          {resolvedPath && !isProtectedDir && !matchedWebLoc && (
            <div className="alert-item alert-warn">
              <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", fontWeight: 600, fontSize: "0.82rem" }}>
                <AlertTriangle size={15} aria-hidden="true" />
                <span>{lang === "fa" ? "خارج از محدوده FileBrowser وب و بکاپ آینه‌ای" : "Outside FileBrowser Web & Auto-Mirror Scope"}</span>
              </div>
              <span className="field-hint" style={{ color: "var(--text-primary)" }}>
                {lang === "fa"
                  ? "این مسیر در شبکه ویندوز کار می‌کند، اما چون زیر CloudData، PC-Data یا هارد دوم نیست، در فایل‌منیجر وب دیده نمی‌شود و بکاپ خودکار هم نمی‌گیرد."
                  : "Works over Windows/macOS SMB, but stays hidden from FileBrowser web UI and excluded from scheduled mirror backups."}
              </span>
              {!editing && cloudLoc && (
                <div>
                  <button type="button" className="btn btn-sm btn-primary" onClick={() => setLocChoice(cloudLoc.key)}>
                    {lang === "fa" ? "انتقال به مسیر استاندارد CloudData" : "Switch to CloudData (Recommended)"}
                  </button>
                </div>
              )}
            </div>
          )}

          {resolvedPath && (!isProtectedDir || readOnly) && matchedWebLoc && (
            <div className={`alert-item ${matchedWebLoc.auto_backed_up ? "alert-ok" : "alert-info"}`}>
              <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", fontWeight: 600, fontSize: "0.82rem" }}>
                {matchedWebLoc.auto_backed_up ? <CheckCircle2 size={15} aria-hidden="true" /> : <Info size={15} aria-hidden="true" />}
                <span>
                  {matchedWebLoc.auto_backed_up
                    ? lang === "fa"
                      ? "تایید استاندارد: قابل دسترس در شبکه + وب + بکاپ آینه‌ای هارد دوم"
                      : "Standard Ready: Windows SMB + FileBrowser Web + Auto-Mirror"
                    : lang === "fa"
                      ? "قابل دسترس در شبکه ویندوز و فایل‌منیجر وب"
                      : "Accessible via Windows SMB & FileBrowser Web"}
                </span>
              </div>
              <span className="field-hint" style={{ color: "var(--text-primary)" }}>
                {lang === "fa"
                  ? `این پوشه خودکار در FileBrowser زیر بخش «${matchedWebLoc.web_source}» هم دیده می‌شود${matchedWebLoc.auto_backed_up ? " و ۵ بار در روز به هارد دوم بکاپ گرفته می‌شود" : ""}.`
                  : `Automatically visible inside FileBrowser under ${matchedWebLoc.web_source}${matchedWebLoc.auto_backed_up ? " and included in scheduled mirror backups" : ""}.`}
              </span>
            </div>
          )}

          <div className="field">
            <label htmlFor="sh-desc">{lang === "fa" ? "توضیحات (اختیاری)" : "Description"}</label>
            <input id="sh-desc" className="input" value={comment} onChange={(e) => setComment(e.target.value)} />
          </div>

          <fieldset style={{ border: "1px solid var(--border-hairline)", borderRadius: "var(--radius-sm)", padding: "0.75rem" }}>
            <legend style={{ paddingInline: "0.4rem", fontSize: "0.82rem", fontWeight: 600 }}>
              {lang === "fa" ? "دسترسی کاربران و نوع مجوز" : "User Access & Permissions"}
            </legend>

            <div style={{ display: "flex", flexDirection: "column", gap: "0.6rem" }}>
              <label style={{ display: "flex", alignItems: "flex-start", gap: "0.5rem", cursor: "pointer" }}>
                <input type="checkbox" style={{ marginBlockStart: "0.2rem", flexShrink: 0 }} checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} />
                <span style={{ fontSize: "0.84rem" }}>{t.shares.readOnly} ({lang === "fa" ? "کاربر فقط بتواند ببیند و دانلود کند، نه حذف/تغییر" : "prevent edits/deletes"})</span>
              </label>
              <label style={{ display: "flex", alignItems: "flex-start", gap: "0.5rem", cursor: "pointer" }}>
                <input type="checkbox" style={{ marginBlockStart: "0.2rem", flexShrink: 0 }} checked={guestOk} onChange={(e) => setGuestOk(e.target.checked)} />
                <span style={{ fontSize: "0.84rem" }}>{t.shares.guestAllowed} ({lang === "fa" ? "باز برای همه دستگاه‌های شبکه بدون رمز" : "open to LAN guests"})</span>
              </label>

              {!guestOk && allUsers.length > 0 && (
                <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", paddingBlockStart: "0.35rem", borderBlockStart: "1px solid var(--border-hairline)" }}>
                  {allUsers.map((u) => {
                    const active = validUsers.includes(u.username);
                    return (
                      <label key={u.username} className={`pill-check ${active ? "active" : ""}`}>
                        <input
                          type="checkbox"
                          checked={active}
                          onChange={() => toggleUser(u.username)}
                        />
                        <span className="mono">{u.username}</span>
                        {active && (
                          <StatusBadge
                            kind={readOnly ? "warn" : "ok"}
                            label={readOnly ? "RO" : "R/W"}
                          />
                        )}
                      </label>
                    );
                  })}
                </div>
              )}
              {!guestOk && validUsers.length === 0 && <p className="field-hint">
                {lang === "fa" ? "تا کاربری انتخاب نشود، این اشتراک بسته می‌ماند؛ فایل‌ها حذف نمی‌شوند." : "This share stays closed until an account is selected. Files are retained."}
              </p>}
            </div>
          </fieldset>

        </fieldset>
      </form>
    </DialogModal>
  );
}
