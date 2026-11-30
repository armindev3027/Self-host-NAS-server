import { AlertTriangle, ShieldAlert } from "lucide-react";
import { useLayoutEffect, useState } from "react";
import { useI18n } from "../i18n";
import { DialogModal } from "./DialogModal";

export function ConfirmModal({
  open,
  title,
  message,
  bullets,
  confirmLabel,
  danger = true,
  requireSecondStep,
  secondStepLabel,
  busy = false,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  message: string;
  bullets?: string[];
  confirmLabel: string;
  danger?: boolean;
  requireSecondStep?: boolean;
  secondStepLabel?: string;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const { lang, t } = useI18n();
  const [stepTwoChecked, setStepTwoChecked] = useState(false);

  const needsTwoStep = requireSecondStep ?? danger;

  // Reset before the dialog can receive a click. A passive effect could
  // otherwise erase a fast user's acknowledgement after it was checked.
  useLayoutEffect(() => {
    if (open) {
      setStepTwoChecked(false);
    }
  }, [open, title]);

  const checkLabel =
    secondStepLabel ??
    (lang === "fa"
      ? "نکات بالا را خواندم و می‌خواهم انجام شود"
      : "I understand the note above and confirm");

  return (
    <DialogModal
      open={open}
      size="sm"
      icon={danger ? <ShieldAlert size={18} /> : <AlertTriangle size={18} />}
      title={title}
      subtitle={
        needsTwoStep
          ? lang === "fa"
            ? "تایید نهایی"
            : "Confirm Action"
          : undefined
      }
      onClose={onCancel}
      busy={busy}
      closeLabel={t.common.close}
      footer={
        <>
          <button type="button" className="btn" autoFocus onClick={onCancel} disabled={busy}>
            {t.common.cancel}
          </button>
          <button
            type="button"
            className={danger ? "btn btn-danger" : "btn btn-primary"}
            onClick={onConfirm}
            disabled={busy || (needsTwoStep && !stepTwoChecked)}
          >
            {busy ? t.common.loading : confirmLabel}
          </button>
        </>
      }
    >
      <div style={{ display: "flex", flexDirection: "column", gap: "0.9rem" }}>
        <div
          className={danger ? "alert-item alert-warn" : "alert-item alert-info"}
          style={{ flexDirection: "row", alignItems: "flex-start", gap: "0.65rem" }}
        >
          <AlertTriangle
            size={18}
            style={{ flexShrink: 0, marginBlockStart: "0.1rem", color: danger ? "var(--warn)" : "var(--info)" }}
            aria-hidden="true"
          />
          <div style={{ display: "flex", flexDirection: "column", gap: "0.4rem" }}>
            <p style={{ fontSize: "0.86rem", lineHeight: 1.55, color: "var(--text-primary)", fontWeight: 500 }}>
              {message}
            </p>
            {bullets && bullets.length > 0 && (
              <ul style={{ margin: 0, paddingInlineStart: "1.1rem", display: "flex", flexDirection: "column", gap: "0.25rem", fontSize: "0.8rem", color: "var(--text-secondary)" }}>
                {bullets.map((b, i) => (
                  <li key={i}>{b}</li>
                ))}
              </ul>
            )}
          </div>
        </div>

        {needsTwoStep && (
          <label
            className={`pill-check ${stepTwoChecked ? "active" : ""}`}
            style={{ borderRadius: "var(--radius-md)", padding: "0.65rem 0.85rem", justifyContent: "flex-start" }}
          >
            <input
              type="checkbox"
              checked={stepTwoChecked}
              onChange={(e) => setStepTwoChecked(e.target.checked)}
              disabled={busy}
            />
            <span style={{ fontSize: "0.83rem", lineHeight: 1.4 }}>{checkLabel}</span>
          </label>
        )}
      </div>
    </DialogModal>
  );
}
