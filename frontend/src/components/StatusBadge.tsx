import { AlertTriangle, CheckCircle2, MinusCircle } from "lucide-react";
import type { ReactNode } from "react";

export function StatusBadge({
  kind,
  label,
}: {
  kind: "ok" | "warn" | "danger" | "neutral";
  label: ReactNode;
}) {
  const Icon =
    kind === "ok" ? CheckCircle2 : kind === "warn" || kind === "danger" ? AlertTriangle : MinusCircle;
  return (
    <span className={`badge badge-${kind}`}>
      <Icon size={13} aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
