import { ArrowDownToLine, Download, FileText, Layers, Lock, Play, RefreshCw, RotateCw, ShieldAlert, Sparkles, Square } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { apiFetch } from "../api/client";
import type { ContainerInfo, DeployStatus, SystemUnit } from "../api/types";
import { ConfirmModal } from "../components/ConfirmModal";
import { DialogModal } from "../components/DialogModal";
import { ManagementNotice } from "../components/ManagementLayout";
import type { OperationHistory } from "../components/OperationStatus";
import { ProDisclosure } from "../components/ProDisclosure";
import { PageSkeleton } from "../components/Skeleton";
import { SquircleIcon } from "../components/SquircleIcon";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";

const CONTAINER_ROLES: Record<string, { fa: string; en: string }> = {
  "selfhost-nas-caddy": {
    fa: "پروکسی معکوس وب — سرو همین پنل (/) و فایل‌ها (/files/) روی پورت ۸۰",
    en: "Web Reverse Proxy — serves Hub UI (/) and /files/ on port 80",
  },
  filebrowser: {
    fa: "فایل‌منیجر وب و WebDAV (مسیر /files از طریق Caddy)",
    en: "Web File Manager & WebDAV (/files behind Caddy)",
  },
  "immich-server": {
    fa: "گالری عکس و بکاپ موبایل (پورت مستقیم ۲۲۸۳)",
    en: "Photo gallery & mobile backup server (direct port 2283)",
  },
  "immich-machine-learning": {
    fa: "پردازش هوش مصنوعی و جستجوی چهره در Immich",
    en: "Immich smart search & face/clip ML worker",
  },
  "immich-postgres": {
    fa: "دیتابیس PostgreSQL گالری Immich",
    en: "Immich PostgreSQL database",
  },
  "immich-redis": {
    fa: "حافظه صف و کش گالری Immich",
    en: "Immich Redis job queue & cache",
  },
};

const UNIT_ROLES: Record<string, { fa: string; en: string }> = {
  "docker.service": { fa: "موتور اجرای کانتینرهای Docker", en: "Docker container runtime" },
  "smbd.service": { fa: "اشتراک فایل شبکه ویندوز / مک (Samba :445)", en: "Windows / macOS LAN file server (Samba :445)" },
  "nmbd.service": { fa: "کشف نام سرور در شبکه محلی (NetBIOS)", en: "LAN NetBIOS discovery helper" },
  "nas-mirror.timer": { fa: "زمان‌بندی خودکار بکاپ آینه‌ای روی هارد دوم", en: "Scheduled disk-to-disk mirror timer" },
  "selfhost-nas-proxy.service": {
    fa: "پروکسی معکوس وب (سرویس سیستمی) — سرو پنل (/) و فایل‌ها (/files/) روی پورت ۸۰/۴۴۳",
    en: "Native Web Reverse Proxy — serves Hub UI (/) and /files/ on port 80/443",
  },
  "selfhost-nas.service": { fa: "هسته کنترل‌پنل وب + پورت اضطراری :8090", en: "Web control plane + emergency :8090 recovery UI" },
};

const PROTECTED_UNITS = new Set(["selfhost-nas-proxy.service", "selfhost-nas.service", "selfhost-nas-core.service"]);
const BACKUP_CONTAINERS = new Set(["immich-server", "immich-postgres", "immich-redis", "filebrowser"]);

