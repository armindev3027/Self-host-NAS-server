export type Lang = "en" | "fa";
export type ThemeMode = "system" | "dark" | "light";
export type PageKey = "overview" | "storage" | "services" | "backups" | "shares" | "settings";

export interface AuthState {
  initialized: boolean;
  authenticated: boolean;
  username: string;
  wizard_completed: boolean;
  app_name: string;
  default_language: Lang;
  default_theme: ThemeMode;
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
  passed: boolean;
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
  custom_watch_dirs?: { name: string; path: string; exists: boolean; human: string; files: number }[];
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
