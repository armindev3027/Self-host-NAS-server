"""External alert delivery via Telegram Bot API (with optional proxy) and JSON Webhook."""

from __future__ import annotations

from typing import Any

import httpx

from ..config import HubConfig


def _build_client(proxy_url: str = "", timeout: float = 10.0) -> httpx.Client:
    clean_proxy = proxy_url.strip()
    if clean_proxy:
        return httpx.Client(proxy=clean_proxy, timeout=timeout)
    return httpx.Client(timeout=timeout)


def send_telegram_text(
    token: str,
    chat_id: str,
    text: str,
    proxy_url: str = "",
    parse_mode: str | None = None,
) -> tuple[bool, str]:
    """Send a Telegram message cleanly with optional HTTP/SOCKS proxy support."""
    clean_token = token.strip()
    clean_chat = chat_id.strip()
    if not clean_token or not clean_chat:
        return False, "Missing Telegram token or chat_id"
    payload: dict[str, Any] = {
        "chat_id": clean_chat,
        "text": text,
        "disable_web_page_preview": True,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    try:
        with _build_client(proxy_url=proxy_url, timeout=10.0) as client:
            resp = client.post(f"https://api.telegram.org/bot{clean_token}/sendMessage", json=payload)
        if resp.is_success:
            return True, "Telegram sent"
        return False, f"Telegram HTTP {resp.status_code}"
    except Exception as exc:
        return False, f"Telegram: {exc}"


def send_alert_notification(cfg: HubConfig, title: str, message: str) -> tuple[bool, str]:
    """Send an operational alert to configured Telegram and/or Webhook endpoints."""
    notif = cfg.notifications
    sent_any = False
    errors: list[str] = []
    text = f"🖥 {cfg.app.name}\n🔔 {title}\n{message}"

    token = notif.telegram_bot_token.strip()
    chat_id = notif.telegram_chat_id.strip()
    if token and chat_id:
        ok, err = send_telegram_text(token, chat_id, text, proxy_url=notif.telegram_proxy_url)
        if ok:
            sent_any = True
        else:
            errors.append(err)

    hook = notif.webhook_url.strip()
    if hook:
        try:
            with _build_client(timeout=8.0) as client:
                resp = client.post(hook, json={"app": cfg.app.name, "title": title, "message": message})
            if resp.is_success:
                sent_any = True
            else:
                errors.append(f"Webhook HTTP {resp.status_code}")
        except Exception as exc:
            errors.append(f"Webhook: {exc}")

    if not token and not hook:
        return False, "No Telegram bot or Webhook URL configured"
    if errors and not sent_any:
        return False, "; ".join(errors)
    if errors:
        return True, f"Partially sent ({'; '.join(errors)})"
    return True, "Notification sent"
