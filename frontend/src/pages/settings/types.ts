import type { AccentColor, Lang, ThemeMode } from "../../api/types";

export interface SettingsPayload {
  app: { name: string; language: Lang; theme: ThemeMode; accent?: AccentColor; trusted_networks?: string[] };
  storage: {
    backup_path?: string;
    disk_warn_pct?: number;
    temp_warn_c?: number;
    custom_watch_dirs: { name: string; path: string; backup_to_mirror?: boolean }[];
  };
  modules: {
    immich: { enabled: boolean; port: number; ml_enabled?: boolean; memory_limit_mb?: number };
    filebrowser: {
      enabled: boolean;
      base_path: string;
      backend_port: number;
      webdav_source: string;
      hide_system_dirs?: boolean;
    };
    samba: { enabled: boolean; shares: { name: string; path: string; description: string }[] };
    mirror_backup: { enabled: boolean; include_pc_data: boolean };
    caddy_https?: boolean;
  };
  notifications?: {
    telegram_bot_token: string;
    telegram_chat_id: string;
    telegram_bot_enabled?: boolean;
    telegram_proxy_url?: string;
    webhook_url: string;
    notify_on_backup_fail: boolean;
    notify_on_backup_success?: boolean;
    notify_on_health_warn: boolean;
    notify_on_security?: boolean;
    daily_summary_enabled?: boolean;
    daily_summary_time?: string;
  };
  custom_apps: { name: string; url: string; description: string; icon: string; proxy_path?: string }[];
}

export interface NetworkInfoPayload {
  hostname: string;
  mdns_host: string;
  mdns_url: string;
  ip: string;
  interface: string;
  gateway: string;
  cidr: string;
  netplan_yaml: string;
}

export type SettingsTab = "general" | "modules" | "notifications" | "admins";

export interface NotificationsForm {
  telegram_bot_token: string;
  telegram_chat_id: string;
  telegram_bot_enabled: boolean;
  telegram_proxy_url: string;
  webhook_url: string;
  notify_on_backup_fail: boolean;
  notify_on_backup_success: boolean;
  notify_on_health_warn: boolean;
  notify_on_security: boolean;
  daily_summary_enabled: boolean;
  daily_summary_time: string;
}

/** Determine whether runtime service stacks need reconciliation on settings save. */
export function hasModuleRuntimeChanges(
  prev: SettingsPayload["modules"],
  next: SettingsPayload["modules"],
): boolean {
  return (
    prev.immich.enabled !== next.immich.enabled ||
    Number(prev.immich.port) !== Number(next.immich.port) ||
    (prev.immich.ml_enabled ?? true) !== (next.immich.ml_enabled ?? true) ||
    Number(prev.immich.memory_limit_mb ?? 0) !== Number(next.immich.memory_limit_mb ?? 0) ||
    prev.filebrowser.enabled !== next.filebrowser.enabled ||
    prev.filebrowser.base_path.trim() !== next.filebrowser.base_path.trim() ||
    Number(prev.filebrowser.backend_port) !== Number(next.filebrowser.backend_port) ||
    prev.filebrowser.webdav_source.trim() !== next.filebrowser.webdav_source.trim() ||
    (prev.filebrowser.hide_system_dirs ?? true) !== (next.filebrowser.hide_system_dirs ?? true) ||
    prev.samba.enabled !== next.samba.enabled ||
    JSON.stringify(prev.samba.shares ?? []) !== JSON.stringify(next.samba.shares ?? []) ||
    prev.mirror_backup.enabled !== next.mirror_backup.enabled ||
    prev.mirror_backup.include_pc_data !== next.mirror_backup.include_pc_data ||
    (prev.caddy_https ?? false) !== (next.caddy_https ?? false)
  );
}
