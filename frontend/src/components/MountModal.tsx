import { HardDrive } from "lucide-react";
import { useEffect, useId, useState, type FormEvent } from "react";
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
  const formId = useId();
  const [name, setName] = useState("nas_disk");
  const [addFstab, setAddFstab] = useState(true);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!volume) return;
    const raw = (volume.label || volume.name || "nas_disk").replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 24);
    setName(raw.length >= 2 ? raw : "nas_disk");
    setAddFstab(true);
    setErr("");
  }, [volume]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!volume || busy) return;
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
    <DialogModal
      open={Boolean(volume)}
      size="sm"
      icon={<HardDrive size={18} />}
      title={t.storage.mountModalTitle}
      onClose={onClose}
      busy={busy}
      error={err}
      closeLabel={t.common.close}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose} disabled={busy}>{t.common.cancel}</button>
          <button type="submit" form={formId} className="btn btn-primary" disabled={busy}>{busy ? t.common.loading : t.storage.mountSafeBtn}</button>
        </>
      }
    >
      {volume && (
        <form id={formId} onSubmit={submit}>
          <fieldset className="dialog-fields" disabled={busy}>
            <p className="field-hint">{t.storage.mountHint}</p>
            <div className="badge badge-info ltr" style={{ alignSelf: "flex-start" }}>
              {volume.dev_path} · {volume.fstype} · {volume.size_h}
            </div>
            <div className="field">
              <label htmlFor="mnt-name">{t.storage.mountFolderLabel}</label>
              <span id="mnt-hint" className="field-hint ltr">{t.storage.mountNamePatternHint}</span>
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
              <span className="error-msg">{t.storage.mountNameError}</span>
            </div>
            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <input type="checkbox" checked={addFstab} onChange={(e) => setAddFstab(e.target.checked)} />
              <span>{t.storage.mountFstabLabel}</span>
            </label>
          </fieldset>
        </form>
      )}
    </DialogModal>
  );
}
