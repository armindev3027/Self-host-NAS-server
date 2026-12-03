import { AlertTriangle } from "lucide-react";
import { useEffect, useId, useState, type FormEvent } from "react";
import { apiFetch } from "../api/client";
import type { PhysicalDrive } from "../api/types";
import { useI18n } from "../i18n";
import { DialogModal } from "./DialogModal";

export function PrepareRawDiskModal({
  drive,
  onClose,
  onPrepared,
}: {
  drive: PhysicalDrive | null;
  onClose: () => void;
  onPrepared: (target: string, message: string) => void;
}) {
  const { t } = useI18n();
  const formId = useId();
  const [mountName, setMountName] = useState("nas_disk");
  const [label, setLabel] = useState("NAS_DATA");
  const [confirmName, setConfirmName] = useState("");
  const [confirmWipe, setConfirmWipe] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!drive) return;
    setMountName(`disk_${drive.name}`.replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 24));
    setLabel("NAS_DATA");
    setConfirmName("");
    setConfirmWipe(false);
    setErr("");
  }, [drive]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!drive || busy || !confirmWipe || confirmName.trim() !== drive.name) return;
    setBusy(true);
    setErr("");
    try {
      const res = await apiFetch<{ message: string; target: string }>("/api/storage/prepare-raw-disk", {
        method: "POST",
        body: JSON.stringify({
          dev_path: drive.dev_path,
          mount_name: mountName.trim(),
          label: label.trim() || "NAS_DATA",
          confirm_device_short: confirmName.trim(),
          confirm_wipe: confirmWipe,
        }),
      });
      onPrepared(res.target, res.message);
      onClose();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Failed to initialize disk");
    } finally {
      setBusy(false);
    }
  };

  return (
    <DialogModal
      open={Boolean(drive)}
      size="md"
      tone="danger"
      icon={<AlertTriangle size={18} />}
      title={t.storage.rawModalTitle}
      onClose={onClose}
      busy={busy}
      error={err}
      closeLabel={t.common.close}
      footer={
        <>
          <button type="button" className="btn" data-dialog-focus="" onClick={onClose} disabled={busy}>{t.common.cancel}</button>
          <button type="submit" form={formId} className="btn btn-danger" disabled={busy || !confirmWipe || confirmName.trim() !== drive?.name}>
            {busy ? t.common.loading : t.storage.rawFormatBtn}
          </button>
        </>
      }
    >
      {drive && (
        <form id={formId} onSubmit={submit}>
          <fieldset className="dialog-fields" disabled={busy}>
            <div className="alert-item alert-warn">
              <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", fontWeight: 600, color: "var(--warn)" }}>
                <AlertTriangle size={16} aria-hidden="true" />
                <span>{drive.dev_path} · {drive.model} · {drive.size_h}</span>
              </div>
              <p className="field-hint" style={{ color: "var(--text-primary)" }}>{t.storage.rawModalWarn}</p>
            </div>

            <div className="card-grid">
              <div className="field">
                <label htmlFor="raw-mnt">{t.storage.mountFolderLabel}</label>
                <span id="raw-mnt-hint" className="field-hint ltr">a-z, 0-9, _ or - (2–32)</span>
                <input
                  id="raw-mnt"
                  dir="ltr"
                  className="input mono"
                  required
                  pattern="[A-Za-z0-9][A-Za-z0-9_\-]{1,31}"
                  aria-describedby="raw-mnt-hint"
                  value={mountName}
                  onChange={(e) => setMountName(e.target.value)}
                />
              </div>

              <div className="field">
                <label htmlFor="raw-lbl">{t.storage.rawLabelInput}</label>
                <span id="raw-lbl-hint" className="field-hint ltr">ext4 volume label</span>
                <input
                  id="raw-lbl"
                  dir="ltr"
                  className="input mono"
                  maxLength={16}
                  aria-describedby="raw-lbl-hint"
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                />
              </div>
            </div>

            <div className="field">
              <label htmlFor="raw-confirm">{t.storage.rawTypeName} <code className="mono ltr">{drive.name}</code></label>
              <input
                id="raw-confirm"
                dir="ltr"
                className="input mono"
                required
                autoComplete="off"
                value={confirmName}
                onChange={(e) => setConfirmName(e.target.value)}
                placeholder={drive.name}
              />
            </div>

            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <input type="checkbox" checked={confirmWipe} onChange={(e) => setConfirmWipe(e.target.checked)} />
              <span>{t.storage.rawWipeCheck}</span>
            </label>

          </fieldset>
        </form>
      )}
    </DialogModal>
  );
}
