import { ArchiveRestore, BookOpen, Download, Play, RefreshCw, ShieldCheck, Trash2 } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { apiFetch } from "../api/client";
import type { ArchiveFileItem, BackupSummary } from "../api/types";
import { ConfirmModal } from "../components/ConfirmModal";
import { DialogModal } from "../components/DialogModal";
import { ProDisclosure } from "../components/ProDisclosure";
import { PageSkeleton } from "../components/Skeleton";
import { SquircleIcon } from "../components/SquircleIcon";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";
import { ExternalBackup } from "../components/ExternalBackup";

export function BackupsPage({ onNotify, owner = false }: { onNotify: (msg: string) => void; owner?: boolean }) {
  const { lang, t } = useI18n();
  const [data, setData] = useState<BackupSummary | null>(null);
  const [loadError, setLoadError] = useState("");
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
  const scheduleDirtyRef = useRef(false);
  const capId = useId();

  const load = () => {
    apiFetch<BackupSummary>("/api/backups/summary")
      .then((d) => {
        setLoadError("");
        setData(d);
        if (d.timer && !scheduleDirtyRef.current) {
          setMode(d.timer.mode);
          setTimesStr(d.timer.times.join(", "));
          setSingleTime(d.timer.single_time);
        }
      })
      .catch((e) => setLoadError(e instanceof Error ? e.message : "Backup status unavailable"));
  };

  useEffect(() => {
    load();
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        load();
      }
    }, 8000);
    return () => window.clearInterval(id);
  }, []);

  const postAction = async (url: string, body?: unknown, reportError = onNotify): Promise<boolean> => {
    try {
      const r = await apiFetch<{ message: string }>(url, {
        method: "POST",
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
      onNotify(r.message);
      load();
      return true;
    } catch (e) {
      reportError(e instanceof Error ? e.message : (lang === "fa" ? "عملیات ناموفق بود." : "Operation failed."));
      return false;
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

  if (!data) return loadError ? <div role="alert" className="card">{loadError} <button type="button" className="btn" onClick={load}>{t.common.refresh}</button></div> : <PageSkeleton cards={2} rows={4} />;
  if (!data.enabled) {
    return (
      <>
        <div className="page-head">
          <div>
            <h1 className="page-title">{t.backups.title}</h1>
            <p className="page-sub">{t.backups.sub}</p>
          </div>
          <div className="topbar-group">
            {owner && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => postAction("/api/backups/local-snapshot")}>
                <Play size={14} aria-hidden="true" /> {t.backups.createLocalSnapshot}
              </button>
            )}
            <button type="button" className="btn btn-sm" onClick={load} aria-label={t.common.refresh}>
              <RefreshCw size={14} aria-hidden="true" />
            </button>
          </div>
        </div>
        {!owner && (
          <p role="status" className="field-hint">
            {lang === "fa"
              ? "بکاپ، زمان‌بندی، بازیابی و دانلود آرشیوها فقط با حساب مالک اصلی امکان‌پذیر است."
              : "Running backups, editing schedules, restoring files, and downloading archives require the owner account."}
          </p>
        )}
        <ExternalBackup owner={owner} />
        <section className="hero-banner">
          <div style={{ display: "flex", alignItems: "center", gap: "0.85rem" }}>
            <SquircleIcon kind="backup" size={20} />
            <div style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
              <strong style={{ fontSize: "1rem" }}>{t.backups.singleDiskDisabledTitle}</strong>
              <p className="field-hint" style={{ color: "var(--text-primary)" }}>{t.backups.singleDiskDisabledDesc}</p>
            </div>
          </div>
          <StatusBadge kind="info" label={t.common.singleDiskBadge} />
        </section>

        {(Boolean(data.db_dumps?.length) || Boolean(data.sys_tarballs?.length)) && (
          <section className="card">
            <h2 className="card-title">{t.backups.downloadsTitle}</h2>
            <div className="card-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(310px, 1fr))" }}>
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
      </>
    );
  }

  const vRes = data.verify?.result as Record<string, unknown> | null | undefined;

  return (
    <>
      <ExternalBackup owner={owner} />
      {loadError && <div role="alert" className="card">{lang === "fa" ? "دریافت وضعیت ناموفق بود؛ اطلاعات زیر ممکن است قدیمی باشد: " : "Status refresh failed; data below may be stale: "}{loadError}</div>}
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.backups.title}</h1>
          <p className="page-sub">{t.backups.sub}</p>
        </div>
        <div className="topbar-group">
          {owner && (
            <button type="button" className="btn btn-primary btn-sm" disabled={data.timer?.running_now} onClick={() => postAction("/api/backups/run-now")}>
              <Play size={14} aria-hidden="true" /> {t.backups.runNow}
            </button>
          )}
          <button type="button" className="btn btn-sm" onClick={openReadme}>
            <BookOpen size={14} aria-hidden="true" /> {t.backups.restoreGuide}
          </button>
          <button type="button" className="btn btn-sm" onClick={load} aria-label={t.common.refresh}>
            <RefreshCw size={14} aria-hidden="true" />
          </button>
        </div>
      </div>

      {!owner && (
        <p role="status" className="field-hint">
          {lang === "fa"
            ? "بخش بکاپ برای شما فقط قابل مشاهده است؛ اجرای بکاپ، بررسی صحت، پاک‌سازی سطل بازیافت، بازیابی فایل و تغییر زمان‌بندی فقط با مالک اصلی است."
            : "Backups are read-only for this account. Running backups, verifying, pruning, restoring, downloading, and editing schedules require the owner account."}
        </p>
      )}

      {data.verify?.running && (
        <div className="card">
          <StatusBadge kind="warn" label={`${t.backups.verifyRunning} (${data.verify.phase || "sync"})…`} />
        </div>
      )}

      {data.verify?.error && <div role="alert" className="card">{lang === "fa" ? "بررسی صحت ناموفق بود: " : "Verification failed: "}{data.verify.error}</div>}

      {vRes && !data.verify?.running && !data.verify?.error && (
        <div className="card">
          <div className="card-header">
            <span className="card-title">{t.backups.verifyResultTitle} ({String(vRes.checked_at ?? "")})</span>
            <StatusBadge
              kind={vRes.status === "verified" ? "ok" : "warn"}
              label={`${t.backups.verifySummaryDiff}: Immich ${String(vRes.immich_diff_count ?? 0)} · Cloud ${String(vRes.cloud_diff_count ?? 0)} · ${lang === "fa" ? "سایر" : "Other"} ${String(vRes.additional_diff_count ?? 0)}`}
            />
          </div>
          {vRes.status === "incomplete" && <p role="alert">{lang === "fa" ? "بررسی کامل نیست؛ اسنپ‌شات تنظیمات یا دیتابیس موجود نیست یا معتبر نیست." : "Verification is incomplete: the config or database snapshot is missing or invalid."}</p>}
          {vRes.status === "metadata_matched" && <p>{lang === "fa" ? "بررسی سریع فقط مشخصات فایل‌ها را مقایسه کرده؛ محتوای فایل‌ها بررسی نشده است." : "Fast verification compared file metadata; file contents were not checked."}</p>}
        </div>
      )}

      {data.enabled && !data.timer?.active && <div role="alert" className="card">{lang === "fa" ? "بکاپ خودکار در حال اجرا نیست؛ وضعیت دیسک و زمان‌بندی را بررسی کنید. انتخاب فضای بکاپ به‌تنهایی به معنی فعال‌بودن بکاپ خودکار نیست." : "Automatic backup is not running. Check the disk and schedule; choosing backup storage alone does not enable automatic protection."}</div>}
      <section className="card">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
            <SquircleIcon kind="backup" size={18} />
            <h2 id={capId} className="card-title">{t.backups.mirrorMatrix}</h2>
          </div>
          {data.timer && (
            <StatusBadge
              kind={data.timer.enabled && data.timer.active ? "ok" : "warn"}
              label={`${t.backups.schedule}: ${data.timer.mode === "5x" ? t.backups.mode5x : t.backups.mode1x}`}
              pulse={data.timer.enabled && data.timer.active}
            />
          )}
        </div>
        <div tabIndex={0} role="region" aria-labelledby={capId} className="table-wrapper">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">{t.backups.colDataset}</th>
                <th scope="col">{t.backups.colSource}</th>
                <th scope="col">{t.backups.colMirror}</th>
                <th scope="col">{t.backups.colStatus}</th>
              </tr>
            </thead>
            <tbody>
              {data.pairs?.map((p) => (
                <tr key={p.key}>
                  <th scope="row" className="mono">{p.key}</th>
                  <td className="num"><span className="ltr">{p.src.human} ({p.src.files})</span></td>
                  <td className="num"><span className="ltr">{p.dst.human} ({p.dst.files})</span></td>
                  <td><StatusBadge kind={p.synced ? "ok" : "warn"} label={p.synced ? t.backups.synced : t.backups.diff} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <h2 className="card-title">{t.backups.deletedBin}</h2>
          {owner && (
            <button type="button" className="btn btn-sm" onClick={() => setPruneConfirmOpen(true)}>
              <Trash2 size={13} aria-hidden="true" /> {t.backups.pruneBtn}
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
      </section>

      <ProDisclosure title={t.backups.advancedBackupTitle}>
        {owner && (
          <div className="topbar-group">
            <button type="button" className="btn btn-sm" disabled={data.verify?.running} onClick={() => postAction("/api/backups/verify", { deep: false })}>
              <ShieldCheck size={14} aria-hidden="true" /> {t.backups.fastVerify}
            </button>
            <button type="button" className="btn btn-sm" disabled={data.verify?.running} onClick={() => postAction("/api/backups/verify", { deep: true })}>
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
            <div className="card-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(310px, 1fr))" }}>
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
      </ProDisclosure>

      <DialogModal
        open={readmeOpen}
        size="lg"
        icon={<BookOpen size={18} />}
        title="README_RESTORE.txt"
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
    </>
  );
}
