export type Lang = "en" | "fa";
export type ThemeMode = "system" | "dark" | "light";
export type PageKey = "overview" | "storage" | "services" | "backups" | "shares" | "notifications" | "settings";

export interface AuthState {
  initialized: boolean;
  authenticated: boolean;
  username: string;
  role?: "owner" | "admin" | "";
  admins_count?: number;
  wizard_completed: boolean;
  app_name: string;
  default_language: Lang;
  default_theme: ThemeMode;
}

export interface HubAdminItem {
  username: string;
  role: "owner" | "admin";
  created_at: string;
  last_login: string;
  last_ip: string;
  is_current: boolean;
}

export type NotifCategory = "backups" | "storage" | "services" | "security";
export type NotifSeverity = "error" | "warn" | "info" | "resolved";

export interface NotificationItem {
  id: string;
  ts: string;
  category: NotifCategory;
  severity: NotifSeverity;
  code: string;
  title_en: string;
  title_fa: string;
  detail_en: string;
  detail_fa: string;
  source: string;
  read: boolean;
}

export interface NotificationFeedResponse {
  items: NotificationItem[];
  total: number;
  unread_count: number;
  unread_by_category: Record<NotifCategory, number>;
}

export interface MountUsage {
  path: string;
  label: string;
  role: string;
  exists: boolean;
  mounted: boolean;
  total: number;
  used: number;
  free: number;
  pct: number;
  total_h: string;
  used_h: string;
  free_h: string;
}

export interface SmartDisk {
  device: string;
  name: string;
  model: string;
  size_h: string;
  passed: boolean | null;
  temp_c: number | null;
  power_hours: number | null;
  reallocated: number;
  pending: number;
  uncorrectable: number;
}

export interface AppShortcut {
  id: string;
  name: string;
  url: string;
  description: string;
  healthy: boolean | null;
  builtin: boolean;
}

export interface SystemAlert {
  code: string;
  severity: "error" | "warn" | "info" | "ok";
  page: PageKey;
  title_en: string;
  title_fa: string;
  detail_en: string;
  detail_fa: string;
}

export interface HardwareProfile {
  tier: "minimal" | "balanced" | "full";
  cpu_cores: number;
  arch: string;
  ram_gb: number;
  ram_total_h: string;
  ram_avail_h: string;
  swap_total_h: string;
  root_free_h: string;
  docker_ready: boolean;
  immich_recommended: boolean;
  ml_recommended: boolean;
  recommended_immich_mem_mb: number;
  summary_en: string;
  summary_fa: string;
  advisories: PreflightAlert[];
}

export interface StorageRecommendation {
  recommended_live_path: string;
  recommended_backup_path: string;
  single_disk_mode: boolean;
  single_disk_candidate: string;
  mirror_recommended: boolean;
}

export interface DeployStatus {
  running: boolean;
  phase: string;
  message: string;
  error: string | null;
  results: Record<string, string>;
}

export interface ArchiveFileItem {
  rel_path: string;
  name: string;
  size: number;
  size_h: string;
  mtime: string;
}

export interface OverviewResponse {
  host: {
    hostname: string;
    now: string;
    uptime_human: string;
    load: number[];
    mem_total_h: string;
    mem_used_h: string;
    mem_pct: number;
  };
  host_ip: string;
  mounts: MountUsage[];
  smart_summary: { count: number; all_passed: boolean; max_temp: number | null };
  containers_summary: { total: number; running: number };
  immich: {
    enabled: boolean;
    url?: string;
    port?: number;
    healthy?: boolean;
    assets?: number | null;
    albums?: number | null;
    users?: number | null;
  };
  backup: BackupSummary;
  apps: AppShortcut[];
  alerts?: SystemAlert[];
  unread_notifications?: number;
  hardware?: HardwareProfile;
}

export interface BackupPair {
  key: string;
  src_path: string;
  dst_path: string;
  src: { exists: boolean; bytes: number; human: string; files: number };
  dst: { exists: boolean; bytes: number; human: string; files: number };
  synced: boolean;
}

export interface BackupSummary {
  enabled: boolean;
  backup_root?: string;
  timer?: {
    enabled: boolean;
    active: boolean;
    running_now: boolean;
    next_run: string;
    mode: "5x" | "1x";
    times: string[];
    single_time: string;
    retention_days: number;
  };
  pairs?: BackupPair[];
  custom_watch_dirs?: { name: string; path: string; backup_to_mirror?: boolean; exists: boolean; human: string; files: number }[];
  db_dumps?: { name: string; size_h: string; mtime: string }[];
  sys_tarballs?: { name: string; size_h: string; mtime: string }[];
  deleted_archive?: { category: string; date: string; human: string; files: number }[];
  deleted_total?: { human: string; files: number };
  logs?: string[];
  verify?: { running: boolean; phase: string; ts: number; result: Record<string, unknown> | null; error: string | null };
}

export interface ContainerInfo {
  name: string;
  image: string;
  state: string;
  status: string;
  healthy: boolean;
  ports: string;
  cpu: string;
  mem: string;
  managed: boolean;
}

export interface SystemUnit {
  unit: string;
  active: boolean;
  state: string;
  enabled: boolean;
}

export interface CandidateMount {
  target: string;
  source: string;
  fstype: string;
  size_h: string;
  avail_h: string;
  use_pct: string;
  physical_disks: string[];
}

export interface IsolationReport {
  live_disks: string[];
  backup_disks: string[];
  isolated: boolean;
  overlap: string[];
}

export interface DiskVolume {
  name: string;
  dev_path: string;
  type: string;
  fstype: string | null;
  label: string | null;
  uuid: string | null;
  size: number;
  size_h: string;
  mountpoint: string | null;
  parent_disk: string;
  tran: string;
  is_os: boolean;
  is_swap: boolean;
  is_lvm_pv: boolean;
  is_unmounted: boolean;
  is_windows_fs: boolean;
  is_linux_native: boolean;
  is_usb: boolean;
}

export interface PhysicalDrive {
  name: string;
  dev_path: string;
  model: string;
  size: number;
  size_h: string;
  tran: string;
  hosts_os: boolean;
  is_raw: boolean;
  smart_passed: boolean | null;
  temp_c: number | null;
  volumes: DiskVolume[];
}

export interface DiskTopology {
  drives: PhysicalDrive[];
  volumes: DiskVolume[];
}

export interface PreflightAlert {
  code: string;
  severity: "error" | "warn" | "info" | "ok";
  title_en: string;
  title_fa: string;
  detail_en: string;
  detail_fa: string;
  command_hint: string;
}

export interface ShareLocationOption {
  key: "cloud" | "pc" | "archive";
  base_path: string;
  web_source: string | null;
  web_visible: boolean;
  auto_backed_up: boolean;
  recommended: boolean;
  free_h: string;
  total_h: string;
}

export interface SambaShareItem {
  name: string;
  path: string;
  description: string;
  unc: string;
  exists: boolean;
  free_h: string;
  total_h: string;
  pct: number;
  read_only: boolean;
  guest_ok: boolean;
  valid_users: string[];
  in_smb_conf: boolean;
  web_visible?: boolean;
  web_source?: string | null;
  auto_backed_up?: boolean;
}

export interface SambaUserItem {
  username: string;
  uid: number | null;
  is_primary_linux_user: boolean;
  allowed_shares: { name: string; read_only: boolean }[];
}

export interface ImmichUserItem {
  name: string;
  email: string;
  is_admin: boolean;
}

