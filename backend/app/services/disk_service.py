"""Host disk, mount, LVM, and SMART inspection services."""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from .runner import run_cmd
from .protected_storage import storage_pool_available

_SMART_CACHE: dict[str, Any] = {"ts": 0.0, "data": []}


def fmt_bytes(n: int | float | None) -> str:
    if n is None:
        return "0 B"
    val = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024 or unit == "TB":
            return f"{val:.2f} {unit}" if unit in ("GB", "TB") else f"{val:.1f} {unit}"
        val /= 1024
    return f"{val:.2f} TB"


def get_mount_usage(path_str: str, label: str = "", role: str = "", allow_subpool: bool = False) -> dict[str, Any]:
    exists = bool(path_str) and os.path.exists(path_str)
    mounted = False
    if exists:
        mounted = run_cmd(["mountpoint", "-q", path_str], timeout=3).returncode == 0
        if not mounted and (path_str == "/" or (allow_subpool and path_str.startswith("/srv/"))):
            mounted = path_str == "/" or storage_pool_available(path_str, single_disk=path_str == "/srv/selfhost-nas")
        if not mounted and allow_subpool:
            mounted = storage_pool_available(path_str, single_disk=path_str == "/srv/selfhost-nas")
    total = used = free = 0
    pct = 0.0
    if exists:
        try:
            st = shutil.disk_usage(path_str)
            total, used, free = st.total, st.used, st.free
            pct = round((used / total) * 100, 1) if total else 0.0
        except OSError:
            pass
    return {
        "path": path_str,
        "label": label or path_str,
        "role": role,
        "exists": exists,
        "mounted": mounted,
        "total": total,
        "used": used,
        "free": free,
        "pct": pct,
        "total_h": fmt_bytes(total),
        "used_h": fmt_bytes(used),
        "free_h": fmt_bytes(free),
    }


def list_block_devices() -> list[dict[str, Any]]:
    res = run_cmd(["lsblk", "-J", "-b", "-o", "NAME,KNAME,TYPE,SIZE,FSTYPE,LABEL,UUID,MOUNTPOINT,PKNAME,MODEL,TRAN"], timeout=8)
    if res.returncode != 0 or not res.stdout.strip():
        return []
    try:
        parsed = json.loads(res.stdout)
        return parsed.get("blockdevices", [])
    except json.JSONDecodeError:
        return []


def list_candidate_mounts() -> list[dict[str, Any]]:
    """Return mounted non-system Linux filesystems suitable for NAS setup wizard."""
    res = run_cmd(["findmnt", "-J", "-b", "-o", "TARGET,SOURCE,FSTYPE,SIZE,AVAIL,USE%"], timeout=6)
    if res.returncode != 0 or not res.stdout.strip():
        return []
    try:
        filesystems = json.loads(res.stdout).get("filesystems", [])
    except json.JSONDecodeError:
        return []

    items: list[dict[str, Any]] = []

    def walk(nodes: list[dict[str, Any]]) -> None:
        for node in nodes:
            target = str(node.get("target", ""))
            source = str(node.get("source", ""))
            fstype = str(node.get("fstype", ""))
            if target.startswith(("/mnt", "/srv", "/media", "/data")) and fstype in ("ext4", "xfs", "btrfs", "zfs", "ntfs3", "ntfs"):
                items.append({
                    "target": target,
                    "source": source,
                    "fstype": fstype,
                    "size_h": fmt_bytes(node.get("size")),
                    "avail_h": fmt_bytes(node.get("avail")),
                    "use_pct": node.get("use%"),
                    "physical_disks": sorted(resolve_physical_disks(target)),
                })
            if node.get("children"):
                walk(node["children"])

    walk(filesystems)
    return items


def resolve_physical_disks(path_str: str) -> set[str]:
    """Resolve physical base disk names (e.g. {'sda'}) backing a mount path, including LVM."""
    if not path_str or not os.path.exists(path_str):
        return set()
    fs = run_cmd(["findmnt", "-no", "FSTYPE", "--target", path_str], timeout=4)
    if fs.returncode:
        return set()
    if fs.stdout.strip() == "btrfs":
        # findmnt's SOURCE lists only one member of multi-device Btrfs. Never
        # mistake a second member/partition for an independent backup disk.
        topology = run_cmd(["btrfs", "filesystem", "show", "--raw", path_str], timeout=8)
        count = re.search(r"Total devices\s+(\d+)", topology.stdout)
        members = re.findall(r"devid\s+\d+\s+size\s+\d+\s+used\s+\d+\s+path\s+(.+)", topology.stdout)
        if topology.returncode or not count or len(members) != int(count.group(1)):
            return set()
        disks = set()
        for member in members:
            if not member.strip().startswith("/dev/"):
                return set()
            resolved = resolve_source_disks(member.strip())
            if not resolved:
                return set()
            disks.update(resolved)
        return disks
    if fs.stdout.strip() not in {"ext4", "xfs", "ntfs", "ntfs3", "exfat", "vfat"}:
        return set()
    src_res = run_cmd(["findmnt", "-no", "SOURCE", "--target", path_str], timeout=4)
    source = src_res.stdout.strip().split("[", 1)[0]
    if not source.startswith("/dev/"):
        return set()
    return resolve_source_disks(source)


