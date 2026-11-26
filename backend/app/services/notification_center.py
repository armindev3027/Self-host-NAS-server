"""Persistent categorized notification feed and health transition tracker."""

from __future__ import annotations

from contextlib import contextmanager
import datetime
import json
import os
import secrets
import threading
from pathlib import Path
from typing import Any, Literal

from ..config import HubConfig
from .atomic_file import replace_bytes
from .notifications import send_alert_notification

NotifCategory = Literal["backups", "storage", "services", "security"]
NotifSeverity = Literal["error", "warn", "info", "resolved"]

_NOTIF_LOCK = threading.Lock()
_MAX_ITEMS = 250

# Tracks active health alert codes in memory so only transitions emit notifications.
_ACTIVE_ALERTS: dict[str, dict[str, Any]] = {}
_TRACKER_INITIALIZED = False

_PAGE_TO_CATEGORY: dict[str, NotifCategory] = {
    "backups": "backups",
    "storage": "storage",
    "services": "services",
    "shares": "services",
    "settings": "security",
    "overview": "services",
}


def get_notif_file() -> Path:
    return Path(os.environ.get("SELFHOST_NAS_NOTIF_FILE", "/etc/selfhost-nas/notifications.jsonl"))


def _read_all_unlocked() -> list[dict[str, Any]]:
    path = get_notif_file()
    if not path.is_file():
        return []
    items: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                ln = line.strip()
                if not ln:
                    continue
                try:
                    obj = json.loads(ln)
                    if isinstance(obj, dict) and "id" in obj:
                        items.append(obj)
                except json.JSONDecodeError:
                    continue
    except OSError:
        return []
    return items[-_MAX_ITEMS:]


