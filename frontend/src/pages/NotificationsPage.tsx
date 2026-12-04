import { Activity, Bell, BellOff, Check, CheckCheck, HardDrive, RefreshCw, ShieldAlert, ShieldCheck, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { apiFetch } from "../api/client";
import type { NotifCategory, NotificationFeedResponse, NotificationItem } from "../api/types";
import { ConfirmModal } from "../components/ConfirmModal";
import { ManagementHeader, ManagementNotice } from "../components/ManagementLayout";
import { PageSkeleton } from "../components/Skeleton";
import { StatusBadge, type BadgeKind } from "../components/StatusBadge";
import { useI18n } from "../i18n";

type Category = "all" | NotifCategory;

const categoryIcons = { backups: ShieldCheck, storage: HardDrive, services: Activity, security: ShieldAlert };
const severityKinds: Record<NotificationItem["severity"], BadgeKind> = { error: "danger", warn: "warn", resolved: "ok", info: "info" };

export function NotificationsPage({ onUnreadChange, onNotify }: {
  onUnreadChange?: (count: number) => void;
  onNotify: (msg: string) => void;
}) {
  const { lang, t } = useI18n();
  const fa = lang === "fa";
  const number = new Intl.NumberFormat(fa ? "fa-IR" : "en");
  const date = new Intl.DateTimeFormat(fa ? "fa-IR" : "en", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" });
  const [feed, setFeed] = useState<{ data: NotificationFeedResponse; category: Category; unreadOnly: boolean } | null>(null);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [category, setCategory] = useState<Category>("all");
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState(false);
  const [clearTarget, setClearTarget] = useState<Category | null>(null);
  const [clearError, setClearError] = useState("");

  useEffect(() => {
    const request = new AbortController();
    const query = new URLSearchParams({ category, unread_only: String(unreadOnly), limit: "120" });
    setLoadError("");
    setLoading(true);
    apiFetch<NotificationFeedResponse>(`/api/notifications?${query}`, {
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(12000)]),
    }).then(data => {
      if (request.signal.aborted) return;
      setFeed({ data, category, unreadOnly });
      onUnreadChange?.(data.unread_count);
    }).catch((error: unknown) => {
      if (!request.signal.aborted) {
        setLoadError(error instanceof Error ? error.message : (fa ? "دریافت اعلان‌ها ناموفق بود." : "Could not load notifications."));
      }
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false);
    });
    return () => request.abort();
  }, [category, unreadOnly, refresh, onUnreadChange, fa]);

  const reload = () => setRefresh(previous => previous + 1);
  const markRead = async (item?: NotificationItem) => {
    if (pending) return;
    setPending(true);
    setActionError("");
    try {
      const { unread_count } = await apiFetch<{ unread_count: number }>("/api/notifications/read", {
        method: "POST",
        body: JSON.stringify({ ids: item ? [item.id] : null }),
      });
      onUnreadChange?.(unread_count);
      reload();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : (fa ? "ثبت وضعیت خواندن ناموفق بود." : "Could not mark notifications as read."));
    } finally {
      setPending(false);
    }
  };

  const clearList = async () => {
    if (!clearTarget || pending) return;
    setPending(true);
    setClearError("");
    try {
      await apiFetch(`/api/notifications?category=${encodeURIComponent(clearTarget)}`, { method: "DELETE" });
      setClearTarget(null);
      onNotify(fa ? "اعلان‌ها پاک شدند." : "Notifications cleared.");
      reload();
    } catch (error) {
      setClearError(error instanceof Error ? error.message : (fa ? "پاک کردن اعلان‌ها ناموفق بود." : "Could not clear notifications."));
    } finally {
      setPending(false);
    }
  };

  const labels: Record<Category, string> = {
    all: t.notifications.tabAll,
    backups: fa ? "بکاپ" : "Backups",
    storage: fa ? "ذخیره‌سازی" : "Storage",
    services: t.notifications.tabServices,
    security: fa ? "امنیت" : "Security",
  };
  const categories: Category[] = ["all", "backups", "storage", "services", "security"];
  const severityLabels: Record<NotificationItem["severity"], string> = {
    error: t.notifications.severityError,
    warn: t.notifications.severityWarn,
    resolved: t.notifications.severityResolved,
    info: t.notifications.severityInfo,
  };
  const activeFeed = feed?.category === category && feed.unreadOnly === unreadOnly ? feed.data : null;
  const unreadTotal = feed?.data.unread_count ?? 0;
  const hasNotifications = Boolean(activeFeed?.items.length || (category === "all" && activeFeed?.total));
  const title = fa ? "مرکز اعلان‌ها" : "Notifications";
  const refreshButton = <button type="button" className="btn" disabled={loading || pending} onClick={reload}>
    <RefreshCw size={16} aria-hidden="true" />{t.common.refresh}
  </button>;

  return (
    <div className="management-page notifications-page">
      <ManagementHeader title={title} icon={Bell}
        description={feed
          ? <span className="notification-summary"><span className="unread-count">{number.format(unreadTotal)}</span>{t.notifications.badgeUnread}</span>
          : undefined}
        actions={<>
          <button type="button" className="btn" disabled={loading || pending || unreadTotal === 0} onClick={() => void markRead()}>
            <CheckCheck size={16} aria-hidden="true" /> {fa ? "خواندن همه" : t.notifications.markAllRead}
          </button>
          {refreshButton}
        </>}
      />

      <section className="card notifications-feed" aria-label={title} aria-busy={loading}>
        <div className="notification-controls">
          <div className="notification-filters" role="group" aria-label={fa ? "دستهٔ اعلان" : "Notification category"}>
            {categories.map(key => {
              const unread = key === "all" ? unreadTotal : feed?.data.unread_by_category?.[key] ?? 0;
              return (
                <button key={key} type="button" className="btn notification-filter" aria-pressed={category === key}
                  aria-label={unread ? `${labels[key]} · ${number.format(unread)} ${t.notifications.badgeUnread}` : labels[key]}
                  onClick={() => setCategory(key)}>
                  {labels[key]}
                  {unread > 0 && <span className="unread-count" aria-hidden="true">{number.format(unread)}</span>}
                </button>
              );
            })}
          </div>
          <div className="notification-options">
            <label className="management-option">
              <input type="checkbox" checked={unreadOnly} onChange={event => setUnreadOnly(event.target.checked)} />
              {t.notifications.unreadOnly}
            </label>
            <button type="button" className="btn notification-clear" disabled={loading || pending || !hasNotifications} onClick={() => {
              setClearError("");
              setClearTarget(category);
            }}>
              <Trash2 size={16} aria-hidden="true" />{fa ? "پاک کردن اعلان‌ها" : t.notifications.clearAll}
            </button>
          </div>
        </div>

        {loadError && <ManagementNotice title={fa ? "اعلان‌ها به‌روز نشدند" : "Could not refresh notifications"} detail={loadError} />}
        {actionError && <ManagementNotice tone="error" title={fa ? "ثبت تغییر ناموفق بود" : "Could not save your change"} detail={actionError} />}
        {!activeFeed && loading && <PageSkeleton cards={0} rows={4} />}
        {activeFeed && !activeFeed.items.length && <div className="notification-empty">
          <BellOff size={25} aria-hidden="true" />
          <p>{unreadOnly ? (fa ? "اعلان خوانده‌نشده‌ای در این دسته نیست." : "There are no unread notifications in this category.") : t.notifications.empty}</p>
        </div>}
        {Boolean(activeFeed?.items.length) && <ul className="notification-list">
          {activeFeed?.items.map(item => {
            const Icon = categoryIcons[item.category] ?? Bell;
            const headline = fa ? item.title_fa : item.title_en;
            const detail = fa ? item.detail_fa : item.detail_en;
            const machineTime = item.ts.replace(" ", "T");
            const wallTime = new Date(machineTime + "Z");
            return (
              <li key={item.id} className="notification-row" data-unread={!item.read || undefined}>
                <span className="notification-symbol" aria-hidden="true"><Icon size={17} /></span>
                <article className="notification-copy">
                  <div className="notification-meta">
                    <StatusBadge kind={severityKinds[item.severity]} label={severityLabels[item.severity]} />
                    <time dateTime={machineTime}>{Number.isNaN(wallTime.getTime()) ? item.ts : date.format(wallTime)}</time>
                    {!item.read && <span className="notification-new">{t.notifications.badgeUnread}</span>}
                  </div>
                  <h2>{headline}</h2>
                  {detail && <p>{detail}</p>}
                </article>
                {!item.read && (
                  <button type="button" className="btn notification-mark" disabled={pending}
                    title={fa ? "علامت‌گذاری به‌عنوان خوانده‌شده" : "Mark as read"}
                    aria-label={fa ? `خوانده شد: ${headline}` : `Mark as read: ${headline}`}
                    onClick={() => void markRead(item)}>
                    <Check size={17} aria-hidden="true" />
                  </button>
                )}
              </li>
            );
          })}
        </ul>}
      </section>

      <ConfirmModal open={clearTarget !== null} requireSecondStep={false} busy={pending} error={clearError}
        title={fa ? "پاک کردن اعلان‌ها" : "Clear notifications"}
        message={clearTarget && clearTarget !== "all"
          ? (fa ? `همهٔ اعلان‌های دستهٔ «${labels[clearTarget]}» پاک می‌شوند.` : `All notifications in ${labels[clearTarget]} will be removed.`)
          : (fa ? "همهٔ اعلان‌ها در همهٔ دسته‌ها پاک می‌شوند." : "All notifications in every category will be removed.")}
        confirmLabel={fa ? "پاک کردن" : "Clear notifications"} onConfirm={() => void clearList()} onCancel={() => setClearTarget(null)}
      />
    </div>
  );
}
