import { ChevronDown, SlidersHorizontal } from "lucide-react";
import type { ReactNode } from "react";
import { useI18n } from "../i18n";

export function ProDisclosure({
  title,
  defaultOpen = false,
  children,
}: {
  title?: string;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const { t } = useI18n();
  return (
    <details className="pro-disclosure" open={defaultOpen || undefined}>
      <summary className="pro-disclosure-summary">
        <span style={{ display: "inline-flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
          <SlidersHorizontal size={14} aria-hidden="true" style={{ color: "var(--accent)", flexShrink: 0 }} />
          <span>{title ?? t.common.advancedOptions}</span>
          <span className="badge badge-os" style={{ fontSize: "0.66rem", padding: "0.08rem 0.42rem" }}>
            {t.common.advancedBadge}
          </span>
        </span>
        <ChevronDown size={16} aria-hidden="true" className="pro-disclosure-chevron" />
      </summary>
      <div style={{ display: "flex", flexDirection: "column", gap: "0.85rem", paddingBlockStart: "0.45rem" }}>
        {children}
      </div>
    </details>
  );
}
