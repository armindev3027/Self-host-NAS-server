"""Home-NAS disk topology inspection, OS/filesystem diagnostics, and safe mount helper."""

from __future__ import annotations

import os
import re
import shutil
import stat
from pathlib import Path
from typing import Any

from ..config import HubConfig, load_config, save_config
from .protected_storage import ProtectedDataError, assert_device_change_allowed, assert_writable, verify_pool_identities, storage_pool_available, filesystem_location
from .disk_service import (
    check_backup_isolation,
    fmt_bytes,
    get_smart_disks,
    list_block_devices,
    resolve_physical_disks,
)
from .runner import run_cmd
from .atomic_file import replace_bytes
from .host_mounts import mount_command
from .live_relocation import MIGRATED_FOLDERS
from .path_safety import require_disjoint_paths
from .stack_generator import ensure_mount_guards

LINUX_NATIVE_FS = {"ext4", "xfs", "btrfs", "zfs"}
WINDOWS_FS = {"ntfs", "ntfs3", "fuseblk", "exfat", "vfat", "msdos"}
OS_MOUNTS = {"/", "/boot", "/boot/efi", "/var", "/usr"}
LOW_FREE_THRESHOLD = 15 * 1024**3


def validate_storage_selection(live: str, pc: str = "", backup: str = "", *, single_disk: bool = False, mirror: bool = False) -> None:
    """Fail before creating directories, saving roles, or queuing deployments."""
    if not live.strip():
        raise ValueError("A live storage pool is required")
    paths = [p for p in (live, pc, backup) if p]
    require_disjoint_paths(*paths)
    for role, raw in (("live", live), ("pc", pc), ("backup", backup)):
        if not raw:
            continue
        path = Path(raw)
        if not path.is_absolute() or any(c in raw for c in ("\n", "\r", "\x00")):
            raise ValueError(f"Invalid {role} storage path")
        resolved = path.resolve()
        if os.name == "posix":
            for protected in ("/etc", "/usr", "/var", "/boot", "/dev", "/proc", "/sys", "/run", "/bin", "/sbin", "/opt", "/home", "/root"):
                if resolved.is_relative_to(Path(protected).resolve()) or Path(protected).resolve().is_relative_to(resolved):
                    raise ValueError(f"System path cannot be used as a storage pool: {raw}")
        subpool = role == "live" and single_disk and resolved.is_relative_to(Path("/srv").resolve()) and resolved != Path("/srv").resolve()
        exact_mount = path.is_dir() and run_cmd(["mountpoint", "-q", raw], timeout=4).returncode == 0
        if exact_mount:
            fs_probe = run_cmd(["findmnt", "-no", "FSTYPE", "--target", raw], timeout=4)
            fstype = fs_probe.stdout.strip().lower() if fs_probe.returncode == 0 else ""
            if fstype and fstype not in LINUX_NATIVE_FS:
                raise ValueError(f"Storage pool must use a native Linux filesystem (ext4/xfs/btrfs/zfs), not {fstype}")
        if not exact_mount and not storage_pool_available(raw, single_disk=subpool, allow_create=True):
            raise ValueError(f"Storage pool is not mounted: {raw}")
    if mirror:
        # A validated proposal can create a new directory inside an existing
        # pool. Resolve its confirmed mount before testing physical separation.
        live_source = live
        if not Path(live).exists():
            location = filesystem_location(live)
            if location:
                live_source = location["mount"]
        if not backup or not check_backup_isolation(live_source, backup)["isolated"]:
            raise ValueError("Mirror backup requires a mounted pool on a separate physical disk")


def _dev_node_path(dev_type: str, name: str) -> str:
    if dev_type == "lvm":
        return f"/dev/mapper/{name}"
    return f"/dev/{name}"


def _classify_leaf(node: dict[str, Any], parent_disk: str, disk_tran: str) -> dict[str, Any]:
    name = str(node.get("name") or "")
    dev_type = str(node.get("type") or "")
    fstype = (node.get("fstype") or "").strip().lower()
    mp = (node.get("mountpoint") or "").strip()
    size_b = int(node.get("size") or 0)
    is_os = mp in OS_MOUNTS or mp.startswith("/boot")
    is_swap = fstype == "swap" or mp == "[SWAP]"
    is_pv = fstype == "lvm2_member"
    is_win = fstype in WINDOWS_FS
    is_linux = fstype in LINUX_NATIVE_FS
    is_unmounted = bool(fstype) and not mp and not is_swap and not is_pv and fstype != "crypto_luks"

    return {
        "name": name,
        "dev_path": _dev_node_path(dev_type, name),
        "type": dev_type,
        "fstype": fstype or None,
        "label": (node.get("label") or "").strip() or None,
        "uuid": (node.get("uuid") or "").strip() or None,
        "size": size_b,
        "size_h": fmt_bytes(size_b),
        "mountpoint": mp or None,
        "parent_disk": parent_disk,
        "tran": disk_tran,
        "is_os": is_os,
        "is_swap": is_swap,
        "is_lvm_pv": is_pv,
        "is_unmounted": is_unmounted,
        "is_windows_fs": is_win,
        "is_linux_native": is_linux,
        "is_usb": disk_tran == "usb",
    }


