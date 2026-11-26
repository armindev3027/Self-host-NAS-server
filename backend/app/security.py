"""Password hashing and signed HttpOnly session cookie management."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

import bcrypt

SESSION_COOKIE = "shnas_session"
SESSION_TTL_SEC = 60 * 60 * 24 * 7  # 7 days
_EPHEMERAL_SECRET = secrets.token_hex(32)


def _get_secret() -> bytes:
    env_val = os.environ.get("SELFHOST_NAS_SECRET", "").strip()
    raw = env_val or _EPHEMERAL_SECRET
    return hashlib.sha256(raw.encode("utf-8")).digest()


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    if not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def password_fingerprint(password_hash: str, session_version: int = 0) -> str:
    if not password_hash:
        return ""
    material = f"{password_hash}:{session_version}" if session_version else password_hash
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:10]


def create_session_token(username: str, ttl_sec: int = SESSION_TTL_SEC, password_hash: str = "", session_version: int = 0) -> str:
    payload: dict[str, object] = {
        "u": username,
        "exp": int(time.time()) + ttl_sec,
        "nonce": secrets.token_hex(8),
    }
    if password_hash:
        payload["ph"] = password_fingerprint(password_hash, session_version)
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(_get_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_session_token_claims(token: str) -> tuple[str | None, str]:
    if not token or len(token) > 4096 or "." not in token:
        return None, ""
    b64, sig = token.split(".", 1)
    expected = hmac.new(_get_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None, ""
    padding = "=" * (-len(b64) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(b64 + padding).decode("utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("exp"), int) or isinstance(payload.get("exp"), bool):
            return None, ""
        if not isinstance(payload.get("u"), str) or not 1 <= len(payload["u"]) <= 32:
            return None, ""
    except Exception:
        return None, ""
    if payload["exp"] <= int(time.time()):
        return None, ""
    uname = str(payload.get("u") or "") or None
    return uname, str(payload.get("ph") or "")


def verify_session_token(token: str) -> str | None:
    uname, _ = verify_session_token_claims(token)
    return uname
