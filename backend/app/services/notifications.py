"""External alert delivery via Telegram Bot API and JSON Webhook."""

from __future__ import annotations

import httpx

from ..config import HubConfig


def send_alert_notification(cfg: HubConfig, title: str, message: str) -> tuple[bool, str]:
    """Send an operational alert to configured Telegram and/or Webhook endpoints."""
    notif = cfg.notifications
    sent_any = False
    errors: list[str] = []
    text = f"🖥 {cfg.app.name}\n🔔 {title}\n{message}"

    token = notif.telegram_bot_token.strip()
    chat_id = notif.telegram_chat_id.strip()
    if token and chat_id:
        try:
            resp = httpx.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
                timeout=8.0,
            )
            if resp.is_success:
                sent_any = True
            else:
                errors.append(f"Telegram HTTP {resp.status_code}")
        except httpx.HTTPError as exc:
            errors.append(f"Telegram: {exc}")

    hook = notif.webhook_url.strip()
    if hook:
        try:
            resp = httpx.post(
                hook,
                json={"app": cfg.app.name, "title": title, "message": message},
                timeout=8.0,
            )
            if resp.is_success:
                sent_any = True
            else:
                errors.append(f"Webhook HTTP {resp.status_code}")
        except httpx.HTTPError as exc:
            errors.append(f"Webhook: {exc}")

    if not token and not hook:
        return False, "No Telegram bot or Webhook URL configured"
    if errors and not sent_any:
        return False, "; ".join(errors)
    if errors:
        return True, f"Partially sent ({'; '.join(errors)})"
    return True, "Notification sent"
