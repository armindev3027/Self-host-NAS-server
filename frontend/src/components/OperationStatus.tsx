import { useEffect, useState } from "react";
import { apiFetch } from "../api/client";
import { useI18n } from "../i18n";
import { ConfirmModal } from "./ConfirmModal";

interface Operation {
  id: string;
  kind: string;
  status: "running" | "succeeded" | "failed" | "interrupted";
  phase: string;
  started_at: number;
  error: string | null;
}

interface History {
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

export function OperationStatus({ owner }: { owner: boolean }) {
  const { lang } = useI18n();
  const fa = lang === "fa";
  const [history, setHistory] = useState<History | null>(null);
  const [error, setError] = useState("");
  const [review, setReview] = useState<Operation | null>(null);
  const [saving, setSaving] = useState(false);
  const [reviewError, setReviewError] = useState("");
  const name = (kind: string) => names[kind]?.[fa ? 0 : 1] || (fa ? "عملیات سیستم" : "System operation");
  const statuses = {
    running: fa ? "در حال انجام" : "In progress",
    succeeded: fa ? "کامل شد" : "Completed",
    failed: fa ? "ناموفق" : "Failed",
    interrupted: fa ? "نیمه‌تمام؛ موفقیت تأیید نشده" : "Interrupted; completion unconfirmed",
  };
  const statusLabel = (item: Operation) => item.kind === "backup_request" && item.status === "succeeded"
    ? (fa ? "درخواست ارسال شد؛ نتیجه بکاپ جداگانه ثبت می‌شود" : "Request submitted; backup completion is recorded separately")
    : statuses[item.status];

  const load = async () => {
    try {
      setHistory(await apiFetch<History>("/api/operations"));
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
        const value = await apiFetch<History>("/api/operations", { signal: controller.signal });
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
  if (!history && !error) return null;
  if (history && !history.busy && !history.items.length && !recovery?.needs_recovery && !error) return null;

  return <section className="card" aria-label={fa ? "وضعیت عملیات" : "Operation status"}>
    {recovery?.needs_recovery && (
      <div role="alert" className="alert-item alert-error" style={{ marginBlockEnd: "0.5rem" }}>
        <strong>
          {fa ? "عملیات ذخیره‌سازی نیاز به بازیابی با دسترسی مدیر سیستم (root) دارد" : "Storage configuration requires OS-root recovery"}
        </strong>
        <p className="field-hint" style={{ color: "var(--text-primary)" }}>
          {fa
            ? "تا پیش از بررسی و تکمیل بازیابی در سرور (scripts/storage_recovery.py review یا install.sh --recover)، تغییرات و سرویس‌های داده مسدود هستند."
            : "Data services and storage changes are blocked until interrupted storage changes are reviewed as root (scripts/storage_recovery.py review or install.sh --recover)."}
        </p>
        {(recovery.operation || recovery.phase || recovery.reason) && (
          <div className="mono ltr stat-meta">
            {[recovery.operation, recovery.phase, recovery.reason].filter(Boolean).join(" · ")}
          </div>
        )}
      </div>
    )}
    {error && <p role="alert">{fa ? "وضعیت عملیات قابل دریافت نیست؛ اطلاعات قبلی ممکن است قدیمی باشد. " : "Operation status is unavailable; previous information may be stale. "}{error}</p>}
    {history?.busy && <p role="status" aria-live="polite">
      {history.current ? `${name(history.current.kind)} — ${statuses.running}` : (fa ? "نصب یا نگهداری سیستم در حال انجام است." : "System installation or maintenance is in progress.")}
      {fa ? " تغییرات ناسازگار تا پایان این کار مسدود هستند." : " Conflicting changes are blocked until this finishes."}
    </p>}
    {history?.needs_review.map((item) => <div key={item.id} role="alert">
      <p>{name(item.kind)}: {statuses.interrupted}. {fa ? "برای محافظت از اطلاعات، تغییرات جدید موقتاً متوقف شده‌اند." : "New changes are temporarily blocked to protect your data."}</p>
      {owner ? <button type="button" className="btn" onClick={() => {
        setReviewError("");
        setReview(item);
      }}>{fa ? "بررسی عملیات نیمه‌تمام" : "Review interrupted operation"}</button> : <p>{fa ? "مالک اصلی باید وضعیت را بررسی کند." : "The owner must review this operation."}</p>}
    </div>)}
    {history?.items[0]?.status === "failed" && <p role="alert">{fa ? "آخرین عملیات ناموفق بود؛ جزئیات در گزارش ثبت شده است." : "The latest operation failed; details are recorded in the history."}</p>}
    {!!history?.items.length && <details>
      <summary>{fa ? "گزارش عملیات" : "Operation history"}</summary>
      <ul>{history.items.slice(0, 10).map((item) => <li key={item.id}>
        {name(item.kind)} — {statusLabel(item)} — {new Date(item.started_at * 1000).toLocaleString(fa ? "fa-IR" : "en")}
        {item.error && <p>{item.error}</p>}
      </li>)}</ul>
    </details>}
    <ConfirmModal open={review !== null} danger={false} requireSecondStep busy={saving} error={reviewError}
      title={fa ? "بررسی عملیات نیمه‌تمام" : "Review interrupted operation"}
      message={fa ? "اتصال دیسک‌ها و نتیجه عملیات قبلی را بررسی کنید. این تأیید فقط اجازه شروع کارهای جدید را می‌دهد؛ عملیات قبلی تکرار نمی‌شود و موفق اعلام نمی‌شود." : "Check disk connections and the previous operation's outcome. This acknowledgement only allows new work; it does not retry the old operation or mark it successful."}
      bullets={review ? [name(review.kind), review.error || statuses.interrupted] : []}
      secondStepLabel={fa ? "اتصال دیسک‌ها و نتیجه عملیات قبلی را بررسی کردم" : "I checked the disks and the previous operation's outcome"}
      confirmLabel={fa ? "ثبت بررسی و اجازه ادامه" : "Record review and allow new work"}
      onConfirm={acknowledge} onCancel={() => { if (!saving) setReview(null); }} />
  </section>;
}