def inspect_disk_topology() -> dict[str, Any]:
    """Build hierarchical drive & partition view with OS, NTFS, unmounted, and raw-disk tags."""
    raw_devs = list_block_devices()
    smart_map = {s["name"]: s for s in get_smart_disks()}
    drives: list[dict[str, Any]] = []
    all_volumes: list[dict[str, Any]] = []

    for dev in raw_devs:
        if dev.get("type") != "disk":
            continue
        dname = str(dev.get("name") or "")
        if dname.startswith(("loop", "ram", "zram", "sr", "fd")):
            continue
        tran = (dev.get("tran") or "").strip().lower()
        size_b = int(dev.get("size") or 0)
        if 0 < size_b < 1024**3:
            continue  # Floppy/firmware/card-reader stubs are never NAS storage.
        seen_vols: dict[str, dict[str, Any]] = {}

        def collect(children: list[dict[str, Any]]) -> None:
            for child in children:
                sub = child.get("children") or []
                vol = _classify_leaf(child, dname, tran)
                # Keep leaf volumes (skip intermediate LVM PV wrappers only if they have LVs underneath)
                if not (vol["is_lvm_pv"] and sub):
                    seen_vols.setdefault(vol["dev_path"], vol)
                if sub:
                    collect(sub)

        children = dev.get("children") or []
        collect(children)
        if not children and (dev.get("fstype") or "").strip():
            whole_vol = _classify_leaf(dev, dname, tran)
            seen_vols.setdefault(whole_vol["dev_path"], whole_vol)
        vols = list(seen_vols.values())
        hosts_os = any(v["is_os"] for v in vols)
        is_raw = len(children) == 0 and not (dev.get("fstype") or "").strip()
        smart_info = smart_map.get(dname, {})

        drives.append({
            "name": dname,
            "dev_path": f"/dev/{dname}",
            "model": (dev.get("model") or "Disk").strip(),
            "size": size_b,
            "size_h": fmt_bytes(size_b),
            "tran": tran or "sata",
            "hosts_os": hosts_os,
            "is_raw": is_raw,
            "smart_passed": smart_info.get("passed"),
            "temp_c": smart_info.get("temp_c"),
            "volumes": vols,
        })
        all_volumes.extend(vols)

    return {"drives": drives, "volumes": all_volumes}


