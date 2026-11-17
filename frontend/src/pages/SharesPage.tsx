import { Check, Copy, ExternalLink, FolderPlus, KeyRound, Lock, Plus, Shield, Trash2, UserPlus, Users } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { apiFetch } from "../api/client";
import type { ImmichUserItem, SambaShareItem, SambaUserItem } from "../api/types";
import { SambaUserModal } from "../components/SambaUserModal";
import { ShareModal } from "../components/ShareModal";
import { SquircleIcon } from "../components/SquircleIcon";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";

interface SharesPayload {
  host_ip: string;
  samba_enabled: boolean;
  smb_conf_path?: string;
  shares: SambaShareItem[];
  users?: SambaUserItem[];
  immich_users?: ImmichUserItem[];
  immich_url?: string;
  connections: { pid: string; user: string; group: string; machine: string }[];
  filebrowser_enabled: boolean;
  web_files_url: string | null;
  webdav_url: string | null;
}

type SharesTab = "shares" | "users" | "guide";

export function SharesPage({ onNotify }: { onNotify?: (msg: string) => void }) {
  const { lang, t } = useI18n();
  const [data, setData] = useState<SharesPayload | null>(null);
  const [tab, setTab] = useState<SharesTab>("shares");
  const [copiedId, setCopiedId] = useState("");
  const [shareModalOpen, setShareModalOpen] = useState(false);
  const [editingShare, setEditingShare] = useState<SambaShareItem | null>(null);
  const [userModalOpen, setUserModalOpen] = useState(false);
  const [passTargetUser, setPassTargetUser] = useState<string | null>(null);
  const connCap = useId();

  const load = () => {
    apiFetch<SharesPayload>("/api/shares/overview").then(setData).catch(() => undefined);
  };

  useEffect(() => {
    load();
  }, []);

  const copyText = (id: string, text: string) => {
    navigator.clipboard?.writeText(text).then(() => {
      setCopiedId(id);
      window.setTimeout(() => setCopiedId(""), 1800);
    }).catch(() => undefined);
  };

  const removeShare = async (name: string) => {
    try {
      const r = await apiFetch<{ message: string }>(`/api/shares/share/${encodeURIComponent(name)}`, { method: "DELETE" });
      onNotify?.(r.message);
      load();
    } catch (ex) {
      onNotify?.(ex instanceof Error ? ex.message : "Failed to remove share");
    }
  };

  const removeUser = async (username: string) => {
    try {
      const r = await apiFetch<{ message: string }>(`/api/shares/users/${encodeURIComponent(username)}`, { method: "DELETE" });
      onNotify?.(r.message);
      load();
    } catch (ex) {
      onNotify?.(ex instanceof Error ? ex.message : "Failed to remove user");
    }
  };

  if (!data) return <div className="card">{t.common.loading}</div>;

  const users = data.users ?? [];
  const immichUsers = data.immich_users ?? [];
  const defaultShareRoot = data.shares[0]?.path ? data.shares[0].path.split("/").slice(0, 3).join("/") : "/mnt/disk1";

  return (
    <>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.shares.title}</h1>
          <p className="page-sub">{t.shares.sub}</p>
        </div>
        <div className="topbar-group">
          {data.samba_enabled && (
            <>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  setPassTargetUser(null);
                  setUserModalOpen(true);
                }}
              >
                <UserPlus size={14} aria-hidden="true" /> {t.shares.newUserBtn}
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => {
                  setEditingShare(null);
                  setShareModalOpen(true);
                }}
              >
                <FolderPlus size={14} aria-hidden="true" /> {t.shares.newShareBtn}
              </button>
            </>
          )}
        </div>
      </div>

      {/* Clear 3-layer isolation banner */}
      <section className="card">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
            <SquircleIcon kind="samba" size={18} />
            <div>
              <h2 className="card-title">{t.shares.isolationBannerTitle}</h2>
              {data.smb_conf_path && <span className="stat-meta mono ltr">{data.smb_conf_path}</span>}
            </div>
          </div>
        </div>
        <div className="card-grid">
          <div className="alert-item alert-info">
            <strong style={{ fontSize: "0.82rem", display: "inline-flex", alignItems: "center", gap: "0.35rem" }}>
              <Users size={14} /> Samba (445)
            </strong>
            <span className="field-hint" style={{ color: "var(--text-primary)" }}>{t.shares.isolationSamba}</span>
          </div>
          <div className="alert-item alert-ok">
            <strong style={{ fontSize: "0.82rem", display: "inline-flex", alignItems: "center", gap: "0.35rem" }}>
              <Shield size={14} /> Immich (2283)
            </strong>
            <span className="field-hint" style={{ color: "var(--text-primary)" }}>{t.shares.isolationImmich}</span>
          </div>
          <div className="alert-item alert-info">
            <strong style={{ fontSize: "0.82rem", display: "inline-flex", alignItems: "center", gap: "0.35rem" }}>
              <Lock size={14} /> WebDAV (/files)
            </strong>
            <span className="field-hint" style={{ color: "var(--text-primary)" }}>{t.shares.isolationFb}</span>
          </div>
        </div>
      </section>

      <div
        role="tablist"
        aria-label={t.shares.title}
        className="tablist"
        onKeyDown={(e) => {
          const order: SharesTab[] = ["shares", "users", "guide"];
          const idx = order.indexOf(tab);
          const isRtl = document.documentElement.dir === "rtl";
          const nextKey = isRtl ? "ArrowLeft" : "ArrowRight";
          const prevKey = isRtl ? "ArrowRight" : "ArrowLeft";
          if (e.key === nextKey) {
            e.preventDefault();
            setTab(order[(idx + 1) % order.length]);
          } else if (e.key === prevKey) {
            e.preventDefault();
            setTab(order[(idx - 1 + order.length) % order.length]);
          }
        }}
      >
        <button type="button" role="tab" tabIndex={tab === "shares" ? 0 : -1} aria-selected={tab === "shares"} onClick={() => setTab("shares")}>
          {t.shares.tabShares}
        </button>
        <button type="button" role="tab" tabIndex={tab === "users" ? 0 : -1} aria-selected={tab === "users"} onClick={() => setTab("users")}>
          {t.shares.tabUsers}
        </button>
        <button type="button" role="tab" tabIndex={tab === "guide" ? 0 : -1} aria-selected={tab === "guide"} onClick={() => setTab("guide")}>
          {t.shares.tabGuide}
        </button>
      </div>

      {/* Tab 1: Samba Shares */}
      <div role="tabpanel" hidden={tab !== "shares"}>
        {data.samba_enabled && (
          <section className="card">
            <div className="card-header">
              <h2 className="card-title">{t.shares.smbShares}</h2>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  setEditingShare(null);
                  setShareModalOpen(true);
                }}
              >
                <Plus size={14} /> {t.shares.newShareBtn}
              </button>
            </div>
            <div className="card-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(330px, 1fr))" }}>
              {data.shares.map((s) => (
                <article key={s.name} className="drive-box">
                  <div className="card-header" style={{ flexWrap: "wrap" }}>
                    <strong style={{ whiteSpace: "nowrap" }}>{s.name}</strong>
                    <div className="topbar-group">
                      <StatusBadge kind={s.read_only ? "warn" : "info"} label={s.read_only ? t.shares.readOnly : t.shares.readWrite} />
                      <StatusBadge kind={s.exists ? "ok" : "warn"} label={<span className="ltr">{s.free_h} free</span>} />
                    </div>
                  </div>
                  {s.description && <span className="stat-meta">{s.description}</span>}
                  <div className="stat-meta mono ltr" style={{ fontSize: "0.75rem" }}>{s.path}</div>

                  <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap", alignItems: "center" }}>
                    <span className="field-hint">{lang === "fa" ? "مجاز:" : "Access:"}</span>
                    {s.guest_ok ? (
                      <StatusBadge kind="warn" label={t.shares.guestAllowed} />
                    ) : s.valid_users.length > 0 ? (
                      s.valid_users.map((u) => (
                        <span key={u} className="badge badge-neutral mono ltr">{u}</span>
                      ))
                    ) : (
                      <span className="badge badge-neutral">{lang === "fa" ? "تنظیم‌نشده" : "Unrestricted"}</span>
                    )}
                  </div>

                  <div className="unc-chip">
                    <code className="unc-code">{s.unc}</code>
                    <button type="button" className="btn btn-sm" onClick={() => copyText(s.name, s.unc)}>
                      {copiedId === s.name ? <Check size={13} /> : <Copy size={13} />}
                      <span>{copiedId === s.name ? t.common.copied : t.common.copy}</span>
                    </button>
                  </div>

                  <div className="topbar-group">
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        setEditingShare(s);
                        setShareModalOpen(true);
                      }}
                    >
                      {t.shares.editShareBtn}
                    </button>
                    {s.in_smb_conf && (
                      <button type="button" className="btn btn-danger btn-sm" onClick={() => removeShare(s.name)}>
                        <Trash2 size={13} aria-hidden="true" /> {t.shares.deleteShareBtn}
                      </button>
                    )}
                  </div>
                </article>
              ))}
            </div>
          </section>
        )}
      </div>

      {/* Tab 2: Users & Access Matrix */}
      <div role="tabpanel" hidden={tab !== "users"}>
        <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
        {data.samba_enabled && (
          <section className="card">
            <div className="card-header">
              <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                <SquircleIcon kind="samba" size={18} />
                <h2 className="card-title">{t.shares.smbUsersTitle}</h2>
              </div>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => {
                  setPassTargetUser(null);
                  setUserModalOpen(true);
                }}
              >
                <UserPlus size={14} /> {t.shares.newUserBtn}
              </button>
            </div>

            <div className="card-grid">
              {users.map((u) => (
                <article key={u.username} className="drive-box">
                  <div className="card-header">
                    <strong className="mono ltr">{u.username}</strong>
                    {u.is_primary_linux_user && <StatusBadge kind="os" label="Primary UID 1000" />}
                  </div>
                  <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                    {u.allowed_shares.length > 0 ? (
                      u.allowed_shares.map((sh) => (
                        <span key={sh.name} className={`badge ${sh.read_only ? "badge-warn" : "badge-ok"} ltr`}>
                          {sh.name} ({sh.read_only ? "RO" : "R/W"})
                        </span>
                      ))
                    ) : (
                      <span className="field-hint">{lang === "fa" ? "بدون دسترسی به پوشه اشتراکی" : "No share permissions assigned yet"}</span>
                    )}
                  </div>
                  <div className="topbar-group">
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        setPassTargetUser(u.username);
                        setUserModalOpen(true);
                      }}
                    >
                      <KeyRound size={13} aria-hidden="true" /> {t.shares.changePassBtn}
                    </button>
                    {!u.is_primary_linux_user && (
                      <button type="button" className="btn btn-danger btn-sm" onClick={() => removeUser(u.username)}>
                        <Trash2 size={13} aria-hidden="true" /> {t.shares.revokeUserBtn}
                      </button>
                    )}
                  </div>
                </article>
              ))}
            </div>
          </section>
        )}

        <section className="card">
          <div className="card-header">
            <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
              <SquircleIcon kind="immich" size={18} />
              <h2 className="card-title">{t.shares.immichUsersTitle}</h2>
            </div>
            {data.immich_url && (
              <a href={`${data.immich_url}/admin/user-management`} target="_blank" rel="noreferrer" className="btn btn-sm">
                <ExternalLink size={14} aria-hidden="true" /> {t.shares.openImmichUsers}
              </a>
            )}
          </div>
          <p className="field-hint">{t.shares.isolationImmich}</p>
          {immichUsers.length > 0 && (
            <div className="vol-list">
              {immichUsers.map((iu) => (
                <div key={iu.email} className="vol-item">
                  <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <strong>{iu.name}</strong>
                    <span className="mono stat-meta ltr">{iu.email}</span>
                  </div>
                  <StatusBadge kind={iu.is_admin ? "os" : "ok"} label={iu.is_admin ? "Immich Admin" : "Mobile Photos Only"} />
                </div>
              ))}
            </div>
          )}
        </section>

        {data.filebrowser_enabled && data.web_files_url && (
          <section className="card">
            <div className="card-header">
              <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                <SquircleIcon kind="files" size={18} />
                <h2 className="card-title">{t.shares.webdavTitle}</h2>
              </div>
              <a href={`${data.web_files_url}settings/users`} target="_blank" rel="noreferrer" className="btn btn-sm">
                <ExternalLink size={14} aria-hidden="true" /> {t.shares.openFbUsers}
              </a>
            </div>
            <p className="field-hint">{t.shares.materialHint}</p>
            {data.webdav_url && (
              <div className="unc-chip">
                <code className="unc-code">{data.webdav_url}</code>
                <button type="button" className="btn btn-sm" onClick={() => copyText("webdav2", data.webdav_url!)}>
                  {copiedId === "webdav2" ? <Check size={13} /> : <Copy size={13} />}
                  <span>{copiedId === "webdav2" ? t.common.copied : t.common.copy}</span>
                </button>
              </div>
            )}
          </section>
        )}
        </div>
      </div>

      {/* Tab 3: Guide & Active Sessions */}
      <div role="tabpanel" hidden={tab !== "guide"}>
        <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
        <section className="accordion" aria-label={t.shares.tabGuide}>
          <details open>
            <summary>{lang === "fa" ? "اتصال در ویندوز (File Explorer)" : "Connect on Windows (File Explorer)"}</summary>
            <div style={{ paddingBlockEnd: "0.85rem", display: "flex", flexDirection: "column", gap: "0.5rem" }}>
              <p className="field-hint">
                {lang === "fa"
                  ? "در نوار آدرس This PC مسیر شبکه را وارد کنید و با نام کاربری و رمز Samba (مثلاً نام کاربری ساخته‌شده در بخش کاربران) وارد شوید:"
                  : "Paste the share path in Windows File Explorer address bar and sign in with a Samba account:"}
              </p>
              <code className="unc-code" style={{ padding: "0.45rem 0.65rem", background: "var(--bg-subtle)", borderRadius: "var(--radius-sm)" }}>
                \\{data.host_ip}\PC-Data
              </code>
            </div>
          </details>

          <details>
            <summary>{lang === "fa" ? "اتصال در مک (Finder) و آیفون (Files)" : "Connect on macOS (Finder) & iOS (Files)"}</summary>
            <div style={{ paddingBlockEnd: "0.85rem", display: "flex", flexDirection: "column", gap: "0.5rem" }}>
              <p className="field-hint">
                {lang === "fa"
                  ? "در Finder کلید Cmd + K را بزنید یا در اپلیکیشن Files آیفون گزینه Connect to Server را انتخاب کنید:"
                  : "Press Cmd + K in macOS Finder or Connect to Server in iOS Files:"}
              </p>
              <code className="unc-code" style={{ padding: "0.45rem 0.65rem", background: "var(--bg-subtle)", borderRadius: "var(--radius-sm)" }}>
                smb://{data.host_ip}/
              </code>
            </div>
          </details>

          {data.filebrowser_enabled && data.webdav_url && (
            <details>
              <summary>{lang === "fa" ? "اتصال در گوشی اندروید (Material Files WebDAV)" : "Connect on Android (Material Files WebDAV)"}</summary>
              <div style={{ paddingBlockEnd: "0.85rem", display: "flex", flexDirection: "column", gap: "0.5rem" }}>
                <p className="field-hint">{t.shares.materialHint}</p>
                <div className="unc-chip">
                  <code className="unc-code">{data.webdav_url}</code>
                  <button type="button" className="btn btn-sm" onClick={() => copyText("webdav", data.webdav_url!)}>
                    {copiedId === "webdav" ? <Check size={13} /> : <Copy size={13} />}
                    <span>{copiedId === "webdav" ? t.common.copied : t.common.copy}</span>
                  </button>
                </div>
              </div>
            </details>
          )}
        </section>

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
        </div>
      </div>

      <ShareModal
        open={shareModalOpen}
        editing={editingShare}
        allUsers={users}
        defaultBasePath={defaultShareRoot}
        onClose={() => setShareModalOpen(false)}
        onSaved={(msg) => {
          onNotify?.(msg);
          load();
        }}
      />

      <SambaUserModal
        open={userModalOpen}
        passwordTargetUser={passTargetUser}
        existingShares={data.shares}
        onClose={() => setUserModalOpen(false)}
        onSaved={(msg) => {
          onNotify?.(msg);
          load();
        }}
      />
    </>
  );
}
