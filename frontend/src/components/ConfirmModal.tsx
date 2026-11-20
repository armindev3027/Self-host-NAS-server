import { AlertTriangle } from "lucide-react";
import { useI18n } from "../i18n";
import { DialogModal } from "./DialogModal";

export function ConfirmModal({
  open,
  title,
  message,
  confirmLabel,
  danger = true,
  busy = false,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  message: string;
  confirmLabel: string;
  danger?: boolean;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const { t } = useI18n();

  return (
    <DialogModal open={open} title={title} onClose={onCancel} closeLabel={t.common.close}>
      <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
        <div className={danger ? "alert-item alert-warn" : "alert-item alert-info"} style={{ flexDirection: "row", alignItems: "flex-start", gap: "0.6rem" }}>
          <AlertTriangle size={18} style={{ flexShrink: 0, marginBlockStart: "0.1rem", color: danger ? "var(--warn)" : "var(--info)" }} aria-hidden="true" />
          <p style={{ fontSize: "0.86rem", lineHeight: 1.55, color: "var(--text-primary)" }}>{message}</p>
        </div>

        <div className="topbar-group" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn" autoFocus onClick={onCancel} disabled={busy}>
            {t.common.cancel}
          </button>
          <button
            type="button"
            className={danger ? "btn btn-danger" : "btn btn-primary"}
            onClick={onConfirm}
            disabled={busy}
          >
            {busy ? t.common.loading : confirmLabel}
          </button>
        </div>
      </div>
    </DialogModal>
  );
}