export function ServicesPage({ onNotify, owner = false, operations, onOpenUpdates }: {
  onNotify: (msg: string) => void;
  owner?: boolean;
  operations: OperationHistory | null;
  onOpenUpdates: () => void;
}) {
  const { lang, t } = useI18n();
  const fa = lang === "fa";
  const [containers, setContainers] = useState<ContainerInfo[]>([]);
  const [units, setUnits] = useState<SystemUnit[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [deploy, setDeploy] = useState<DeployStatus | null>(null);
  const [logTitle, setLogTitle] = useState("");
  const [logLines, setLogLines] = useState<string[]>([]);
  const [logQuery, setLogQuery] = useState("");
  const [logErrorsOnly, setLogErrorsOnly] = useState(false);
  const [logOpen, setLogOpen] = useState(false);
  const [logLoading, setLogLoading] = useState(false);
  const [logError, setLogError] = useState("");
  const logRequest = useRef(0);
  const [pendingStop, setPendingStop] = useState<{ kind: "container" | "unit"; name: string } | null>(null);
  const [stopping, setStopping] = useState(false);
  const [stopError, setStopError] = useState("");
  const dockerCap = useId();
  const sysCap = useId();

  const load = () => {
    apiFetch<{ containers: ContainerInfo[]; units: SystemUnit[]; deploy?: DeployStatus }>("/api/services/list")
      .then((d) => {
        setLoadError("");
        setContainers(d.containers);
        setUnits(d.units);
        if (d.deploy) setDeploy(d.deploy);
        setLoaded(true);
      })
      .catch((e) => {
        setLoadError(e instanceof Error ? e.message : "Failed to load services");
      });
  };

  useEffect(() => {
    load();
  }, []);

  useEffect(() => {
    if (logOpen || pendingStop) return;
    const ms = deploy?.running ? 4000 : 12000;
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        load();
      }
    }, ms);
    return () => window.clearInterval(id);
  }, [deploy?.running, logOpen, pendingStop]);

  const runServiceAction = async (kind: "container" | "unit", name: string, action: "start" | "stop" | "restart") => {
    const r = await apiFetch<{ message: string }>(`/api/services/${kind}/${encodeURIComponent(name)}/${action}`, { method: "POST" });
    onNotify(r.message);
    load();
  };

  const actService = async (kind: "container" | "unit", name: string, action: "start" | "stop" | "restart") => {
    try {
      await runServiceAction(kind, name, action);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : "Action failed");
    }
  };

  const openLogs = async (kind: "container" | "unit", name: string) => {
    const request = ++logRequest.current;
    setLogTitle(`${kind === "container" ? t.services.logsTitle : t.services.hostJournalBtn}: ${name}`);
    setLogLines([]);
    setLogQuery("");
    setLogErrorsOnly(false);
    setLogError("");
    setLogLoading(true);
    setLogOpen(true);
    try {
      const target = encodeURIComponent(name);
      const url = kind === "container" ? `/api/services/container/${target}/logs?lines=250` : `/api/system/logs?unit=${target}&lines=160`;
      const r = await apiFetch<{ lines: string[] }>(url);
      if (request === logRequest.current) setLogLines(r.lines);
    } catch (e) {
      if (request === logRequest.current) setLogError(e instanceof Error ? e.message : (lang === "fa" ? "دریافت گزارش ناموفق بود." : "Could not load the logs."));
    } finally {
      if (request === logRequest.current) setLogLoading(false);
    }
  };

  const closeLogs = () => {
    logRequest.current++;
    setLogOpen(false);
  };

  const reconcileStacks = async () => {
    try {
      const r = await apiFetch<{ message: string }>("/api/services/reconcile", {
        method: "POST",
        body: JSON.stringify({ force_hub_manage: false }),
      });
      onNotify(r.message);
      load();
    } catch (e) {
      onNotify(e instanceof Error ? e.message : "Failed to queue deployment");
    }
  };

  const updateStacks = async () => {
    try {
      const r = await apiFetch<{ message: string }>("/api/services/update-stacks", { method: "POST" });
      onNotify(r.message);
      load();
    } catch (e) {
      onNotify(e instanceof Error ? e.message : "Failed to start container update");
    }
  };

  const cleanupSystem = async () => {
    try {
      const r = await apiFetch<{ message: string }>("/api/services/cleanup-system", { method: "POST" });
      onNotify(r.message);
      load();
    } catch (e) {
      onNotify(e instanceof Error ? e.message : "Cleanup failed");
    }
  };

  const filteredLogs = logLines.filter((ln) => {
    if (logErrorsOnly && !/(err|fail|warn|fatal|crit|exception|denied)/i.test(ln)) return false;
    if (logQuery.trim() && !ln.toLowerCase().includes(logQuery.trim().toLowerCase())) return false;
    return true;
  });

  const downloadLog = () => {
    const blob = new Blob([filteredLogs.join("\n")], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "service-logs.txt";
    a.click();
    URL.revokeObjectURL(url);
  };

  const caddy = containers.find((c) => c.name === "selfhost-nas-caddy");
  const proxyUnit = units.find((u) => u.unit === "selfhost-nas-proxy.service");
  const proxyPresent = Boolean(proxyUnit || caddy);
  const proxyRunning = proxyUnit ? proxyUnit.active : Boolean(caddy && caddy.state === "running");
  const hostName = typeof window !== "undefined" ? window.location.hostname : "127.0.0.1";
  const fallbackUrl = `http://${hostName}:8090/`;

  const immichC = containers.find((c) => c.name === "immich-server");
  const fbC = containers.find((c) => c.name === "filebrowser");
  const smbU = units.find((u) => u.unit === "smbd.service");
  const mirrorU = units.find((u) => u.unit === "nas-mirror.timer");
  const backup = operations?.busy && operations.current?.status === "running" && operations.current.kind === "backup"
    ? operations.current : null;
  const pausedWriters = backup?.result?.paused_writers;
  const pausedByBackup = (container: ContainerInfo | undefined) => {
    const observedId = container?.id;
    return Boolean(container?.state === "exited" && observedId && observedId.length >= 12
      && pausedWriters?.[container.name]?.startsWith(observedId)
      && /^Exited \((?:0|143)\)/.test(container.status));
  };
  const backupPauseLabel = fa ? "مکث برای بکاپ" : "Paused for backup";
  const backupOfflineLabel = fa ? "موقتاً در دسترس نیست" : "Temporarily unavailable";
  const sambaWaitingForBackup = smbU?.state === "inactive" && Boolean(pausedWriters && Object.keys(pausedWriters).length);

  const coreCards = [
    {
      key: "immich",
      kind: "immich" as const,
      title: t.wizard.immichTitle,
      desc: t.wizard.immichDesc,
      present: Boolean(immichC),
      running: immichC?.state === "running",
      healthy: Boolean(immichC?.healthy),
      paused: pausedByBackup(immichC),
      writer: true,
      onAction: () => immichC && actService("container", immichC.name, immichC.state === "running" ? "restart" : "start"),
      onStop: () => immichC && setPendingStop({ kind: "container", name: immichC.name }),
    },
    {
      key: "filebrowser",
      kind: "files" as const,
      title: t.wizard.fbTitle,
      desc: t.wizard.fbDesc,
      present: Boolean(fbC),
      running: fbC?.state === "running",
      healthy: Boolean(fbC?.healthy),
      paused: pausedByBackup(fbC),
      writer: true,
      onAction: () => fbC && actService("container", fbC.name, fbC.state === "running" ? "restart" : "start"),
      onStop: () => fbC && setPendingStop({ kind: "container", name: fbC.name }),
    },
    {
      key: "samba",
      kind: "samba" as const,
      title: t.wizard.sambaTitle,
      desc: t.wizard.sambaDesc,
      present: Boolean(smbU),
      running: Boolean(smbU?.active),
      healthy: Boolean(smbU?.active),
      writer: true,
      onAction: () => smbU && actService("unit", smbU.unit, smbU.active ? "restart" : "start"),
      onStop: () => smbU && setPendingStop({ kind: "unit", name: smbU.unit }),
    },
    {
      key: "caddy",
      kind: "os" as const,
      title: t.services.caddyTitle,
      desc: proxyRunning ? t.services.caddyUpDesc : t.services.caddyDownDesc,
      present: proxyPresent,
      running: proxyRunning,
      healthy: proxyRunning,
      onAction: () =>
        proxyUnit
          ? actService("unit", proxyUnit.unit, proxyUnit.active ? "restart" : "start")
          : caddy && actService("container", caddy.name, caddy.state === "running" ? "restart" : "start"),
    },
    ...(mirrorU
      ? [
          {
            key: "mirror",
            kind: "backup" as const,
            title: t.wizard.mirrorTitle,
            desc: t.wizard.mirrorDesc,
            present: true,
            running: mirrorU.active,
            healthy: mirrorU.active,
            onAction: () => actService("unit", mirrorU.unit, mirrorU.active ? "restart" : "start"),
          },
        ]
      : []),
  ];

  if (!loaded) return loadError ? <ManagementNotice tone="error"
    title={fa ? "وضعیت سرویس‌ها در دسترس نیست" : "Service status unavailable"}
    detail={loadError} action={<button type="button" className="btn" onClick={load}>{t.common.refresh}</button>} />
    : <PageSkeleton cards={2} rows={5} />;

  return (
    <>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.services.title}</h1>
          <p className="page-sub">{t.services.sub}</p>
        </div>
        <div className="topbar-group">
          <button type="button" className="btn btn-sm" onClick={load}>
            <RefreshCw size={14} aria-hidden="true" />
            <span>{t.common.refresh}</span>
          </button>
        </div>
      </div>

      {loadError && (
        <div role="alert" className="alert-item alert-error">
          <span>{loadError}</span>
        </div>
      )}
      {!owner && (
        <p role="status" className="field-hint">
          {lang === "fa"
            ? "وضعیت سرویس‌ها برای شما فقط قابل مشاهده است؛ شروع، توقف، به‌روزرسانی و مشاهده لاگ‌ها فقط با مالک اصلی است."
            : "Services are read-only for this account. Starting, stopping, updating, and reading logs require the owner account."}
        </p>
      )}
      {deploy?.error && <div className="alert-item alert-error">{deploy.error}</div>}
      <div className="service-updates-link">
        <button type="button" className="btn btn-sm" onClick={onOpenUpdates}>{t.nav.about}</button>
      </div>

      {proxyPresent && !proxyRunning && (
        <section className="alert-item alert-warn">
          <div className="card-header" style={{ flexWrap: "wrap", inlineSize: "100%" }}>
            <strong style={{ display: "inline-flex", alignItems: "center", gap: "0.45rem", fontSize: "0.92rem" }}>
              <ShieldAlert size={16} aria-hidden="true" />
              {t.services.caddyTitle}
            </strong>
            <div className="topbar-group">
              <StatusBadge kind="danger" label={t.common.offline} />
              {owner && (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => (proxyUnit ? actService("unit", proxyUnit.unit, "start") : caddy && actService("container", caddy.name, "start"))}
                >
                  <Play size={13} aria-hidden="true" /> {t.services.start} Caddy
                </button>
              )}
            </div>
          </div>
          <p className="field-hint" style={{ color: "var(--text-primary)" }}>{t.services.caddyDownDesc}</p>
          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
            {proxyUnit ? (
              <span className="field-hint">
                {lang === "fa"
                  ? "هسته پنل فقط روی localhost (127.0.0.1:8090) گوش می‌دهد؛ در صورت قطع پورت ۸۰، از طریق SSH سرویس selfhost-nas-proxy را راه‌اندازی کنید."
                  : "Core API binds loopback only (127.0.0.1:8090); if port 80 is unreachable, restart selfhost-nas-proxy.service via SSH."}
              </span>
            ) : (
              <>
                <span className="field-hint">{t.services.fallbackUrlHint}</span>
                <code className="badge badge-neutral mono ltr">{fallbackUrl}</code>
              </>
            )}
          </div>
        </section>
      )}

      {backup && <ManagementNotice tone="info" title={fa ? "بکاپ آینه‌ای در حال اجراست" : "Mirror backup in progress"}
        message={fa
          ? "سرویس‌هایی که بکاپ متوقف کرده، پس از پایان کار خودکار برمی‌گردند."
          : "Services paused by the backup resume automatically afterwards."} />}
      <section className="card">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
            <SquircleIcon kind="os" size={18} />
            <h2 className="card-title">{t.services.overviewCardsTitle}</h2>
          </div>
          <span className="badge badge-info">
            {new Intl.NumberFormat(fa ? "fa-IR" : "en").format(coreCards.filter(svc => svc.running).length)}
            {" "}{fa ? "سرویس فعال" : "active"}
          </span>
        </div>

        <div className="card-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(250px, 1fr))" }}>
          {coreCards.map((svc) => {
            const paused = "paused" in svc && svc.paused;
            const writerLocked = Boolean(backup && "writer" in svc && svc.writer);
            const waitingForBackup = svc.key === "samba" && sambaWaitingForBackup;
            return (
            <article key={svc.key} className="service-pill-card">
              <div style={{ display: "flex", flexDirection: "column", gap: "0.45rem" }}>
                <div className="card-header">
                  <div style={{ display: "flex", alignItems: "center", gap: "0.6rem" }}>
                    <SquircleIcon kind={svc.kind} size={18} />
                    <strong style={{ fontSize: "0.94rem" }}>{svc.title}</strong>
                  </div>
                  <StatusBadge
                    kind={!svc.present ? "neutral" : paused || waitingForBackup ? "info" : svc.healthy ? "ok" : svc.running ? "warn" : "danger"}
                    label={!svc.present ? t.common.disabled : paused ? backupPauseLabel : waitingForBackup ? backupOfflineLabel
                      : svc.healthy ? t.common.healthy : svc.running ? t.common.warning : t.common.offline}
                    pulse={svc.present && svc.healthy}
                  />
                </div>
                <p className="field-hint" style={{ color: "var(--text-secondary)", lineHeight: 1.5 }}>{svc.desc}</p>
              </div>
              {owner && svc.present && (
                <div className="topbar-group">
                  <button type="button" className="btn" disabled={writerLocked} onClick={svc.onAction}>
                    {svc.running ? <RotateCw size={13} aria-hidden="true" /> : <Play size={13} aria-hidden="true" />}
                    <span>{svc.running ? t.services.restart : t.services.start}</span>
                  </button>
                  {svc.running && "onStop" in svc && (
                    <button type="button" className="btn" disabled={writerLocked} onClick={svc.onStop}>
                      <Square size={13} aria-hidden="true" />
                      <span>{t.services.stop}</span>
                    </button>
                  )}
                </div>
              )}
            </article>
            );
          })}
        </div>
      </section>

      <ProDisclosure title={t.services.advancedInfraTitle}>
        <div className="topbar-group" style={{ justifyContent: "space-between" }}>
          {owner && (
            <div className="topbar-group">
              <button type="button" className="btn btn-sm btn-primary" disabled={deploy?.running} onClick={reconcileStacks}>
                <Layers size={14} aria-hidden="true" />
                <span>{deploy?.running ? (deploy.message || t.common.loading) : t.services.reconcileBtn}</span>
              </button>
              <button type="button" className="btn btn-sm" disabled={deploy?.running} onClick={updateStacks}>
                <ArrowDownToLine size={14} aria-hidden="true" />
                <span>{t.services.updateAppsBtn}</span>
              </button>
              <button type="button" className="btn btn-sm" onClick={cleanupSystem}>
                <Sparkles size={14} aria-hidden="true" />
                <span>{t.services.cleanupSpaceBtn}</span>
              </button>
            </div>
          )}
          <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", flexWrap: "wrap" }}>
            {proxyUnit ? (
              <span className="field-hint">
                {lang === "fa"
                  ? "پروکسی بومی فعال است (API فقط روی 127.0.0.1:8090)."
                  : "Native proxy active (API binds loopback 127.0.0.1:8090 only)."}
              </span>
            ) : (
              <>
                <span className="field-hint">{t.services.fallbackUrlHint}</span>
                <code className="badge badge-neutral mono ltr">{fallbackUrl}</code>
              </>
            )}
          </div>
        </div>

        <section className="card" style={{ boxShadow: "none" }}>
          <div className="card-header">
            <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
              <SquircleIcon kind="files" size={18} />
              <h2 id={dockerCap} className="card-title">{t.services.dockerTitle}</h2>
            </div>
            <span className="badge badge-info num ltr">{containers.filter((c) => c.state === "running").length}/{containers.length}</span>
          </div>
          <div tabIndex={0} role="region" aria-labelledby={dockerCap} className="table-wrapper">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">{t.services.colContainer}</th>
                  <th scope="col">{t.services.colStatus}</th>
                  <th scope="col">{t.services.colCpu}</th>
                  <th scope="col">{t.services.colMemory}</th>
                  <th scope="col">{t.services.colActions}</th>
                </tr>
              </thead>
              <tbody>
                {containers.map((c) => {
                  const role = CONTAINER_ROLES[c.name]?.[lang];
                  const paused = pausedByBackup(c);
                  const locked = Boolean(backup && BACKUP_CONTAINERS.has(c.name));
                  return (
                  <tr key={c.name}>
                    <th scope="row">
                      <div className="mono ltr">{c.name}</div>
                      {role && <div className="field-hint" style={{ fontWeight: 400, whiteSpace: "normal" }}>{role}</div>}
                    </th>
                    <td>
                      <StatusBadge
                        kind={paused ? "info" : c.state === "running" ? (c.healthy ? "ok" : "warn") : "danger"}
                        label={paused ? backupPauseLabel : c.status || c.state}
                      />
                    </td>
                    <td className="mono num">{c.cpu}</td>
                    <td className="mono num">{c.mem}</td>
                    <td>
                      <div className="topbar-group">
                        {!owner ? (
                          <span className="badge badge-neutral">{lang === "fa" ? "فقط مشاهده" : "Read-only"}</span>
                        ) : (
                          <>
                            {c.name === "selfhost-nas-caddy" ? (
                              <span className="badge badge-os">
                                <Lock size={11} aria-hidden="true" />
                                <span>{lang === "fa" ? "محافظت‌شده" : "Protected"}</span>
                              </span>
                            ) : c.state !== "running" ? (
                              <button type="button" className="btn btn-sm" disabled={locked} onClick={() => actService("container", c.name, "start")}>
                                <Play size={13} aria-hidden="true" /> {t.services.start}
                              </button>
                            ) : (
                              <button type="button" className="btn btn-sm btn-danger" disabled={locked} onClick={() => setPendingStop({ kind: "container", name: c.name })}>
                                <Square size={13} aria-hidden="true" /> {t.services.stop}
                              </button>
                            )}
                            <button type="button" className="btn btn-sm" disabled={locked} onClick={() => actService("container", c.name, "restart")}>
                              <RotateCw size={13} aria-hidden="true" /> {t.services.restart}
                            </button>
                            <button type="button" className="btn btn-sm" onClick={() => void openLogs("container", c.name)}>
                              <FileText size={13} aria-hidden="true" /> {t.services.logs}
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>

        <section className="card" style={{ boxShadow: "none" }}>
          <h2 id={sysCap} className="card-title">{t.services.systemdTitle}</h2>
          <div tabIndex={0} role="region" aria-labelledby={sysCap} className="table-wrapper">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">{t.services.colUnit}</th>
                  <th scope="col">{t.services.colState}</th>
                  <th scope="col">{t.services.colBoot}</th>
                  <th scope="col">{t.services.colActions}</th>
                </tr>
              </thead>
              <tbody>
                {units.map((u) => {
                  const uRole = UNIT_ROLES[u.unit]?.[lang];
                  const samba = u.unit === "smbd.service";
                  const waiting = samba && sambaWaitingForBackup;
                  const locked = Boolean(backup && (samba || u.unit === "docker.service"));
                  return (
                  <tr key={u.unit}>
                    <th scope="row">
                      <div className="mono ltr">{u.unit}</div>
                      {uRole && <div className="field-hint" style={{ fontWeight: 400, whiteSpace: "normal" }}>{uRole}</div>}
                    </th>
                    <td><StatusBadge kind={waiting ? "info" : u.active ? "ok" : "warn"} label={waiting ? backupOfflineLabel : u.state} /></td>
                    <td>{u.enabled ? t.common.enabled : t.common.disabled}</td>
                    <td>
                      <div className="topbar-group">
                        {!owner ? (
                          <span className="badge badge-neutral">{lang === "fa" ? "فقط مشاهده" : "Read-only"}</span>
                        ) : (
                          <>
                            {PROTECTED_UNITS.has(u.unit) ? (
                              <span className="badge badge-os">
                                <Lock size={11} aria-hidden="true" />
                                <span>{lang === "fa" ? "محافظت‌شده" : "Protected"}</span>
                              </span>
                            ) : !u.active ? (
                              <button type="button" className="btn btn-sm" disabled={locked} onClick={() => actService("unit", u.unit, "start")}>
                                <Play size={13} aria-hidden="true" /> {t.services.start}
                              </button>
                            ) : (
                              <button type="button" className="btn btn-sm btn-danger" disabled={locked} onClick={() => setPendingStop({ kind: "unit", name: u.unit })}>
                                <Square size={13} aria-hidden="true" /> {t.services.stop}
                              </button>
                            )}
                            <button type="button" className="btn btn-sm" disabled={locked} onClick={() => actService("unit", u.unit, "restart")}>
                              <RotateCw size={13} aria-hidden="true" /> {t.services.restart}
                            </button>
                            <button type="button" className="btn btn-sm" onClick={() => void openLogs("unit", u.unit)}>
                              <FileText size={13} aria-hidden="true" /> {t.services.hostJournalBtn}
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      </ProDisclosure>

      <DialogModal
        open={logOpen}
        size="lg"
        icon={<FileText size={18} />}
        title={logTitle}
        dismissOnBackdrop
        onClose={closeLogs}
        error={logError}
        closeLabel={t.common.close}
        footer={
          <button type="button" className="btn" onClick={closeLogs}>
            {t.common.close}
          </button>
        }
      >
        <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
          <div className="topbar-group" style={{ justifyContent: "space-between" }}>
            <input
              type="search"
              className="input"
              style={{ flex: "1 1 200px" }}
              placeholder={t.services.logSearch}
              aria-label={t.services.logSearch}
              value={logQuery}
              onChange={(e) => setLogQuery(e.target.value)}
            />
            <label style={{ display: "inline-flex", alignItems: "center", gap: "0.4rem", fontSize: "0.82rem" }}>
              <input type="checkbox" checked={logErrorsOnly} onChange={(e) => setLogErrorsOnly(e.target.checked)} />
              <span>{t.services.logErrorsOnly}</span>
            </label>
            <button type="button" className="btn btn-sm" onClick={downloadLog} disabled={logLoading || !filteredLogs.length}>
              <Download size={13} aria-hidden="true" /> {t.services.logDownload}
            </button>
          </div>
          {logLoading ? (
            <p className="field-hint" role="status">{t.common.loading}</p>
          ) : !logError && (
            <pre className="log-box">{filteredLogs.length ? filteredLogs.join("\n") : (lang === "fa" ? "گزارشی مطابق جست‌وجو پیدا نشد." : "No matching log lines.")}</pre>
          )}
        </div>
      </DialogModal>

      <ConfirmModal
        open={Boolean(pendingStop)}
        title={`${t.services.stopConfirmTitle}: ${pendingStop?.name ?? ""}`}
        message={t.services.stopConfirmMsg}
        bullets={
          pendingStop
            ? lang === "fa"
              ? [
                  pendingStop.name.includes("postgres") || pendingStop.name.includes("redis")
                    ? "توقف دیتابیس یا Redis باعث اختلال فوری در کارکرد کامل گالری Immich می‌شود."
                    : pendingStop.name === "immich-server"
                      ? "اپلیکیشن موبایل Immich و صفحه وب عکس‌ها موقتاً از دسترس خارج می‌شوند."
                      : pendingStop.name === "filebrowser"
                        ? "بخش فایل‌منیجر وب (/files) تا شروع مجدد باز نخواهد شد (فایل‌ها روی دیسک محفوظ می‌مانند)."
                        : pendingStop.name === "smbd.service" || pendingStop.name === "nmbd.service"
                          ? "اشتراک‌های شبکه ویندوز و مک (Samba) موقتاً متوقف می‌شوند (برای کپی یا بکاپ امن لازم است)."
                          : pendingStop.name === "nas-mirror.timer"
                            ? "زمان‌بندی خودکار بکاپ آینه‌ای تا شروع مجدد متوقف می‌شود."
                            : "این سرویس موقتاً متوقف شده و سرویس وابسته از دسترس خارج می‌شود.",
                  "هیچ عکس یا فایلی پاک نمی‌شود و هر زمان بخواهید می‌توانید دوباره دکمه «شروع» را بزنید.",
                ]
              : [
                  `Stopping ${pendingStop.name} temporarily interrupts that service until started again.`,
                  "Your files and databases on disk remain completely intact.",
                ]
            : undefined
        }
        confirmLabel={t.services.stop}
        danger
        requireSecondStep
        busy={stopping}
        error={stopError}
        onCancel={() => {
          setPendingStop(null);
          setStopError("");
        }}
        onConfirm={async () => {
          if (!pendingStop || stopping) return;
          setStopping(true);
          setStopError("");
          try {
            await runServiceAction(pendingStop.kind, pendingStop.name, "stop");
            setPendingStop(null);
          } catch (error) {
            setStopError(error instanceof Error ? error.message : (lang === "fa" ? "توقف سرویس ناموفق بود." : "Could not stop the service."));
          } finally {
            setStopping(false);
          }
        }}
      />
    </>
  );
}