def _find_volume_for_path(path_str: str, volumes: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not path_str or not os.path.exists(path_str):
        return None
    norm = os.path.realpath(path_str)
    mounted = [v for v in volumes if v.get("mountpoint")]
    mounted.sort(key=lambda v: len(str(v["mountpoint"])), reverse=True)
    for v in mounted:
        mp = os.path.realpath(str(v["mountpoint"]))
        if norm == mp or norm.startswith(mp.rstrip("/") + "/") or mp == "/":
            return v
    return None


def analyze_storage_preflight(
    cfg: HubConfig,
    live_path: str | None = None,
    pc_data_path: str | None = None,
    backup_path: str | None = None,
) -> dict[str, Any]:
    """Evaluate all real-world home-NAS storage edge cases and return actionable alerts."""
    live = (live_path if live_path is not None else cfg.storage.live_path).strip()
    pc = (pc_data_path if pc_data_path is not None else cfg.storage.pc_data_path).strip()
    backup = (backup_path if backup_path is not None else cfg.storage.backup_path).strip()

    topology = inspect_disk_topology()
    drives = topology["drives"]
    vols = topology["volumes"]
    isolation = check_backup_isolation(live, backup) if (live and backup) else {
        "live_disks": sorted(resolve_physical_disks(live)) if live else [],
        "backup_disks": [],
        "isolated": False,
        "single_disk_ok": bool(live and not backup),
        "overlap": [],
    }

    os_disks = {d["name"] for d in drives if d["hosts_os"]}
    alerts: list[dict[str, Any]] = []

    def add_alert(
        code: str,
        severity: str,
        title_en: str,
        title_fa: str,
        detail_en: str,
        detail_fa: str,
        cmd_hint: str = "",
    ) -> None:
        alerts.append({
            "code": code,
            "severity": severity,
            "title_en": title_en,
            "title_fa": title_fa,
            "detail_en": detail_en,
            "detail_fa": detail_fa,
            "command_hint": cmd_hint,
        })

    selected_roles = [("Live Pool", live), ("PC Storage", pc), ("Backup HDD", backup)]
    for role_label, path_val in selected_roles:
        if not path_val:
            continue
        if path_val in OS_MOUNTS or path_val.startswith("/boot"):
            add_alert(
                "os_partition_selected",
                "error",
                f"{role_label} targets OS system partition",
                f"مسیر {role_label} روی پارتیشن سیستم‌عامل تنظیم شده است",
                "Avoid storing NAS libraries or mirrors inside the Linux root (/) partition.",
                "ذخیره عکس‌ها یا بکاپ داخل پارتیشن ریشه لینوکس (/) باعث پر شدن سیستم‌عامل و از کار افتادن سرور می‌شود.",
            )
            continue

        if role_label == "Live Pool" and path_val.rstrip("/") == "/srv/selfhost-nas":
            add_alert(
                "single_disk_subpool",
                "info",
                "Single-disk root subpool selected (/srv/selfhost-nas)",
                "حالت تک‌دیسک روی پوشه اختصاصی (/srv/selfhost-nas)",
                "Stores NAS data inside a dedicated /srv folder on your primary drive. Add a dedicated second drive later to enable cross-disk mirror backups.",
                "داده‌ها داخل پوشه اختصاصی /srv روی همان دیسک اصلی نگهداری می‌شوند. هر زمان هارد دوم اضافه کردید می‌توانید بکاپ آینه‌ای را فعال کنید.",
            )

        vol = _find_volume_for_path(path_val, vols)
        if vol and vol["is_windows_fs"]:
            add_alert(
                "windows_filesystem",
                "warn",
                f"{role_label} uses Windows filesystem ({vol['fstype']})",
                f"فرمت غیراستاندارد لینوکس ({vol['fstype']}) در {role_label}",
                "Immich databases and rsync Linux permissions work poorly on NTFS/exFAT/FAT32. Format as ext4 for reliable NAS storage (backup data first!).",
                f"پارتیشن {vol['dev_path']} با فرمت {vol['fstype']} است؛ دیتابیس Immich و مجوزهای لینوکسی روی NTFS مشکل می‌خورند. پیشنهاد می‌شود (پس از بکاپ از فایل‌های قبلی) به ext4 فرمت شود.",
                f"sudo mkfs.ext4 -L NAS_DATA {vol['dev_path']}",
            )
        if vol and vol["is_usb"] and role_label == "Live Pool":
            add_alert(
                "usb_live_storage",
                "warn",
                "Live data pool is on a USB drive",
                "فضای زنده روی درایو USB قرار دارد",
                "USB drives may sleep or disconnect under continuous 24/7 Immich writes; internal SATA/NVMe is recommended.",
                "درایوهای USB برای استفاده مداوم ۲۴ ساعته دیتابیس Immich ناپایدارند؛ استفاده از SATA یا NVMe داخلی توصیه می‌شود.",
            )

    if live and set(isolation["live_disks"]) & os_disks:
        add_alert(
            "shared_os_disk",
            "info",
            "Live pool shares a physical drive with the OS",
            "فضای زنده روی همان هارد فیزیکی سیستم‌عامل است",
            "This works safely with separate partitions/LVM, but remember an OS drive failure or disk wipe affects both.",
            "با وجود پارتیشن/LVM مجزا کاملاً کار می‌کند، اما توجه داشته باشید که خرابی فیزیکی یا فرمت این هارد همزمان روی سیستم‌عامل و دیتا اثر می‌گذارد.",
        )

    if live and backup:
        if isolation["isolated"]:
            add_alert(
                "cross_disk_ok",
                "ok",
                "Cross-disk redundancy verified",
                "ایزولاسیون دو هارد تایید شد",
                f"Live data ({', '.join(isolation['live_disks'])}) and Backup ({', '.join(isolation['backup_disks'])}) sit on independent physical disks.",
                f"داده‌های زنده ({', '.join(isolation['live_disks'])}) و بکاپ ({', '.join(isolation['backup_disks'])}) روی دو هارد فیزیکی کاملاً مجزا هستند.",
            )
        else:
            add_alert(
                "same_disk_backup",
                "warn",
                "Backup and Live data share the same physical disk!",
                "هشدار جدی: فضای زنده و مقصد بکاپ روی یک هارد فیزیکی هستند!",
                f"Shared disk(s): {', '.join(isolation['overlap']) or 'unknown'}. If that HDD dies, both live files and backups are lost.",
                "در صورت خرابی این هارد، هم اطلاعات اصلی و هم بکاپ همزمان از دست می‌روند. برای امنیت واقعی هارد دوم فیزیکی انتخاب کنید.",
            )

        try:
            st_live = shutil.disk_usage(live)
            st_bk = shutil.disk_usage(backup)
            if st_live.used > st_bk.total:
                add_alert(
                    "backup_smaller_than_live",
                    "warn",
                    "Backup drive is smaller than existing live data",
                    "ظرفیت هارد بکاپ کمتر از حجم فعلی اطلاعات زنده است",
                    f"Live used ({fmt_bytes(st_live.used)}) exceeds backup capacity ({fmt_bytes(st_bk.total)}).",
                    f"فضای مصرف‌شده فعلی ({fmt_bytes(st_live.used)}) از کل ظرفیت مقصد بکاپ ({fmt_bytes(st_bk.total)}) بیشتر است.",
                )
        except OSError:
            pass

    if live and os.path.exists(live):
        try:
            st_live = shutil.disk_usage(live)
            if st_live.free < LOW_FREE_THRESHOLD:
                add_alert(
                    "low_free_space",
                    "warn",
                    f"Low free space on Live pool ({fmt_bytes(st_live.free)})",
                    f"کمبود فضای خالی در فضای اصلی ({fmt_bytes(st_live.free)})",
                    "Leave at least 15 GB free for Immich thumbnails, PostgreSQL dumps, and thumbnails.",
                    "حداقل ۱۵ گیگابایت فضای خالی برای پردازش عکس‌های Immich و بکاپ دیتابیس نیاز است.",
                )
        except OSError:
            pass

    if not backup:
        add_alert(
            "single_disk_ready",
            "ok" if cfg.modules.mirror_backup.enabled is False else "info",
            "Single-disk NAS mode ready (no secondary backup drive)",
            "حالت تک‌دیسک آماده است (بدون نیاز به هارد بکاپ)",
            "All NAS services (Immich, FileBrowser, Samba) run cleanly on your single disk. Attach a second HDD anytime later to enable cross-disk mirror backups.",
            "تمام سرویس‌های سرور (گالری عکس، فایل‌منیجر و پوشه‌های شبکه) روی همین یک هارد کاملاً اجرا می‌شوند. هر زمان هارد دوم وصل کردید می‌توانید بکاپ آینه‌ای را فعال کنید.",
        )

    unmounted = [v for v in vols if v["is_unmounted"]]
    if unmounted:
        names = ", ".join(f"{v['dev_path']} ({v['fstype']}, {v['size_h']})" for v in unmounted)
        add_alert(
            "unmounted_partitions",
            "info",
            f"{len(unmounted)} unmounted formatted partition(s) detected",
            f"{len(unmounted)} پارتیشن فرمت‌شده ولی مانت‌نشده پیدا شد",
            f"Ready to mount non-destructively under /mnt without losing data: {names}",
            f"پارتیشن‌های آماده ولی مانت‌نشده: {names}. از بخش زیر می‌توانید بدون حذف اطلاعات و بدون فرمت آن‌ها را زیر /mnt مانت کنید.",
        )

    raw_disks = [d for d in drives if d["is_raw"]]
    if raw_disks:
        d_first = raw_disks[0]
        add_alert(
            "raw_disks",
            "warn",
            f"{len(raw_disks)} unformatted raw disk(s) found ({d_first['dev_path']})",
            f"{len(raw_disks)} هارد خام بدون پارتیشن شناسایی شد ({d_first['dev_path']})",
            # No shell command here: a copy-pasted parted/mkfs line skips the
            # typed-name and empty-disk checks of the guarded action below.
            "The Hub never formats drives automatically. If this empty disk is meant for NAS storage, use Initialize Raw Disk (ext4) below; it asks you to type the disk name and refuses disks that hold data.",
            "برای جلوگیری از پاک شدن اشتباهی اطلاعات، هاب هرگز هاردها را خودکار فرمت نمی‌کند. اگر این دیسک خالی برای NAS است، از دکمهٔ «آماده‌سازی و فرمت (ext4)» در همین صفحه استفاده کنید؛ این دکمه نام دیسک را از شما می‌پرسد و دیسکی را که اطلاعات دارد فرمت نمی‌کند.",
        )

    try:
        verify_pool_identities(cfg)
    except ProtectedDataError as exc:
        add_alert("storage_identity_changed", "error", "Storage identity needs review", "شناسه فضای ذخیره‌سازی نیازمند بررسی است", str(exc), "اتصال هارد اصلی و مسیر انتخاب‌شده را بررسی کنید؛ نوشتن اطلاعات تا تأیید شناسه متوقف می‌شود.")
    return {"topology": topology, "isolation": isolation, "alerts": alerts}


def mount_partition_safely(dev_path: str, mount_name: str, add_fstab: bool = True) -> tuple[bool, str, str]:
    """Mount an existing formatted, unmounted non-OS partition safely under /mnt/<name>."""
    if not re.match(r"^/dev/[A-Za-z0-9_/-]{2,48}$", dev_path):
        return False, "Invalid device path", ""
    clean_name = mount_name.strip()
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,31}$", clean_name):
        return False, "Mount folder name must be 2–32 alphanumeric/underscore/dash characters", ""

    mnt_base = os.environ.get("SELFHOST_NAS_MNT_BASE", "/mnt").rstrip("/\\")
    target = f"{mnt_base}/{clean_name}"
    topo = inspect_disk_topology()
    vol = next((v for v in topo["volumes"] if v["dev_path"] == dev_path), None)
    if not vol:
        return False, f"Partition {dev_path} not found", ""
    if vol["is_os"] or vol["is_swap"] or vol["is_lvm_pv"]:
        return False, "Refusing to mount OS, swap, or LVM PV device", ""
    if vol["mountpoint"]:
        return False, f"{dev_path} is already mounted at {vol['mountpoint']}", ""
    # lsblk may still contain udev's pre-mkfs metadata. Probe the actual device
    # rather than telling the owner to format an already initialized disk again.
    probed = run_cmd(["blkid", "-p", "-o", "export", dev_path], timeout=8)
    metadata = dict(line.split("=", 1) for line in probed.stdout.splitlines() if "=" in line) if probed.returncode == 0 else {}
    if metadata.get("TYPE") and metadata.get("UUID"):
        if metadata["TYPE"] not in LINUX_NATIVE_FS | WINDOWS_FS:
            return False, f"Unsupported filesystem for direct mounting: {metadata['TYPE']}", ""
        vol = {**vol, "fstype": metadata["TYPE"], "uuid": metadata.get("UUID")}
    else:
        return False, "The actual filesystem type and UUID could not be verified; mounting was stopped", ""
    if not vol["fstype"]:
        return False, f"{dev_path} has no filesystem yet; format safely as ext4 first", ""

    cfg = load_config()
    if any(entry.filesystem_uuid == vol.get("uuid") for entry in cfg.storage.protected_paths):
        raise ProtectedDataError("This filesystem contains protected data and cannot be mounted read-write by the Hub")
    assert_writable(cfg, target)
    target_path = Path(target)
    if target_path.is_symlink() or not target_path.resolve().is_relative_to(Path(mnt_base).resolve()):
        return False, "Mount folder must not redirect outside the mount base", ""
    if target_path.exists() and (not target_path.is_dir() or any(target_path.iterdir())):
        return False, "Mount folder is not empty; choose a new name to avoid hiding existing data", ""
    target_path.mkdir(parents=True, exist_ok=True)
    m_res = mount_command(["mount", dev_path, target], timeout=12, runner=run_cmd)
    if m_res.returncode != 0:
        return False, m_res.stderr.strip() or f"mount {dev_path} failed", ""
    visible = filesystem_location(target)
    if not visible or visible["uuid"] != vol["uuid"] or Path(visible["mount"]).resolve() != target_path.resolve():
        return False, "The host mount is not visible with the expected filesystem identity in the service; review mount propagation before writing", ""

    if add_fstab and vol.get("uuid"):
        fstab_path = Path(os.environ.get("SELFHOST_NAS_FSTAB", "/etc/fstab"))
        if fstab_path.exists():
            txt = fstab_path.read_text(encoding="utf-8", errors="replace")
            if vol["uuid"] not in txt and f" {target} " not in txt:
                replace_bytes(Path(f"{fstab_path}.bak"), txt.encode("utf-8"))
                entry = f"UUID={vol['uuid']} {target} {vol['fstype']} defaults,nofail,x-systemd.device-timeout=15 0 2\n"
                replace_bytes(fstab_path, (txt.rstrip("\n") + "\n" + entry).encode("utf-8"), fstab_path.stat().st_mode & 0o777)

    return True, f"Mounted {dev_path} at {target}", target


