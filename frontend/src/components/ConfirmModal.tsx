import { AlertTriangle, ShieldAlert } from "lucide-react";
import { useId, useLayoutEffect, useState } from "react";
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
  error,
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
  error?: string;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const { lang, t } = useI18n();
  const messageId = useId();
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
      ? "پیامدهای این عملیات را می‌پذیرم."
      : "I understand the consequences and wish to proceed.");

  return (
    <DialogModal
      open={open}
      size="sm"
      tone={danger ? "danger" : "default"}
      icon={danger ? <ShieldAlert size={18} /> : <AlertTriangle size={18} />}
      title={title}
      descriptionId={messageId}
      onClose={onCancel}
      busy={busy}
      error={error}
      closeLabel={t.common.close}
      footer={
        <>
          <button type="button" className="btn" data-dialog-focus="" onClick={onCancel} disabled={busy}>
            {t.common.cancel}
          </button>
          <button
            type="button"
            className={danger ? "btn btn-danger" : "btn btn-primary"}
            onClick={() => {
              if (!busy && (!needsTwoStep || stepTwoChecked)) onConfirm();
            }}
            disabled={busy || (needsTwoStep && !stepTwoChecked)}
          >
            <span role="status">{busy ? t.common.loading : confirmLabel}</span>
          </button>
        </>
      }
    >
      <div className="confirm-content">
        <div className="confirm-summary">
          <p id={messageId}>{message}</p>
          {bullets && bullets.length > 0 && (
            <ul>
              {bullets.map((bullet, i) => <li key={i}><bdi>{bullet}</bdi></li>)}
            </ul>
          )}
        </div>

        {needsTwoStep && (
          <label
            className={`pill-check confirm-check ${stepTwoChecked ? "active" : ""}`}
          >
            <input
              type="checkbox"
              checked={stepTwoChecked}
              onChange={(e) => setStepTwoChecked(e.target.checked)}
              disabled={busy}
            />
            <span>{checkLabel}</span>
          </label>
        )}
      </div>
    </DialogModal>
  );
}
