"""Samba /etc/samba/smb.conf parser, writer, and pdbedit/smbpasswd user manager."""

from __future__ import annotations

import os
import posixpath
import re
import logging
from pathlib import Path
from typing import Any

from ..config import HubConfig, SambaShareDef, load_config, save_config, save_managed_config
from ..operations import serialized
from .atomic_file import replace_bytes
from .capacity_guard import require_configured_capacity
from .runner import run_cmd
from .protected_storage import assert_writable, verify_pool_identities, storage_pool_available
from .samba_runtime import resume_samba

RESERVED_USERS = {
    "root", "daemon", "bin", "sys", "sync", "games", "man", "lp", "mail",
    "news", "uucp", "proxy", "www-data", "backup", "list", "irc", "nobody",
    "systemd-network", "systemd-resolve", "messagebus", "syslog", "sshd",
    "postgres", "immich", "filebrowser", "admin", "nas-web", "selfhost-nas-proxy",
}
RESERVED_SHARES = {"global", "homes", "printers", "print$"}
USERNAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,24}$")
SHARE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
EMPTY_ACL_MARKER = '# selfhost-nas: closed because no accounts are allowed'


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
        replace_bytes(Path(f"{path}.bak"), backup_txt.encode("utf-8"))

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
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    replace_bytes(path, "\n".join(out_lines).encode("utf-8"), mode)

    tp = run_cmd(["testparm", "-s", str(path)], timeout=8)
    if tp.returncode != 0:
        if backup_txt is not None:
            replace_bytes(path, backup_txt.encode("utf-8"), mode)
        else:
            path.unlink(missing_ok=True)
        return False, tp.stderr.strip() or "Invalid smb.conf syntax"

    try:
        require_configured_capacity(load_config())
        applied = run_cmd(["systemctl", "reload-or-restart", "smbd"], timeout=8)
        if applied.returncode:
            raise RuntimeError(applied.stderr.strip() or "Samba reload failed")
    except Exception as exc:
        if backup_txt is not None:
            replace_bytes(path, backup_txt.encode("utf-8"), mode)
            rolled_back = run_cmd(["systemctl", "reload", "smbd"], timeout=8)
            suffix = "; previous config restored, but service reload also failed" if rolled_back.returncode else "; previous config restored"
        else:
            path.unlink(missing_ok=True)
            suffix = "; new config removed"
        return False, f"{exc}{suffix}"
    return True, "Samba configuration saved and reloaded"


def render_smb_conf(global_lines, shares) -> bytes:
    lines=list(global_lines) if global_lines else ['[global]','   workgroup = WORKGROUP','   server min protocol = SMB2','   security = user','   map to guest = Never']
    for share in shares.values():
        lines.extend(['',*_format_share(share)])
    return ('\n'.join(lines)+'\n').encode('utf-8')


