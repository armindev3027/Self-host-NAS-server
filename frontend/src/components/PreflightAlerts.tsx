import { AlertTriangle, Check, CheckCircle2, Copy, Info } from "lucide-react";
import { useState } from "react";
import type { PreflightAlert } from "../api/types";
import { useI18n } from "../i18n";
import { copyTextToClipboard } from "../utils/clipboard";

export function PreflightAlerts({ alerts }: { alerts: PreflightAlert[] }) {
  const { lang, t } = useI18n();
  const [copiedCode, setCopiedCode] = useState("");

  if (!alerts.length) return null;

  const copyCmd = (code: string, txt: string) => {
    copyTextToClipboard(txt).then((ok) => {
      if (!ok) return;
      setCopiedCode(code);
      window.setTimeout(() => setCopiedCode(""), 1800);
    });
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.55rem" }} role="region" aria-label="Storage diagnostics">
      <span className="visually-hidden" role="status" aria-live="polite">{copiedCode ? t.common.copied : ""}</span>
      {alerts.map((a) => {
        const title = lang === "fa" ? a.title_fa : a.title_en;
        const detail = lang === "fa" ? a.detail_fa : a.detail_en;
        const Icon = a.severity === "ok" ? CheckCircle2 : a.severity === "info" ? Info : AlertTriangle;
        const toneColor =
          a.severity === "ok"
            ? "var(--ok)"
            : a.severity === "info"
              ? "var(--info)"
              : a.severity === "warn"
                ? "var(--warn)"
                : "var(--danger)";

        return (
          <div key={a.code + a.command_hint} className={`alert-item alert-${a.severity}`}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.45rem", fontWeight: 600, fontSize: "0.86rem", color: toneColor }}>
              <Icon size={16} aria-hidden="true" />
              <span>{title}</span>
            </div>
            <p style={{ fontSize: "0.8rem", color: "var(--text-primary)", lineHeight: 1.55 }}>{detail}</p>
            {a.command_hint && (
              <div className="unc-chip" style={{ marginBlockStart: "0.15rem" }}>
                <code className="unc-code">{a.command_hint}</code>
                <button type="button" className="btn btn-sm" onClick={() => copyCmd(a.code, a.command_hint)}>
                  {copiedCode === a.code ? <Check size={13} /> : <Copy size={13} />}
                  <span>{copiedCode === a.code ? t.common.copied : t.common.copy}</span>
                </button>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
