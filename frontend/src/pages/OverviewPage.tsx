import {
  AlertTriangle,
  ArrowDownUp,
  ArrowUpRight,
  BatteryCharging,
  Check,
  Copy,
  Cpu,
  HardDrive,
  Images,
  Power,
  QrCode,
  RefreshCw,
  RotateCcw,
  Server,
  ShieldCheck,
  Thermometer,
} from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { apiFetch } from "../api/client";
import type { OverviewResponse, PageKey } from "../api/types";
import { ConfirmModal } from "../components/ConfirmModal";
import { ProgressBar } from "../components/ProgressBar";
import { QuickConnectModal } from "../components/QuickConnectModal";
import { RingGauge } from "../components/RingGauge";
import { SquircleIcon } from "../components/SquircleIcon";
import { StatCard } from "../components/StatCard";
import { StatusBadge, type BadgeKind } from "../components/StatusBadge";
import { TelemetryChartRibbon } from "../components/TelemetryChartRibbon";
import { useI18n } from "../i18n";
import { copyTextToClipboard } from "../utils/clipboard";

const POOL_COLORS: Record<string, string> = {
  live: "#0a84ff",
  pc_data: "#8b5cf6",
  backup: "#30d158",
  os: "#64748b",
};

const Glass = lazy(() => import("glisse").then(module => ({ default: module.Glass })));

