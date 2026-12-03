import { Check, Copy, ExternalLink, FolderCheck, FolderPlus, KeyRound, QrCode, Shield, Trash2, UserPlus } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { apiFetch } from "../api/client";
import type { ImmichUserItem, SambaShareItem, SambaUserItem, ShareLocationOption } from "../api/types";
import { ConfirmModal } from "../components/ConfirmModal";
import { QuickConnectModal } from "../components/QuickConnectModal";
import { SambaUserModal, type SambaUserModalMode } from "../components/SambaUserModal";
import { ShareModal } from "../components/ShareModal";
import { PageSkeleton } from "../components/Skeleton";
import { SquircleIcon } from "../components/SquircleIcon";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";
import { copyTextToClipboard } from "../utils/clipboard";

interface SharesPayload {
  host_ip: string;
  samba_enabled: boolean;
  smb_conf_path?: string;
  shares: SambaShareItem[];
  share_locations?: ShareLocationOption[];
  users?: SambaUserItem[];
  immich_users?: ImmichUserItem[];
  immich_url?: string;
  connections: { pid: string; user: string; group: string; machine: string }[];
  filebrowser_enabled: boolean;
  web_files_url: string | null;
  webdav_url: string | null;
}

type SharesTab = "users" | "shares" | "guide";
const NO_USERS: SambaUserItem[] = [];
const NO_SHARE_LOCATIONS: ShareLocationOption[] = [];

