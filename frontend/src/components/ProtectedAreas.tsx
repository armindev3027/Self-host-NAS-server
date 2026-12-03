import { useEffect, useId, useState } from "react";
import { apiFetch } from "../api/client";
import { useI18n } from "../i18n";
import { ConfirmModal } from "./ConfirmModal";
import { DialogModal } from "./DialogModal";

interface Area { id: string; label: string; path: string; identity_confirmed: boolean }
interface FolderList { roots: string[]; path: string; parent: string | null; items: { name: string; path: string; directory: boolean }[]; has_more: boolean; next_cursor?: string; page_cursor?: string }

export function ProtectedAreas({ owner, onChanged }: { owner: boolean; onChanged?: () => void }) {
  const { lang } = useI18n();
  const fa = lang === "fa";
  const inputId = useId();
  const [areas, setAreas] = useState<Area[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [browser, setBrowser] = useState<FolderList | null>(null);
  const [selected, setSelected] = useState("");
  const [label, setLabel] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [remove, setRemove] = useState<Area | null>(null);

  const load = async () => {
    try { setAreas((await apiFetch<{ items: Area[] }>("/api/storage/protected")).items); setLoaded(true); }
    catch (e) { setError(e instanceof Error ? e.message : "Protection status unavailable"); }
  };
  useEffect(() => { void load(); }, []);

  const browse = async (path = "", cursor = "") => {
    setBusy(true); setError("");
    try {
      const value = await apiFetch<FolderList>(`/api/storage/folders?path=${encodeURIComponent(path)}&cursor=${encodeURIComponent(cursor)}`);
      setBrowser(value); setSelected(value.path); setLabel(value.path.split("/").filter(Boolean).pop() || "");
    } catch (e) { setError(e instanceof Error ? e.message : "Folder unavailable"); }
    finally { setBusy(false); }
  };

  const protect = async () => {
    setBusy(true); setError("");
    try {
      await apiFetch("/api/storage/protected", { method: "POST", body: JSON.stringify({ label: label.trim(), path: selected }) });
      setBrowser(null); await load(); onChanged?.();
    } catch (e) { setError(e instanceof Error ? e.message : "Protection could not be saved"); }
    finally { setBusy(false); }
  };

  const unprotect = async () => {
    if (!remove) return;
    setBusy(true); setError("");
    try {
      await apiFetch(`/api/storage/protected/${encodeURIComponent(remove.id)}`, { method: "DELETE", body: JSON.stringify({ confirmed: true, path: remove.path }) });
      setRemove(null); await load(); onChanged?.();
    } catch (e) { setError(e instanceof Error ? e.message : "Protection could not be removed"); }
    finally { setBusy(false); }
  };

  return <section className="card">
    <h2 className="card-title">{fa ? "اطلاعات قبلی که باید حفظ شوند" : "Previous data to preserve"}</h2>
    <p className="field-hint">{fa ? "این محدوده‌ها از نوشتن، جابه‌جایی و اشتراک‌گذاری توسط هاب خارج می‌شوند. فایل‌ها جابه‌جا نمی‌شوند و مجوزهای سیستم‌عامل تغییر نمی‌کنند." : "These areas are excluded from Hub writes, migration, and sharing. Files are not moved and OS permissions are unchanged."}</p>
    {error && <p role="alert">{error}</p>}
    {!loaded && !error && <p role="status">{fa ? "در حال دریافت وضعیت حفاظت…" : "Loading protection status…"}</p>}
    {loaded && !areas.length && <p>{fa ? "هنوز محدوده‌ای انتخاب نشده است." : "No areas selected yet."}</p>}
    <ul>{areas.map(area => <li key={area.id}>
      <strong>{area.label}</strong> — {area.identity_confirmed ? (fa ? "شناسه تأیید شد" : "Identity confirmed") : (fa ? "نیازمند بررسی اتصال یا مسیر" : "Connection or path needs review")}
      <div className="mono ltr" style={{ overflowWrap: "anywhere" }}>{area.path}</div>
      {owner && <button type="button" className="btn btn-sm" disabled={busy} onClick={() => { setError(""); setRemove(area); }}>{fa ? "برداشتن حفاظت" : "Remove protection"}</button>}
    </li>)}</ul>
    {owner && <button type="button" className="btn" disabled={busy || !loaded} onClick={() => void browse()}>{fa ? "انتخاب فایل یا پوشه برای حفظ‌کردن" : "Choose data to preserve"}</button>}
    {error && <button type="button" className="btn btn-sm" onClick={() => void load()}>{fa ? "دریافت دوباره وضعیت" : "Reload status"}</button>}
    {!owner && <p className="field-hint">{fa ? "انتخاب و تغییر این محدوده‌ها با مالک اصلی است." : "Only the owner can change these areas."}</p>}
    <DialogModal open={browser !== null} title={fa ? "انتخاب اطلاعات قبلی" : "Choose previous data"} closeLabel={fa ? "بستن" : "Close"} busy={busy} error={error}
      onClose={() => { if (!busy) setBrowser(null); }} footer={<button type="button" className="btn btn-primary" disabled={busy || !selected || !label.trim()} onClick={() => void protect()}>{busy ? (fa ? "در حال بررسی…" : "Checking…") : (fa ? "حفظ این محدوده" : "Protect this area")}</button>}>
      <div className="folder-picker">
      <label htmlFor={`${inputId}-root`}>{fa ? "فضای ذخیره‌سازی" : "Storage location"}</label>
      <select id={`${inputId}-root`} className="input" value="" disabled={busy} onChange={e => { if (e.target.value) void browse(e.target.value); }}>
        <option value="">{fa ? "یک فضا انتخاب کنید" : "Choose a location"}</option>
        {browser?.roots.map(root => <option key={root} value={root}>{root}</option>)}
      </select>
      {browser?.path && <>
        <p className="mono ltr" style={{ overflowWrap: "anywhere" }}>{browser.path}</p>
        <button type="button" className="btn btn-sm" disabled={busy || !browser.parent} onClick={() => browser.parent && void browse(browser.parent)}>{fa ? "پوشه بالاتر" : "Parent folder"}</button>
        <ul>{browser.items.map(item => <li key={item.path}><button type="button" className="btn btn-sm" disabled={busy} onClick={() => item.directory ? void browse(item.path) : (setSelected(item.path), setLabel(item.name))}>{item.directory ? "📁 " : "📄 "}{item.name}</button></li>)}</ul>
        {browser?.has_more && <button type="button" className="btn" disabled={busy} onClick={() => browser && void browse(browser.path, browser.next_cursor)}>{fa ? "۲۰۰ مورد بعدی" : "Next 200 entries"}</button>}{browser?.page_cursor && <button type="button" className="btn" disabled={busy} onClick={() => browser && void browse(browser.path)}>{fa ? "صفحه اول / تازه‌سازی" : "First page / refresh"}</button>}
      </>}
      {!!selected && <>
        <p>{fa ? "انتخاب فعلی:" : "Selected:"} <span className="mono ltr" style={{ overflowWrap: "anywhere" }}>{selected}</span></p>
        <label htmlFor={`${inputId}-label`}>{fa ? "نام قابل تشخیص" : "A recognizable name"}</label>
        <input id={`${inputId}-label`} className="input" maxLength={64} value={label} disabled={busy} onChange={e => setLabel(e.target.value)} />
      </>}
      </div>
    </DialogModal>
    <ConfirmModal open={remove !== null} danger={false} requireSecondStep busy={busy} error={error}
      title={fa ? "برداشتن حفاظت این محدوده" : "Remove protection from this area"}
      message={fa ? "فایل‌ها پاک یا جابه‌جا نمی‌شوند. پس از برداشتن حفاظت، برنامه می‌تواند در صورت انتخاب این مسیر از آن استفاده کند." : "Files will not be deleted or moved. After removing protection, the Hub can use this path if you assign it."}
      bullets={remove ? [remove.label, remove.path] : []} confirmLabel={fa ? "برداشتن حفاظت" : "Remove protection"}
      secondStepLabel={fa ? "می‌دانم محدودیت حفاظت این محدوده برداشته می‌شود" : "I understand this area's protection will be removed"}
      onConfirm={() => void unprotect()} onCancel={() => { if (!busy) setRemove(null); }} />
  </section>;
}
