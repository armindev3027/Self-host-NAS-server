import { Check, Copy, ExternalLink } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { apiFetch } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";

interface SharesPayload {
  host_ip: string;
  samba_enabled: boolean;
  shares: { name: string; path: string; description: string; unc: string; exists: boolean; free_h: string; total_h: string; pct: number }[];
  connections: { pid: string; user: string; group: string; machine: string }[];
  filebrowser_enabled: boolean;
  web_files_url: string | null;
  webdav_url: string | null;
}

export function SharesPage() {
  const { t } = useI18n();
  const [data, setData] = useState<SharesPayload | null>(null);
  const [copiedId, setCopiedId] = useState("");
  const connCap = useId();

  useEffect(() => {
    apiFetch<SharesPayload>("/api/shares/overview").then(setData).catch(() => undefined);
  }, []);

  const copyText = (id: string, text: string) => {
    navigator.clipboard?.writeText(text).then(() => {
      setCopiedId(id);
      window.setTimeout(() => setCopiedId(""), 1800);
    }).catch(() => undefined);
  };

  if (!data) return <div className="card">{t.common.loading}</div>;

  return (
    <>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.shares.title}</h1>
          <p className="page-sub">{t.shares.sub}</p>
        </div>
      </div>

      {data.filebrowser_enabled && data.webdav_url && (
        <section className="card">
          <div className="card-header">
            <h2 className="card-title">{t.shares.webdavTitle}</h2>
            {data.web_files_url && (
              <a href={data.web_files_url} target="_blank" rel="noreferrer" className="btn btn-primary btn-sm">
                <ExternalLink size={14} aria-hidden="true" /> {t.common.open}
              </a>
            )}
          </div>
          <p className="field-hint">{t.shares.materialHint}</p>
          <div className="card-header" style={{ background: "var(--bg-subtle)", padding: "0.65rem 0.85rem", borderRadius: "var(--radius-sm)" }}>
            <code className="mono ltr" style={{ overflowWrap: "anywhere", fontSize: "0.85rem" }}>{data.webdav_url}</code>
            <button type="button" className="btn btn-sm" onClick={() => copyText("webdav", data.webdav_url!)}>
              {copiedId === "webdav" ? <Check size={14} /> : <Copy size={14} />}
              <span>{copiedId === "webdav" ? t.common.copied : t.common.copy}</span>
            </button>
          </div>
        </section>
      )}

      {data.samba_enabled && (
        <section className="card">
          <h2 className="card-title">{t.shares.smbShares}</h2>
          <div className="card-grid">
            {data.shares.map((s) => (
              <div key={s.name} className="card" style={{ boxShadow: "none", background: "var(--bg-subtle)" }}>
                <div className="card-header">
                  <strong>{s.name}</strong>
                  <StatusBadge kind={s.exists ? "ok" : "warn"} label={<span className="ltr">{s.free_h} free</span>} />
                </div>
                {s.description && <span className="stat-meta">{s.description}</span>}
                <div className="card-header">
                  <code className="mono ltr" style={{ fontSize: "0.8rem" }}>{s.unc}</code>
                  <button type="button" className="btn btn-sm" onClick={() => copyText(s.name, s.unc)}>
                    {copiedId === s.name ? <Check size={13} /> : <Copy size={13} />}
                    <span>{copiedId === s.name ? t.common.copied : t.common.copy}</span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="card">
        <h2 id={connCap} className="card-title">{t.shares.activeClients}</h2>
        {data.connections.length === 0 ? (
          <p className="stat-meta">{t.shares.noClients}</p>
        ) : (
          <div tabIndex={0} role="region" aria-labelledby={connCap} className="table-wrapper">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">User</th>
                  <th scope="col">Group</th>
                  <th scope="col">Client</th>
                  <th scope="col">PID</th>
                </tr>
              </thead>
              <tbody>
                {data.connections.map((c) => (
                  <tr key={c.pid}>
                    <td>{c.user}</td>
                    <td>{c.group}</td>
                    <td className="mono">{c.machine}</td>
                    <td className="mono num">{c.pid}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