def prepare_raw_disk_safely(
    dev_path: str,
    mount_name: str,
    confirm_device_short: str,
    confirm_wipe: bool,
    label: str = "NAS_DATA",
) -> tuple[bool, str, str]:
    """Safely initialize an empty raw (unpartitioned) non-OS disk as GPT+ext4 and mount under /mnt/<name>."""
    dev = dev_path.strip()
    if not re.match(r"^/dev/(sd[a-z]+|nvme\d+n\d+|vd[a-z]+|mmcblk\d+)$", dev):
        return False, "Invalid physical disk path", ""
    short_name = Path(dev).name
    if not confirm_wipe or confirm_device_short.strip() != short_name:
        return False, f"Confirmation mismatch: type '{short_name}' and check erasure confirmation", ""

    clean_name = mount_name.strip()
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,31}$", clean_name):
        return False, "Mount folder name must be 2–32 alphanumeric/underscore/dash characters", ""
    clean_label = re.sub(r"[^A-Za-z0-9_-]", "_", label.strip() or "NAS_DATA")[:16] or "NAS_DATA"
    mount_base = Path(os.environ.get("SELFHOST_NAS_MNT_BASE", "/mnt"))
    mount_target = mount_base / clean_name
    if mount_target.is_symlink() or not mount_target.resolve().is_relative_to(mount_base.resolve()):
        return False, "Invalid mount folder target", ""
    if mount_target.exists() and (not mount_target.is_dir() or any(mount_target.iterdir())):
        return False, "Mount folder is not empty; disk preparation stopped", ""

    topo = inspect_disk_topology()
    drive = next((d for d in topo["drives"] if d["dev_path"] == dev), None)
    if not drive:
        return False, f"Disk {dev} not found", ""
    cfg = load_config()
    assert_device_change_allowed(cfg, drive, topo)
    assert_writable(cfg, mount_target)
    if drive["hosts_os"]:
        return False, f"Refusing to touch {dev}: hosts OS partition", ""
    if not drive["is_raw"] or any(v.get("mountpoint") or v.get("is_os") or v.get("is_lvm_pv") for v in drive["volumes"]):
        return False, f"Refusing to format {dev}: only completely unpartitioned/raw disks may be formatted here", ""
    probed = run_cmd(["blkid", "-p", "-o", "export", dev], timeout=8)
    if probed.returncode == 0 and any(line.startswith(("TYPE=", "PTTYPE=")) for line in probed.stdout.splitlines()):
        return False, f"Refusing to format {dev}: existing filesystem or partition table detected by blkid", ""

    p_res = run_cmd(["parted", "-s", dev, "mklabel", "gpt", "mkpart", "primary", "ext4", "0%", "100%"], timeout=30)
    if p_res.returncode != 0:
        return False, p_res.stderr.strip() or f"parted failed on {dev}", ""
    run_cmd(["partprobe", dev], timeout=10)
    run_cmd(["udevadm", "settle", "--timeout=5"], timeout=10)

    part_path = f"{dev}p1" if re.search(r"\d$", dev) else f"{dev}1"
    f_res = run_cmd(["mkfs.ext4", "-F", "-L", clean_label, part_path], timeout=120)
    if f_res.returncode != 0:
        return False, f_res.stderr.strip() or f"mkfs.ext4 failed on {part_path}", ""
    run_cmd(["udevadm", "trigger", "--action=change", f"--sysname-match={Path(part_path).name}"], timeout=10)
    run_cmd(["udevadm", "settle", "--timeout=10"], timeout=15)
    ok, message, target = mount_partition_safely(part_path, clean_name, add_fstab=True)
    if not ok:
        return False, f"Disk initialization completed at {part_path}, but mounting failed: {message}. Use Mount on that partition; do not format it again", ""
    return ok, message, target


