import { useEffect, useState, type FormEvent } from "react";
import { apiFetch } from "../api/client";
import type { DiskVolume } from "../api/types";
import { useI18n } from "../i18n";
import { DialogModal } from "./DialogModal";

export function MountModal({
  volume,
  onClose,
  onMounted,
}: {
  volume: DiskVolume | null;
  onClose: () => void;
  onMounted: (mountedTarget: string, message: string) => void;
}) {
  const { t } = useI18n();
  const [name, setName] = useState("nas_disk");
  const [addFstab, setAddFstab] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!volume) return;
    const raw = (volume.label || volume.name || "nas_disk").replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 24);
    setName(raw.length >= 2 ? raw : "nas_disk");
    setErr("");
  }, [volume]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!volume) return;
    setBusy(true);
    setErr("");
    try {
      const res = await apiFetch<{ message: string; target: string }>("/api/storage/mount-partition", {
        method: "POST",
        body: JSON.stringify({ dev_path: volume.dev_path, mount_name: name.trim(), add_fstab: addFstab }),
      });
      onMounted(res.target, res.message);
      onClose();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Mount failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <DialogModal open={Boolean(volume)} title={t.storage.mountModalTitle} onClose={onClose} closeLabel={t.common.close}>
      {volume && (
        <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
          <p className="field-hint">{t.storage.mountHint}</p>
          <div className="badge badge-info ltr" style={{ alignSelf: "flex-start" }}>
            {volume.dev_path} · {volume.fstype} · {volume.size_h}
          </div>
          <div className="field">
            <label htmlFor="mnt-name">{t.storage.mountFolderLabel}</label>
            <span id="mnt-hint" className="field-hint ltr">a-z, 0-9, _ or - (2–32 chars)</span>
            <input
              id="mnt-name"
              dir="ltr"
              className="input mono"
              required
              pattern="[A-Za-z0-9][A-Za-z0-9_\-]{1,31}"
              autoCorrect="off"
              autoCapitalize="none"
              spellCheck={false}
              aria-describedby="mnt-hint"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <span className="error-msg">Use 2–32 letters, numbers, underscores, or dashes.</span>
          </div>
          <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <input type="checkbox" checked={addFstab} onChange={(e) => setAddFstab(e.target.checked)} />
            <span>Register UUID cleanly in /etc/fstab (nofail)</span>
          </label>
          {err && <div className="badge badge-danger">{err}</div>}
          <div className="topbar-group">
            <button type="submit" className="btn btn-primary" disabled={busy}>{t.storage.mountSafeBtn}</button>
            <button type="button" className="btn" onClick={onClose}>{t.common.cancel}</button>
          </div>
        </form>
      )}
    </DialogModal>
  );
}
