import { ExternalLink, RefreshCw } from "lucide-react";
import type { OverviewResponse, PageKey } from "../api/types";
import { ProgressBar } from "../components/ProgressBar";
import { StatCard } from "../components/StatCard";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";

export function OverviewPage({
  data,
  onRefresh,
  onNavigate,
}: {
  data: OverviewResponse;
  onRefresh: () => void;
  onNavigate: (p: PageKey) => void;
}) {
  const { t } = useI18n();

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
          badge={<StatusBadge kind="ok" label={t.common.healthy} />}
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
          badge={<StatusBadge kind={data.smart_summary.all_passed ? "ok" : "warn"} label={data.smart_summary.all_passed ? t.common.healthy : t.common.warning} />}
        />
        <StatCard
          title={t.overview.containers}
          value={`${data.containers_summary.running}/${data.containers_summary.total}`}
          meta={data.host_ip}
        />
      </section>

      <section className="card">
        <div className="card-header">
          <h2 className="card-title">{t.overview.appsTitle}</h2>
          {data.immich.enabled && data.immich.assets != null && (
            <span className="stat-meta num">
              {data.immich.assets} {t.overview.assets} · {data.immich.albums} {t.overview.albums}
            </span>
          )}
        </div>
        <div className="card-grid">
          {data.apps.map((app) => (
            <a
              key={app.id}
              href={app.url}
              target="_blank"
              rel="noreferrer"
              className="card"
              style={{ textDecoration: "none", color: "inherit", gap: "0.4rem" }}
            >
              <div className="card-header">
                <span style={{ fontWeight: 600 }}>{app.name}</span>
                {app.healthy != null ? (
                  <StatusBadge kind={app.healthy ? "ok" : "danger"} label={app.healthy ? t.common.healthy : t.common.offline} />
                ) : (
                  <ExternalLink size={15} aria-hidden="true" />
                )}
              </div>
              <span className="stat-meta">{app.description}</span>
              <div><span className="mono ltr" style={{ fontSize: "0.74rem", color: "var(--accent)", overflowWrap: "anywhere" }}>{app.url}</span></div>
            </a>
          ))}
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <h2 className="card-title">{t.overview.storageTitle}</h2>
          <button type="button" className="btn btn-sm" onClick={() => onNavigate("storage")}>{t.common.open}</button>
        </div>
        <div className="card-grid">
          {data.mounts.map((m) => (
            <div key={m.path} style={{ display: "flex", flexDirection: "column", gap: "0.4rem" }}>
              <div className="card-header">
                <span style={{ fontWeight: 600, fontSize: "0.86rem" }}>{m.label}</span>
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
