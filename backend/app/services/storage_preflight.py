"""Home-NAS disk topology inspection, OS/filesystem diagnostics, and safe mount helper."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

from ..config import HubConfig, save_config
from .disk_service import (
    check_backup_isolation,
    fmt_bytes,
    get_smart_disks,
    list_block_devices,
    resolve_physical_disks,
)
from .runner import run_cmd
from .stack_generator import ensure_mount_guards

LINUX_NATIVE_FS = {"ext4", "xfs", "btrfs", "zfs"}
WINDOWS_FS = {"ntfs", "ntfs3", "fuseblk", "exfat", "vfat", "msdos"}
OS_MOUNTS = {"/", "/boot", "/boot/efi", "/var", "/usr"}
LOW_FREE_THRESHOLD = 15 * 1024**3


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
        if dname.startswith(("loop", "ram", "zram", "sr")):
            continue
        tran = (dev.get("tran") or "").strip().lower()
        size_b = int(dev.get("size") or 0)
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
            "The Hub never formats drives automatically for data safety. Partition and format as ext4 via SSH if this drive is meant for NAS storage.",
            "برای جلوگیری از پاک شدن اشتباهی اطلاعات، هاب هرگز هاردها را خودکار فرمت نمی‌کند. اگر این دیسک خالی است و قصد آماده‌سازی دارید از دستور زیر استفاده کنید:",
            f"sudo parted -s {d_first['dev_path']} mklabel gpt mkpart primary ext4 0% 100% && sudo mkfs.ext4 -L NAS_DISK {d_first['dev_path']}1",
        )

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
    if not vol["fstype"]:
        return False, f"{dev_path} has no filesystem yet; format safely as ext4 first", ""

    Path(target).mkdir(parents=True, exist_ok=True)
    m_res = run_cmd(["mount", dev_path, target], timeout=12)
    if m_res.returncode != 0 and vol["fstype"] in ("ntfs", "ntfs3", "fuseblk"):
        run_cmd(["ntfsfix", "-d", dev_path], timeout=15)
        m_res = run_cmd(["mount", dev_path, target], timeout=12)
    if m_res.returncode != 0:
        return False, m_res.stderr.strip() or f"mount {dev_path} failed", ""

    if add_fstab and vol.get("uuid"):
        fstab_path = Path(os.environ.get("SELFHOST_NAS_FSTAB", "/etc/fstab"))
        if fstab_path.exists():
            txt = fstab_path.read_text(encoding="utf-8", errors="replace")
            if vol["uuid"] not in txt and f" {target} " not in txt:
                Path(f"{fstab_path}.bak").write_text(txt, encoding="utf-8")
                entry = f"UUID={vol['uuid']} {target} {vol['fstype']} defaults,nofail,x-systemd.device-timeout=15 0 2\n"
                fstab_path.write_text(txt.rstrip("\n") + "\n" + entry, encoding="utf-8")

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

    topo = inspect_disk_topology()
    drive = next((d for d in topo["drives"] if d["dev_path"] == dev), None)
    if not drive:
        return False, f"Disk {dev} not found", ""
    if drive["hosts_os"]:
        return False, f"Refusing to touch {dev}: hosts OS partition", ""
    if not drive["is_raw"] or any(v.get("mountpoint") or v.get("is_os") or v.get("is_lvm_pv") for v in drive["volumes"]):
        return False, f"Refusing to format {dev}: only completely unpartitioned/raw disks may be formatted here", ""

    p_res = run_cmd(["parted", "-s", dev, "mklabel", "gpt", "mkpart", "primary", "ext4", "0%", "100%"], timeout=30)
    if p_res.returncode != 0:
        return False, p_res.stderr.strip() or f"parted failed on {dev}", ""
    run_cmd(["partprobe", dev], timeout=10)
    run_cmd(["udevadm", "settle", "--timeout=5"], timeout=10)

    part_path = f"{dev}p1" if re.search(r"\d$", dev) else f"{dev}1"
    f_res = run_cmd(["mkfs.ext4", "-F", "-L", clean_label, part_path], timeout=120)
    if f_res.returncode != 0:
        return False, f_res.stderr.strip() or f"mkfs.ext4 failed on {part_path}", ""

    return mount_partition_safely(part_path, clean_name, add_fstab=True)


def _dir_has_entries(path_obj: Path) -> bool:
    if not path_obj.is_dir():
        return False
    try:
        for entry in path_obj.iterdir():
            if entry.name in ("lost+found", ".nas_pool_ready", "_Restored_From_Backup"):
                continue
            if entry.is_file():
                return True
            if entry.is_dir():
                try:
                    next(entry.iterdir())
                    return True
                except StopIteration:
                    continue
    except OSError:
        return False
    return False


def check_existing_pool_data(live_path: str) -> dict[str, Any]:
    """Quickly detect whether the active Live Pool already holds user libraries or files."""
    clean = live_path.strip()
    if not clean:
        return {"has_data": False, "has_cloud": False, "has_immich": False, "live_path": ""}
    root = Path(clean)
    has_cloud = _dir_has_entries(root / "CloudData")
    has_immich = _dir_has_entries(root / "immich" / "upload") or _dir_has_entries(root / "immich" / "pgdata")
    return {
        "has_data": has_cloud or has_immich,
        "has_cloud": has_cloud,
        "has_immich": has_immich,
        "live_path": clean,
    }


def migrate_live_pool_data(old_live: str, new_live: str) -> tuple[bool, str]:
    """Safely rsync CloudData, appdata, and Immich folders from old Live Pool to new Live Pool."""
    old_p = Path(old_live.strip())
    new_p = Path(new_live.strip())
    if not old_p.is_dir():
        return False, f"Source live pool {old_live} does not exist"
    if not new_p.is_dir() and not str(new_p).startswith("/srv/"):
        return False, f"Target live pool {new_live} is not mounted"
    if os.path.realpath(old_p) == os.path.realpath(new_p):
        return True, "Source and target live pools are identical"

    new_p.mkdir(parents=True, exist_ok=True)
    for sub in ("CloudData", "appdata", "immich"):
        src_sub = old_p / sub
        if src_sub.is_dir():
            dst_sub = new_p / sub
            dst_sub.mkdir(parents=True, exist_ok=True)
            res = run_cmd(["rsync", "-a", f"{src_sub}/", f"{dst_sub}/"], timeout=600)
            if res.returncode != 0:
                return False, res.stderr.strip() or f"Failed migrating {sub}"
    return True, f"Migrated NAS data from {old_live} to {new_live}"


def unmount_partition_safely(cfg: HubConfig, mountpoint: str) -> tuple[bool, str]:
    """Safely unmount a non-OS, non-active-Live partition and remove its fstab/mount guards."""
    mp = mountpoint.strip().rstrip("/") or "/"
    if not mp.startswith("/") or mp in OS_MOUNTS or mp.startswith("/boot"):
        return False, "Refusing to unmount OS system partition"
    if cfg.storage.live_path and mp == cfg.storage.live_path.strip().rstrip("/"):
        return False, "Cannot eject active Live Pool while services depend on it; move Live role first"

    run_cmd(["sync"], timeout=8)
    u_res = run_cmd(["umount", mp], timeout=12)
    if u_res.returncode != 0:
        return False, u_res.stderr.strip() or f"Could not unmount {mp} (close open files or stop Samba shares first)"

    changed = False
    if cfg.storage.pc_data_path and cfg.storage.pc_data_path.strip().rstrip("/") == mp:
        cfg.storage.pc_data_path = ""
        changed = True
    if cfg.storage.backup_path and cfg.storage.backup_path.strip().rstrip("/") == mp:
        cfg.storage.backup_path = ""
        cfg.storage.archive_path = ""
        cfg.modules.mirror_backup.backup_root = ""
        cfg.modules.mirror_backup.enabled = False
        changed = True
    if changed:
        save_config(cfg)
        ensure_mount_guards(cfg)

    fstab_path = Path(os.environ.get("SELFHOST_NAS_FSTAB", "/etc/fstab"))
    if fstab_path.is_file():
        orig_lines = fstab_path.read_text(encoding="utf-8", errors="replace").splitlines()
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
            Path(f"{fstab_path}.bak").write_text("\n".join(orig_lines) + "\n", encoding="utf-8")
            fstab_path.write_text("\n".join(kept_lines) + "\n", encoding="utf-8")
            run_cmd(["systemctl", "daemon-reload"], timeout=8)

    return True, f"Safely unmounted {mp} — drive can now be disconnected"
