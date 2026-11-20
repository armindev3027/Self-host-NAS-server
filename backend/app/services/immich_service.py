"""Live Immich statistics service (when Immich module is enabled)."""

from __future__ import annotations

from typing import Any

from ..config import HubConfig
from .runner import run_cmd


def get_immich_stats(cfg: HubConfig, request_host: str = "") -> dict[str, Any]:
    mod = cfg.modules.immich
    if not mod.enabled:
        return {"enabled": False}

    base_host = request_host.split(":")[0] if request_host else "localhost"
    public_url = mod.url or f"http://{base_host}:{mod.port}"
    res: dict[str, Any] = {
        "enabled": True,
        "url": public_url,
        "port": mod.port,
        "healthy": False,
        "assets": None,
        "photos": None,
        "videos": None,
        "albums": None,
        "users": None,
        "latest_asset": None,
    }

    ping = run_cmd(["curl", "-fsS", "--max-time", "2", f"http://127.0.0.1:{mod.port}/api/server/ping"], timeout=4)
    if ping.returncode == 0 and "pong" in ping.stdout:
        res["healthy"] = True

    sql_candidates = (
        (
            "SELECT (SELECT count(*) FROM asset), "
            "(SELECT count(*) FROM asset WHERE type = 'IMAGE'), "
            "(SELECT count(*) FROM asset WHERE type = 'VIDEO'), "
            '(SELECT count(*) FROM album), '
            '(SELECT count(*) FROM "user"), '
            '(SELECT coalesce(to_char(max("createdAt"), \'YYYY-MM-DD HH24:MI\'), \'\') FROM asset);'
        ),
        (
            "SELECT (SELECT count(*) FROM assets), "
            "(SELECT count(*) FROM assets WHERE type = 'IMAGE'), "
            "(SELECT count(*) FROM assets WHERE type = 'VIDEO'), "
            '(SELECT count(*) FROM albums), '
            '(SELECT count(*) FROM users), '
            '(SELECT coalesce(to_char(max("createdAt"), \'YYYY-MM-DD HH24:MI\'), \'\') FROM assets);'
        ),
    )
    for sql in sql_candidates:
        q = run_cmd(
            ["docker", "exec", mod.postgres_container, "psql", "-U", "postgres", "-d", "immich", "-t", "-A", "-c", sql],
            timeout=5,
        )
        if q.returncode == 0 and "|" in q.stdout:
            parts = q.stdout.strip().splitlines()[-1].split("|")
            if len(parts) >= 6:
                res["assets"] = int(parts[0] or 0)
                res["photos"] = int(parts[1] or 0)
                res["videos"] = int(parts[2] or 0)
                res["albums"] = int(parts[3] or 0)
                res["users"] = int(parts[4] or 0)
                res["latest_asset"] = parts[5] or None
                break
    return res


def list_immich_users(cfg: HubConfig) -> list[dict[str, Any]]:
    """Return read-only list of Immich mobile/photo accounts for access clarity."""
    mod = cfg.modules.immich
    if not mod.enabled:
        return []
    q = None
    for sql in (
        'SELECT name, email, "isAdmin" FROM "user" ORDER BY "createdAt";',
        'SELECT name, email, "isAdmin" FROM users ORDER BY "createdAt";',
    ):
        attempt = run_cmd(
            [
                "docker",
                "exec",
                mod.postgres_container,
                "psql",
                "-U",
                "postgres",
                "-d",
                "immich",
                "-t",
                "-A",
                "-c",
                sql,
            ],
            timeout=5,
        )
        if attempt.returncode == 0:
            q = attempt
            break
    if q is None or q.returncode != 0:
        return []
    users: list[dict[str, Any]] = []
    for line in q.stdout.splitlines():
        parts = line.split("|")
        if len(parts) >= 3:
            users.append({
                "name": parts[0].strip(),
                "email": parts[1].strip(),
                "is_admin": parts[2].strip().lower() in ("t", "true", "1"),
            })
    return users
