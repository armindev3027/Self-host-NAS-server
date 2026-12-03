import { Activity } from "lucide-react";
import { useEffect, useState } from "react";
import { apiFetch } from "../api/client";
import { useI18n } from "../i18n";
import { ConfirmModal } from "./ConfirmModal";
import { DialogModal } from "./DialogModal";
import { ManagementNotice } from "./ManagementLayout";
import { StatusBadge, type BadgeKind } from "./StatusBadge";

interface Operation {
  id: string;
  kind: string;
  status: "running" | "succeeded" | "failed" | "interrupted";
  phase: string;
  started_at: number;
  error: string | null;
  result?: { paused_writers?: Record<string, string> } | null;
}

export interface OperationHistory {
  busy: boolean;
  current: Operation | null;
  needs_review: Operation[];
  items: Operation[];
  storage_recovery?: {
    needs_recovery: boolean;
    phase?: string;
    operation?: string;
    reason?: string;
    details?: string;
  };
}

const names: Record<string, [string, string]> = {
  storage: ["تغییر فضای ذخیره‌سازی", "Storage change"],
  external_backup: ["بکاپ روی هارد مستقل", "External backup"],
  external_restore: ["بازیابی در پوشه جداگانه", "Staged external recovery"],
  capacity_guard: ["محافظ کمبود فضای دیسک", "Storage headroom protection"],
  setup: ["راه‌اندازی", "Setup"],
  deployment: ["راه‌اندازی یا به‌روزرسانی سرویس‌ها", "Service deployment or update"],
  upgrade: ["ارتقای برنامهٔ NAS", "NAS Hub upgrade"],
  backup: ["بکاپ", "Backup"],
  backup_request: ["درخواست اجرای بکاپ", "Backup request"],
  verification: ["بررسی صحت بکاپ", "Backup verification"],
  snapshot: ["نسخه پشتیبان تنظیمات و دیتابیس", "Config and database snapshot"],
  restore: ["بازیابی فایل", "File restore"],
  shares: ["تغییر اشتراک‌ها", "Share change"],
  settings: ["ذخیره تنظیمات", "Settings change"],
  maintenance: ["نگهداری سیستم", "System maintenance"],
  power: ["خاموش کردن یا ریستارت", "Shutdown or restart"],
};

