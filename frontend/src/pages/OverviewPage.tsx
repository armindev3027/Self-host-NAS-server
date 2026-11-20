import { AlertTriangle, ArrowUpRight, HardDrive, RefreshCw, Server, ShieldCheck } from "lucide-react";
import type { OverviewResponse, PageKey } from "../api/types";
import { ProgressBar } from "../components/ProgressBar";
import { RingGauge } from "../components/RingGauge";
import { SquircleIcon } from "../components/SquircleIcon";
import { StatCard } from "../components/StatCard";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";

const POOL_COLORS: Record<string, string> = {
  live: "#0a84ff",
  pc_data: "#8b5cf6",
  backup: "#30d158",
  os: "#64748b",
};

export function OverviewPage({
  data,
  onRefresh,
  onNavigate,
}: {
  data: OverviewResponse;
  onRefresh: () => void;
  onNavigate: (p: PageKey) => void;
}) {
  const { lang, t } = useI18n();

  const totalPoolBytes = data.mounts.reduce((acc, m) => acc + (m.total || 0), 0) || 1;
  const containerPct = data.containers_summary.total
    ? Math.round((data.containers_summary.running / data.containers_summary.total) * 100)
    : 0;

  return (
    <>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.overview.title}</h1>
          <p className="page-sub">{t.overview.sub}</p>
        </div>
        <button type="button" className="btn btn-sm" onClick={onRefresh}>
          <RefreshCw size={14} aria-hidden="true" />
          <span>{t.common.refresh}</span>
        </button>
      </div>

      {/* Hero Server Status Ribbon */}
      <section className="hero-banner" aria-label={data.host.hostname}>
        <div style={{ display: "flex", alignItems: "center", gap: "0.85rem" }}>
          <SquircleIcon kind="files" size={21} />
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
              <strong style={{ fontSize: "1.05rem" }} className="mono ltr">{data.host.hostname}</strong>
              <StatusBadge kind="ok" label={lang === "fa" ? "سرور آنلاین" : "Online"} pulse />
              <span className="badge badge-neutral mono ltr">{data.host_ip}</span>
            </div>
            <div className="stat-meta" style={{ marginBlockStart: "0.2rem" }}>
              {lang === "fa"
                ? "تمامی سرویس‌های شبکه، گالری موبایل و پشتیبان‌گیری از یک درگاه یکپارچه مدیریت می‌شوند."
                : "Storage pools, media cloud, LAN shares, and automated cross-disk backups active."}
            </div>
          </div>
        </div>

        <div className="topbar-group">
          {data.immich.enabled && data.immich.assets != null && (
            <span className="badge badge-info ltr">
              {data.immich.assets} Assets · {data.immich.albums} Albums
            </span>
          )}
          {data.backup.enabled && data.backup.timer && (
            <StatusBadge
              kind={data.backup.timer.enabled ? "ok" : "neutral"}
              label={`${t.overview.backupStatus}: ${data.backup.timer.mode === "5x" ? t.backups.mode5x : t.backups.mode1x}`}
              pulse={data.backup.timer.enabled}
            />
          )}
        </div>
      </section>

      {Boolean(data.alerts?.length) && (
        <section style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }} aria-label={t.alerts.centerTitle}>
          {data.alerts!.map((al) => (
            <button
              key={al.code}
              type="button"
              className={`alert-item alert-${al.severity}`}
              style={{ textAlign: "start", cursor: "pointer" }}
              onClick={() => onNavigate(al.page)}
            >
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.5rem", width: "100%" }}>
                <span style={{ display: "inline-flex", alignItems: "center", gap: "0.45rem", fontWeight: 600, fontSize: "0.86rem" }}>
                  <AlertTriangle size={15} aria-hidden="true" />
                  <span>{lang === "fa" ? al.title_fa : al.title_en}</span>
                </span>
                <span className="badge badge-neutral">{t.common.open}</span>
              </div>
              <span className="field-hint" style={{ color: "var(--text-primary)" }}>
                {lang === "fa" ? al.detail_fa : al.detail_en}
              </span>
            </button>
          ))}
        </section>
      )}

      <section className="card-grid" aria-label={t.overview.title}>
        <StatCard
          title={t.overview.uptime}
          value={data.host.uptime_human}
          meta={`Load ${data.host.load.join(" / ")}`}
          badge={<StatusBadge kind="ok" label={t.common.healthy} pulse />}
          visual={
            <span className="squircle" style={{ background: "var(--grad-backup)", inlineSize: 44, blockSize: 44 }} aria-hidden="true">
              <Server size={20} />
            </span>
          }
        />
        <StatCard
          title={t.overview.memory}
          value={`${data.host.mem_pct}%`}
          meta={`${data.host.mem_used_h} / ${data.host.mem_total_h}`}
          visual={<RingGauge pct={data.host.mem_pct} color="var(--accent)" label={`${Math.round(data.host.mem_pct)}%`} />}
        />
        <StatCard
          title={t.overview.disks}
          value={`${data.smart_summary.count}`}
          meta={data.smart_summary.max_temp != null ? `Max ${data.smart_summary.max_temp}°C` : "SMART"}
          badge={<StatusBadge kind={data.smart_summary.all_passed ? "ok" : "warn"} label={data.smart_summary.all_passed ? t.common.healthy : t.common.warning} pulse />}
          visual={
            <span className="squircle" style={{ background: "var(--grad-os)", inlineSize: 44, blockSize: 44 }} aria-hidden="true">
              <HardDrive size={20} />
            </span>
          }
        />
        <StatCard
          title={t.overview.containers}
          value={`${data.containers_summary.running}/${data.containers_summary.total}`}
          meta={data.host_ip}
          badge={
            <StatusBadge
              kind={data.containers_summary.running === data.containers_summary.total ? "ok" : "warn"}
              label={data.containers_summary.running === data.containers_summary.total ? t.common.healthy : t.common.warning}
              pulse
            />
          }
          visual={<RingGauge pct={containerPct} color="var(--ok)" label={`${containerPct}%`} />}
        />
      </section>

      <section className="card">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
            <SquircleIcon kind="immich" size={18} />
            <div>
              <h2 className="card-title">{t.overview.appsTitle}</h2>
              {data.immich.enabled && data.immich.assets != null && (
                <div className="stat-meta num">
                  {data.immich.assets} {t.overview.assets} · {data.immich.albums} {t.overview.albums}
                </div>
              )}
            </div>
          </div>
        </div>
        <div className="card-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))" }}>
          {data.apps.map((app) => {
            const iconKind = app.id.includes("immich") ? "immich" : app.id.includes("file") ? "files" : "link";
            const tileClass =
              iconKind === "immich" ? "app-tile-immich" : iconKind === "files" ? "app-tile-files" : "app-tile-link";
            return (
              <a
                key={app.id}
                href={app.url}
                target="_blank"
                rel="noreferrer"
                className={`card card-interactive app-tile ${tileClass}`}
              >
                <div style={{ display: "flex", flexDirection: "column", gap: "0.55rem" }}>
                  <div className="card-header">
                    <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                      <SquircleIcon kind={iconKind} size={20} />
                      <div>
                        <div style={{ fontWeight: 700, fontSize: "0.96rem" }}>{app.name}</div>
                        <div className="stat-meta">{app.description}</div>
                      </div>
                    </div>
                    {app.healthy != null && (
                      <StatusBadge kind={app.healthy ? "ok" : "danger"} label={app.healthy ? t.common.healthy : t.common.offline} pulse />
                    )}
                  </div>
                </div>
                <div className="launch-pill" title={app.url}>
                  <code className="unc-code" style={{ color: "var(--accent)" }}>{app.url}</code>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: "0.25rem", whiteSpace: "nowrap", fontWeight: 600 }}>
                    {t.common.open}
                    <ArrowUpRight size={14} aria-hidden="true" />
                  </span>
                </div>
              </a>
            );
          })}
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
            <SquircleIcon kind="samba" size={18} />
            <h2 className="card-title">{t.overview.storageTitle}</h2>
          </div>
          <button type="button" className="btn btn-sm" onClick={() => onNavigate("storage")}>
            <ShieldCheck size={14} aria-hidden="true" /> {t.common.open}
          </button>
        </div>

        <div className="seg-bar" style={{ blockSize: "14px" }} aria-label={lang === "fa" ? "توزیع فضای مصرف‌شده روی پارتیشن‌ها" : "Storage allocation breakdown"}>
          {data.mounts.map((m) => (
            <div
              key={m.path}
              className="seg-slice"
              title={`${m.label}: ${m.used_h} / ${m.total_h}`}
              style={{
                inlineSize: `${Math.max(3, (m.used / totalPoolBytes) * 100)}%`,
                background: POOL_COLORS[m.role] ?? "var(--accent)",
              }}
            />
          ))}
        </div>

        <div className="card-grid">
          {data.mounts.map((m) => (
            <div key={m.path} className="drive-box" style={{ gap: "0.45rem" }}>
              <div className="card-header">
                <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem", fontWeight: 600, fontSize: "0.86rem" }}>
                  <span style={{ inlineSize: 9, blockSize: 9, borderRadius: "50%", background: POOL_COLORS[m.role] ?? "var(--accent)" }} />
                  {m.label}
                </span>
                <span className="badge badge-neutral mono ltr">{m.pct}%</span>
              </div>
              <ProgressBar pct={m.pct} />
              <div className="stat-meta num">
                <span className="ltr">{m.used_h} / {m.total_h} ({m.free_h} free)</span>
              </div>
              <code className="mono ltr" style={{ fontSize: "0.74rem", color: "var(--accent)" }}>{m.path}</code>
            </div>
          ))}
        </div>
      </section>
    </>
  );
}