def publish_smb(cfg, global_lines, shares):
    """Keep the share registry and actual service file in one durable bundle."""
    import tempfile
    path=get_smb_conf_path()
    before=path.read_bytes() if path.is_file() else None
    after=render_smb_conf(global_lines,shares)
    fd,name=tempfile.mkstemp(prefix='.smb-proposal-',suffix='.conf',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(after)
        checked=run_cmd(['testparm','-s',name],timeout=10)
        if checked.returncode:
            return False,'Proposed Samba configuration is invalid; no configuration was published'
    finally:
        Path(name).unlink(missing_ok=True)
    state=run_cmd(['systemctl','is-active','smbd.service'],timeout=5)
    if state.returncode not in (0,3,4):
        return False,'Cannot confirm Samba state; no configuration was published'
    active=state.returncode==0
    if active and run_cmd(['systemctl','stop','smbd.service'],timeout=20).returncode:
        return False,'Samba could not be stopped safely; no configuration was published'
    cfg.modules.samba.shares=[SambaShareDef(name=s['name'],path=s['path'],description=s.get('comment','')) for s in shares.values() if s.get('path')]
    save_managed_config(cfg,{path:(before,after,path.stat().st_mode&0o777 if path.is_file() else 0o644)})
    if active:
        try:
            resume_samba(cfg)
        except Exception:
            return False,'Share configuration was committed, but Samba remains stopped. Inspect storage and resume the service explicitly'
    return True,'Share configuration committed; previous service activity preserved'


def _sync_cfg_shares(cfg: HubConfig, shares: dict[str, dict[str, Any]]) -> None:
    cfg.modules.samba.shares = [
        SambaShareDef(name=s["name"], path=s["path"], description=s.get("comment", ""))
        for s in shares.values()
        if s.get("path")
    ]
    save_config(cfg)


def _unix_ids(username):
    import pwd
    account=pwd.getpwnam(username)
    return account.pw_uid,account.pw_gid


def _folder_access_available(username, share):
    path=share.get('path','')
    if not path or not Path(path).is_dir():
        logging.getLogger(__name__).warning('LAN access probe: directory unavailable: %r',path)
        return False
    try:
        uid,gid=_unix_ids(username)
    except (ImportError,KeyError,OSError) as error:
        logging.getLogger(__name__).warning('LAN access probe: account lookup failed for %r: %s',username,type(error).__name__)
        return False
    modes=['-x','-r']+([] if share.get('read_only') else ['-w'])
    # A permission probe is not a login. Avoid opening PAM/logind sessions for
    # a newly created account (and their asynchronous startup/deadline effects).
    for mode in modes:
        result=run_cmd(['setpriv','--reuid',str(uid),'--regid',str(gid),'--init-groups','--no-new-privs','--','test',mode,path],timeout=5)
        if result.returncode:
            logging.getLogger(__name__).warning('LAN access probe: uid=%s gid=%s mode=%s rc=%s stderr=%r',uid,gid,mode,result.returncode,result.stderr[:300])
            return False
    return True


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


@serialized('shares')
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
    if clean_pw is None or len(clean_pw) < 12:
        return False, "SMB password must be at least 12 characters without line breaks"
    if create_private_share and cfg.storage.live_path:
        assert_writable(cfg, Path(cfg.storage.live_path) / "CloudData" / uname)
    if create_private_share:
        verify_pool_identities(cfg)
        if not cfg.storage.live_path or not Path(cfg.storage.live_path).is_dir() or not storage_pool_available(cfg.storage.live_path,single_disk=cfg.storage.single_disk_mode):
            return False,'Private-folder storage is unavailable; no LAN account or share was created. Configure and verify the live pool first'
    if cfg.storage.protected_paths:
        _, existing_shares = parse_smb_conf()
        assert_writable(cfg, *[share["path"] for share in existing_shares.values() if share["name"] in set(share_names or [])])
    if create_private_share and cfg.storage.live_path:
        private=Path(cfg.storage.live_path)/'CloudData'/uname
        if private.is_symlink() or private.exists() and (not private.is_dir() or any(private.iterdir())):
            return False,'An existing private-folder selection contains data. Review its ownership and use the existing-share workflow instead; nothing was changed'

    id_check = run_cmd(["id", "-u", uname], timeout=4)
    if id_check.returncode==0 and (not id_check.stdout.strip().isdigit() or not 1000<=int(id_check.stdout.strip())<60000):
        return False,'System/service identities cannot be enabled as LAN accounts here; choose a separate personal account name'
    if id_check.returncode == 0 and share_names:
        _, existing_shares = parse_smb_conf()
        for s in existing_shares.values():
            if s["name"] in set(share_names) and uname not in (s.get("valid_users") or []):
                if not _folder_access_available(uname, s):
                    return False, f"Linux folder permissions do not allow this account to access [{s['name']}]. No Samba account or share permissions were published; use a shared folder or review OS permissions separately"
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
            if not _folder_access_available(uname,s):
                return False,f"LAN account created, but Linux folder permissions do not allow access to [{s['name']}]. No share permissions were published; use a shared folder or review OS permissions separately"
            s["valid_users"].append(uname)
            s["extra_lines"] = _rebuild_share_extra(s.get("extra_lines", []), s["valid_users"],guest_ok=s.get('guest_ok',False))
            changed = True

    if create_private_share and cfg.storage.live_path:
        priv_path = f"{cfg.storage.live_path.rstrip('/')}/CloudData/{uname}"
        if os.path.isdir(cfg.storage.live_path):
            Path(priv_path).mkdir(parents=True, exist_ok=True)
            # Every LAN account belongs to sambashare. Group-readable private
            # folders could therefore leak through a shared parent/alias even
            # when the private share itself has a valid-users restriction.
            for command in (["chown", f"{uname}:sambashare", priv_path], ["chmod", "0700", priv_path]):
                if run_cmd(command, timeout=4).returncode:
                    return False,'LAN account created, but private-folder permissions could not be confirmed. No share was published; review before retrying'
            if not _folder_access_available(uname,{'path':priv_path,'read_only':False}):
                return False,'LAN account and private folder created, but parent-directory permissions prevent access. No share was published; review the parent or choose a fresh managed namespace'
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
        ok, msg = publish_smb(cfg,global_lines, shares)
        if not ok:
            return False, msg

    return True, f"Samba user '{uname}' created"


def share_available(extra_lines):
    available=True
    for line in extra_lines:
        if '=' in line:
            key,value=line.split('=',1)
            if key.strip().lower()=='available':
                available=value.strip().lower() in ('yes','true','1')
    return available


def _rebuild_share_extra(extra_lines: list[str], valid_users: list[str], *, guest_ok=False) -> list[str]:
    """Normalize mask and ownership lines when a share's valid_users list changes."""
    retained=[]
    skip_managed_setting=False
    for line in extra_lines:
        if line.strip()==EMPTY_ACL_MARKER:
            skip_managed_setting=True
            continue
        if skip_managed_setting:
            skip_managed_setting=False
            if line.strip().lower().replace(' ','')=='available=no':
                continue
        retained.append(line)
    extra = [
        ln for ln in retained
        if not ln.strip().lower().startswith(("force user", "force group", "create mask", "directory mask"))
    ]
    extra.extend(["   create mask = 0775", "   directory mask = 0775"])
    if len(valid_users) == 1:
        extra.append(f"   force user = {valid_users[0]}")
    else:
        extra.append("   force group = sambashare")
    if not valid_users and not guest_ok and share_available(extra):
        # Samba interprets an absent/empty valid-users setting as unrestricted
        # authenticated access. An explicitly emptied ACL must instead close.
        extra.extend([EMPTY_ACL_MARKER,'   available = no'])
    return extra


@serialized('shares')
def update_samba_password(username: str, new_password: str) -> tuple[bool, str]:
    uname = username.strip()
    if not USERNAME_RE.match(uname) or uname in RESERVED_USERS:
        return False, "Invalid username"
    clean_pw = _clean_smb_pw(new_password)
    if clean_pw is None or len(clean_pw) < 12:
        return False, "Password must be at least 12 characters without line breaks"
    res = run_cmd(["smbpasswd", "-s", uname], timeout=6, input_text=f"{clean_pw}\n{clean_pw}\n")
    if res.returncode != 0:
        return False, res.stderr.strip() or "Failed to update password"
    return True, f"Password updated for '{uname}'"


@serialized('shares')
def update_samba_user_access(cfg: HubConfig, username: str, share_names: list[str]) -> tuple[bool, str]:
    """Set which Samba shares an existing user is permitted to access."""
    uname = username.strip()
    if not USERNAME_RE.match(uname) or uname in RESERVED_USERS:
        return False, "Invalid username"

    global_lines, shares = parse_smb_conf()
    selected = {s.strip() for s in share_names if s.strip()}
    assert_writable(cfg, *[share["path"] for share in shares.values() if share["name"] in selected])
    changed = False
    for s in shares.values():
        cur = list(s.get("valid_users") or [])
        want = s["name"] in selected
        if want and uname not in cur:
            if not _folder_access_available(uname,s):
                return False,f"Linux folder permissions do not allow this account to access [{s['name']}]. No share permissions were published; private folders are not automatically made public"
            cur.append(uname)
            s["valid_users"] = cur
            s["extra_lines"] = _rebuild_share_extra(s.get("extra_lines", []), cur,guest_ok=s.get('guest_ok',False))
            changed = True
        elif not want and uname in cur:
            cur = [u for u in cur if u != uname]
            s["valid_users"] = cur
            s["extra_lines"] = _rebuild_share_extra(s.get("extra_lines", []), cur,guest_ok=s.get('guest_ok',False))
            changed = True

    if not changed:
        return True, f"Access permissions unchanged for '{uname}'"
    ok, msg = publish_smb(cfg,global_lines, shares)
    if not ok:
        return False, msg
    return True, f"Updated folder access for '{uname}'"


@serialized('shares')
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
            s['extra_lines']=_rebuild_share_extra(s.get('extra_lines',[]),s['valid_users'],guest_ok=s.get('guest_ok',False))
            changed = True
    # Always cycle an active daemon, even for an account absent from explicit
    # ACLs: deleting its password entry alone does not close existing sessions.
    ok,msg=publish_smb(cfg,global_lines,shares)
    if not ok:
        return False,'Samba account removed, but session/share cleanup was not confirmed: '+msg
    return True, f"Samba access revoked for '{uname}' (files untouched)"


@serialized('shares')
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
    raw_path = Path(norm_path)
    if raw_path.is_symlink():
        return False, "Share path must not be a symbolic link"
    resolved_path = raw_path.resolve()
    norm_resolved = resolved_path.as_posix()
    assert_writable(cfg, norm_resolved)
    allowed_roots = {"/mnt", "/srv", "/media", "/data"}
    for root_candidate in (cfg.storage.live_path, cfg.storage.pc_data_path, cfg.storage.backup_path, cfg.storage.archive_path):
        if root_candidate:
            allowed_roots.add(posixpath.normpath(root_candidate.replace("\\", "/").rstrip("/")))
    resolved_roots = {Path(r).resolve().as_posix() for r in allowed_roots} | allowed_roots
    if not any(norm_path == r or norm_path.startswith(r + "/") for r in allowed_roots) or not any(norm_resolved == r or norm_resolved.startswith(r + "/") for r in resolved_roots):
        return False, "Share path must be under a configured NAS storage mount (/mnt, /srv, /media, /data)"

    norm_low = norm_resolved.rstrip("/").lower()
    protected_prefixes = []
    if cfg.storage.live_path:
        lp = Path(cfg.storage.live_path).resolve().as_posix().rstrip("/").lower()
        protected_prefixes.extend([f"{lp}/immich", f"{lp}/appdata"])
    if cfg.storage.backup_path:
        bp = Path(cfg.storage.backup_path).resolve().as_posix().rstrip("/").lower()
        protected_prefixes.append(f"{bp}/server_backups")
    if cfg.modules.mirror_backup.backup_root:
        protected_prefixes.append(Path(cfg.modules.mirror_backup.backup_root).resolve().as_posix().rstrip("/").lower())
    is_protected = (
        norm_low.endswith("/lost+found")
        or "/lost+found/" in norm_low
        or any(norm_low == p or norm_low.startswith(p + "/") or p.startswith(norm_low + "/") for p in protected_prefixes)
    )
    if not read_only and is_protected:
        return False, "Protected Immich, appdata, or backup directory must be Read-Only (or place new shares under CloudData instead)."

    clean_comment = re.sub(r"[\r\n]+", " ", comment).strip()
    clean_users = [u.strip() for u in valid_users if USERNAME_RE.fullmatch(u.strip())]
    if len(clean_users) != len(valid_users):
        return False, 'Every allowed account name must be valid; no permissions were changed'
    if any(u in RESERVED_USERS for u in clean_users):
        return False, "Reserved system accounts cannot be granted Samba share access"
    if create_dir:
        verify_pool_identities(cfg)
    if create_dir and not os.path.lexists(norm_path) and os.path.isdir(os.path.dirname(norm_path.rstrip("/")) or "/"):
        Path(norm_path).mkdir(parents=True, exist_ok=True)
        for command in (["chgrp", "sambashare", norm_path], ["chmod", "2775", norm_path]):
            if run_cmd(command, timeout=4).returncode:
                return False,'The new share folder was created, but its permissions could not be confirmed; no share was published'

    global_lines, shares = parse_smb_conf()
    case_match = next((k for k in shares if k.casefold() == clean_name.casefold()), None)
    target_name = case_match or clean_name
    existing = shares.get(target_name, {})
    extra = _rebuild_share_extra(existing.get("extra_lines", []), clean_users,guest_ok=guest_ok)

    shares[target_name] = {
        "name": target_name,
        "path": norm_path,
        "comment": clean_comment,
        "read_only": read_only,
        "browseable": True,
        "guest_ok": guest_ok,
        "valid_users": clean_users,
        "extra_lines": extra,
    }
    ok, msg = publish_smb(cfg,global_lines, shares)
    if not ok:
        return False, msg
    return True, f"Share [{target_name}] saved"


@serialized('shares')
def delete_samba_share(cfg: HubConfig, name: str) -> tuple[bool, str]:
    clean_name = name.strip()
    global_lines, shares = parse_smb_conf()
    if clean_name not in shares:
        return False, f"Share [{clean_name}] not found in smb.conf"
    del shares[clean_name]
    ok, msg = publish_smb(cfg,global_lines, shares)
    if not ok:
        return False, msg
    return True, f"Share [{clean_name}] removed from Samba (files untouched)"
