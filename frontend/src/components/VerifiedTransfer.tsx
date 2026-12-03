import { useEffect, useState } from "react";
import { apiFetch, ApiError } from "../api/client";
import { useI18n } from "../i18n";
import { ConfirmModal } from "./ConfirmModal";
import { DialogModal } from "./DialogModal";

interface Listing { roots: string[]; path: string; parent: string | null; items: { name: string; path: string; directory: boolean }[]; has_more: boolean; next_cursor?: string; page_cursor?: string }
interface Proposal { version: string; source: string; destination: string; bytes: number; files: number; folders: number; free_bytes: number; required_bytes: number }
interface Job { status: "running" | "succeeded" | "failed" | "interrupted"; phase: string; error: string | null; result: { verified?: boolean; destination?: string; files?: number; report_path?: string } | null }

const savedJob = "selfhost-nas.personal-copy";
const phases: Record<string, [string, string]> = {
  inspecting_transfer: ["بررسی دوباره مبدأ و مقصد", "Rechecking source and destination"],
  copying_files: ["کپی فایل‌ها", "Copying files"],
  verifying_file_contents: ["مقایسه محتوای فایل‌ها", "Comparing file contents"],
  saving_transfer_report: ["ثبت گزارش بررسی", "Saving verification report"],
};

export function VerifiedTransfer({ owner }: { owner: boolean }) {
  const { lang } = useI18n();
  const fa = lang === "fa";
  const [source, setSource] = useState("");
  const [parent, setParent] = useState("");
  const [name, setName] = useState("Imported-files");
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [browser, setBrowser] = useState<Listing | null>(null);
  const [choosing, setChoosing] = useState<"source" | "destination">("source");
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [jobId, setJobId] = useState(() => { try { return localStorage.getItem(savedJob) || ""; } catch { return ""; } });
  const [job, setJob] = useState<Job | null>(null);
  const active = Boolean(jobId && (!job || job.status === "running"));

  const clearTrackedJob = () => {
    try { localStorage.removeItem(savedJob); } catch { /* ignore */ }
    setJobId("");
    setJob(null);
    setError("");
  };

  useEffect(() => {
    if (!jobId || !owner || (job && job.status !== "running")) return;
    const controller = new AbortController();
    const poll = async () => {
      try {
        const value = await apiFetch<Job>(`/api/operations/${encodeURIComponent(jobId)}`, { signal: controller.signal });
        if (!controller.signal.aborted) {
          setJob(value);
          setError("");
          if (value.status !== "running") {
            try { localStorage.removeItem(savedJob); } catch { /* ignore */ }
          }
        }
      } catch (e) {
        if (!controller.signal.aborted) {
          if (e instanceof ApiError && e.status === 404) {
            clearTrackedJob();
            return;
          }
          setError(e instanceof Error ? e.message : "Copy status unavailable");
        }
      }
    };
    void poll();
    const timer = window.setInterval(() => { void poll(); }, 3000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [jobId, owner, job?.status]);

  const browse = async (path = "", role = choosing, cursor = "") => {
    setBusy(true); setError(""); setChoosing(role);
    try { const value = await apiFetch<Listing>(`/api/storage/folders?path=${encodeURIComponent(path)}&cursor=${encodeURIComponent(cursor)}`); setBrowser(value); setSelected(value.path); }
    catch (e) { setError(e instanceof Error ? e.message : "Folder unavailable"); }
    finally { setBusy(false); }
  };
  const inspect = async () => {
    setBusy(true); setError(""); setProposal(null);
    try { setProposal(await apiFetch<Proposal>("/api/storage/transfer/preview", { method: "POST", body: JSON.stringify({ source, destination_parent: parent, folder_name: name }) })); }
    catch (e) { setError(e instanceof Error ? e.message : "Copy proposal unavailable"); }
    finally { setBusy(false); }
  };
  const start = async () => {
    if (!proposal) return;
    setBusy(true); setError("");
    try {
      const value = await apiFetch<{ operation_id: string }>("/api/storage/transfer/start", { method: "POST", body: JSON.stringify({ source, destination_parent: parent, folder_name: name, version: proposal.version, confirmed: true }) });
      setJob(null); setJobId(value.operation_id); setConfirm(false); setProposal(null);
      try { localStorage.setItem(savedJob, value.operation_id); } catch { /* The server still retains the result. */ }
    } catch (e) { setError(e instanceof Error ? e.message : "Copy could not start"); }
    finally { setBusy(false); }
  };
  const size = (bytes: number) => `${(bytes / 1024 ** 3).toFixed(2)} GiB`;
  if (!owner) return null;
  return <section className="card">
    <h2 className="card-title">{fa ? "کپی امن اطلاعات قبلی" : "Verified copy of previous files"}</h2>
    <p>{fa ? "فایل‌ها به یک پوشه تازه کپی و محتوای آن‌ها بررسی می‌شود. اصل فایل‌ها حذف نمی‌شوند و محل اصلی برنامه تغییر نمی‌کند. برای این کار، فایل‌ها نباید توسط برنامه یا کاربر دیگری تغییر کنند؛ Samba باید متوقف باشد." : "Files are copied to a fresh folder and their contents are verified. Originals are retained and application storage is not switched. Keep the source idle and stop Samba before copying."}</p>
    <p className="field-hint">{fa ? "این ابزار برای فایل‌های شخصی است؛ دیتابیس فعال، لینک‌ها و پارتیشن‌بندی به روش جداگانه نیاز دارند." : "This tool copies personal files. Live databases, symbolic links and partition changes need separate handling."}</p>
    {error && <p role="alert">{error}</p>}
    <div className="field"><span>{fa ? "مبدأ" : "Source"}</span><span className="mono ltr">{source || "—"}</span><button type="button" className="btn" disabled={busy || active} onClick={() => void browse("", "source")}>{fa ? "انتخاب فایل یا پوشه" : "Choose file or folder"}</button></div>
    <div className="field"><span>{fa ? "پوشه مقصد" : "Destination parent"}</span><span className="mono ltr">{parent || "—"}</span><button type="button" className="btn" disabled={busy || active} onClick={() => void browse("", "destination")}>{fa ? "انتخاب پوشه مقصد" : "Choose destination folder"}</button></div>
    <label className="field">{fa ? "نام پوشه جدید" : "New folder name"}<input className="input" value={name} maxLength={64} disabled={busy || active} onChange={e => { setName(e.target.value); setProposal(null); }} /></label>
    <button type="button" className="btn" disabled={busy || active || !source || !parent || !name.trim()} onClick={() => void inspect()}>{busy ? (fa ? "در حال بررسی…" : "Checking…") : (fa ? "بررسی حجم و مقصد" : "Inspect size and destination")}</button>
    {proposal && <div aria-live="polite">
      <p>{fa ? `${proposal.files} فایل و ${proposal.folders} پوشه؛ حجم ${size(proposal.bytes)}` : `${proposal.files} files, ${proposal.folders} folders; ${size(proposal.bytes)}`}</p>
      <p>{fa ? `فضای خالی: ${size(proposal.free_bytes)}؛ فضای لازم با حاشیه ایمنی: ${size(proposal.required_bytes)}` : `Free: ${size(proposal.free_bytes)}; required including safety allowance: ${size(proposal.required_bytes)}`}</p>
      <p className="mono ltr" style={{ overflowWrap: "anywhere" }}>{proposal.destination}</p>
      <button type="button" className="btn btn-primary" disabled={busy || active} onClick={() => setConfirm(true)}>{fa ? "شروع کپی و بررسی" : "Copy and verify"}</button>
    </div>}
    {jobId && <div role="status" aria-live="polite">
      {!job || job.status === "running" ? <p>{fa ? "کپی هنوز تأیید نشده: " : "Copy is not confirmed yet: "}{job ? phases[job.phase]?.[fa ? 0 : 1] || (fa ? "در حال بررسی وضعیت" : "Checking status") : (fa ? "دریافت وضعیت" : "Loading status")}</p> : job.status === "succeeded" && job.result?.verified ? <>
        <p>{fa ? "کپی و مقایسه محتوای فایل‌ها موفق بود. اصل فایل‌ها همچنان در مبدأ هستند." : "Copy and file content verification succeeded. Original files remain at the source."}</p>
        <p className="mono ltr">{job.result.destination}</p>
        <a className="btn btn-sm" href={`/api/storage/transfer/report/${encodeURIComponent(jobId)}`}>{fa ? "دریافت گزارش بررسی فایل‌ها" : "Download file verification report"}</a>
      </> : <><p>{fa ? "کپی تأیید نشد. اصل فایل‌ها حذف نشده‌اند؛ کپی ناقص را بررسی کنید و برای تلاش دوباره نام تازه‌ای انتخاب کنید." : "Copy was not confirmed. Originals were retained. Review the partial copy and choose a new folder name to retry."}</p><p>{job.error}</p></>}
      {(!active || Boolean(error)) && <button type="button" className="btn btn-sm" onClick={clearTrackedJob}>{fa ? "پاک‌کردن وضعیت" : "Dismiss status"}</button>}
    </div>}
    <DialogModal open={browser !== null} title={choosing === "source" ? (fa ? "انتخاب مبدأ" : "Choose source") : (fa ? "انتخاب مقصد" : "Choose destination")} closeLabel={fa ? "بستن" : "Close"} busy={busy} error={error} onClose={() => { if (!busy) setBrowser(null); }} footer={<button type="button" className="btn btn-primary" disabled={busy || !selected} onClick={() => { if (choosing === "source") setSource(selected); else setParent(selected); setProposal(null); setBrowser(null); }}>{fa ? "انتخاب این مسیر" : "Use this location"}</button>}>
      <div className="folder-picker">
      <select className="select" aria-label={fa ? "فضای ذخیره‌سازی" : "Storage location"} value="" disabled={busy} onChange={e => { if (e.target.value) void browse(e.target.value); }}><option value="">{fa ? "انتخاب فضا" : "Choose location"}</option>{browser?.roots.map(root => <option key={root} value={root}>{root}</option>)}</select>
      <p className="mono ltr">{browser?.path}</p>
      <button type="button" className="btn" disabled={busy || !browser?.parent} onClick={() => browser?.parent && void browse(browser.parent)}>{fa ? "پوشه بالاتر" : "Parent folder"}</button>
      <ul>{browser?.items.filter(item => choosing === "source" || item.directory).map(item => <li key={item.path}><button type="button" className="btn btn-sm" disabled={busy} onClick={() => item.directory ? void browse(item.path) : setSelected(item.path)}>{item.directory ? "📁 " : "📄 "}{item.name}</button></li>)}</ul>
      {browser?.has_more && <button type="button" className="btn" disabled={busy} onClick={() => browser && void browse(browser.path, choosing, browser.next_cursor)}>{fa ? "۲۰۰ مورد بعدی" : "Next 200 entries"}</button>}{browser?.page_cursor && <button type="button" className="btn" disabled={busy} onClick={() => browser && void browse(browser.path)}>{fa ? "صفحه اول / تازه‌سازی" : "First page / refresh"}</button>}
      <p className="mono ltr">{selected}</p>
      </div>
    </DialogModal>
    <ConfirmModal open={confirm} danger={false} title={fa ? "تأیید کپی اطلاعات" : "Confirm file copy"} message={fa ? "فایل‌ها فقط به مقصد زیر کپی می‌شوند. مبدأ حفظ می‌شود. هنگام کپی فایل‌ها را تغییر ندهید." : "Files will be copied to the following new folder. Originals are retained. Keep the source unchanged during copying."} bullets={proposal ? [proposal.source, proposal.destination] : []} confirmLabel={fa ? "شروع کپی" : "Start copy"} busy={busy} error={error} onConfirm={() => void start()} onCancel={() => { if (!busy) setConfirm(false); }} />
  </section>;
}
