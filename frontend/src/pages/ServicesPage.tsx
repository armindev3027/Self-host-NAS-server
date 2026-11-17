import { FileText, Play, RefreshCw, RotateCw } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { apiFetch } from "../api/client";
import type { ContainerInfo, SystemUnit } from "../api/types";
import { DialogModal } from "../components/DialogModal";
import { SquircleIcon } from "../components/SquircleIcon";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";

export function ServicesPage({ onNotify }: { onNotify: (msg: string) => void }) {
  const { t } = useI18n();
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
              {containers.map((c) => (
                <tr key={c.name}>
                  <th scope="row" className="mono">{c.name}</th>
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
              ))}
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
              {units.map((u) => (
                <tr key={u.unit}>
                  <th scope="row" className="mono">{u.unit}</th>
                  <td><StatusBadge kind={u.active ? "ok" : "warn"} label={u.state} /></td>
                  <td>{u.enabled ? t.common.enabled : t.common.disabled}</td>
                  <td>
                    <button type="button" className="btn btn-sm" onClick={() => actUnit(u.unit, "restart")}>
                      <RotateCw size={13} aria-hidden="true" /> {t.services.restart}
                    </button>
                  </td>
                </tr>
              ))}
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
