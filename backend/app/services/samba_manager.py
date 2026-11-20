"""Samba /etc/samba/smb.conf parser, writer, and pdbedit/smbpasswd user manager."""

from __future__ import annotations

import os
import posixpath
import re
from pathlib import Path
from typing import Any

from ..config import HubConfig, SambaShareDef, save_config
from .runner import run_cmd

RESERVED_USERS = {
    "root", "daemon", "bin", "sys", "sync", "games", "man", "lp", "mail",
    "news", "uucp", "proxy", "www-data", "backup", "list", "irc", "nobody",
    "systemd-network", "systemd-resolve", "messagebus", "syslog", "sshd",
    "postgres", "immich", "filebrowser", "admin",
}
RESERVED_SHARES = {"global", "homes", "printers", "print$"}
USERNAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,24}$")
SHARE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")


def get_smb_conf_path() -> Path:
    return Path(os.environ.get("SELFHOST_NAS_SMB_CONF", "/etc/samba/smb.conf"))


def _split_users(val: str) -> list[str]:
    return [u.strip() for u in re.split(r"[\s,]+", val.strip()) if u.strip()]


def parse_smb_conf() -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Parse smb.conf into untouched header/global lines plus ordered share dicts."""
    path = get_smb_conf_path()
    if not path.is_file():
        return [], {}

    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    global_lines: list[str] = []
    shares: dict[str, dict[str, Any]] = {}
    cur_section: str | None = None

    for line in raw_lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            sec = stripped[1:-1].strip()
            cur_section = sec
            if sec.lower() != "global":
                shares[sec] = {
                    "name": sec,
                    "path": "",
                    "comment": "",
                    "read_only": False,
                    "browseable": True,
                    "guest_ok": False,
                    "valid_users": [],
                    "extra_lines": [],
                }
            else:
                global_lines.append(line)
            continue

        if cur_section is None or cur_section.lower() == "global":
            global_lines.append(line)
            continue

        target = shares[cur_section]
        if not stripped or stripped.startswith(("#", ";")):
            target["extra_lines"].append(line)
            continue

        if "=" in stripped:
            k, v = [p.strip() for p in stripped.split("=", 1)]
            lk = k.lower()
            if lk == "path":
                target["path"] = v
            elif lk == "comment":
                target["comment"] = v
            elif lk == "read only":
                target["read_only"] = v.lower() in ("yes", "true", "1")
            elif lk == "writable":
                target["read_only"] = v.lower() not in ("yes", "true", "1")
            elif lk == "browseable":
                target["browseable"] = v.lower() in ("yes", "true", "1")
            elif lk == "guest ok":
                target["guest_ok"] = v.lower() in ("yes", "true", "1")
            elif lk == "valid users":
                target["valid_users"] = _split_users(v)
            else:
                target["extra_lines"].append(line)
        else:
            target["extra_lines"].append(line)

    return global_lines, shares


def _format_share(s: dict[str, Any]) -> list[str]:
    lines = [f"[{s['name']}]"]
    if s.get("comment"):
        lines.append(f"   comment = {s['comment']}")
    lines.append(f"   path = {s['path']}")
    lines.append(f"   browseable = {'yes' if s.get('browseable', True) else 'no'}")
    lines.append(f"   read only = {'yes' if s.get('read_only', False) else 'no'}")
    if s.get("guest_ok"):
        lines.append("   guest ok = yes")
    else:
        lines.append("   guest ok = no")
    valid_users = s.get("valid_users") or []
    if valid_users:
        lines.append(f"   valid users = {', '.join(valid_users)}")
    for extra in s.get("extra_lines") or []:
        if extra.strip():
            lines.append(extra)
    return lines


def _write_and_reload_smb(global_lines: list[str], shares: dict[str, dict[str, Any]]) -> tuple[bool, str]:
    path = get_smb_conf_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_txt = path.read_text(encoding="utf-8", errors="replace") if path.exists() else None
    if backup_txt is not None:
        Path(f"{path}.bak").write_text(backup_txt, encoding="utf-8")

    out_lines = list(global_lines) if global_lines else [
        "[global]",
        "   workgroup = WORKGROUP",
        "   server min protocol = SMB2",
        "   security = user",
        "   map to guest = Never",
    ]
    for sec in shares.values():
        out_lines.append("")
        out_lines.extend(_format_share(sec))
    out_lines.append("")
    path.write_text("\n".join(out_lines), encoding="utf-8")

    tp = run_cmd(["testparm", "-s", str(path)], timeout=8)
    if tp.returncode not in (0, 127):
        if backup_txt is not None:
            path.write_text(backup_txt, encoding="utf-8")
        return False, tp.stderr.strip() or "Invalid smb.conf syntax"

    run_cmd(["systemctl", "reload-or-restart", "smbd"], timeout=8)
    return True, "Samba configuration saved and reloaded"


def _sync_cfg_shares(cfg: HubConfig, shares: dict[str, dict[str, Any]]) -> None:
    cfg.modules.samba.shares = [
        SambaShareDef(name=s["name"], path=s["path"], description=s.get("comment", ""))
        for s in shares.values()
        if s.get("path")
    ]
    save_config(cfg)


def list_samba_users(shares: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    if shares is None:
        _, shares = parse_smb_conf()
    res = run_cmd(["pdbedit", "-L"], timeout=5)
    users: list[dict[str, Any]] = []
    if res.returncode != 0:
        return users
    for line in res.stdout.splitlines():
        if ":" not in line:
            continue
        parts = line.split(":")
        uname = parts[0].strip()
        if not uname:
            continue
        uid = int(parts[1]) if len(parts) > 1 and parts[1].strip().isdigit() else None
        allowed = [
            {"name": s["name"], "read_only": bool(s.get("read_only", False))}
            for s in shares.values()
            if uname in (s.get("valid_users") or [])
        ]
        users.append({
            "username": uname,
            "uid": uid,
            "is_primary_linux_user": uid is not None and uid == 1000,
            "allowed_shares": allowed,
        })
    return users


def _clean_smb_pw(raw: str) -> str | None:
    if any(ch in raw for ch in ("\r", "\n", "\x00")):
        return None
    return raw


def create_samba_user(
    cfg: HubConfig,
    username: str,
    password: str,
    create_private_share: bool = False,
    share_names: list[str] | None = None,
) -> tuple[bool, str]:
    uname = username.strip()
    if not USERNAME_RE.match(uname) or uname in RESERVED_USERS:
        return False, "Username must be 2–25 lowercase letters/digits (_ or -) and not reserved"
    clean_pw = _clean_smb_pw(password)
    if clean_pw is None or len(clean_pw) < 3:
        return False, "SMB password must be at least 3 characters without line breaks"

    id_check = run_cmd(["id", "-u", uname], timeout=4)
    if id_check.returncode != 0:
        grp = "sambashare"
        grp_ok = run_cmd(["getent", "group", grp], timeout=3).returncode == 0
        cmd = ["useradd", "-M", "-s", "/usr/sbin/nologin"]
        if grp_ok:
            cmd.extend(["-G", grp])
        cmd.append(uname)
        add_res = run_cmd(cmd, timeout=6)
        if add_res.returncode != 0:
            return False, add_res.stderr.strip() or f"Failed to create system user {uname}"

    smb_res = run_cmd(["smbpasswd", "-s", "-a", uname], timeout=6, input_text=f"{clean_pw}\n{clean_pw}\n")
    if smb_res.returncode != 0:
        return False, smb_res.stderr.strip() or f"smbpasswd failed for {uname}"

    global_lines, shares = parse_smb_conf()
    selected = set(share_names or [])
    changed = False
    for s in shares.values():
        if s["name"] in selected and uname not in (s.get("valid_users") or []):
            s["valid_users"].append(uname)
            s["extra_lines"] = _rebuild_share_extra(s.get("extra_lines", []), s["valid_users"])
            changed = True

    if create_private_share and cfg.storage.live_path:
        priv_path = f"{cfg.storage.live_path.rstrip('/')}/CloudData/{uname}"
        if os.path.isdir(cfg.storage.live_path):
            Path(priv_path).mkdir(parents=True, exist_ok=True)
            run_cmd(["chown", f"{uname}:sambashare", priv_path], timeout=4)
            run_cmd(["chmod", "2770", priv_path], timeout=4)
        if uname not in shares:
            shares[uname] = {
                "name": uname,
                "path": priv_path,
                "comment": f"{uname} Private Folder",
                "read_only": False,
                "browseable": True,
                "guest_ok": False,
                "valid_users": [uname],
                "extra_lines": [
                    "   create mask = 0775",
                    "   directory mask = 0775",
                    f"   force user = {uname}",
                ],
            }
            changed = True

    if changed:
        ok, msg = _write_and_reload_smb(global_lines, shares)
        if not ok:
            return False, msg
        _sync_cfg_shares(cfg, shares)

    return True, f"Samba user '{uname}' created"


def _rebuild_share_extra(extra_lines: list[str], valid_users: list[str]) -> list[str]:
    """Normalize mask and ownership lines when a share's valid_users list changes."""
    extra = [
        ln for ln in extra_lines
        if not ln.strip().lower().startswith(("force user", "force group", "create mask", "directory mask"))
    ]
    extra.extend(["   create mask = 0775", "   directory mask = 0775"])
    if len(valid_users) == 1:
        extra.append(f"   force user = {valid_users[0]}")
    else:
        extra.append("   force group = sambashare")
    return extra


