import { useEffect, useState } from "react";
import { apiFetch } from "../api/client";
import { useI18n } from "../i18n";
import { ProtectedAreas } from "./ProtectedAreas";

interface Option { path: string; eligible: boolean; reasons: string[]; usable_bytes: number | null; free_bytes: number | null }
export interface StoragePlan { version: string; selected: Option | null; options: Option[]; recommended_live_path: string; recommended_backup_path: string; recommended_backup_root: string; mirror_recommended: boolean }

const reasons: Record<string, [string, string]> = {
  invalid_path: ["مسیر انتخابی معتبر نیست.", "The selected path is invalid."],
  filesystem_unconfirmed_or_unsupported: ["نوع یا شناسه فایل‌سیستم قابل تأیید نیست؛ یک فضای سازگار و متصل انتخاب کنید.", "Filesystem identity or compatibility could not be confirmed."],
  not_a_mounted_pool: ["این مسیر، فضای ذخیره‌سازی متصل‌شده نیست.", "This path is not a mounted data pool."],
  insufficient_free_space: ["پس از کنارگذاشتن فضای سیستم‌عامل، فضای کافی باقی نمی‌ماند.", "Insufficient space remains after reserving room for the OS."],
  existing_application_folders_need_review: ["پوشه‌های برنامه با اطلاعات قبلی وجود دارند؛ قبل از استفاده باید بررسی شوند.", "Existing application folders contain data and need review before use."],
  protected_data_conflict: ["این انتخاب با محدوده محافظت‌شده یا شناسه ثبت‌شده دیسک سازگار نیست.", "This choice conflicts with protected data or a recorded disk identity."],
  storage_inspection_failed: ["بررسی این فضا ناموفق بود؛ اتصال و دسترسی را بررسی کنید.", "Storage inspection failed; check its connection and access."],
  existing_files_kept: ["اطلاعات قبلی حذف یا منتقل نمی‌شوند.", "Previous files will not be deleted or moved."],
  no_partition_changes: ["فقط پوشه‌های لازم ساخته می‌شوند؛ پارتیشن‌بندی تغییر نمی‌کند.", "Only application folders are created; partitions are not changed."],
  os_space_is_shared_not_a_quota: ["این فضا با سیستم‌عامل مشترک است. حجم نشان‌داده‌شده برآورد است و محدودیت مصرف اعمال نمی‌کند.", "This space is shared with the OS. The estimate does not enforce a storage quota."],
};

export function StoragePlanPreview({ path, owner, onSelect, onPlan, enableImmich, enableFilebrowser, enableSamba }: { path: string; owner: boolean; onSelect?: (path: string) => void; onPlan?: (plan: StoragePlan | null) => void; enableImmich?: boolean; enableFilebrowser?: boolean; enableSamba?: boolean }) {
  const { lang } = useI18n();
  const fa = lang === "fa";
  const [plan, setPlan] = useState<StoragePlan | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setPlan(null); onPlan?.(null); setError("");
    apiFetch<StoragePlan>("/api/storage/plan", {
      method: "POST",
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]),
      body: JSON.stringify({ selected_path: path, enable_immich: enableImmich, enable_filebrowser: enableFilebrowser, enable_samba: enableSamba }),
    })
      .then(value => { if (!controller.signal.aborted) { setPlan(value); onPlan?.(value); } })
      .catch(e => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Proposal unavailable"); });
    return () => controller.abort();
  }, [path, revision, onPlan, enableImmich, enableFilebrowser, enableSamba]);

  return <>
    <ProtectedAreas owner={owner} onChanged={() => setRevision(value => value + 1)} />
    <section className="card">
      <h2 className="card-title">{fa ? "پیش‌نمایش استفاده از فضا" : "Storage proposal preview"}</h2>
      {error ? <p role="alert">{error}</p> : !plan ? <p role="status">{fa ? "در حال بررسی فضا…" : "Checking storage…"}</p> : <>
        {plan.selected && <>
          <p className="mono ltr" style={{ overflowWrap: "anywhere" }}>{plan.selected.path}</p>
          <p>{plan.selected.eligible ? (fa ? "این انتخاب برای ساخت پوشه‌های برنامه مناسب است." : "This choice is suitable for application folders.") : (fa ? "پیش از ادامه، این انتخاب نیازمند بررسی است." : "This choice needs review before continuing.")}</p>
          {plan.selected.usable_bytes !== null && <p>{fa ? "فضای قابل استفاده فعلی، با درنظرگرفتن ذخیره سیستم:" : "Currently usable space after the OS allowance:"} {(plan.selected.usable_bytes / 1024 ** 3).toFixed(1)} GiB</p>}
          <ul>{plan.selected.reasons.map(reason => <li key={reason}>{reasons[reason]?.[fa ? 0 : 1] || (fa ? "این انتخاب قابل تأیید نیست." : "This choice could not be confirmed.")}</li>)}</ul>
        </>}
        {!plan.mirror_recommended && <p>{fa ? "بکاپ آینه‌ای روی همان هارد پیشنهاد نمی‌شود. بکاپ روی دیسک خارجی، حفاظت جداگانه‌ای است." : "A mirror on the same physical disk is not recommended. An external disk provides separate backup storage."}</p>}
        {plan.mirror_recommended && <p>{fa ? "پوشه پیشنهادی بکاپ روی هارد مستقل:" : "Proposed backup folder on an independent disk:"} <span className="mono ltr">{plan.recommended_backup_root}</span></p>}
        {onSelect && <div className="topbar-group">{plan.options.filter(option => option.eligible && option.path !== path).map(option => <button type="button" className="btn btn-sm" key={option.path} onClick={() => onSelect(option.path)}>{fa ? "انتخاب " : "Choose "}{option.path}</button>)}</div>}
      </>}
      <button type="button" className="btn btn-sm" onClick={() => setRevision(value => value + 1)}>{fa ? "بررسی دوباره" : "Check again"}</button>
    </section>
  </>;
}
