import {
  Activity,
  Bell,
  CheckCheck,
  HardDrive,
  Info,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { useEffect, useState, type KeyboardEvent } from "react";
import { apiFetch } from "../api/client";
import type { NotifCategory, NotificationFeedResponse, NotificationItem } from "../api/types";
import { PageSkeleton } from "../components/Skeleton";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";

type FilterTab = "all" | NotifCategory;

export function NotificationsPage({
  onUnreadChange,
  onNotify,
}: {
  onUnreadChange?: (count: number) => void;
  onNotify: (msg: string) => void;
}) {
  const { lang, t } = useI18n();
  const [feed, setFeed] = useState<NotificationFeedResponse | null>(null);
  const [loadError, setLoadError] = useState("");
  const [cat, setCat] = useState<FilterTab>("all");
  const [unreadOnly, setUnreadOnly] = useState(false);

  const load = async (targetCat: FilterTab = cat, onlyUnread: boolean = unreadOnly) => {
    try {
      setLoadError("");
      const qs = new URLSearchParams({
        category: targetCat,
        unread_only: onlyUnread ? "true" : "false",
        limit: "120",
      });
      const res = await apiFetch<NotificationFeedResponse>(`/api/notifications?${qs}`);
      setFeed(res);
      onUnreadChange?.(res.unread_count);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "Failed to load notifications");
    }
  };

  useEffect(() => {
    load(cat, unreadOnly);
  }, [cat, unreadOnly]);

  const markRead = async (ids?: string[]) => {
    try {
      const res = await apiFetch<{ ok: boolean; unread_count: number }>("/api/notifications/read", {
        method: "POST",
        body: JSON.stringify({ ids: ids ?? null }),
      });
      onUnreadChange?.(res.unread_count);
      await load(cat, unreadOnly);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : "Failed to update notifications");
    }
  };

  const clearList = async () => {
    try {
      await apiFetch(`/api/notifications?category=${encodeURIComponent(cat)}`, { method: "DELETE" });
      onNotify(t.notifications.clearAll);
      await load(cat, unreadOnly);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : "Failed to clear notifications");
    }
  };

  const tabs: { key: FilterTab; label: string; badge?: number }[] = [
    { key: "all", label: t.notifications.tabAll, badge: feed?.unread_count ?? 0 },
    { key: "backups", label: t.notifications.tabBackups, badge: feed?.unread_by_category?.backups ?? 0 },
    { key: "storage", label: t.notifications.tabStorage, badge: feed?.unread_by_category?.storage ?? 0 },
    { key: "services", label: t.notifications.tabServices, badge: feed?.unread_by_category?.services ?? 0 },
    { key: "security", label: t.notifications.tabSecurity, badge: feed?.unread_by_category?.security ?? 0 },
  ];

  const onTabKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const idx = tabs.findIndex((tb) => tb.key === cat);
    if (idx < 0) return;
    let nextIdx = -1;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % tabs.length;
    else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = tabs.length - 1;
    if (nextIdx >= 0) {
      e.preventDefault();
      const targetKey = tabs[nextIdx].key;
      setCat(targetKey);
      const btn = e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')[nextIdx];
      btn?.focus();
      btn?.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  };

  if (!feed) {
    return loadError ? (
      <div role="alert" className="card">
        <p>{loadError}</p>
        <button type="button" className="btn btn-sm" onClick={() => void load(cat, unreadOnly)}>{t.common.refresh}</button>
      </div>
    ) : (
      <PageSkeleton cards={0} rows={5} />
    );
  }

  const sevKind = (sev: NotificationItem["severity"]) =>
    sev === "error" ? "danger" : sev === "warn" ? "warn" : sev === "resolved" ? "ok" : "info";

  const sevLabel = (sev: NotificationItem["severity"]) =>
    sev === "error"
      ? t.notifications.severityError
      : sev === "warn"
        ? t.notifications.severityWarn
        : sev === "resolved"
          ? t.notifications.severityResolved
          : t.notifications.severityInfo;

  const CatIcon = ({ category }: { category: NotifCategory }) => {
    if (category === "backups") return <ShieldCheck size={16} aria-hidden="true" />;
    if (category === "storage") return <HardDrive size={16} aria-hidden="true" />;
    if (category === "security") return <ShieldAlert size={16} aria-hidden="true" />;
    return <Activity size={16} aria-hidden="true" />;
  };

  return (
    <>
      <div className="page-head">
        <div>
          <h1 className="page-title">{t.notifications.title}</h1>
          <p className="page-sub">{t.notifications.sub}</p>
        </div>
        <div className="topbar-group">
          <button
            type="button"
            className="btn btn-sm"
            disabled={feed.unread_count === 0}
            onClick={() => markRead()}
          >
            <CheckCheck size={14} aria-hidden="true" /> {t.notifications.markAllRead}
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={feed.items.length === 0}
            onClick={clearList}
          >
            <Trash2 size={14} aria-hidden="true" /> {t.notifications.clearAll}
          </button>
          <button type="button" className="btn btn-sm" onClick={() => load(cat, unreadOnly)}>
            <RefreshCw size={14} aria-hidden="true" /> {t.common.refresh}
          </button>
        </div>
      </div>

      <section className="card">
        <div className="card-header notif-head-controls" style={{ flexWrap: "wrap" }}>
          <div role="tablist" aria-label={t.notifications.title} className="tablist notif-tablist" onKeyDown={onTabKeyDown}>
            {tabs.map((tb) => (
              <button
                key={tb.key}
                type="button"
                role="tab"
                id={`notif-tab-${tb.key}`}
                aria-selected={cat === tb.key}
                onClick={(e) => {
                  setCat(tb.key);
                  e.currentTarget.scrollIntoView({ block: "nearest", inline: "nearest" });
                }}
              >
                <span>{tb.label}</span>
                {Boolean(tb.badge && tb.badge > 0) && (
                  <span className="badge badge-danger" style={{ marginInlineStart: "0.4rem", padding: "0.08rem 0.42rem", fontSize: "0.7rem" }}>
                    {tb.badge}
                  </span>
                )}
              </button>
            ))}
          </div>

          <label className={`pill-check ${unreadOnly ? "active" : ""}`}>
            <input type="checkbox" checked={unreadOnly} onChange={(e) => setUnreadOnly(e.target.checked)} />
            <span>{t.notifications.unreadOnly}</span>
          </label>
        </div>

        <div role="tabpanel" aria-labelledby={`notif-tab-${cat}`}>
          {feed.items.length === 0 ? (
            <div style={{ padding: "2rem 1rem", textAlign: "center", display: "flex", flexDirection: "column", alignItems: "center", gap: "0.5rem" }}>
              <Bell size={28} style={{ color: "var(--text-muted)", opacity: 0.6 }} aria-hidden="true" />
              <div className="stat-meta">{t.notifications.empty}</div>
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: "0.55rem" }}>
              {feed.items.map((n) => {
                const title = lang === "fa" ? n.title_fa : n.title_en;
                const detail = lang === "fa" ? n.detail_fa : n.detail_en;
                const alertTone =
                  n.severity === "error"
                    ? "alert-error"
                    : n.severity === "warn"
                      ? "alert-warn"
                      : n.severity === "resolved"
                        ? "alert-ok"
                        : "alert-info";
                return (
                  <article
                    key={n.id}
                    className={`alert-item ${alertTone}`}
                    style={{
                      opacity: n.read ? 0.78 : 1,
                      cursor: n.read ? "default" : "pointer",
                      borderInlineStartWidth: n.read ? "1px" : "3px",
                    }}
                    onClick={() => {
                      if (!n.read) markRead([n.id]);
                    }}
                  >
                    <div className="card-header" style={{ flexWrap: "wrap", gap: "0.5rem" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                        <CatIcon category={n.category} />
                        <strong style={{ fontSize: "0.88rem" }}>{title}</strong>
                        <StatusBadge kind={sevKind(n.severity)} label={sevLabel(n.severity)} />
                        {!n.read && <span className="pulse-dot" title={t.notifications.badgeUnread} />}
                      </div>
                      <span className="stat-meta mono ltr" style={{ fontSize: "0.74rem" }}>{n.ts}</span>
                    </div>
                    {detail && (
                      <div className="field-hint" style={{ color: "var(--text-primary)" }}>
                        <Info size={12} style={{ verticalAlign: "middle", marginInlineEnd: "0.3rem", opacity: 0.7 }} aria-hidden="true" />
                        {detail}
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </div>
      </section>
    </>
  );
}