def resolve_source_disks(dev_path: str) -> set[str]:
    """Resolve a block device path (partition or LVM DM mapper) to parent physical disks."""
    lsblk_res = run_cmd(["lsblk", "-no", "TYPE,PKNAME", dev_path], timeout=4)
    if lsblk_res.returncode == 0:
        for line in lsblk_res.stdout.splitlines():
            parts = line.split()
            if parts and parts[0] == "part" and len(parts) > 1:
                return {parts[1]}
            if parts and parts[0] == "disk":
                return {Path(dev_path).name}

    lvs_res = run_cmd(["lvs", "--noheadings", "-o", "vg_name", dev_path], timeout=4)
    vg_name = lvs_res.stdout.strip()
    if vg_name:
        pvs_res = run_cmd(["pvs", "--noheadings", "-o", "pv_name,vg_name"], timeout=4)
        disks: set[str] = set()
        for line in pvs_res.stdout.splitlines():
            cols = line.split()
            if len(cols) >= 2 and cols[1] == vg_name:
                pk_out = run_cmd(["lsblk", "-no", "PKNAME", cols[0]], timeout=4).stdout.splitlines()
                pk = pk_out[0].strip() if pk_out else ""
                disks.add(pk or Path(cols[0]).name)
        if disks:
            return disks
    return set()


def check_backup_isolation(live_path: str, backup_path: str) -> dict[str, Any]:
    live_disks = resolve_physical_disks(live_path)
    backup_disks = resolve_physical_disks(backup_path)
    overlap = sorted(live_disks & backup_disks)
    return {
        "live_disks": sorted(live_disks),
        "backup_disks": sorted(backup_disks),
        "isolated": bool(live_disks and backup_disks and not overlap),
        "overlap": overlap,
    }


def get_lvm_summary() -> dict[str, Any]:
    vgs = run_cmd(["vgs", "--reportformat", "json", "--units", "g"], timeout=5)
    lvs = run_cmd(["lvs", "--reportformat", "json", "--units", "g"], timeout=5)
    pvs = run_cmd(["pvs", "--reportformat", "json", "--units", "g"], timeout=5)
    out: dict[str, Any] = {"vgs": [], "lvs": [], "pvs": []}
    for key, res in (("vgs", vgs), ("lvs", lvs), ("pvs", pvs)):
        if res.returncode == 0 and res.stdout.strip():
            try:
                rep = json.loads(res.stdout).get("report", [])
                if rep:
                    out[key] = rep[0].get(key[:-1], [])
            except json.JSONDecodeError:
                pass
    return out


def get_smart_disks(force: bool = False) -> list[dict[str, Any]]:
    if not force and _SMART_CACHE["data"] and (time.time() - _SMART_CACHE["ts"] < 120):
        return _SMART_CACHE["data"]

    devices = [
        d for d in list_block_devices()
        if d.get("type") == "disk" and not str(d.get("name", "")).startswith(("loop", "ram", "zram", "sr"))
    ]
    rows: list[dict[str, Any]] = []
    for dev in devices:
        dev_path = f"/dev/{dev['name']}"
        info: dict[str, Any] = {
            "device": dev_path,
            "name": dev["name"],
            "model": (dev.get("model") or "Disk").strip(),
            "size_h": fmt_bytes(dev.get("size")),
            "passed": None,
            "temp_c": None,
            "power_hours": None,
            "reallocated": 0,
            "pending": 0,
            "uncorrectable": 0,
        }
        smart = run_cmd(["smartctl", "-H", "-A", "-j", dev_path], timeout=8)
        if smart.stdout.strip():
            try:
                sj = json.loads(smart.stdout)
                if "smart_status" in sj and "passed" in sj["smart_status"]:
                    info["passed"] = bool(sj["smart_status"]["passed"])
                info["temp_c"] = sj.get("temperature", {}).get("current")
                info["power_hours"] = sj.get("power_on_time", {}).get("hours")
                for attr in sj.get("ata_smart_attributes", {}).get("table", []):
                    aid = attr.get("id")
                    raw_val = int(attr.get("raw", {}).get("value", 0) or 0)
                    if aid == 5:
                        info["reallocated"] = raw_val
                    elif aid == 197:
                        info["pending"] = raw_val
                    elif aid == 198:
                        info["uncorrectable"] = raw_val
                nvme = sj.get("nvme_smart_health_information_log")
                if isinstance(nvme, dict):
                    if info["temp_c"] is None and nvme.get("temperature") is not None:
                        info["temp_c"] = int(nvme["temperature"])
                    if info["power_hours"] is None and nvme.get("power_on_hours") is not None:
                        info["power_hours"] = int(nvme["power_on_hours"])
                    info["uncorrectable"] += int(nvme.get("media_errors", 0) or 0)
                    info["nvme_wear_pct"] = nvme.get("percentage_used")
                    if int(nvme.get("critical_warning", 0) or 0) > 0:
                        info["passed"] = False
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
        if info["passed"] is None:
            txt = run_cmd(["smartctl", "-H", dev_path], timeout=8)
            if re.search(r"PASSED|OK", txt.stdout):
                info["passed"] = True
            elif re.search(r"FAILED", txt.stdout):
                info["passed"] = False
        rows.append(info)

    _SMART_CACHE["ts"] = time.time()
    _SMART_CACHE["data"] = rows
    return rows