def _dir_has_entries(path_obj: Path) -> bool:
    try:
        path_obj.lstat()
        if path_obj.is_symlink() or not path_obj.is_dir():
            return True  # Unexpected entries must never be treated as empty.
        for entry in path_obj.iterdir():
            if entry.name in ("lost+found", ".nas_pool_ready"):
                continue
            if entry.is_symlink():
                return True
            if entry.is_file():
                return True
            if entry.is_dir():
                try:
                    next(entry.iterdir())
                    return True
                except StopIteration:
                    continue
    except FileNotFoundError:
        return False
    except OSError:
        return True  # An unreadable tree cannot safely authorize switching away.
    return False


def check_existing_pool_data(live_path: str) -> dict[str, Any]:
    """Quickly detect whether the active Live Pool already holds user libraries or files."""
    clean = live_path.strip()
    if not clean:
        return {"has_data": False, "has_cloud": False, "has_immich": False, "live_path": ""}
    root = Path(clean)
    has_cloud = _dir_has_entries(root / "CloudData")
    has_immich = _dir_has_entries(root / "immich" / "upload") or _dir_has_entries(root / "immich" / "pgdata")
    has_appdata = _dir_has_entries(root / "appdata")
    return {
        "has_data": has_cloud or has_immich or has_appdata or _dir_has_entries(root),
        "has_cloud": has_cloud,
        "has_immich": has_immich,
        "has_appdata": has_appdata,
        "live_path": clean,
    }