export function OverviewPage({
  data,
  stale = false,
  onRefresh,
  onNavigate,
  onNotify,
  owner = false,
}: {
  data: OverviewResponse;
  stale?: boolean;
  onRefresh: () => void;
  onNavigate: (p: PageKey) => void;
  onNotify?: (msg: string) => void;
  owner?: boolean;
}) {
  const { lang, t } = useI18n();
  const [copiedIp, setCopiedIp] = useState(false);
  const [qrOpen, setQrOpen] = useState(false);
  const [powerModal, setPowerModal] = useState<"reboot" | "poweroff" | null>(null);
  const [powerBusy, setPowerBusy] = useState(false);

  const execPower = async () => {
    if (!powerModal) return;
    setPowerBusy(true);
    try {
      const r = await apiFetch<{ message: string }>("/api/system/power", {
        method: "POST",
        body: JSON.stringify({ action: powerModal }),
      });
      onNotify?.(r.message);
      setPowerModal(null);
    } catch (ex) {
      onNotify?.(ex instanceof Error ? ex.message : "Power command failed");
    } finally {
      setPowerBusy(false);
    }
  };

  const totalPoolBytes = data.mounts.reduce((acc, m) => acc + (m.total || 0), 0) || 1;
  const totalUsedBytes = data.mounts.reduce((acc, m) => acc + (m.used || 0), 0);
  const overallUsedPct = Math.round((totalUsedBytes / totalPoolBytes) * 100);

  let angleAcc = 0;
  const conicStops = data.mounts
    .filter((m) => m.total > 0 && m.used > 0)
    .map((m) => {
      const share = Math.max(2, (m.used / totalPoolBytes) * 100);
      const start = angleAcc;
      const end = Math.min(100, start + share);
      angleAcc = end;
      return `${POOL_COLORS[m.role] ?? "var(--accent)"} ${start.toFixed(1)}% ${end.toFixed(1)}%`;
    });
  if (angleAcc < 100) {
    conicStops.push(`var(--bg-subtle) ${angleAcc.toFixed(1)}% 100%`);
  }
  const conicBg = conicStops.length ? `conic-gradient(${conicStops.join(", ")})` : "conic-gradient(var(--bg-subtle) 0 100%)";

  const containers = data.containers_summary;
  const containerPct = containers.total ? Math.round((containers.healthy / containers.total) * 100) : 0;
  const containerStatus: { label: string; kind: BadgeKind } = containers.unavailable ? { label: t.common.warning, kind: "warn" }
    : containers.paused ? { label: t.overview.pausedForBackup, kind: "info" }
      : containers.total ? { label: t.common.healthy, kind: "ok" }
        : { label: t.overview.notConfigured, kind: "neutral" };
  const backup = data.backup;
  const lastBackupStatus = backup.last_operation?.status;
  const timerResponding = Boolean(backup.timer?.enabled && backup.timer.active);
  const backupStatus: { label: string; kind: BadgeKind } = !backup.enabled ? { label: t.overview.mirrorOff, kind: "neutral" }
    : backup.timer?.running_now || lastBackupStatus === "running" ? { label: t.overview.backupRunning, kind: "info" }
      : lastBackupStatus === "failed" || lastBackupStatus === "interrupted" ? { label: t.overview.backupFailed, kind: "danger" }
        : !timerResponding ? { label: t.common.disabled, kind: "warn" }
          : !backup.last_success_at ? { label: t.overview.backupNotRun, kind: "info" }
            : { label: t.overview.backupOk, kind: "ok" };
  const verificationStatus = backup.verify?.result?.status;
  const checkLabel = backup.verify?.error ? t.overview.verifyAttention
    : verificationStatus === "verified" ? t.overview.contentCheck
      : verificationStatus === "metadata_matched" ? t.overview.metadataCheck
        : verificationStatus ? t.overview.verifyAttention : "";
  const eventTime = (ts?: number | null) => ts && ts > 0
    ? <time dateTime={new Date(ts * 1000).toISOString()}>
      {new Date(ts * 1000).toLocaleString(lang === "fa" ? "fa-IR" : "en", { dateStyle: "medium", timeStyle: "short" })}
    </time>
    : t.overview.noRecord;

  const copyIp = () => {
    copyTextToClipboard(data.host_ip).then((ok) => {
      if (!ok) return;
      setCopiedIp(true);
      window.setTimeout(() => setCopiedIp(false), 1800);
    });
  };

  const hostIdentity = <>
    <div className="hero-identity">
      <span className="hero-symbol" aria-hidden="true"><Server size={26} /></span>
      <div className="hero-host">
        <div className="hero-heading">
          <strong className="hero-hostname"><bdi>{data.host.hostname}</bdi></strong>
          <StatusBadge kind={stale ? "warn" : "ok"} label={stale ? t.overview.stale : t.overview.online} pulse={!stale} />
        </div>
        <div className="hero-facts">
          <button type="button" className="btn btn-sm" onClick={copyIp} aria-label={t.common.copy + " IP"} title={t.common.copy}>
            <span className="mono ltr">{data.host_ip}</span>
            {copiedIp ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />}
          </button>
          {data.host.mdns_host && <span className="badge badge-neutral mono ltr">{data.host.mdns_host}</span>}
          {data.hardware && <span className="badge badge-neutral ltr">
            <Cpu size={12} aria-hidden="true" /> {data.hardware.ram_total_h} · {data.hardware.cpu_cores}C
          </span>}
          {data.host.battery?.present && <StatusBadge
            kind={data.host.battery.on_battery ? "warn" : "neutral"}
            label={t.overview.batteryLabel + " " + (data.host.battery.percent ?? "?") + "%"} />}
        </div>
      </div>
    </div>
    <div className="hero-actions">
      {data.installed_version && <button type="button" className="version-pill mono ltr"
        aria-label={t.about.installedVersion + " " + data.installed_version + " · " + t.nav.about}
        onClick={() => onNavigate("about")}>v{data.installed_version}</button>}
      <button type="button" className="btn btn-sm" onClick={() => onNavigate(data.backup.enabled ? "backups" : "storage")}>
        <ShieldCheck size={15} aria-hidden="true" /> {data.backup.enabled ? t.nav.backups : t.nav.storage}
      </button>
    </div>
  </>;

  return (
    <>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.overview.title}</h1>
          <p className="page-sub">{t.overview.sub}</p>
        </div>
        <div className="topbar-group">
          <button type="button" className="btn btn-sm btn-primary" onClick={() => setQrOpen(true)}>
            <QrCode size={14} aria-hidden="true" />
            <span>{t.common.quickConnect}</span>
          </button>
          <button type="button" className="btn btn-sm" onClick={onRefresh}>
            <RefreshCw size={14} aria-hidden="true" />
            <span>{t.common.refresh}</span>
          </button>
        </div>
      </div>

      <div className="hero-atmosphere" role="region" aria-label={data.host.hostname}>
        <Suspense fallback={<div className="hero-banner">{hostIdentity}</div>}>
          <Glass className="hero-banner" variant="regular">{hostIdentity}</Glass>
        </Suspense>
      </div>

      <section className="bento-grid" aria-label={t.overview.title}>
        <StatCard
          title={t.overview.cpuTitle}
          value={`${data.host.cpu_pct ?? 0}%`}
          meta={
            data.host.cpu_temp_c != null
              ? `${data.host.cpu_temp_c}°C · Load ${data.host.load[0]}`
              : `Load ${data.host.load.join(" / ")} · ${data.host.uptime_human}`
          }
          progressPct={data.host.cpu_pct ?? 0}
          badge={
            data.host.cpu_temp_c != null ? (
              <span className="badge badge-neutral ltr">
                <Thermometer size={12} aria-hidden="true" /> {data.host.cpu_temp_c}°C
              </span>
            ) : (
              <StatusBadge kind="ok" label={data.host.uptime_human} pulse />
            )
          }
          onClick={() => onNavigate("services")}
          visual={
            <span className="squircle" style={{ background: "var(--grad-backup)", inlineSize: 44, blockSize: 44 }} aria-hidden="true">
              {data.host.battery?.present ? <BatteryCharging size={20} /> : <Server size={20} />}
            </span>
          }
        />
        <StatCard
          title={t.overview.memory}
          value={`${data.host.mem_pct}%`}
          meta={`${data.host.mem_used_h} / ${data.host.mem_total_h}`}
          progressPct={data.host.mem_pct}
          onClick={() => onNavigate("services")}
          visual={<RingGauge pct={data.host.mem_pct} color="var(--accent)" label={`${Math.round(data.host.mem_pct)}%`} />}
        />
        <StatCard
          title={t.overview.netTitle}
          value={data.host.net_rx_h ?? "0 B/s"}
          meta={`↑ ${data.host.net_tx_h ?? "0 B/s"} · ${data.host.uptime_human}`}
          badge={<StatusBadge kind="info" label="LAN" />}
          visual={
            <span className="squircle" style={{ background: "var(--grad-files)", inlineSize: 44, blockSize: 44 }} aria-hidden="true">
              <ArrowDownUp size={20} />
            </span>
          }
        />
        <StatCard
          title={t.overview.disks}
          value={`${data.smart_summary.count}`}
          meta={data.smart_summary.max_temp != null ? `Max ${data.smart_summary.max_temp}°C` : "SMART"}
          badge={<StatusBadge kind={data.smart_summary.all_passed ? "ok" : "warn"} label={data.smart_summary.all_passed ? t.common.healthy : t.common.warning} pulse />}
          onClick={() => onNavigate("storage")}
          visual={
            <span className="squircle" style={{ background: "var(--grad-os)", inlineSize: 44, blockSize: 44 }} aria-hidden="true">
              <HardDrive size={20} />
            </span>
          }
        />
        <StatCard
          title={t.overview.containers}
          value={containers.total ? containers.healthy + "/" + containers.total : "—"}
          meta={containers.paused ? t.overview.pausedForBackup : data.host_ip}
          progressPct={containers.total ? containerPct : undefined}
          onClick={() => onNavigate("services")}
          badge={<StatusBadge kind={containerStatus.kind} label={containerStatus.label} />}
          visual={<RingGauge pct={containerPct} color={containers.unavailable ? "var(--warn)" : "var(--ok)"} label={containerPct + "%"} />}
        />
        <StatCard
          title={t.overview.backupStatus}
          value={backup.enabled ? (backup.timer?.mode === "5x" ? t.backups.mode5x : t.backups.mode1x) : t.common.disabled}
          meta={backup.enabled ? <span className="backup-meta">
            <span>{t.overview.lastBackup} <strong>{eventTime(backup.last_success_at)}</strong></span>
            <span>{t.overview.lastVerification} <strong>{eventTime(backup.verify?.running ? null : backup.verify?.ts)}</strong>
              {backup.verify?.running ? " · " + t.overview.backupRunning : checkLabel && " · " + checkLabel}
            </span>
          </span> : t.overview.mirrorOff}
          onClick={() => onNavigate("backups")}
          badge={<StatusBadge kind={backupStatus.kind} label={backupStatus.label} />}
          visual={<SquircleIcon kind="backup" size={20} />}
        />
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

      <TelemetryChartRibbon
        history={data.telemetry_history}
        fallbackSample={{
          ts: Math.floor(Date.now() / 1000),
          time: data.host.now.slice(11, 16) || "Now",
          cpu_pct: data.host.cpu_pct ?? 0,
          mem_pct: data.host.mem_pct,
          net_rx_kbps: Math.round((data.host.net_rx_bps ?? 0) / 1024),
          net_tx_kbps: Math.round((data.host.net_tx_bps ?? 0) / 1024),
          temp_c: data.host.cpu_temp_c ?? data.smart_summary.max_temp ?? null,
        }}
      />

      {data.immich.enabled && data.immich.assets != null && (
        <section className="card bento-card" aria-label={t.overview.immichWidgetTitle}>
          <div className="card-header" style={{ flexWrap: "wrap" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.7rem" }}>
              <SquircleIcon kind="immich" size={20} />
              <div>
                <h2 className="card-title">{t.overview.immichWidgetTitle}</h2>
                {data.immich.latest_asset && (
                  <div className="stat-meta ltr">{t.overview.lastBackupUpload}: {data.immich.latest_asset}</div>
                )}
              </div>
            </div>
            <div className="topbar-group">
              <StatusBadge kind={data.immich.healthy ? "ok" : "danger"} label={data.immich.healthy ? t.common.healthy : t.common.offline} pulse={Boolean(data.immich.healthy)} />
              {data.immich.url && (
                <a href={data.immich.url} target="_blank" rel="noreferrer" className="btn btn-sm btn-primary">
                  <Images size={13} aria-hidden="true" /> {t.common.open}
                </a>
              )}
            </div>
          </div>
          <div className="card-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))" }}>
            <div className="drive-box" style={{ gap: "0.2rem" }}>
              <span className="stat-meta">{t.overview.photosLabel}</span>
              <strong className="stat-val num ltr">{(data.immich.photos ?? data.immich.assets ?? 0).toLocaleString()}</strong>
            </div>
            <div className="drive-box" style={{ gap: "0.2rem" }}>
              <span className="stat-meta">{t.overview.videosLabel}</span>
              <strong className="stat-val num ltr">{(data.immich.videos ?? 0).toLocaleString()}</strong>
            </div>
            <div className="drive-box" style={{ gap: "0.2rem" }}>
              <span className="stat-meta">{t.overview.albums}</span>
              <strong className="stat-val num ltr">{(data.immich.albums ?? 0).toLocaleString()}</strong>
            </div>
            <div className="drive-box" style={{ gap: "0.2rem" }}>
              <span className="stat-meta">{t.shares.colUser}</span>
              <strong className="stat-val num ltr">{(data.immich.users ?? 0).toLocaleString()}</strong>
            </div>
          </div>
        </section>
      )}

      <section className="card">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
            <SquircleIcon kind="immich" size={18} />
            <h2 className="card-title">{t.overview.appsTitle}</h2>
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

      <section className="card card-container">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
            <SquircleIcon kind="samba" size={18} />
            <h2 className="card-title">{t.overview.storageTitle}</h2>
          </div>
          <button type="button" className="btn btn-sm" onClick={() => onNavigate("storage")}>
            <ShieldCheck size={14} aria-hidden="true" /> {t.common.open}
          </button>
        </div>

        <div className="storage-overview-layout">
          <div className="storage-conic-wrap">
            <div className="storage-conic" style={{ background: conicBg }}>
              <div className="storage-conic-inner">
                <strong className="mono num" style={{ fontSize: "1.1rem", lineHeight: 1.1 }}>{overallUsedPct}%</strong>
                <span className="stat-meta" style={{ fontSize: "0.68rem" }}>{t.overview.totalUsedLabel}</span>
              </div>
            </div>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: "0.85rem", minWidth: 0 }}>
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
          </div>
        </div>
      </section>

      {owner && <details className="card power-tools">
        <summary>{t.overview.powerActions}</summary>
        <div className="topbar-group">
          <button type="button" className="btn btn-sm" onClick={() => setPowerModal("reboot")}>
            <RotateCcw size={15} aria-hidden="true" /> {t.common.rebootServer}
          </button>
          <button type="button" className="btn btn-sm btn-danger" onClick={() => setPowerModal("poweroff")}>
            <Power size={15} aria-hidden="true" /> {t.common.poweroffServer}
          </button>
        </div>
      </details>}

      <QuickConnectModal
        open={qrOpen}
        onClose={() => setQrOpen(false)}
        hostIp={data.host_ip}
        mdnsHost={data.host.mdns_host}
        immichUrl={data.immich.url}
        webFilesUrl={data.apps.find((a) => a.id === "filebrowser")?.url ?? null}
        shares={data.shares}
      />

      <ConfirmModal
        open={Boolean(powerModal)}
        title={powerModal === "reboot" ? t.common.rebootServer : t.common.poweroffServer}
        message={
          lang === "fa"
            ? powerModal === "reboot"
              ? "با تایید این مورد، تمامی سرویس‌ها متوقف و سرور مجدداً راه‌اندازی می‌شود."
              : "با تایید این مورد، سرویس‌ها متوقف شده و سرور خاموش می‌شود."
            : powerModal === "reboot"
              ? "Stops services cleanly and restarts the NAS computer."
              : "Stops services cleanly and powers off the NAS computer."
        }
        bullets={
          lang === "fa"
            ? powerModal === "reboot"
              ? [
                  "گالری عکس و پوشه‌های شبکه حدود ۶۰ ثانیه در دسترس نخواهند بود.",
                  "پس از بالا آمدن مجدد لینوکس، داشبورد و تمام سرویس‌ها خودکار روشن می‌شوند.",
                ]
              : [
                  "تمامی کانتینرها و پوشه‌های شبکه ویندوز بلافاصله متوقف می‌شوند.",
                  "برای روشن کردن مجدد باید دکمه فیزیکی پاور روی دستگاه را بزنید.",
                ]
            : powerModal === "reboot"
              ? [
                  "Photos, Web Files, and Windows shares will pause for ~60 seconds.",
                  "All services restart automatically once Ubuntu boots back up.",
                ]
              : [
                  "All containers and SMB shared drives stop immediately.",
                  "You must press the physical power button on the machine to turn it back on.",
                ]
        }
        confirmLabel={powerModal === "reboot" ? t.common.rebootServer : t.common.poweroffServer}
        danger={true}
        requireSecondStep={true}
        busy={powerBusy}
        onCancel={() => setPowerModal(null)}
        onConfirm={execPower}
      />
    </>
  );
}