export function SharesPage({ onNotify, owner = false }: { onNotify?: (msg: string) => void; owner?: boolean }) {
  const { lang, t } = useI18n();
  const [data, setData] = useState<SharesPayload | null>(null);
  const [loadError, setLoadError] = useState("");
  const [tab, setTab] = useState<SharesTab>("users");
  const [copiedId, setCopiedId] = useState("");
  const [shareModalOpen, setShareModalOpen] = useState(false);
  const [editingShare, setEditingShare] = useState<SambaShareItem | null>(null);
  const [userModalOpen, setUserModalOpen] = useState(false);
  const [userModalMode, setUserModalMode] = useState<SambaUserModalMode>("create");
  const [userModalTarget, setUserModalTarget] = useState<SambaUserItem | null>(null);
  const [pendingDelete, setPendingDelete] = useState<{ kind: "share" | "user"; name: string } | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [quickConnectOpen, setQuickConnectOpen] = useState(false);
  const connCap = useId();

  const load = () => {
    apiFetch<SharesPayload>("/api/shares/overview")
      .then((d) => {
        setLoadError("");
        setData(d);
      })
      .catch((e) => setLoadError(e instanceof Error ? e.message : "Failed to load shares"));
  };

  useEffect(() => {
    load();
  }, []);

  const copyText = (id: string, text: string) => {
    copyTextToClipboard(text).then((ok) => {
      if (!ok) {
        onNotify?.("Copy failed");
        return;
      }
      setCopiedId(id);
      window.setTimeout(() => setCopiedId(""), 1800);
    });
  };

  const openUserModal = (mode: SambaUserModalMode, target: SambaUserItem | null) => {
    setUserModalMode(mode);
    setUserModalTarget(target);
    setUserModalOpen(true);
  };

  const executePendingDelete = async () => {
    if (!pendingDelete || deleting) return;
    setDeleting(true);
    setDeleteError("");
    try {
      const url =
        pendingDelete.kind === "share"
          ? `/api/shares/share/${encodeURIComponent(pendingDelete.name)}`
          : `/api/shares/users/${encodeURIComponent(pendingDelete.name)}`;
      const r = await apiFetch<{ message: string }>(url, { method: "DELETE" });
      onNotify?.(r.message);
      setPendingDelete(null);
      load();
    } catch (ex) {
      setDeleteError(ex instanceof Error ? ex.message : (lang === "fa" ? "حذف ناموفق بود." : "Delete failed."));
    } finally {
      setDeleting(false);
    }
  };

  if (!data) {
    return loadError ? (
      <div role="alert" className="card">
        <p>{loadError}</p>
        <button type="button" className="btn btn-sm" onClick={load}>{t.common.refresh}</button>
      </div>
    ) : (
      <PageSkeleton cards={4} rows={2} />
    );
  }

  const users = data.users ?? NO_USERS;
  const immichUsers = data.immich_users ?? [];
  const defaultShareRoot = data.shares[0]?.path ? data.shares[0].path.split("/").slice(0, 3).join("/") : "/mnt/disk1";

  return (
    <>
      <span className="visually-hidden" role="status" aria-live="polite">{copiedId ? t.common.copied : ""}</span>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.shares.title}</h1>
          <p className="page-sub">{t.shares.sub}</p>
        </div>
        <button type="button" className="btn btn-sm btn-primary" onClick={() => setQuickConnectOpen(true)}>
          <QrCode size={14} aria-hidden="true" />
          <span>{t.common.quickConnect}</span>
        </button>
      </div>

      {!owner && (
        <p role="status" className="field-hint">
          {lang === "fa"
            ? "ساخت، ویرایش و حذف کاربران شبکه و پوشه‌های اشتراکی فقط با حساب مالک اصلی امکان‌پذیر است."
            : "Creating, editing, or deleting LAN users and shared folders requires the owner account."}
        </p>
      )}

      {/* Clear 2-choice goal selector: Mobile Photos vs LAN PC Folders */}
      <div className="card-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(310px, 1fr))" }}>
        <section className="card">
          <div className="card-header">
            <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
              <SquircleIcon kind="immich" size={18} />
              <h2 className="card-title">{t.shares.goalImmichTitle}</h2>
            </div>
            <Shield size={16} style={{ color: "var(--ok)" }} aria-hidden="true" />
          </div>
          <p className="field-hint" style={{ color: "var(--text-secondary)" }}>{t.shares.goalImmichDesc}</p>
          {data.immich_url && (
            <div>
              <a href={`${data.immich_url}/admin/user-management`} target="_blank" rel="noreferrer" className="btn btn-sm">
                <ExternalLink size={14} aria-hidden="true" /> {t.shares.openImmichUsers}
              </a>
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-header">
            <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
              <SquircleIcon kind="samba" size={18} />
              <h2 className="card-title">{t.shares.goalSambaTitle}</h2>
            </div>
          </div>
          <p className="field-hint" style={{ color: "var(--text-secondary)" }}>{t.shares.goalSambaDesc}</p>
          {owner && data.samba_enabled && (
            <div>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => openUserModal("create", null)}>
                <UserPlus size={14} aria-hidden="true" /> {t.shares.newUserBtn}
              </button>
            </div>
          )}
        </section>
      </div>

      <div
        role="tablist"
        aria-label={t.shares.title}
        className="tablist"
        onKeyDown={(e) => {
          const order: SharesTab[] = ["users", "shares", "guide"];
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
        <button type="button" role="tab" tabIndex={tab === "users" ? 0 : -1} aria-selected={tab === "users"} onClick={() => setTab("users")}>
          {t.shares.tabUsers} ({users.length})
        </button>
        <button type="button" role="tab" tabIndex={tab === "shares" ? 0 : -1} aria-selected={tab === "shares"} onClick={() => setTab("shares")}>
          {t.shares.tabShares} ({data.shares.length})
        </button>
        <button type="button" role="tab" tabIndex={tab === "guide" ? 0 : -1} aria-selected={tab === "guide"} onClick={() => setTab("guide")}>
          {t.shares.tabGuide}
        </button>
      </div>

      {/* Tab 1: Users & Direct Per-User Folder Access */}
      <div role="tabpanel" hidden={tab !== "users"}>
        <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
          {data.samba_enabled && (
            <section className="card">
              <div className="card-header">
                <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
                  <SquircleIcon kind="samba" size={18} />
                  <h2 className="card-title">{t.shares.smbUsersTitle}</h2>
                </div>
              </div>

              <div className="card-grid">
                {users.map((u) => (
                  <article key={u.username} className="drive-box">
                    <div className="card-header">
                      <strong className="mono ltr" style={{ fontSize: "1rem" }}>{u.username}</strong>
                      {u.is_primary_linux_user && <StatusBadge kind="os" label="Primary Admin" />}
                    </div>
                    <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                      {u.allowed_shares.length > 0 ? (
                        u.allowed_shares.map((sh) => (
                          <span key={sh.name} className={`badge ${sh.read_only ? "badge-warn" : "badge-ok"} ltr`}>
                            {sh.name} ({sh.read_only ? "RO" : "R/W"})
                          </span>
                        ))
                      ) : (
                        <span className="field-hint">
                          {lang === "fa" ? "بدون دسترسی به پوشه اشتراکی" : "No folders checked yet"}
                        </span>
                      )}
                    </div>
                    {owner && (
                      <div className="topbar-group">
                        <button type="button" className="btn btn-primary btn-sm" onClick={() => openUserModal("access", u)}>
                          <FolderCheck size={13} aria-hidden="true" /> {t.shares.userAccessBtn}
                        </button>
                        <button type="button" className="btn btn-sm" onClick={() => openUserModal("password", u)}>
                          <KeyRound size={13} aria-hidden="true" /> {t.shares.changePassBtn}
                        </button>
                        {!u.is_primary_linux_user && (
                          <button type="button" className="btn btn-danger btn-sm" onClick={() => setPendingDelete({ kind: "user", name: u.username })}>
                            <Trash2 size={13} aria-hidden="true" /> {t.shares.revokeUserBtn}
                          </button>
                        )}
                      </div>
                    )}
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
            {immichUsers.length > 0 && (
              <div className="vol-list">
                {immichUsers.map((iu) => (
                  <div key={iu.email} className="vol-item">
                    <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                      <strong>{iu.name}</strong>
                      <span className="mono stat-meta ltr">{iu.email}</span>
                    </div>
                    <StatusBadge
                      kind={iu.is_admin ? "os" : "ok"}
                      label={iu.is_admin ? "Immich Admin" : lang === "fa" ? "فقط عکس موبایل" : "Mobile Photos Only"}
                    />
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>

      {/* Tab 2: Shared Folders */}
      <div role="tabpanel" hidden={tab !== "shares"}>
        {data.samba_enabled && (
          <section className="card">
            <div className="card-header">
              <h2 className="card-title">{t.shares.smbShares}</h2>
              {owner && (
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
              )}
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
                  <div className="stat-meta mono ltr" style={{ fontSize: "0.75rem", overflowWrap: "anywhere", whiteSpace: "normal" }}>{s.path}</div>

                  <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap", alignItems: "center" }}>
                    <span className={`badge ${s.web_visible ? "badge-info" : "badge-neutral"}`}>
                      {s.web_visible ? t.shares.webVisibleBadge : t.shares.lanOnlyBadge}
                    </span>
                    {s.auto_backed_up && (
                      <span className="badge badge-ok">{t.shares.mirroredBadge}</span>
                    )}
                  </div>

                  <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap", alignItems: "center" }}>
                    <span className="field-hint">{lang === "fa" ? "مجاز:" : "Access:"}</span>
                    {s.available === false ? (
                      <StatusBadge kind="warn" label={lang === "fa" ? "اشتراک بسته است" : "Share closed"} />
                    ) : s.guest_ok ? (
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
                    {owner && (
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
                    )}
                    {s.web_visible && data.web_files_url && (
                      <a
                        href={data.web_files_url}
                        target="_blank"
                        rel="noreferrer"
                        className="btn btn-sm"
                      >
                        <ExternalLink size={13} aria-hidden="true" />
                        <span>{lang === "fa" ? "باز کردن در وب" : "Web Files"}</span>
                      </a>
                    )}
                    {owner && s.in_smb_conf && (
                      <button type="button" className="btn btn-danger btn-sm" onClick={() => setPendingDelete({ kind: "share", name: s.name })}>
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

      {/* Tab 3: Connection Guide, WebDAV & Active Sessions */}
      <div role="tabpanel" hidden={tab !== "guide"}>
        <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
          <section className="accordion" aria-label={t.shares.tabGuide}>
            <details open>
              <summary>{lang === "fa" ? "اتصال در ویندوز (File Explorer)" : "Connect on Windows (File Explorer)"}</summary>
              <div style={{ paddingBlockEnd: "0.85rem", display: "flex", flexDirection: "column", gap: "0.5rem" }}>
                <p className="field-hint">
                  {lang === "fa"
                    ? "در نوار آدرس This PC مسیر شبکه زیر را وارد کنید و با نام کاربری و رمز ساخته‌شده در تب «کاربران» وارد شوید:"
                    : "Paste this network path in Windows File Explorer and sign in with any LAN user from the Users tab:"}
                </p>
                <code className="unc-code" style={{ padding: "0.45rem 0.65rem", background: "var(--bg-subtle)", borderRadius: "var(--radius-sm)" }}>
                  {data.shares[0]?.unc || `\\\\${data.host_ip}\\CloudData`}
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
                <summary>{t.shares.webdavTitle}</summary>
                <div style={{ paddingBlockEnd: "0.85rem", display: "flex", flexDirection: "column", gap: "0.6rem" }}>
                  <p className="field-hint">{t.shares.materialHint}</p>
                  <div className="unc-chip">
                    <code className="unc-code">{data.webdav_url}</code>
                    <button type="button" className="btn btn-sm" onClick={() => copyText("webdav", data.webdav_url!)}>
                      {copiedId === "webdav" ? <Check size={13} /> : <Copy size={13} />}
                      <span>{copiedId === "webdav" ? t.common.copied : t.common.copy}</span>
                    </button>
                  </div>
                  {data.web_files_url && (
                    <div>
                      <a href={`${data.web_files_url}settings/users`} target="_blank" rel="noreferrer" className="btn btn-sm">
                        <ExternalLink size={14} aria-hidden="true" /> {t.shares.openFbUsers}
                      </a>
                    </div>
                  )}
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
                      <th scope="col">{t.shares.colUser}</th>
                      <th scope="col">{t.shares.colGroup}</th>
                      <th scope="col">{t.shares.colClient}</th>
                      <th scope="col">{t.shares.colPid}</th>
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
        shareLocations={data.share_locations ?? NO_SHARE_LOCATIONS}
        defaultBasePath={defaultShareRoot}
        onClose={() => setShareModalOpen(false)}
        onSaved={(msg) => {
          onNotify?.(msg);
          load();
        }}
      />

      <SambaUserModal
        open={userModalOpen}
        mode={userModalMode}
        targetUser={userModalTarget}
        existingShares={data.shares}
        onClose={() => setUserModalOpen(false)}
        onSaved={(msg) => {
          onNotify?.(msg);
          load();
        }}
      />

      <ConfirmModal
        open={Boolean(pendingDelete)}
        title={pendingDelete?.kind === "share" ? t.shares.confirmDeleteShareTitle : t.shares.confirmDeleteUserTitle}
        message={`${pendingDelete?.name ?? ""}: ${pendingDelete?.kind === "share" ? t.shares.confirmDeleteShareMsg : t.shares.confirmDeleteUserMsg}`}
        confirmLabel={pendingDelete?.kind === "share" ? t.shares.deleteShareBtn : t.shares.revokeUserBtn}
        busy={deleting}
        error={deleteError}
        onCancel={() => {
          setPendingDelete(null);
          setDeleteError("");
        }}
        onConfirm={executePendingDelete}
      />

      <QuickConnectModal
        open={quickConnectOpen}
        onClose={() => setQuickConnectOpen(false)}
        hostIp={data.host_ip}
        immichUrl={data.immich_url}
        webFilesUrl={data.web_files_url}
        shares={data.samba_enabled ? data.shares : []}
      />
    </>
  );
}