def _offline_tree_signature(root: Path) -> dict:
    """Detect source changes while checking ordinary offline application files."""
    signature = {}
    root_device = root.stat().st_dev

    def unreadable(error):
        raise error

    for base, dirs, files in os.walk(root, onerror=unreadable):
        for path in [Path(base)] + [Path(base) / name for name in dirs + files]:
            info = path.lstat()
            if path.is_symlink() or (not path.is_dir() and not path.is_file()) or info.st_dev != root_device:
                raise ValueError("Links, special files and nested filesystems need manual review before migration")
            signature[path.relative_to(root).as_posix()] = (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            if len(signature) > 100_000:
                raise ValueError("Too many entries for a guarded migration; split the selection before copying")
    return signature


def migrate_live_pool_data(old_live: str, new_live: str) -> tuple[bool, str]:
    """Offline copy with content verification; never remove originals or overwrite prior data."""
    old_p = Path(old_live.strip())
    new_p = Path(new_live.strip())
    cfg = load_config()
    verify_pool_identities(cfg)
    assert_writable(cfg, *[pool / name for pool in (old_p, new_p) for name in MIGRATED_FOLDERS])
    if not old_p.is_dir():
        return False, f"Source live pool {old_live} does not exist"
    for entry in old_p.iterdir():
        if entry.name not in {*MIGRATED_FOLDERS, "lost+found", ".nas_pool_ready"}:
            return False, f"Unmanaged data exists in the old pool: {entry.name}. Review or copy it separately before switching pools"
    new_single = str(new_p) == "/srv/selfhost-nas"
    if not new_p.is_dir() and not storage_pool_available(str(new_p), single_disk=new_single, allow_create=True):
        return False, f"Target live pool {new_live} is not mounted"
    if os.path.realpath(old_p) == os.path.realpath(new_p):
        return True, "Source and target live pools are identical"

    try:
        require_disjoint_paths(old_p, new_p)
    except ValueError as exc:
        return False, str(exc)
    # A directory can still exist on the OS disk after its data disk disconnects.
    if run_cmd(["mountpoint", "-q", str(old_p)], timeout=4).returncode != 0 and not storage_pool_available(str(old_p), single_disk=str(old_p) == "/srv/selfhost-nas"):
        return False, f"Live pool is not mounted: {old_p}"
    if run_cmd(["mountpoint", "-q", str(new_p)], timeout=4).returncode != 0 and not storage_pool_available(str(new_p), single_disk=new_single, allow_create=True):
        return False, f"Live pool is not mounted: {new_p}"

    running = run_cmd(["docker", "ps", "-aq"], timeout=10)
    if running.returncode != 0:
        return False, "Cannot confirm Docker is idle; migration stopped"
    ids = running.stdout.split()
    if ids:
        import json
        inspected = run_cmd(["docker", "inspect", *ids], timeout=10)
        try:
            if inspected.returncode != 0:
                raise ValueError("Docker inspection failed")
            for container in json.loads(inspected.stdout):
                for mount in container.get("Mounts", []):
                    source = mount.get("Source")
                    if source:
                        try:
                            require_disjoint_paths(source, old_p, new_p)
                        except ValueError:
                            return False, "Existing containers reference these pools; remove or retarget their mounts offline before migration, including stopped containers"
        except (ValueError, TypeError, AttributeError):
            return False, "Cannot confirm container mount safety; migration stopped"
    samba = run_cmd(["systemctl", "is-active", "smbd.service"], timeout=4)
    if samba.returncode not in (0, 3, 4) or samba.stdout.strip() not in ("inactive", "failed", "unknown"):
        return False, "Stop Samba before migration and confirm it is inactive"

    new_p.mkdir(parents=True, exist_ok=True)
    sources = []
    source_snapshots = {}
    required = 0
    for sub in MIGRATED_FOLDERS:
        src = old_p / sub
        dst = new_p / sub
        if src.is_symlink() or dst.is_symlink():
            return False, "Application folders cannot be symbolic links during migration"
        if src.exists() and not src.is_dir():
            return False, f"Source application folder is not a directory: {sub}"
        if dst.exists() and (not dst.is_dir() or any(dst.iterdir())):
            return False, f"Destination {sub} already contains information; choose a fresh destination"
        if src.is_dir():
            try:
                source_snapshots[sub] = _offline_tree_signature(src)
            except (OSError, ValueError) as exc:
                return False, str(exc)
            required += sum(info[3] for info in source_snapshots[sub].values() if stat.S_ISREG(info[2]))
            sources.append(sub)
    allowance = max(64 * 1024**2, required // 20)
    if new_p.stat().st_dev == Path(new_p.anchor).stat().st_dev:
        allowance += cfg.storage.system_reserve_gb * 1024**3
    if shutil.disk_usage(new_p).free < required + allowance:
        return False, "Insufficient destination space including the safety allowance"
    for sub in MIGRATED_FOLDERS:
        src_sub = old_p / sub
        if sub in sources:
            dst_sub = new_p / sub
            dst_sub.mkdir(parents=True, exist_ok=True)
            res = run_cmd(["rsync", "-a", "--ignore-existing", "--fsync", f"{src_sub}/", f"{dst_sub}/"], timeout=12 * 3600)
            if res.returncode != 0:
                return False, res.stderr.strip() or f"Failed migrating {sub}"
    for sub in sources:
        checked = run_cmd(["rsync", "-a", "--checksum", "--dry-run", "--itemize-changes", f"{old_p / sub}/", f"{new_p / sub}/"], timeout=3600)
        if checked.returncode != 0 or checked.stdout.strip():
            return False, f"Content verification failed for {sub}; originals retained and the live role was not changed"
        if _offline_tree_signature(old_p / sub) != source_snapshots[sub]:
            return False, "Source files changed during migration; originals retained and the live role was not changed"
        destination_snapshot = _offline_tree_signature(new_p / sub)
        if destination_snapshot.keys() != source_snapshots[sub].keys():
            return False, "Destination contents changed during migration; the live role was not changed"
    verify_pool_identities(cfg)
    return True, f"Copied and checksum-verified NAS data to {new_live}; originals retained at {old_live}"


def unmount_partition_safely(cfg: HubConfig, mountpoint: str) -> tuple[bool, str]:
    """Safely unmount a non-OS, non-active-Live partition and remove its fstab/mount guards."""
    mp = mountpoint.strip().rstrip("/") or "/"
    assert_writable(cfg, mp)
    if not mp.startswith("/") or mp in OS_MOUNTS or mp.startswith("/boot"):
        return False, "Refusing to unmount OS system partition"
    if cfg.storage.live_path and (Path(cfg.storage.live_path).resolve().is_relative_to(Path(mp).resolve()) or Path(mp).resolve().is_relative_to(Path(cfg.storage.live_path).resolve())):
        return False, "Cannot eject active Live Pool while services depend on it; move Live role first"

    run_cmd(["sync"], timeout=8)
    u_res = mount_command(["umount", mp], timeout=12, runner=run_cmd)
    if u_res.returncode != 0:
        return False, u_res.stderr.strip() or f"Could not unmount {mp} (close open files or stop Samba shares first)"

    changed = False
    mp_resolved = Path(mp).resolve()
    if cfg.storage.pc_data_path:
        pc_p = cfg.storage.pc_data_path.strip().rstrip("/")
        if pc_p == mp or Path(pc_p).resolve().is_relative_to(mp_resolved):
            cfg.storage.pc_data_path = ""
            cfg.storage.pc_data_filesystem_uuid = ""
            cfg.storage.pc_data_filesystem_path = ""
            changed = True
    if cfg.storage.backup_path:
        bk_p = cfg.storage.backup_path.strip().rstrip("/")
        if bk_p == mp or Path(bk_p).resolve().is_relative_to(mp_resolved):
            cfg.storage.backup_path = ""
            cfg.storage.backup_filesystem_uuid = ""
            cfg.storage.backup_filesystem_path = ""
            cfg.storage.archive_path = ""
            cfg.modules.mirror_backup.backup_root = ""
            cfg.modules.mirror_backup.enabled = False
            run_cmd(["systemctl", "disable", "--now", cfg.modules.mirror_backup.timer_unit], timeout=8)
            changed = True
    if changed:
        save_config(cfg)
        ensure_mount_guards(cfg)

    fstab_path = Path(os.environ.get("SELFHOST_NAS_FSTAB", "/etc/fstab"))
    if fstab_path.is_file():
        orig_text = fstab_path.read_text(encoding="utf-8", errors="replace")
        orig_lines = orig_text.splitlines()
        kept_lines: list[str] = []
        removed = False
        for ln in orig_lines:
            stripped = ln.strip()
            if stripped and not stripped.startswith("#"):
                cols = stripped.split()
                if len(cols) >= 2 and cols[1].rstrip("/") == mp:
                    removed = True
                    continue
            kept_lines.append(ln)
        if removed:
            mode = fstab_path.stat().st_mode & 0o777
            replace_bytes(Path(f"{fstab_path}.bak"), (orig_text.rstrip("\n") + "\n").encode("utf-8"), mode)
            replace_bytes(fstab_path, ("\n".join(kept_lines) + "\n").encode("utf-8"), mode)
            run_cmd(["systemctl", "daemon-reload"], timeout=8)

    return True, f"Safely unmounted {mp} — drive can now be disconnected"
