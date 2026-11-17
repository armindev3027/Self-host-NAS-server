import { ExternalLink, RefreshCw } from "lucide-react";
import type { OverviewResponse, PageKey } from "../api/types";
import { ProgressBar } from "../components/ProgressBar";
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

      <section className="card-grid" aria-label={t.overview.title}>
        <StatCard
          title={t.overview.uptime}
          value={data.host.uptime_human}
          meta={`${data.host.hostname} · Load ${data.host.load.join(" / ")}`}
          badge={<StatusBadge kind="ok" label={t.common.healthy} pulse />}
        />
        <StatCard
          title={t.overview.memory}
          value={`${data.host.mem_pct}%`}
          meta={`${data.host.mem_used_h} / ${data.host.mem_total_h}`}
        />
        <StatCard
          title={t.overview.disks}
          value={`${data.smart_summary.count}`}
          meta={data.smart_summary.max_temp != null ? `Max ${data.smart_summary.max_temp}°C` : "SMART"}
          badge={<StatusBadge kind={data.smart_summary.all_passed ? "ok" : "warn"} label={data.smart_summary.all_passed ? t.common.healthy : t.common.warning} pulse />}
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
          {data.backup.enabled && data.backup.timer && (
            <StatusBadge
              kind={data.backup.timer.enabled ? "ok" : "neutral"}
              label={`${t.overview.backupStatus}: ${data.backup.timer.mode === "5x" ? t.backups.mode5x : t.backups.mode1x}`}
              pulse={data.backup.timer.enabled}
            />
          )}
        </div>
        <div className="card-grid">
          {data.apps.map((app) => {
            const iconKind = app.id.includes("immich") ? "immich" : app.id.includes("file") ? "files" : "link";
            return (
              <a
                key={app.id}
                href={app.url}
                target="_blank"
                rel="noreferrer"
                className="card card-interactive"
                style={{ textDecoration: "none", color: "inherit", gap: "0.5rem" }}
              >
                <div className="card-header">
                  <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                    <SquircleIcon kind={iconKind} size={18} />
                    <span style={{ fontWeight: 600 }}>{app.name}</span>
                  </div>
                  {app.healthy != null ? (
                    <StatusBadge kind={app.healthy ? "ok" : "danger"} label={app.healthy ? t.common.healthy : t.common.offline} pulse />
                  ) : (
                    <ExternalLink size={15} aria-hidden="true" />
                  )}
                </div>
                <span className="stat-meta">{app.description}</span>
                <div className="unc-chip">
                  <code className="unc-code" style={{ color: "var(--accent)" }}>{app.url}</code>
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
          <button type="button" className="btn btn-sm" onClick={() => onNavigate("storage")}>{t.common.open}</button>
        </div>

        <div className="seg-bar" aria-label={lang === "fa" ? "توزیع فضای مصرف‌شده روی پارتیشن‌ها" : "Storage allocation breakdown"}>
          {data.mounts.map((m) => (
            <div
              key={m.path}
              className="seg-slice"
              title={`${m.label}: ${m.used_h} / ${m.total_h}`}
              style={{
                inlineSize: `${Math.max(2, (m.used / totalPoolBytes) * 100)}%`,
                background: POOL_COLORS[m.role] ?? "var(--accent)",
              }}
            />
          ))}
        </div>

        <div className="card-grid">
          {data.mounts.map((m) => (
            <div key={m.path} style={{ display: "flex", flexDirection: "column", gap: "0.4rem" }}>
              <div className="card-header">
                <span style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem", fontWeight: 600, fontSize: "0.86rem" }}>
                  <span style={{ inlineSize: 8, blockSize: 8, borderRadius: "50%", background: POOL_COLORS[m.role] ?? "var(--accent)" }} />
                  {m.label}
                </span>
                <span className="mono stat-meta ltr">{m.pct}%</span>
              </div>
              <ProgressBar pct={m.pct} />
              <div className="stat-meta num">
                <span className="ltr">{m.used_h} / {m.total_h} ({m.free_h} free)</span> · <span className="mono ltr">{m.path}</span>
              </div>
            </div>
          ))}
        </div>
      </section>
    </>
  );
}