def update_samba_password(username: str, new_password: str) -> tuple[bool, str]:
    uname = username.strip()
    if not USERNAME_RE.match(uname):
        return False, "Invalid username"
    clean_pw = _clean_smb_pw(new_password)
    if clean_pw is None or len(clean_pw) < 3:
        return False, "Password must be at least 3 characters without line breaks"
    res = run_cmd(["smbpasswd", "-s", uname], timeout=6, input_text=f"{clean_pw}\n{clean_pw}\n")
    if res.returncode != 0:
        return False, res.stderr.strip() or "Failed to update password"
    return True, f"Password updated for '{uname}'"


def update_samba_user_access(cfg: HubConfig, username: str, share_names: list[str]) -> tuple[bool, str]:
    """Set which Samba shares an existing user is permitted to access."""
    uname = username.strip()
    if not USERNAME_RE.match(uname) or uname in RESERVED_USERS:
        return False, "Invalid username"

    global_lines, shares = parse_smb_conf()
    selected = {s.strip() for s in share_names if s.strip()}
    changed = False
    for s in shares.values():
        cur = list(s.get("valid_users") or [])
        want = s["name"] in selected
        if want and uname not in cur:
            cur.append(uname)
            s["valid_users"] = cur
            s["extra_lines"] = _rebuild_share_extra(s.get("extra_lines", []), cur)
            changed = True
        elif not want and uname in cur:
            cur = [u for u in cur if u != uname]
            s["valid_users"] = cur
            s["extra_lines"] = _rebuild_share_extra(s.get("extra_lines", []), cur)
            changed = True

    if not changed:
        return True, f"Access permissions unchanged for '{uname}'"
    ok, msg = _write_and_reload_smb(global_lines, shares)
    if not ok:
        return False, msg
    _sync_cfg_shares(cfg, shares)
    return True, f"Updated folder access for '{uname}'"


