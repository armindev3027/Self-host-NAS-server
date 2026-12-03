import { ArchiveRestore, BookOpen, Download, HardDrive, Play, RefreshCw, Settings2, ShieldCheck, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { apiFetch } from "../api/client";
import type { ArchiveFileItem, BackupSummary } from "../api/types";
import { ConfirmModal } from "../components/ConfirmModal";
import { DialogModal } from "../components/DialogModal";
import { ManagementHeader, ManagementNotice, ManagementSection } from "../components/ManagementLayout";
import { PageSkeleton } from "../components/Skeleton";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";
import { ExternalBackup } from "../components/ExternalBackup";

export function BackupsPage({ onNotify, owner = false }: { onNotify: (msg: string) => void; owner?: boolean }) {
  const { lang, t } = useI18n();
  const fa = lang === "fa";
  const [data, setData] = useState<BackupSummary | null>(null);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionPending, setActionPending] = useState(false);
  const [mode, setMode] = useState<"5x" | "1x">("5x");
  const [timesStr, setTimesStr] = useState("02:00, 07:00, 12:00, 17:00, 22:00");
  const [singleTime, setSingleTime] = useState("02:00");
  const [readmeOpen, setReadmeOpen] = useState(false);
  const [readmeText, setReadmeText] = useState("");
  const [pruneConfirmOpen, setPruneConfirmOpen] = useState(false);
  const [pruning, setPruning] = useState(false);
  const [pruneError, setPruneError] = useState("");
  const [archiveOpen, setArchiveOpen] = useState(false);
  const [selectedDay, setSelectedDay] = useState<{ category: string; date: string } | null>(null);
  const [archiveItems, setArchiveItems] = useState<ArchiveFileItem[]>([]);
  const [loadingArchive, setLoadingArchive] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const [archiveError, setArchiveError] = useState("");
  const [restoreStatus, setRestoreStatus] = useState("");
  const archiveRequest = useRef(0);
  const summaryRequest = useRef<AbortController | null>(null);
  const scheduleDirtyRef = useRef(false);

  const load = () => {
    if (summaryRequest.current) return;
    const controller = new AbortController();
    summaryRequest.current = controller;
    apiFetch<BackupSummary>("/api/backups/summary", {
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]),
    })
      .then((d) => {
        if (controller.signal.aborted) return;
        if (typeof d?.enabled !== "boolean") {
          throw new Error(fa ? "پاسخ وضعیت بکاپ قابل خواندن نیست." : "The backup status response could not be read.");
        }
        setLoadError("");
        setData(d);
        if (d.timer && !scheduleDirtyRef.current) {
          setMode(d.timer.mode);
          if (Array.isArray(d.timer.times)) setTimesStr(d.timer.times.join(", "));
          setSingleTime(d.timer.single_time);
        }
      })
      .catch((e: unknown) => {
        if (controller.signal.aborted) return;
        setLoadError(e instanceof DOMException && e.name === "TimeoutError"
          ? (fa ? "دریافت وضعیت بیش از حد طول کشید." : "The status request timed out.")
          : e instanceof Error ? e.message : (fa ? "وضعیت بکاپ در دسترس نیست." : "Backup status unavailable."));
      })
      .finally(() => {
        if (summaryRequest.current === controller) summaryRequest.current = null;
      });
  };

  useEffect(() => {
    load();
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        load();
      }
    }, 8000);
    return () => {
      window.clearInterval(id);
      summaryRequest.current?.abort();
      summaryRequest.current = null;
    };
  }, []);

  const postAction = async (url: string, body?: unknown, reportError = setActionError): Promise<boolean> => {
    if (actionPending) return false;
    setActionPending(true);
    setActionError("");
    try {
      const r = await apiFetch<{ message: string }>(url, {
        method: "POST",
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
      const feedback: Record<string, string> = {
        "/api/backups/run-now": fa ? "درخواست بکاپ ثبت شد. نتیجه در گزارش عملیات می‌آید." : "Backup requested. Follow the outcome in the activity log.",
        "/api/backups/verify": fa ? "درخواست بررسی ثبت شد." : "Verification requested.",
        "/api/backups/schedule": fa ? "زمان‌بندی ذخیره شد." : "Schedule saved.",
        "/api/backups/local-snapshot": fa ? "نسخهٔ محلی ساخته شد." : "Local snapshot created.",
      };
      onNotify(feedback[url] ?? r.message);
      load();
      return true;
    } catch (e) {
      reportError(e instanceof Error ? e.message : (lang === "fa" ? "عملیات ناموفق بود." : "Operation failed."));
      return false;
    } finally {
      setActionPending(false);
    }
  };

  const openReadme = async () => {
    setReadmeOpen(true);
    setReadmeText(t.common.loading);
    try {
      const r = await apiFetch<{ text: string }>("/api/backups/readme");
      setReadmeText(r.text);
    } catch (e) {
      setReadmeText(e instanceof Error ? e.message : "Not found");
    }
  };

  const openDayArchive = async (category: string, date: string) => {
    const request = ++archiveRequest.current;
    setSelectedDay({ category, date });
    setArchiveError("");
    setRestoreStatus("");
    setArchiveItems([]);
    setArchiveOpen(true);
    setLoadingArchive(true);
    try {
      const r = await apiFetch<{ items: ArchiveFileItem[] }>(
        `/api/backups/archive-items?category=${encodeURIComponent(category)}&date=${encodeURIComponent(date)}`,
      );
      if (request === archiveRequest.current) setArchiveItems(r.items);
    } catch (e) {
      if (request === archiveRequest.current) setArchiveError(e instanceof Error ? e.message : "Failed to inspect archive");
    } finally {
      if (request === archiveRequest.current) setLoadingArchive(false);
    }
  };

  const restoreFile = async (relPath: string) => {
    if (!selectedDay || restoring) return;
    setRestoring(true);
    setArchiveError("");
    setRestoreStatus("");
    try {
      const r = await apiFetch<{ message: string }>("/api/backups/restore-archive", {
        method: "POST",
        body: JSON.stringify({
          category: selectedDay.category,
          date: selectedDay.date,
          rel_path: relPath,
          mode: "restored_folder",
        }),
      });
      setRestoreStatus(r.message);
    } catch (e) {
      setArchiveError(e instanceof Error ? e.message : (lang === "fa" ? "بازیابی ناموفق بود." : "Restore failed."));
    } finally {
      setRestoring(false);
    }
  };

  const title = fa ? "بکاپ و بازیابی" : "Backup and recovery";
  if (!data) return <div className="management-page">
    <ManagementHeader title={title} icon={HardDrive} />
    {loadError ? <ManagementNotice tone="error" title={fa ? "وضعیت بکاپ در دسترس نیست" : "Backup status unavailable"}
      message={loadError} action={<button type="button" className="btn" onClick={load}>{t.common.refresh}</button>} />
      : <><p className="field-hint" role="status">{t.common.loading}</p><PageSkeleton cards={2} rows={4} /></>}
  </div>;
  const scheduled = Boolean(data.timer?.enabled && data.timer.active);
  const running = Boolean(data.timer?.running_now || data.last_operation?.status === "running");
  const lastSuccess = typeof data.last_success_at === "number" && Number.isFinite(data.last_success_at) && data.last_success_at > 0
    ? new Date(data.last_success_at * 1000) : null;
  const sourceNames: Record<string, string> = {
    immich: fa ? "عکس‌های Immich" : "Immich photos",
    clouddata: fa ? "فایل‌های ابری" : "Cloud files",
    appdata: fa ? "داده‌های برنامه‌ها" : "Application data",
    pc_data: fa ? "فایل‌های کامپیوتر" : "PC files",
  };
  const header = <ManagementHeader title={title} icon={HardDrive}
    description={fa ? "وضعیت نسخه‌های پشتیبان و روش‌های بازیابی" : "Backup status and recovery options"}
    actions={<>
      {owner && <button type="button" className="btn btn-primary" disabled={actionPending || running}
        onClick={() => void postAction(data.enabled ? "/api/backups/run-now" : "/api/backups/local-snapshot")}>
        <Play size={16} aria-hidden="true" />
        {actionPending ? t.common.loading : data.enabled ? (fa ? "اجرای بکاپ" : "Run backup") : (fa ? "بکاپ محلی" : "Local snapshot")}
      </button>}
      <button type="button" className="btn" onClick={load}><RefreshCw size={16} aria-hidden="true" />{t.common.refresh}</button>
    </>} />;
  const notices = <>
    {loadError && <ManagementNotice title={fa ? "وضعیت بکاپ به‌روز نشد" : "Could not refresh backups"}
      message={fa ? "آخرین اطلاعات دریافت‌شده نمایش داده می‌شود." : "Showing the last available information."} detail={loadError} />}
    {actionError && <ManagementNotice tone="error" title={fa ? "درخواست بکاپ نیاز به بررسی دارد" : "Backup request needs attention"}
      detail={actionError} />}
    {!owner && <p className="field-hint">{fa ? "اجرای بکاپ و بازیابی با حساب مالک انجام می‌شود." : "Only the owner can run backups and restore files."}</p>}
  </>;
  const external = owner && <ManagementSection title={fa ? "بکاپ و بازیابی با دیسک خارجی" : "External backup and recovery"} icon={HardDrive}>
    <ExternalBackup owner={owner} />
  </ManagementSection>;
  const summary = <section className="card">
    <div className="card-header">
      <h2 className="card-title">{fa ? "بکاپ خودکار" : "Automatic backup"}</h2>
      <StatusBadge kind={running ? "info" : scheduled ? "ok" : "warn"} label={running ? t.overview.backupRunning : scheduled ? t.common.enabled : t.common.disabled} />
    </div>
    {!data.enabled ? <p className="field-hint">{fa ? "مقصد بکاپ خودکار تنظیم نشده است." : "No automatic backup destination is configured."}</p> : <>
      {!scheduled && <p className="field-hint">{fa ? "زمان‌بندی فعال نیست. اتصال دیسک و زمان‌بندی را بررسی کنید." : "The schedule is inactive. Check the drive connection and schedule."}</p>}
      <dl className="management-facts">
        <div><dt>{fa ? "آخرین بکاپ موفق" : "Last successful backup"}</dt><dd>{lastSuccess && Number.isFinite(lastSuccess.getTime())
          ? <time dateTime={lastSuccess.toISOString()}>{lastSuccess.toLocaleString(fa ? "fa-IR" : "en", { dateStyle: "medium", timeStyle: "short" })}</time>
          : t.overview.noRecord}</dd></div>
        {scheduled && data.timer?.next_run && <div><dt>{fa ? "اجرای بعدی" : "Next backup"}</dt><dd><bdi>{data.timer.next_run}</bdi></dd></div>}
      </dl>
    </>}
  </section>;
  if (!data.enabled) {
    return (
      <div className="management-page">
        {header}
        {notices}
        {summary}
        {external}
        {(Boolean(data.db_dumps?.length) || Boolean(data.sys_tarballs?.length)) && (
          <section className="card">
            <h2 className="card-title">{t.backups.downloadsTitle}</h2>
            <div className="management-grid">
              {data.db_dumps?.slice(0, 4).map((f) => (
                <div key={f.name} className="vol-item" style={{ flexWrap: "nowrap" }}>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div className="mono ltr" style={{ fontSize: "0.78rem", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{f.name}</div>
                    <div className="stat-meta ltr">{f.size_h} · {f.mtime}</div>
                  </div>
                  {owner && (
                    <a className="btn btn-sm" style={{ flexShrink: 0 }} href={`/api/backups/download/db/${encodeURIComponent(f.name)}`} download={f.name}>
                      <Download size={13} aria-hidden="true" /> {t.backups.downloadBtn}
                    </a>
                  )}
                </div>
              ))}
              {data.sys_tarballs?.slice(0, 4).map((f) => (
                <div key={f.name} className="vol-item" style={{ flexWrap: "nowrap" }}>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div className="mono ltr" style={{ fontSize: "0.78rem", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{f.name}</div>
                    <div className="stat-meta ltr">{f.size_h} · {f.mtime}</div>
                  </div>
                  {owner && (
                    <a className="btn btn-sm" style={{ flexShrink: 0 }} href={`/api/backups/download/sys/${encodeURIComponent(f.name)}`} download={f.name}>
                      <Download size={13} aria-hidden="true" /> {t.backups.downloadBtn}
                    </a>
                  )}
                </div>
              ))}
            </div>
          </section>
        )}
      </div>
    );
  }

  const vRes = data.verify?.result;
  const verificationLabel = vRes?.status === "verified" ? (fa ? "محتوا بررسی شد" : "Contents verified")
    : vRes?.status === "metadata_matched" ? (fa ? "مشخصات فایل‌ها مطابق است" : "File metadata matched")
      : (fa ? "نیاز به بررسی" : "Needs review");

  return (
    <div className="management-page">
      {header}
      {notices}
      {summary}
      {external}

      {data.verify?.running && (
        <div className="card">
          <StatusBadge kind="info" label={t.backups.verifyRunning} />
        </div>
      )}

      {data.verify?.error && <ManagementNotice tone="error" title={fa ? "بررسی صحت کامل نشد" : "Verification failed"} detail={data.verify.error} />}

      {vRes && !data.verify?.running && !data.verify?.error && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">{t.backups.verifyResultTitle}</h2>
            <StatusBadge kind={vRes.status === "verified" ? "ok" : vRes.status === "metadata_matched" ? "info" : "warn"} label={verificationLabel} />
          </div>
          {vRes.status === "incomplete" && <p role="alert">{lang === "fa" ? "بررسی کامل نیست؛ اسنپ‌شات تنظیمات یا دیتابیس موجود نیست یا معتبر نیست." : "Verification is incomplete: the config or database snapshot is missing or invalid."}</p>}
          {vRes.status === "metadata_matched" && <p className="field-hint">{fa ? "برای بررسی محتوای فایل‌ها، بررسی کامل را اجرا کنید." : "Run a full verification to check file contents."}</p>}
          <details className="technical-detail">
            <summary>{fa ? "زمان بررسی و اختلاف‌ها" : "Check time and differences"}</summary>
            <p><bdi>{String(vRes.checked_at ?? "—")}</bdi></p>
            <p>Immich {String(vRes.immich_diff_count ?? 0)} · Cloud {String(vRes.cloud_diff_count ?? 0)} · {fa ? "سایر" : "Other"} {String(vRes.additional_diff_count ?? 0)}</p>
          </details>
        </div>
      )}

      <section className="card">
        <h2 className="card-title">{fa ? "داده‌های بکاپ آینه‌ای" : "Mirrored data"}</h2>
        {!data.pairs?.length && <p className="overview-empty">{fa ? "هنوز داده‌ای برای بکاپ آینه‌ای ثبت نشده است." : "No datasets are configured for mirroring."}</p>}
        <div className="management-grid">
          {data.pairs?.map(pair => (
            <article key={pair.key} className="drive-box management-tile">
              <div className="card-header">
                <h3><bdi>{sourceNames[pair.key] ?? pair.key}</bdi></h3>
                <StatusBadge kind={pair.synced ? "ok" : "warn"} label={pair.synced ? t.backups.synced : t.backups.diff} />
              </div>
              <dl className="management-facts">
                <div><dt>{t.backups.colSource}</dt><dd><bdi>{pair.src.human}</bdi> · {pair.src.files}</dd></div>
                <div><dt>{t.backups.colMirror}</dt><dd><bdi>{pair.dst.human}</bdi> · {pair.dst.files}</dd></div>
              </dl>
            </article>
          ))}
        </div>
      </section>
      <ManagementSection title={fa ? "بازیابی فایل‌های حذف‌شده" : "Recover deleted files"} icon={ArchiveRestore}>
        <div className="management-actions">
          <button type="button" className="btn" onClick={openReadme}>
            <BookOpen size={16} aria-hidden="true" />{t.backups.restoreGuide}
          </button>
          {owner && (
            <button type="button" className="btn btn-danger" onClick={() => setPruneConfirmOpen(true)}>
              <Trash2 size={16} aria-hidden="true" />{t.backups.pruneBtn}
            </button>
          )}
        </div>
        <div style={{ display: "flex", alignItems: "baseline", gap: "0.75rem", flexWrap: "wrap" }}>
          <div className="stat-val num"><span className="ltr">{data.deleted_total?.human ?? "0 B"}</span></div>
          <div className="stat-meta num"><span className="ltr">{data.deleted_total?.files ?? 0}</span> · {t.backups.filesRetained}</div>
          <div className="stat-meta num">
            {t.backups.dbDumps}: {data.db_dumps?.length ?? 0} · {t.backups.sysArchives}: {data.sys_tarballs?.length ?? 0}
          </div>
        </div>
        {Boolean(data.deleted_archive?.length) && (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(195px, 1fr))", gap: "0.45rem", marginBlockStart: "0.25rem" }}>
            {data.deleted_archive!.slice(0, 6).map((day) => (
              <button
                key={`${day.category}-${day.date}`}
                type="button"
                className="btn btn-sm"
                style={{ justifyContent: "space-between", paddingInline: "0.65rem" }}
                onClick={() => openDayArchive(day.category, day.date)}
              >
                <ArchiveRestore size={13} aria-hidden="true" style={{ flexShrink: 0 }} />
                <span className="ltr" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {day.category} · {day.date} ({day.files})
                </span>
              </button>
            ))}
          </div>
        )}
      </ManagementSection>

      <ManagementSection title={fa ? "زمان‌بندی و بررسی صحت" : "Schedule and verification"} icon={Settings2}>
        {owner && (
          <div className="management-actions">
            <button type="button" className="btn" disabled={actionPending || data.verify?.running} onClick={() => postAction("/api/backups/verify", { deep: false })}>
              <ShieldCheck size={14} aria-hidden="true" /> {t.backups.fastVerify}
            </button>
            <button type="button" className="btn" disabled={actionPending || data.verify?.running} onClick={() => postAction("/api/backups/verify", { deep: true })}>
              {t.backups.deepVerify}
            </button>
          </div>
        )}

        <div className="card-grid">
          <section className="card" style={{ boxShadow: "none" }}>
            <div className="card-header">
              <h2 className="card-title">{t.backups.schedule}</h2>
              <StatusBadge kind={data.timer?.enabled && data.timer.active ? "ok" : "warn"} label={data.timer?.enabled && data.timer.active ? t.common.enabled : t.common.disabled} />
            </div>
            <div className="segmented">
              <button type="button" disabled={!owner} aria-pressed={mode === "5x"} onClick={() => { scheduleDirtyRef.current = true; setMode("5x"); }}>{t.backups.mode5x}</button>
              <button type="button" disabled={!owner} aria-pressed={mode === "1x"} onClick={() => { scheduleDirtyRef.current = true; setMode("1x"); }}>{t.backups.mode1x}</button>
            </div>
            {mode === "5x" ? (
              <div className="field">
                <label htmlFor="bk-times">{t.backups.timesListLabel}</label>
                <input id="bk-times" dir="ltr" className="input mono" disabled={!owner} value={timesStr} onChange={(e) => { scheduleDirtyRef.current = true; setTimesStr(e.target.value); }} />
              </div>
            ) : (
              <div className="field">
                <label htmlFor="bk-single">{t.backups.singleTimeLabel}</label>
                <input id="bk-single" dir="ltr" className="input mono" disabled={!owner} value={singleTime} onChange={(e) => { scheduleDirtyRef.current = true; setSingleTime(e.target.value); }} />
              </div>
            )}
            {owner && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={actionPending}
                style={{ alignSelf: "flex-start" }}
                onClick={async () => {
                  const ok = await postAction("/api/backups/schedule", {
                    enabled: true,
                    mode,
                    times: timesStr.split(",").map((s) => s.trim()).filter(Boolean),
                    single_time: singleTime,
                  });
                  if (ok) scheduleDirtyRef.current = false;
                }}
              >
                {t.common.save}
              </button>
            )}
          </section>

          {Boolean(data.custom_watch_dirs?.length) && (
            <section className="card" style={{ boxShadow: "none" }}>
              <h2 className="card-title">{t.backups.watchDirs}</h2>
              <div style={{ display: "flex", flexDirection: "column", gap: "0.6rem" }}>
                {data.custom_watch_dirs?.map((w) => (
                  <div key={w.name} style={{ display: "flex", flexDirection: "column", gap: "0.2rem" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: "0.4rem" }}>
                      <strong>{w.name}</strong>
                      {w.backup_to_mirror && <StatusBadge kind="ok" label={t.shares.mirroredBadge} />}
                    </div>
                    <span className="num stat-meta"><span className="ltr">{w.human} ({w.files})</span></span>
                    <span className="mono stat-meta ltr" style={{ display: "block", overflowWrap: "anywhere", whiteSpace: "normal" }}>{w.path}</span>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>

        {(Boolean(data.db_dumps?.length) || Boolean(data.sys_tarballs?.length)) && (
          <section className="card" style={{ boxShadow: "none" }}>
            <h2 className="card-title">{t.backups.downloadsTitle}</h2>
            <div className="management-grid">
              {data.db_dumps?.slice(0, 4).map((f) => (
                <div key={f.name} className="vol-item" style={{ flexWrap: "nowrap" }}>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div className="mono ltr" style={{ fontSize: "0.78rem", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{f.name}</div>
                    <div className="stat-meta ltr">{f.size_h} · {f.mtime}</div>
                  </div>
                  {owner && (
                    <a className="btn btn-sm" style={{ flexShrink: 0 }} href={`/api/backups/download/db/${encodeURIComponent(f.name)}`} download={f.name}>
                      <Download size={13} aria-hidden="true" /> {t.backups.downloadBtn}
                    </a>
                  )}
                </div>
              ))}
              {data.sys_tarballs?.slice(0, 4).map((f) => (
                <div key={f.name} className="vol-item" style={{ flexWrap: "nowrap" }}>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div className="mono ltr" style={{ fontSize: "0.78rem", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{f.name}</div>
                    <div className="stat-meta ltr">{f.size_h} · {f.mtime}</div>
                  </div>
                  {owner && (
                    <a className="btn btn-sm" style={{ flexShrink: 0 }} href={`/api/backups/download/sys/${encodeURIComponent(f.name)}`} download={f.name}>
                      <Download size={13} aria-hidden="true" /> {t.backups.downloadBtn}
                    </a>
                  )}
                </div>
              ))}
            </div>
          </section>
        )}

        <section className="card" style={{ boxShadow: "none" }}>
          <h2 className="card-title">{t.backups.mirrorLog}</h2>
          <pre className="log-box">{data.logs?.length ? data.logs.join("\n") : "(empty)"}</pre>
        </section>
      </ManagementSection>

      <DialogModal
        open={readmeOpen}
        size="lg"
        icon={<BookOpen size={18} />}
        title={t.backups.restoreGuide}
        dismissOnBackdrop
        onClose={() => setReadmeOpen(false)}
        closeLabel={t.common.close}
        footer={
          <button type="button" className="btn btn-primary" onClick={() => setReadmeOpen(false)}>
            {t.common.close}
          </button>
        }
      >
        <pre className="log-box">{readmeText}</pre>
      </DialogModal>

      <DialogModal
        open={archiveOpen}
        size="lg"
        icon={<ArchiveRestore size={18} />}
        title={`${t.backups.archiveBrowserTitle}: ${selectedDay ? `${selectedDay.category} (${selectedDay.date})` : ""}`}
        busy={restoring}
        error={archiveError}
        onClose={() => setArchiveOpen(false)}
        closeLabel={t.common.close}
        footer={
          <>
            <p className="dialog-status" role="status">{restoring ? t.common.loading : restoreStatus}</p>
            <button type="button" className="btn" disabled={restoring} onClick={() => setArchiveOpen(false)}>
              {t.common.close}
            </button>
          </>
        }
      >
        <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
          <p className="field-hint">{t.backups.restoredFolderNote}</p>
          {loadingArchive ? (
            <div className="stat-meta">{t.common.loading}</div>
          ) : archiveItems.length === 0 ? (
            !archiveError && <div className="stat-meta">{t.backups.archiveEmpty}</div>
          ) : (
            <div className="vol-list">
              {archiveItems.map((item) => (
                <div key={item.rel_path} className="vol-item">
                  <div style={{ minWidth: 0, flex: "1 1 240px" }}>
                    <div className="mono ltr" style={{ fontSize: "0.78rem", overflow: "hidden", textOverflow: "ellipsis" }}>{item.rel_path}</div>
                    <div className="stat-meta ltr">{item.size_h} · {item.mtime}</div>
                  </div>
                  {owner && (
                    <button type="button" className="btn btn-sm btn-primary" disabled={restoring} onClick={() => restoreFile(item.rel_path)}>
                      <ArchiveRestore size={13} aria-hidden="true" /> {t.backups.restoreFileBtn}
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </DialogModal>

      <ConfirmModal
        open={pruneConfirmOpen}
        title={t.backups.pruneConfirmTitle}
        message={`${t.backups.pruneConfirmMsg} (${lang === "fa" ? "حجم کل سطل:" : "Current bin:"} ${data.deleted_total?.human ?? "0 B"})`}
        confirmLabel={t.backups.pruneBtn}
        busy={pruning}
        error={pruneError}
        onCancel={() => {
          setPruneConfirmOpen(false);
          setPruneError("");
        }}
        onConfirm={async () => {
          if (pruning) return;
          setPruning(true);
          setPruneError("");
          try {
            if (await postAction("/api/backups/prune-deleted", undefined, setPruneError)) setPruneConfirmOpen(false);
          } finally {
            setPruning(false);
          }
        }}
      />
    </div>
  );
}