export function OperationStatus({ owner, toolbar = false, onChange }: {
  owner: boolean;
  toolbar?: boolean;
  onChange?: (history: OperationHistory | null) => void;
}) {
  const { lang } = useI18n();
  const fa = lang === "fa";
  const [history, setHistory] = useState<OperationHistory | null>(null);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  const [review, setReview] = useState<Operation | null>(null);
  const [saving, setSaving] = useState(false);
  const [reviewError, setReviewError] = useState("");
  const name = (kind: string) => names[kind]?.[fa ? 0 : 1] || (fa ? "عملیات سیستم" : "System operation");
  const statuses = {
    running: fa ? "در حال انجام" : "In progress",
    succeeded: fa ? "کامل شد" : "Completed",
    failed: fa ? "ناموفق" : "Failed",
    interrupted: fa ? "نیمه‌تمام" : "Interrupted",
  };
  const kinds: Record<Operation["status"], BadgeKind> = { running: "info", succeeded: "ok", failed: "danger", interrupted: "warn" };
  const statusLabel = (item: Operation) => item.kind === "backup_request" && item.status === "succeeded"
    ? (fa ? "درخواست ثبت شد" : "Request submitted")
    : statuses[item.status];

  const load = async () => {
    try {
      setHistory(await apiFetch<OperationHistory>("/api/operations", { signal: AbortSignal.timeout(10000) }));
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Operation status unavailable");
    }
  };

  useEffect(() => {
    let disposed = false;
    const controller = new AbortController();
    const refresh = async () => {
      try {
        const value = await apiFetch<OperationHistory>("/api/operations", { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10000)]) });
        if (!disposed) { setHistory(value); setError(""); }
      } catch (e) {
        if (!disposed) setError(e instanceof Error ? e.message : "Operation status unavailable");
      }
    };
    void refresh();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, 5000);
    return () => { disposed = true; controller.abort(); window.clearInterval(timer); };
  }, []);

  useEffect(() => {
    onChange?.(error ? null : history);
  }, [error, history, onChange]);

  const acknowledge = async () => {
    if (!review || saving) return;
    setSaving(true);
    setReviewError("");
    try {
      await apiFetch(`/api/operations/${encodeURIComponent(review.id)}/acknowledge`, {
        method: "POST", body: JSON.stringify({ confirmed: true }),
      });
      setReview(null);
      await load();
    } catch (e) {
      setReviewError(e instanceof Error ? e.message : (fa ? "ثبت بررسی ناموفق بود." : "Review could not be saved."));
    } finally { setSaving(false); }
  };

  const recovery = history?.storage_recovery;
  const attention = Boolean(error || recovery?.needs_recovery || history?.needs_review.length || history?.items[0]?.status === "failed");
  const title = fa ? "گزارش عملیات" : "Activity log";
  const indicator = attention ? (fa ? "نیاز به بررسی" : "Needs attention") : history?.busy ? statuses.running : "";
  const items = history?.items ?? [];
  if (!toolbar && !history?.busy && !items.length && !attention) return null;

  const content = <div className="activity-content" role="region" aria-label={fa ? "وضعیت عملیات" : "Operation status"}>
    {recovery?.needs_recovery && (
      <ManagementNotice
        tone="error"
        title={fa ? "ذخیره‌سازی نیاز به بازیابی دارد" : "Storage recovery required"}
        message={fa ? "تغییرات و سرویس‌های داده تا پایان بازیابی با دسترسی root مسدودند." : "Data services and changes are blocked until an administrator completes recovery as root."}
        detail={["scripts/storage_recovery.py review / install.sh --recover", recovery.operation, recovery.phase, recovery.reason, recovery.details].filter(Boolean).join("\n")}
      />
    )}
    {error && <ManagementNotice title={fa ? "گزارش به‌روز نشد" : "Could not refresh activity"}
      message={history ? (fa ? "آخرین اطلاعات دریافت‌شده نمایش داده می‌شود." : "Showing the last available information.") : undefined}
      detail={error} action={<button type="button" className="btn" onClick={() => void load()}>{fa ? "تلاش دوباره" : "Try again"}</button>} />}
    {history?.busy && <ManagementNotice tone="info"
      title={history.current ? `${name(history.current.kind)} · ${statuses.running}` : (fa ? "سیستم مشغول است" : "System busy")}
      message={fa ? "تغییرات وابسته تا پایان این عملیات در دسترس نیستند." : "Related changes are unavailable until this operation finishes."} />}
    {history?.needs_review.map((item) => <ManagementNotice key={item.id} title={`${name(item.kind)} · ${statuses.interrupted}`}
      message={owner ? (fa ? "برای ادامه، نتیجهٔ عملیات قبلی را بررسی کنید." : "Review the previous outcome to continue.") : (fa ? "مالک باید نتیجهٔ عملیات را بررسی کند." : "The owner must review the operation.")}
      detail={item.error ?? undefined} action={owner ? <button type="button" className="btn" onClick={() => {
        setReviewError("");
        setReview(item);
      }}>{fa ? "بررسی عملیات نیمه‌تمام" : "Review interrupted operation"}</button> : undefined} />)}
    {items.length > 0 ? <ul className="activity-list">
      {items.slice(0, 10).map(item => (
        <li key={item.id}>
          <div className="activity-row">
            <strong>{name(item.kind)}</strong>
            <StatusBadge kind={kinds[item.status]} label={statusLabel(item)} />
          </div>
          <time className="field-hint" dateTime={new Date(item.started_at * 1000).toISOString()}>
            {new Date(item.started_at * 1000).toLocaleString(fa ? "fa-IR" : "en", { dateStyle: "medium", timeStyle: "short" })}
          </time>
          {item.error && <details className="technical-detail">
            <summary>{fa ? "جزئیات خطا" : "Error details"}</summary>
            <p dir="auto">{item.error}</p>
          </details>}
        </li>
      ))}
    </ul> : !error && !history?.busy && <p className="field-hint" role="status">
      {!history ? (fa ? "در حال دریافت گزارش…" : "Loading activity…")
        : (fa ? "هنوز عملیاتی ثبت نشده است." : "No recorded operations yet.")}
    </p>}
  </div>;

  return <>
    {toolbar ? <>
      <button type="button" className="btn toolbar-icon" aria-haspopup="dialog" aria-expanded={open}
        aria-label={indicator ? `${title}، ${indicator}` : title} title={title} onClick={() => setOpen(true)}>
        <Activity size={18} aria-hidden="true" />
        {indicator && <span className={`toolbar-dot ${attention ? "is-warning" : ""}`} aria-hidden="true" />}
      </button>
      <DialogModal open={open} title={title} icon={<Activity size={19} />} closeLabel={fa ? "بستن" : "Close"}
        onClose={() => setOpen(false)} dismissOnBackdrop>{content}</DialogModal>
    </> : <section className="card">{content}</section>}
    <ConfirmModal open={review !== null} danger={false} requireSecondStep busy={saving} error={reviewError}
      title={fa ? "بررسی عملیات نیمه‌تمام" : "Review interrupted operation"}
      message={fa ? "اتصال دیسک‌ها و نتیجه عملیات قبلی را بررسی کنید. این تأیید فقط اجازه شروع کارهای جدید را می‌دهد؛ عملیات قبلی تکرار نمی‌شود و موفق اعلام نمی‌شود." : "Check disk connections and the previous operation's outcome. This acknowledgement only allows new work; it does not retry the old operation or mark it successful."}
      bullets={review ? [name(review.kind), review.error || statuses.interrupted] : []}
      secondStepLabel={fa ? "اتصال دیسک‌ها و نتیجه عملیات قبلی را بررسی کردم" : "I checked the disks and the previous operation's outcome"}
      confirmLabel={fa ? "ثبت بررسی و اجازه ادامه" : "Record review and allow new work"}
      onConfirm={acknowledge} onCancel={() => { if (!saving) setReview(null); }} />
  </>;
}