def delete_samba_user(cfg: HubConfig, username: str) -> tuple[bool, str]:
    uname = username.strip()
    if not USERNAME_RE.match(uname):
        return False, "Invalid username"
    users = list_samba_users()
    entry = next((u for u in users if u["username"] == uname), None)
    if entry and entry["is_primary_linux_user"]:
        return False, "Primary host admin user (UID 1000) cannot be removed from Samba here"

    res = run_cmd(["smbpasswd", "-x", uname], timeout=6)
    if res.returncode != 0:
        return False, res.stderr.strip() or f"Failed to remove Samba user {uname}"

    global_lines, shares = parse_smb_conf()
    changed = False
    for s in shares.values():
        if uname in (s.get("valid_users") or []):
            s["valid_users"] = [u for u in s["valid_users"] if u != uname]
            changed = True
    if changed:
        _write_and_reload_smb(global_lines, shares)
    return True, f"Samba access revoked for '{uname}' (files untouched)"


def upsert_samba_share(
    cfg: HubConfig,
    name: str,
    path_str: str,
    comment: str,
    valid_users: list[str],
    read_only: bool,
    guest_ok: bool,
    create_dir: bool = True,
) -> tuple[bool, str]:
    clean_name = name.strip()
    if not SHARE_RE.match(clean_name) or clean_name.lower() in RESERVED_SHARES:
        return False, "Invalid share name"

    clean_path = re.sub(r"[\r\n\x00]+", "", path_str.strip())
    if any(ch in clean_path for ch in (";", "&", "|", "`", "$", "[", "]")):
        return False, "Share path contains invalid characters"
    norm_path = posixpath.normpath(clean_path.replace("\\", "/"))
    allowed_roots = {"/mnt", "/srv", "/media", "/data"}
    for root_candidate in (cfg.storage.live_path, cfg.storage.pc_data_path, cfg.storage.backup_path, cfg.storage.archive_path):
        if root_candidate:
            allowed_roots.add(posixpath.normpath(root_candidate.replace("\\", "/").rstrip("/")))
    if not any(norm_path == r or norm_path.startswith(r + "/") for r in allowed_roots):
        return False, "Share path must be under a configured NAS storage mount (/mnt, /srv, /media, /data)"

    norm_low = norm_path.rstrip("/").lower()
    protected_prefixes = []
    if cfg.storage.live_path:
        lp = posixpath.normpath(cfg.storage.live_path.replace("\\", "/").rstrip("/")).lower()
        protected_prefixes.extend([f"{lp}/immich", f"{lp}/appdata"])
    if cfg.storage.backup_path:
        bp = posixpath.normpath(cfg.storage.backup_path.replace("\\", "/").rstrip("/")).lower()
        protected_prefixes.append(f"{bp}/server_backups")
    if cfg.modules.mirror_backup.backup_root:
        protected_prefixes.append(posixpath.normpath(cfg.modules.mirror_backup.backup_root.replace("\\", "/").rstrip("/")).lower())
    is_protected = (
        norm_low.endswith("/lost+found")
        or "/lost+found/" in norm_low
        or any(norm_low == p or norm_low.startswith(p + "/") for p in protected_prefixes)
    )
    if not read_only and is_protected:
        return False, "Protected Immich, appdata, or backup directory must be Read-Only (or place new shares under CloudData instead)."

    clean_comment = re.sub(r"[\r\n]+", " ", comment).strip()
    if create_dir and os.path.isdir(os.path.dirname(norm_path.rstrip("/")) or "/"):
        Path(norm_path).mkdir(parents=True, exist_ok=True)
        run_cmd(["chgrp", "sambashare", norm_path], timeout=4)
        run_cmd(["chmod", "2775", norm_path], timeout=4)

    global_lines, shares = parse_smb_conf()
    existing = shares.get(clean_name, {})
    clean_users = [u.strip() for u in valid_users if USERNAME_RE.match(u.strip())]
    extra = _rebuild_share_extra(existing.get("extra_lines", []), clean_users)

    shares[clean_name] = {
        "name": clean_name,
        "path": norm_path,
        "comment": clean_comment,
        "read_only": read_only,
        "browseable": True,
        "guest_ok": guest_ok,
        "valid_users": clean_users,
        "extra_lines": extra,
    }
    ok, msg = _write_and_reload_smb(global_lines, shares)
    if not ok:
        return False, msg
    _sync_cfg_shares(cfg, shares)
    return True, f"Share [{clean_name}] saved"


def delete_samba_share(cfg: HubConfig, name: str) -> tuple[bool, str]:
    clean_name = name.strip()
    global_lines, shares = parse_smb_conf()
    if clean_name not in shares:
        return False, f"Share [{clean_name}] not found in smb.conf"
    del shares[clean_name]
    ok, msg = _write_and_reload_smb(global_lines, shares)
    if not ok:
        return False, msg
    _sync_cfg_shares(cfg, shares)
    return True, f"Share [{clean_name}] removed from Samba (files untouched)"
