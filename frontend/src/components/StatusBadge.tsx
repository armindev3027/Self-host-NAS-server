import { AlertTriangle, CheckCircle2, Info, MinusCircle } from "lucide-react";
import type { ReactNode } from "react";

export type BadgeKind = "ok" | "warn" | "danger" | "info" | "os" | "neutral";

export function StatusBadge({
  kind,
  label,
  pulse = false,
}: {
  kind: BadgeKind;
  label: ReactNode;
  pulse?: boolean;
}) {
  const Icon =
    kind === "ok"
      ? CheckCircle2
      : kind === "warn" || kind === "danger"
        ? AlertTriangle
        : kind === "info" || kind === "os"
          ? Info
          : MinusCircle;

  return (
    <span className={`badge badge-${kind}`}>
      {pulse && kind === "ok" ? <span className="pulse-dot" aria-hidden="true" /> : <Icon size={13} aria-hidden="true" />}
      <span>{label}</span>
    </span>
  );
}
