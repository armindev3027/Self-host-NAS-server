import { Cpu, FolderOpen, HardDrive, Images, KeyRound, Link2, ShieldCheck, Users } from "lucide-react";

type SquircleKind = "files" | "immich" | "samba" | "backup" | "os" | "link" | "lock";

const GRADS: Record<SquircleKind, string> = {
  files: "var(--grad-files)",
  immich: "var(--grad-immich)",
  samba: "var(--grad-samba)",
  backup: "var(--grad-backup)",
  os: "var(--grad-os)",
  link: "var(--grad-os)",
  lock: "var(--grad-os)",
};

export function SquircleIcon({ kind, size = 19 }: { kind: SquircleKind; size?: number }) {
  const Icon =
    kind === "immich"
      ? Images
      : kind === "files"
        ? FolderOpen
        : kind === "samba"
          ? Users
          : kind === "backup"
            ? ShieldCheck
            : kind === "os"
              ? Cpu
              : kind === "link"
                ? Link2
                : kind === "lock"
                  ? KeyRound
                  : HardDrive;

  return (
    <span className="squircle" style={{ background: GRADS[kind] }} aria-hidden="true">
      <Icon size={size} strokeWidth={2} />
    </span>
  );
}
