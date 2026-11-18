import { FileText, Play, RefreshCw, RotateCw, ShieldAlert, ShieldCheck } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { apiFetch } from "../api/client";
import type { ContainerInfo, SystemUnit } from "../api/types";
import { DialogModal } from "../components/DialogModal";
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
  "selfhost-nas.service": { fa: "هسته کنترل‌پنل وب + پورت اضطراری :8090", en: "Web control plane + emergency :8090 recovery UI" },
};

export function ServicesPage({ onNotify }: { onNotify: (msg: string) => void }) {
  const { lang, t } = useI18n();
  const [containers, setContainers] = useState<ContainerInfo[]>([]);
  const [units, setUnits] = useState<SystemUnit[]>([]);
  const [logTitle, setLogTitle] = useState("");
  const [logLines, setLogLines] = useState<string[]>([]);
  const [logOpen, setLogOpen] = useState(false);
  const dockerCap = useId();
  const sysCap = useId();

  const load = () => {
    apiFetch<{ containers: ContainerInfo[]; units: SystemUnit[] }>("/api/services/list")
      .then((d) => {
        setContainers(d.containers);
        setUnits(d.units);
      })
      .catch(() => undefined);
  };

  useEffect(() => {
    load();
  }, []);

  const actContainer = async (name: string, action: "start" | "restart") => {
    try {
      const r = await apiFetch<{ message: string }>(`/api/services/container/${encodeURIComponent(name)}/${action}`, { method: "POST" });
      onNotify(r.message);
      load();
    } catch (e) {
      onNotify(e instanceof Error ? e.message : "Action failed");
    }
  };

  const actUnit = async (unit: string, action: "start" | "restart") => {
    try {
      const r = await apiFetch<{ message: string }>(`/api/services/unit/${encodeURIComponent(unit)}/${action}`, { method: "POST" });
      onNotify(r.message);
      load();
    } catch (e) {
      onNotify(e instanceof Error ? e.message : "Action failed");
    }
  };

  const openContainerLogs = async (name: string) => {
    setLogTitle(`${t.services.logsTitle}: ${name}`);
    setLogLines([t.common.loading]);
    setLogOpen(true);
    try {
      const r = await apiFetch<{ lines: string[] }>(`/api/services/container/${encodeURIComponent(name)}/logs?lines=140`);
      setLogLines(r.lines.length ? r.lines : ["(empty)"]);
    } catch (e) {
      setLogLines([e instanceof Error ? e.message : "Failed to fetch logs"]);
    }
  };

  const caddy = containers.find((c) => c.name === "selfhost-nas-caddy");
  const caddyRunning = caddy?.state === "running";
  const hostName = typeof window !== "undefined" ? window.location.hostname : "127.0.0.1";
  const fallbackUrl = `http://${hostName}:8090/`;

  return (
    <>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.services.title}</h1>
          <p className="page-sub">{t.services.sub}</p>
        </div>
        <button type="button" className="btn btn-sm" onClick={load}>
          <RefreshCw size={14} aria-hidden="true" />
          <span>{t.common.refresh}</span>
        </button>
      </div>

      {caddy && (
        <section className={`alert-item ${caddyRunning ? "alert-ok" : "alert-warn"}`}>
          <div className="card-header" style={{ flexWrap: "wrap", inlineSize: "100%" }}>
            <strong style={{ display: "inline-flex", alignItems: "center", gap: "0.45rem", fontSize: "0.92rem" }}>
              {caddyRunning ? <ShieldCheck size={16} aria-hidden="true" /> : <ShieldAlert size={16} aria-hidden="true" />}
              {t.services.caddyTitle}
            </strong>
            <div className="topbar-group">
              <StatusBadge kind={caddyRunning ? "ok" : "danger"} label={caddyRunning ? t.common.healthy : t.common.offline} pulse={caddyRunning} />
              {!caddyRunning && (
                <button type="button" className="btn btn-primary btn-sm" onClick={() => actContainer(caddy.name, "start")}>
                  <Play size={13} aria-hidden="true" /> {t.services.start} Caddy
                </button>
              )}
            </div>
          </div>
          <p className="field-hint" style={{ color: "var(--text-primary)" }}>
            {caddyRunning ? t.services.caddyUpDesc : t.services.caddyDownDesc}
          </p>
          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
            <span className="field-hint">{t.services.fallbackUrlHint}</span>
            <code className="badge badge-neutral mono ltr">{fallbackUrl}</code>
          </div>
        </section>
      )}

      <section className="card">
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
                <th scope="col">Container</th>
                <th scope="col">Status</th>
                <th scope="col">CPU</th>
                <th scope="col">Memory</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {containers.map((c) => {
                const role = CONTAINER_ROLES[c.name]?.[lang];
                return (
                <tr key={c.name}>
                  <th scope="row">
                    <div className="mono ltr">{c.name}</div>
                    {role && <div className="field-hint" style={{ fontWeight: 400, whiteSpace: "normal" }}>{role}</div>}
                  </th>
                  <td>
                    <StatusBadge
                      kind={c.state === "running" ? (c.healthy ? "ok" : "warn") : "danger"}
                      label={c.status || c.state}
                    />
                  </td>
                  <td className="mono num">{c.cpu}</td>
                  <td className="mono num">{c.mem}</td>
                  <td>
                    <div className="topbar-group">
                      {c.state !== "running" && (
                        <button type="button" className="btn btn-sm" onClick={() => actContainer(c.name, "start")}>
                          <Play size={13} aria-hidden="true" /> {t.services.start}
                        </button>
                      )}
                      <button type="button" className="btn btn-sm" onClick={() => actContainer(c.name, "restart")}>
                        <RotateCw size={13} aria-hidden="true" /> {t.services.restart}
                      </button>
                      <button type="button" className="btn btn-sm" onClick={() => openContainerLogs(c.name)}>
                        <FileText size={13} aria-hidden="true" /> {t.services.logs}
                      </button>
                    </div>
                  </td>
                </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <h2 id={sysCap} className="card-title">{t.services.systemdTitle}</h2>
        <div tabIndex={0} role="region" aria-labelledby={sysCap} className="table-wrapper">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Unit</th>
                <th scope="col">State</th>
                <th scope="col">Boot</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {units.map((u) => {
                const uRole = UNIT_ROLES[u.unit]?.[lang];
                return (
                <tr key={u.unit}>
                  <th scope="row">
                    <div className="mono ltr">{u.unit}</div>
                    {uRole && <div className="field-hint" style={{ fontWeight: 400, whiteSpace: "normal" }}>{uRole}</div>}
                  </th>
                  <td><StatusBadge kind={u.active ? "ok" : "warn"} label={u.state} /></td>
                  <td>{u.enabled ? t.common.enabled : t.common.disabled}</td>
                  <td>
                    <button type="button" className="btn btn-sm" onClick={() => actUnit(u.unit, "restart")}>
                      <RotateCw size={13} aria-hidden="true" /> {t.services.restart}
                    </button>
                  </td>
                </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <DialogModal open={logOpen} title={logTitle} onClose={() => setLogOpen(false)} closeLabel={t.common.close}>
        <pre className="log-box">{logLines.join("\n")}</pre>
      </DialogModal>
    </>
  );
}
