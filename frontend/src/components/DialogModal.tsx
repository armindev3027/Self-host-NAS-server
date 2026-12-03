import { X } from "lucide-react";
import { useId, useLayoutEffect, useRef, type PointerEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";

export function DialogModal({
  open,
  title,
  subtitle,
  descriptionId,
  icon,
  size = "md",
  footer,
  onClose,
  closeLabel,
  busy = false,
  error,
  dismissOnBackdrop = false,
  tone = "default",
  children,
}: {
  open: boolean;
  title: string;
  subtitle?: string;
  descriptionId?: string;
  icon?: ReactNode;
  size?: "sm" | "md" | "lg" | "drawer";
  footer?: ReactNode;
  onClose: () => void;
  closeLabel: string;
  busy?: boolean;
  error?: string;
  dismissOnBackdrop?: boolean;
  tone?: "default" | "danger";
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const subtitleId = useId();
  const backdropPointer = useRef<number | null>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!open || !el) return;
    el.showModal();
    el.querySelector<HTMLElement>("[data-dialog-focus]:not(:disabled)")?.focus();
    return () => {
      backdropPointer.current = null;
      el.close();
    };
  }, [open]);

  const dismiss = () => {
    if (!busy) onClose();
  };

  const isBackdrop = (event: PointerEvent<HTMLDialogElement>) => {
    if (event.target !== event.currentTarget) return false;
    const { left, right, top, bottom } = event.currentTarget.getBoundingClientRect();
    return event.clientX < left || event.clientX >= right || event.clientY < top || event.clientY >= bottom;
  };

  return createPortal(
    <dialog
      ref={ref}
      className={`hub-dialog hub-dialog-${size}`}
      data-tone={tone}
      aria-labelledby={titleId}
      aria-describedby={descriptionId ?? (subtitle ? subtitleId : undefined)}
      onCancel={(event) => {
        event.preventDefault();
        dismiss();
      }}
      onPointerDown={(event) => {
        backdropPointer.current = dismissOnBackdrop && !busy && event.button === 0 && isBackdrop(event)
          ? event.pointerId
          : null;
      }}
      onPointerUp={(event) => {
        const startedOnBackdrop = backdropPointer.current === event.pointerId;
        backdropPointer.current = null;
        if (startedOnBackdrop && isBackdrop(event)) dismiss();
      }}
      onPointerCancel={() => { backdropPointer.current = null; }}
    >
      <div className="dialog-head">
        <div className="dialog-head-title-wrap">
          {icon && <div className="dialog-icon-wrap" aria-hidden="true">{icon}</div>}
          <div className="dialog-heading">
            <h2 id={titleId} className="card-title">{title}</h2>
            {subtitle && <div id={subtitleId} className="dialog-sub">{subtitle}</div>}
          </div>
        </div>
        <button type="button" className="btn btn-sm dialog-close-btn" disabled={busy} onClick={dismiss} aria-label={closeLabel}>
          <X size={19} aria-hidden="true" />
        </button>
      </div>
      <div className="dialog-body">{children}</div>
      {(footer || error) && (
        <div className="dialog-foot">
          {error && <p className="alert-item alert-error dialog-error" role="alert">{error}</p>}
          {footer}
        </div>
      )}
    </dialog>,
    document.body,
  );
}
