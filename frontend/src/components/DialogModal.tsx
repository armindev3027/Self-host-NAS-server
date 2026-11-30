import { X } from "lucide-react";
import { useEffect, useId, useRef, type ReactNode } from "react";

export function DialogModal({
  open,
  title,
  subtitle,
  icon,
  size = "md",
  footer,
  onClose,
  closeLabel,
  busy = false,
  children,
}: {
  open: boolean;
  title: string;
  subtitle?: string;
  icon?: ReactNode;
  size?: "sm" | "md" | "lg";
  footer?: ReactNode;
  onClose: () => void;
  closeLabel: string;
  busy?: boolean;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open) {
      el.showModal();
    } else if (!open && el.open) {
      el.close();
    }
  }, [open]);

  useEffect(() => {
    const el = ref.current;
    if (!el || "closedBy" in HTMLDialogElement.prototype) return;
    let downOutside = false;
    const isOutside = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    const onDown = (e: PointerEvent) => {
      downOutside = isOutside(e);
    };
    const onUp = (e: PointerEvent) => {
      if (!busy && downOutside && isOutside(e)) el.close();
    };
    el.addEventListener("pointerdown", onDown);
    el.addEventListener("pointerup", onUp);
    return () => {
      el.removeEventListener("pointerdown", onDown);
      el.removeEventListener("pointerup", onUp);
    };
  }, [busy]);

  return (
    <dialog
      ref={ref}
      className={`hub-dialog hub-dialog-${size}`}
      aria-labelledby={titleId}
      aria-busy={busy}
      onCancel={(event) => { if (busy) event.preventDefault(); }}
      onClose={() => {
        if (ref.current) ref.current.returnValue = "";
        if (!busy) onClose();
      }}
      {...({ closedby: busy ? "none" : "any" } as Record<string, string>)}
    >
      <div className="dialog-head">
        <div className="dialog-head-title-wrap">
          {icon && <div className="dialog-icon-wrap" aria-hidden="true">{icon}</div>}
          <div style={{ minWidth: 0 }}>
            <h2 id={titleId} className="card-title">{title}</h2>
            {subtitle && <div className="dialog-sub">{subtitle}</div>}
          </div>
        </div>
        <button type="button" className="btn btn-sm dialog-close-btn" disabled={busy} onClick={onClose} aria-label={closeLabel}>
          <X size={15} aria-hidden="true" />
        </button>
      </div>
      <div className="dialog-body">{children}</div>
      {footer && <div className="dialog-foot">{footer}</div>}
    </dialog>
  );
}
