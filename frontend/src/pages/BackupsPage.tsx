import { BookOpen, Play, RefreshCw, ShieldCheck, Trash2 } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { apiFetch } from "../api/client";
import type { BackupSummary } from "../api/types";
import { DialogModal } from "../components/DialogModal";
import { SquircleIcon } from "../components/SquircleIcon";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";

export function BackupsPage({ onNotify }: { onNotify: (msg: string) => void }) {
  const { t } = useI18n();
  const [data, setData] = useState<BackupSummary | null>(null);
  const [mode, setMode] = useState<"5x" | "1x">("5x");
  const [timesStr, setTimesStr] = useState("02:00, 07:00, 12:00, 17:00, 22:00");
  const [singleTime, setSingleTime] = useState("02:00");
  const [readmeOpen, setReadmeOpen] = useState(false);
  const [readmeText, setReadmeText] = useState("");
  const capId = useId();

  const load = () => {
    apiFetch<BackupSummary>("/api/backups/summary")
      .then((d) => {
        setData(d);
        if (d.timer) {
          setMode(d.timer.mode);
          setTimesStr(d.timer.times.join(", "));
          setSingleTime(d.timer.single_time);
        }
      })
      .catch(() => undefined);
  };

  useEffect(() => {
    load();
    const id = window.setInterval(load, 8000);
    return () => window.clearInterval(id);
  }, []);

  const postAction = async (url: string, body?: unknown) => {
    try {
      const r = await apiFetch<{ message: string }>(url, {
        method: "POST",
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
      onNotify(r.message);
      load();
    } catch (e) {
      onNotify(e instanceof Error ? e.message : "Operation failed");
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

  if (!data) return <div className="card">{t.common.loading}</div>;
  if (!data.enabled) return <div className="card">{t.common.disabled}</div>;

  const vRes = data.verify?.result as Record<string, unknown> | null | undefined;

  return (
    <>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.backups.title}</h1>
          <p className="page-sub">{t.backups.sub}</p>
        </div>
        <div className="topbar-group">
          <button type="button" className="btn btn-primary btn-sm" disabled={data.timer?.running_now} onClick={() => postAction("/api/backups/run-now")}>
            <Play size={14} aria-hidden="true" /> {t.backups.runNow}
          </button>
          <button type="button" className="btn btn-sm" disabled={data.verify?.running} onClick={() => postAction("/api/backups/verify", { deep: false })}>
            <ShieldCheck size={14} aria-hidden="true" /> {t.backups.fastVerify}
          </button>
          <button type="button" className="btn btn-sm" disabled={data.verify?.running} onClick={() => postAction("/api/backups/verify", { deep: true })}>
            {t.backups.deepVerify}
          </button>
          <button type="button" className="btn btn-sm" onClick={openReadme}>
            <BookOpen size={14} aria-hidden="true" /> {t.backups.restoreGuide}
          </button>
          <button type="button" className="btn btn-sm" onClick={load} aria-label={t.common.refresh}>
            <RefreshCw size={14} aria-hidden="true" />
          </button>
        </div>
      </div>

      {data.verify?.running && (
        <div className="card">
          <StatusBadge kind="warn" label={`Verifying (${data.verify.phase || "sync"})…`} />
        </div>
      )}

      {vRes && !data.verify?.running && (
        <div className="card">
          <div className="card-header">
            <span className="card-title">Verification Result ({String(vRes.checked_at ?? "")})</span>
            <StatusBadge
              kind={Number(vRes.immich_diff_count ?? 0) === 0 && Number(vRes.cloud_diff_count ?? 0) === 0 ? "ok" : "warn"}
              label={`Immich diff: ${String(vRes.immich_diff_count ?? 0)} · Cloud diff: ${String(vRes.cloud_diff_count ?? 0)}`}
            />
          </div>
        </div>
      )}

      <section className="card">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
            <SquircleIcon kind="backup" size={18} />
            <h2 id={capId} className="card-title">{t.backups.mirrorMatrix}</h2>
          </div>
        </div>
        <div tabIndex={0} role="region" aria-labelledby={capId} className="table-wrapper">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Dataset</th>
                <th scope="col">Source</th>
                <th scope="col">Mirror Backup</th>
                <th scope="col">Status</th>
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

      <div className="card-grid">
        <section className="card">
          <div className="card-header">
            <h2 className="card-title">{t.backups.schedule}</h2>
            <StatusBadge kind={data.timer?.enabled ? "ok" : "neutral"} label={data.timer?.enabled ? t.common.enabled : t.common.disabled} />
          </div>
          <div className="segmented">
            <button type="button" aria-pressed={mode === "5x"} onClick={() => setMode("5x")}>{t.backups.mode5x}</button>
            <button type="button" aria-pressed={mode === "1x"} onClick={() => setMode("1x")}>{t.backups.mode1x}</button>
          </div>
          {mode === "5x" ? (
            <div className="field">
              <label htmlFor="bk-times">HH:MM List</label>
              <input id="bk-times" dir="ltr" className="input mono" value={timesStr} onChange={(e) => setTimesStr(e.target.value)} />
            </div>
          ) : (
            <div className="field">
              <label htmlFor="bk-single">HH:MM</label>
              <input id="bk-single" dir="ltr" className="input mono" value={singleTime} onChange={(e) => setSingleTime(e.target.value)} />
            </div>
          )}
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() =>
              postAction("/api/backups/schedule", {
                enabled: true,
                mode,
                times: timesStr.split(",").map((s) => s.trim()).filter(Boolean),
                single_time: singleTime,
              })
            }
          >
            {t.common.save}
          </button>
        </section>

        <section className="card">
          <div className="card-header">
            <h2 className="card-title">{t.backups.deletedBin}</h2>
            <button type="button" className="btn btn-sm" onClick={() => postAction("/api/backups/prune-deleted")}>
              <Trash2 size={13} aria-hidden="true" /> {t.backups.pruneBtn}
            </button>
          </div>
          <div className="stat-val num"><span className="ltr">{data.deleted_total?.human ?? "0 B"}</span></div>
          <div className="stat-meta num"><span className="ltr">{data.deleted_total?.files ?? 0} files retained</span></div>
          <div className="stat-meta num">
            {t.backups.dbDumps}: {data.db_dumps?.length ?? 0} · {t.backups.sysArchives}: {data.sys_tarballs?.length ?? 0}
          </div>
        </section>
      </div>

      {Boolean(data.custom_watch_dirs?.length) && (
        <section className="card">
          <h2 className="card-title">{t.backups.watchDirs}</h2>
          <div className="card-grid">
            {data.custom_watch_dirs?.map((w) => (
              <div key={w.name} style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                <strong>{w.name}</strong>
                <span className="num stat-meta"><span className="ltr">{w.human} ({w.files} files)</span></span>
                <div><span className="mono stat-meta ltr">{w.path}</span></div>
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="card">
        <h2 className="card-title">{t.backups.mirrorLog}</h2>
        <pre className="log-box">{data.logs?.length ? data.logs.join("\n") : "(empty)"}</pre>
      </section>

      <DialogModal open={readmeOpen} title="README_RESTORE.txt" onClose={() => setReadmeOpen(false)} closeLabel={t.common.close}>
        <pre className="log-box">{readmeText}</pre>
      </DialogModal>
    </>
  );
}
