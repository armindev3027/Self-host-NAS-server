import { useEffect, useState } from "react";
import { apiFetch, ApiError } from "../api/client";
import { useI18n } from "../i18n";
import { DialogModal } from "./DialogModal";
import { ConfirmModal } from "./ConfirmModal";

interface Listing { roots: string[]; path: string; parent: string | null; items: { name: string; path: string; directory: boolean }[]; has_more: boolean; next_cursor?: string; page_cursor?: string }
type Coverage = "immich_full" | "immich_files_only" | "files";
interface Plan { version: string; destination: string; bytes: number; required_bytes: number; free_bytes: number; files: number; database_size_is_estimate?: boolean; backup_coverage?: Coverage }
interface Job { status: string; phase: string; error: string | null; result: { verified?: boolean; destination?: string; staged_only?: boolean; backup_coverage?: Coverage } | null }

const freshName = (prefix: string) => `${prefix}-${new Date().toISOString().replace(/[-:]/g, "").slice(0, 15)}Z-${Math.random().toString(36).slice(2, 7)}`;

export function ExternalBackup({ owner }: { owner: boolean }) {
  const { lang } = useI18n(); const fa = lang === "fa";
  const coverageLabel = (coverage: Coverage) => ({
    immich_full: fa ? "بکاپ کامل Immich (فایل‌ها و خروجی دیتابیس)" : "Full Immich backup (files and database dump)",
    immich_files_only: fa ? "فقط فایل‌های Immich؛ بدون خروجی دیتابیس" : "Immich files only (no database dump)",
    files: fa ? "بکاپ فایل‌ها" : "File backup",
  })[coverage];
  const [restore, setRestore] = useState(false);
  const [encrypted, setEncrypted] = useState(true);
  const [filesOnly, setFilesOnly] = useState(false);
  const [password, setPassword] = useState(""); const [passwordConfirm, setPasswordConfirm] = useState("");
  const [keySaved, setKeySaved] = useState(false);
  const [source, setSource] = useState(""); const [parent, setParent] = useState("");
  const [name, setName] = useState(() => freshName("NAS-Backup")); const [plan, setPlan] = useState<Plan | null>(null);
  const [choosing, setChoosing] = useState<"source" | "parent">("parent");
  const [listing, setListing] = useState<Listing | null>(null);
  const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [id, setId] = useState(() => { try { return localStorage.getItem("nas.external-job") || ""; } catch { return ""; } });
  const [job, setJob] = useState<Job | null>(null);
  const active = Boolean(id && (!job || job.status === "running"));
  useEffect(() => {
    if (job && job.status !== "running") setName(freshName(restore ? "Recovered-NAS" : "NAS-Backup"));
  }, [job?.status]);
  const clearTrackedJob = () => {
    try { localStorage.removeItem("nas.external-job"); } catch { /* ignore */ }
    setId("");
    setJob(null);
    setError("");
  };
  useEffect(() => {
    if (!owner || !id || (job && job.status !== "running")) return;
    const controller = new AbortController();
    const poll = () =>
      apiFetch<Job>(`/api/operations/${encodeURIComponent(id)}`, { signal: controller.signal })
        .then(value => {
          if (controller.signal.aborted) return;
          setJob(value);
          setError("");
          if (value.status !== "running") {
            try { localStorage.removeItem("nas.external-job"); } catch { /* ignore */ }
          }
        })
        .catch(e => {
          if (controller.signal.aborted) return;
          if (e instanceof ApiError && e.status === 404) {
            clearTrackedJob();
            return;
          }
          setError(String(e.message || e));
        });
    void poll(); const timer = window.setInterval(() => void poll(), 4000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [owner, id, job?.status]);
  const browse = async (path = "", role = choosing, cursor = "") => {
    setBusy(true); setError(""); setChoosing(role);
    try { setListing(await apiFetch<Listing>(`/api/storage/folders?path=${encodeURIComponent(path)}&cursor=${encodeURIComponent(cursor)}`)); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const inspect = async () => {
    setBusy(true); setError(""); setPlan(null);
    try { setPlan(await apiFetch<Plan>("/api/backups/external/preview", { method: "POST", body: JSON.stringify({ parent, name, source: restore ? source : "", encrypted, files_only: !restore && filesOnly, ...(encrypted && restore ? { password } : {}) }) })); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const start = async () => {
    if (!plan) return; setBusy(true); setError("");
    try {
      const result = await apiFetch<{ operation_id: string }>("/api/backups/external/start", { method: "POST", body: JSON.stringify({ parent, name, source: restore ? source : "", version: plan.version, confirmed: true, confirmed_plaintext: !encrypted, encrypted, files_only: !restore && filesOnly, ...(encrypted ? { password, password_confirm: passwordConfirm, confirmed_key_saved: keySaved } : {}) }) });
      setPassword(""); setPasswordConfirm(""); setKeySaved(false);
      setJob(null); setId(result.operation_id); setPlan(null); setConfirm(false);
      try { localStorage.setItem("nas.external-job", result.operation_id); } catch { /* Durable server history remains available. */ }
    } catch (e) {
      // Show the error outside the dialog and require a fresh preview. A lost
      // response does not prove the server declined to start the operation.
      setConfirm(false); setPlan(null);
      setPassword(""); setPasswordConfirm(""); setKeySaved(false);
      setError(e instanceof Error ? e.message : String(e));
    } finally { setBusy(false); }
  };
  const size = (n: number) => `${(n / 1024 ** 3).toFixed(2)} GiB`;
  if (!owner) return null;
  return <section className="card">
    <h2 className="card-title">{fa ? "بکاپ خارجی و بازیابی" : "External backup and recovery"}</h2>
    <p>{fa ? "هارد مستقل را وصل و در صفحه ذخیره‌سازی متصل کنید. این نسخه از بکاپ به فضای لینوکسی ext4، XFS یا Btrfs نیاز دارد و هیچ دیسکی را فرمت نمی‌کند." : "Connect and mount an independent disk from Storage. This backup requires ext4, XFS or Btrfs storage and never formats disks."}</p>
    {!restore && <p>{fa
      ? "پیش از بکاپ، از صفحهٔ سرویس‌ها Samba، سرور Immich و FileBrowser را در صورت فعال بودن متوقف کنید. برای بکاپ کامل Immich، دیتابیس PostgreSQL آن را روشن بگذارید."
      : "Before backup, use Services to stop Samba, the Immich server, and FileBrowser if active. For a full Immich backup, leave its PostgreSQL database running."}</p>}
    <label><input type="checkbox" checked={encrypted} disabled={busy || active} onChange={e => { setEncrypted(e.target.checked); setPassword(""); setPasswordConfirm(""); setKeySaved(false); setPlan(null); }} /> {fa ? "بکاپ رمزگذاری‌شده؛ برای بازیابی به رمز نیاز است" : "Encrypted backup; recovery requires the passphrase"}</label>
    {!encrypted && <p role="alert">{fa ? "این حالت رمزگذاری ندارد و تنظیمات محرمانه را هم ذخیره می‌کند؛ فقط برای نسخه‌های قدیمی یا خروجی آگاهانه استفاده کنید." : "This mode stores unencrypted private settings. Use it for legacy bundles or an intentional plaintext export."}</p>}
    <label><input type="checkbox" checked={restore} disabled={busy || active} onChange={e => { setRestore(e.target.checked); setFilesOnly(false); setPassword(""); setPasswordConfirm(""); setKeySaved(false); setName(freshName(e.target.checked ? "Recovered-NAS" : "NAS-Backup")); setPlan(null); }} /> {fa ? "می‌خواهم از بکاپ قبلی بازیابی کنم" : "Recover an existing backup"}</label>
    {!restore && <label><input type="checkbox" checked={filesOnly} disabled={busy || active} onChange={e => { setFilesOnly(e.target.checked); setPlan(null); }} /> {fa ? "فقط فایل‌ها؛ خروجی دیتابیس Immich ذخیره نشود" : "Files only (skip the Immich database dump)"}</label>}
    {restore && <div className="field"><span className="mono ltr">{source || "—"}</span><button type="button" className="btn" disabled={busy || active} onClick={() => void browse("", "source")}>{fa ? "انتخاب پوشه بکاپ" : "Choose backup folder"}</button><p>{fa ? "بازیابی در پوشه تازه انجام می‌شود؛ دیتابیس و تنظیمات سرور فعلی بازنویسی نمی‌شوند." : "Recovery stages files into a fresh folder; the running database and host settings are not overwritten."}</p></div>}
    <div className="field"><span className="mono ltr">{parent || "—"}</span><button type="button" className="btn" disabled={busy || active} onClick={() => void browse("", "parent")}>{fa ? "انتخاب مقصد" : "Choose destination"}</button></div>
    <label className="field">{fa ? "نام پوشه تازه" : "New folder name"}<input className="input" maxLength={64} value={name} disabled={busy || active} onChange={e => { setName(e.target.value); setPlan(null); }} /></label>
    {encrypted && <>
      <label className="field">{fa ? "رمز بکاپ؛ حداقل ۱۲ نویسه" : "Backup passphrase; at least 12 characters"}<input className="input" type="password" autoComplete={restore ? "current-password" : "new-password"} maxLength={512} value={password} disabled={busy || active} onChange={e => { setPassword(e.target.value); setKeySaved(false); if (restore) setPlan(null); }} /></label>
      {!restore && <><label className="field">{fa ? "تکرار رمز بکاپ" : "Repeat backup passphrase"}<input className="input" type="password" autoComplete="new-password" maxLength={512} value={passwordConfirm} disabled={busy || active} onChange={e => { setPasswordConfirm(e.target.value); setKeySaved(false); }} /></label><label><input type="checkbox" checked={keySaved} disabled={busy || active} onChange={e => setKeySaved(e.target.checked)} /> {fa ? "رمز را در جای امنی جدا از این سرور نگه می‌دارم؛ بدون آن بازیابی ممکن نیست." : "I will keep the passphrase safely outside this NAS; recovery is impossible without it."}</label></>}
      <p>{fa ? "برنامه رمز را ذخیره نمی‌کند. برای نسخه‌های قدیمی بدون رمز، گزینه رمزگذاری را خاموش کنید." : "The NAS does not store this passphrase. Turn encryption off when recovering older plaintext bundles."}</p>
    </>}
    <button type="button" className="btn" disabled={busy || active || !parent || !name.trim() || restore && !source} onClick={() => void inspect()}>{busy ? (fa ? "در حال بررسی…" : "Checking…") : (fa ? "بررسی حجم و شرایط" : "Check size and readiness")}</button>
    {error && <p role="alert">{error}</p>}
    {plan?.backup_coverage && <p><strong>{coverageLabel(plan.backup_coverage)}</strong></p>}
    {job?.status === "succeeded" && job.result?.verified && job.result.backup_coverage && <p>{coverageLabel(job.result.backup_coverage)}</p>}
    {plan && <><p>{fa ? `${plan.files} فایل؛ حجم داده ${size(plan.bytes)}؛ فضای لازم با حاشیه ایمنی ${size(plan.required_bytes)}؛ فضای خالی ${size(plan.free_bytes)}` : `${plan.files} files; data ${size(plan.bytes)}; required with allowance ${size(plan.required_bytes)}; free ${size(plan.free_bytes)}`}</p>{plan.database_size_is_estimate && <p>{fa ? "اندازه خروجی دیتابیس تخمینی است." : "Database dump size is estimated."}</p>}<p className="mono ltr">{plan.destination}</p><button type="button" className="btn btn-primary" disabled={busy || active || encrypted && (password.length < 12 || !restore && (password !== passwordConfirm || !keySaved))} onClick={() => setConfirm(true)}>{restore ? (fa ? "بازیابی در پوشه تازه" : "Stage recovery") : (fa ? "ساخت بکاپ خارجی" : "Create external backup")}</button></>}
    {id && <div role="status">{!job || job.status === "running" ? <p>{fa ? "عملیات در حال انجام است؛ هنوز موفقیت تأیید نشده." : "Work is in progress; success is not confirmed yet."}</p> : job.status === "succeeded" && job.result?.verified ? <><p>{job.result.staged_only ? (fa ? "فایل‌های بازیابی‌شده بررسی و در پوشه تازه آماده شدند؛ فعال‌سازی برنامه و دیتابیس مرحله جداگانه است." : "Recovered files are verified and staged. Application/database activation is separate.") : (fa ? "بکاپ خارجی ساخته و صحت فایل‌هایش بررسی شد." : "External backup created and file contents verified.")}</p><p className="mono ltr">{job.result.destination}</p></> : <><p>{fa ? "عملیات تأیید نشد. اصل اطلاعات حفظ شده؛ گزارش را بررسی کنید و نام تازه‌ای برای تلاش بعدی انتخاب کنید." : "Completion was not confirmed. Originals remain; review the error and use a fresh name when retrying."}</p><p>{job.error}</p></>}{(!active || Boolean(error)) && <button type="button" className="btn btn-sm" onClick={clearTrackedJob}>{fa ? "پاک‌کردن وضعیت" : "Dismiss status"}</button>}</div>}
    <DialogModal open={listing !== null} busy={busy} error={error} title={fa ? "انتخاب پوشه" : "Choose folder"} closeLabel={fa ? "بستن" : "Close"} onClose={() => { if (!busy) setListing(null); }} footer={<button type="button" className="btn btn-primary" disabled={busy || !listing?.path} onClick={() => { if (listing) { if (choosing === "source") setSource(listing.path); else setParent(listing.path); } setPlan(null); setListing(null); }}>{fa ? "انتخاب این پوشه" : "Use this folder"}</button>}>
      <div className="folder-picker"><select className="select" aria-label={fa ? "فضای ذخیره‌سازی" : "Storage location"} value="" disabled={busy} onChange={e => { if (e.target.value) void browse(e.target.value); }}><option value="">{fa ? "انتخاب فضا" : "Choose location"}</option>{listing?.roots.map(root => <option key={root} value={root}>{root}</option>)}</select><p className="mono ltr">{listing?.path}</p><button type="button" className="btn" disabled={busy || !listing?.parent} onClick={() => listing?.parent && void browse(listing.parent)}>{fa ? "پوشه بالاتر" : "Parent folder"}</button><ul>{listing?.items.filter(item => item.directory).map(item => <li key={item.path}><button type="button" className="btn btn-sm" disabled={busy} onClick={() => void browse(item.path)}>{item.name}</button></li>)}</ul>{listing?.has_more && <button type="button" className="btn" disabled={busy} onClick={() => listing && void browse(listing.path, choosing, listing.next_cursor)}>{fa ? "۲۰۰ مورد بعدی" : "Next 200 entries"}</button>}{listing?.page_cursor && <button type="button" className="btn" disabled={busy} onClick={() => listing && void browse(listing.path)}>{fa ? "صفحه اول / تازه‌سازی" : "First page / refresh"}</button>}</div>
    </DialogModal>
    <ConfirmModal open={confirm} danger={false} requireSecondStep title={restore ? (fa ? "تأیید بازیابی جداگانه" : "Confirm staged recovery") : (fa ? "تأیید بکاپ خارجی" : "Confirm external backup")} message={restore ? (fa ? "فایل‌ها در پوشه تازه بازیابی می‌شوند و اطلاعات فعلی تغییر نمی‌کنند." : "Files are recovered into a fresh folder; current live data is retained.") : encrypted ? (fa ? "بکاپ رمزگذاری می‌شود. رمز را جدا از سرور نگه دارید؛ برنامه امکان بازیابی رمز فراموش‌شده را ندارد. سرویس‌های نویسنده خاموش بمانند." : "This backup is encrypted. Keep the passphrase outside the NAS; forgotten passphrases cannot be recovered. Keep writers stopped.") : (fa ? "این نسخه رمزگذاری نشده و شامل تنظیمات محرمانه است. اصل اطلاعات حذف نمی‌شوند. هنگام بکاپ، سرویس‌های نویسنده را روشن نکنید." : "This copy is unencrypted and includes private settings. Originals remain. Keep writers stopped during backup.")} bullets={plan ? [plan.destination] : []} confirmLabel={fa ? "شروع" : "Start"} busy={busy} onConfirm={() => void start()} onCancel={() => { if (!busy) setConfirm(false); }} />
  </section>;
}