@contextmanager
def _cross_process_lock():
    path = get_notif_file().with_suffix(".jsonl.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock_file:
        if os.name == "posix":
            import fcntl
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "posix":
                import fcntl
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _write_all_unlocked(items: list[dict[str, Any]]) -> None:
    path = get_notif_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    capped = items[-_MAX_ITEMS:]
    payload = "".join(json.dumps(obj, ensure_ascii=False) + "\n" for obj in capped).encode("utf-8")
    replace_bytes(path, payload, 0o600)


def reset_tracker_for_tests() -> None:
    global _TRACKER_INITIALIZED
    with _NOTIF_LOCK:
        _ACTIVE_ALERTS.clear()
        _TRACKER_INITIALIZED = False


def add_notification(
    cfg: HubConfig | None,
    *,
    category: NotifCategory,
    severity: NotifSeverity,
    title_en: str,
    title_fa: str,
    detail_en: str = "",
    detail_fa: str = "",
    code: str = "",
    source: str = "hub",
    dispatch_external: bool = False,
) -> dict[str, Any]:
    """Append a structured notification item cleanly and optionally forward via Telegram/Webhook."""
    item = {
        "id": f"n_{int(datetime.datetime.now().timestamp() * 1000)}_{secrets.token_hex(3)}",
        "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "category": category,
        "severity": severity,
        "code": code,
        "title_en": title_en,
        "title_fa": title_fa,
        "detail_en": detail_en,
        "detail_fa": detail_fa,
        "source": source,
        "read": False,
    }
    with _NOTIF_LOCK, _cross_process_lock():
        items = _read_all_unlocked()
        items.append(item)
        _write_all_unlocked(items)

    if dispatch_external and cfg is not None:
        notif = cfg.notifications
        should_send = (
            (category == "security" and notif.notify_on_security)
            or (category == "backups" and severity == "error" and notif.notify_on_backup_fail)
            or (category == "backups" and severity in ("info", "resolved") and notif.notify_on_backup_success)
            or (category in ("storage", "services") and notif.notify_on_health_warn)
        )
        if should_send:
            lang = cfg.app.language
            t_txt = title_fa if lang == "fa" else title_en
            d_txt = detail_fa if lang == "fa" else detail_en
            if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("SELFHOST_NAS_SKIP_BG_DEPLOY"):
                send_alert_notification(cfg, t_txt, d_txt)
            else:
                threading.Thread(
                    target=send_alert_notification,
                    args=(cfg, t_txt, d_txt),
                    daemon=True,
                    name="nas-notif-dispatch",
                ).start()

    return item


def list_notifications(
    *,
    category: str | None = None,
    severity: str | None = None,
    unread_only: bool = False,
    limit: int = 100,
) -> dict[str, Any]:
    """Return newest-first notifications with category & unread totals."""
    with _NOTIF_LOCK, _cross_process_lock():
        all_items = _read_all_unlocked()

    unread_total = sum(1 for x in all_items if not x.get("read"))
    by_category: dict[str, int] = {"backups": 0, "storage": 0, "services": 0, "security": 0}
    for x in all_items:
        cat = str(x.get("category") or "services")
        if cat in by_category and not x.get("read"):
            by_category[cat] += 1

    filtered = list(reversed(all_items))
    if category and category != "all":
        filtered = [x for x in filtered if x.get("category") == category]
    if severity and severity != "all":
        filtered = [x for x in filtered if x.get("severity") == severity]
    if unread_only:
        filtered = [x for x in filtered if not x.get("read")]

    return {
        "items": filtered[: max(1, min(limit, _MAX_ITEMS))],
        "total": len(all_items),
        "unread_count": unread_total,
        "unread_by_category": by_category,
    }


def get_unread_count() -> int:
    with _NOTIF_LOCK, _cross_process_lock():
        return sum(1 for x in _read_all_unlocked() if not x.get("read"))


def mark_notifications_read(ids: list[str] | None = None) -> int:
    """Mark specific IDs or all notifications as read; returns updated unread count."""
    target_set = set(ids) if ids else None
    with _NOTIF_LOCK, _cross_process_lock():
        items = _read_all_unlocked()
        changed = False
        for item in items:
            if not item.get("read") and (target_set is None or item.get("id") in target_set):
                item["read"] = True
                changed = True
        if changed:
            _write_all_unlocked(items)
        return sum(1 for x in items if not x.get("read"))


def clear_notifications(category: str | None = None) -> int:
    """Remove all notifications (or only one category); returns remaining item count."""
    with _NOTIF_LOCK, _cross_process_lock():
        items = _read_all_unlocked()
        if category and category != "all":
            remaining = [x for x in items if x.get("category") != category]
        else:
            remaining = []
        _write_all_unlocked(remaining)
        return len(remaining)


def reconcile_health_transitions(
    cfg: HubConfig,
    alerts: list[dict[str, Any]],
    *,
    dispatch_external: bool = True,
) -> list[dict[str, Any]]:
    """Emit feed + external notifications only when health alert state transitions."""
    global _TRACKER_INITIALIZED
    emitted: list[dict[str, Any]] = []
    cur_map = {str(a.get("code") or ""): a for a in alerts if a.get("code")}

    with _NOTIF_LOCK:
        first_init = not _TRACKER_INITIALIZED
        prev_map = dict(_ACTIVE_ALERTS)
        _ACTIVE_ALERTS.clear()
        _ACTIVE_ALERTS.update(cur_map)
        _TRACKER_INITIALIZED = True

    if first_init:
        # Record initial active critical/warning issues into local center cleanly,
        # avoiding external burst on daemon restart unless newly triggered later.
        existing_codes = {x.get("code") for x in _read_all_unlocked()[-30:] if not x.get("read")}
        for code, alert in cur_map.items():
            if code in existing_codes:
                continue
            cat = _PAGE_TO_CATEGORY.get(str(alert.get("page") or "services"), "services")
            sev: NotifSeverity = "error" if alert.get("severity") == "error" else "warn"
            emitted.append(add_notification(
                cfg,
                category=cat,
                severity=sev,
                code=code,
                title_en=str(alert.get("title_en") or code),
                title_fa=str(alert.get("title_fa") or code),
                detail_en=str(alert.get("detail_en") or ""),
                detail_fa=str(alert.get("detail_fa") or ""),
                source="monitor",
                dispatch_external=False,
            ))
        return emitted

    for code, alert in cur_map.items():
        if code not in prev_map:
            cat = _PAGE_TO_CATEGORY.get(str(alert.get("page") or "services"), "services")
            sev = "error" if alert.get("severity") == "error" else "warn"
            emitted.append(add_notification(
                cfg,
                category=cat,
                severity=sev,
                code=code,
                title_en=str(alert.get("title_en") or code),
                title_fa=str(alert.get("title_fa") or code),
                detail_en=str(alert.get("detail_en") or ""),
                detail_fa=str(alert.get("detail_fa") or ""),
                source="monitor",
                dispatch_external=dispatch_external,
            ))

    for code, prev_alert in prev_map.items():
        if code not in cur_map:
            cat = _PAGE_TO_CATEGORY.get(str(prev_alert.get("page") or "services"), "services")
            emitted.append(add_notification(
                cfg,
                category=cat,
                severity="resolved",
                code=f"resolved_{code}",
                title_en=f"Resolved: {prev_alert.get('title_en') or code}",
                title_fa=f"رفع شد: {prev_alert.get('title_fa') or code}",
                detail_en="Condition returned to normal.",
                detail_fa="وضعیت به حالت عادی بازگشت.",
                source="monitor",
                dispatch_external=dispatch_external,
            ))

    return emitted
