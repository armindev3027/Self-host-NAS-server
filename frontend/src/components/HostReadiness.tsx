import { useState } from "react";
import { apiFetch } from "../api/client";
import { useI18n } from "../i18n";
import { StatusBadge } from "./StatusBadge";
import { ManagementNotice } from "./ManagementLayout";

type Status = "ready" | "installable" | "optional" | "blocked" | "incompatible";

interface ReadinessReport {
  ready: boolean;
  can_install: boolean;
  upgrade_ready: boolean;
  checks: {
    code: string;
    label: string;
    status: Status;
    scope: "base" | "configured" | "feature";
    detail: string;
    version?: string | null;
  }[];
  network_paths: {
    service: "dashboard" | "filebrowser" | "samba" | "immich";
    access: "proxy" | "direct";
    port: number;
  }[];
}

const statusLabels: Record<Status, { fa: string; en: string; kind: "ok" | "warn" | "danger" | "neutral" }> = {
  ready: { fa: "آماده", en: "Ready", kind: "ok" },
  installable: { fa: "قابل آماده‌سازی", en: "Can be provisioned", kind: "warn" },
  optional: { fa: "در دسترس نیست", en: "Unavailable", kind: "neutral" },
  blocked: { fa: "نیازمند بررسی", en: "Needs review", kind: "danger" },
  incompatible: { fa: "ناسازگار", en: "Incompatible", kind: "danger" },
};

const persianLabels: Record<string, string> = {
  apt_sources: "مخازن بسته‌های APT",
  platform: "سیستم‌عامل", architecture: "معماری پردازنده", systemd: "مدیریت سرویس‌ها",
  base_tools: "ابزارهای نصب پایه", staging_space: "فضای آماده‌سازی و بازگشت",
  application_path: "مسیر نصب برنامه", web_build: "ساخت رابط وب",
  smart: "پایش سلامت دیسک", lvm: "مدیریت LVM", discovery: "کشف نام در شبکه",
  disk_tools: "ابزارهای آماده‌سازی دیسک", mirror_rsync: "ابزار بکاپ آینه‌ای",
  configuration: "تنظیمات نصب‌شده", storage_live: "دیسک داده",
  storage_pc_data: "دیسک دادهٔ کامپیوتر", storage_backup: "دیسک بکاپ",
  backup_isolation: "استقلال فیزیکی دیسک بکاپ",
};

export function HostReadiness({ compact = false }: { compact?: boolean }) {
  const { lang } = useI18n();
  const fa = lang === "fa";
  const [report, setReport] = useState<ReadinessReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const inspect = async () => {
    setBusy(true);
    setError("");
    setReport(null);
    try {
      setReport(await apiFetch<ReadinessReport>("/api/services/readiness"));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  };

  const scopeLabels = fa
    ? { base: "نصب پایه", configured: "در تنظیمات فعال", feature: "قابلیت اختیاری" }
    : { base: "Base installation", configured: "Configured feature", feature: "Optional feature" };
  const serviceLabels = { dashboard: fa ? "داشبورد" : "Dashboard", filebrowser: "FileBrowser", samba: "Samba", immich: "Immich" };

  return (
    <section className={compact ? "activity-content" : "card"}>
      <div className="card-header">
        {!compact && <h2 className="card-title">{fa ? "آمادگی نصب و ارتقا" : "Installation and upgrade readiness"}</h2>}
        <button type="button" className="btn" disabled={busy} onClick={() => void inspect()}>
          {busy ? (fa ? "در حال بررسی…" : "Checking…") : (fa ? "بررسی سرور" : "Check server")}
        </button>
      </div>
      {error && <ManagementNotice title={fa ? "آمادگی سرور بررسی نشد" : "Could not check the server"} detail={error} />}
      {report && <>
        <p role="status">
          {report.ready ? (fa ? "وابستگی‌های نصب پایه آماده‌اند." : "Base installation checks passed.")
            : report.can_install ? (fa ? "نصب‌گر می‌تواند اجزای لازم را آماده کند." : "The installer can provision the missing base components.")
              : (fa ? "قبل از نصب، موارد مسدودشدهٔ نصب پایه را بررسی کنید." : "Resolve the blocked base checks before installing.")}
          {" "}
          {report.upgrade_ready ? (fa ? "بررسی اولیهٔ ارتقا نیز گذشت." : "The upgrade preflight also passed.")
            : (fa ? "آمادگی ارتقا هنوز تأیید نشده است." : "Upgrade readiness has not been confirmed.")}
        </p>
        <details className="technical-detail">
        <summary>{fa ? "نتیجهٔ تک‌تک بررسی‌ها" : "All check results"}</summary>
        <ul className="readiness-list">
          {[...report.checks].sort((a, b) => Number(a.status !== "blocked") - Number(b.status !== "blocked")).map(check => {
            const status = statusLabels[check.status];
            const httpError = check.detail.match(/HTTP [45]\d{2}/)?.[0];
            const aptDetail = check.status === "ready" ? "فرادادهٔ امضاشدهٔ مخازن تنظیم‌شده تأیید شد."
              : "دسترسی یا امضای مخازن APT تأیید نشد." + (httpError ? " " + httpError : "");
            return <li key={check.code}>
              <strong>{fa ? persianLabels[check.code] ?? check.label : check.label}</strong>{" · "}<StatusBadge kind={status.kind} label={status[lang]} />
              {" · "}{scopeLabels[check.scope]}
              {check.version && <>{" · "}<span className="mono ltr">{check.version}</span></>}
              {fa && check.code === "apt_sources"
                ? <p className="field-hint">{aptDetail}</p>
                : <p className="field-hint" dir="ltr">{check.detail}</p>}
            </li>;
          })}
        </ul>
        {report.network_paths.length > 0 && <>
          <h3>{fa ? "مسیرهای دسترسی تنظیم‌شده" : "Configured access paths"}</h3>
          <ul>
            {report.network_paths.map(route => <li key={route.service}>
              <strong>{serviceLabels[route.service]}</strong>{" · "}<span className="mono ltr">TCP {route.port}</span>
              {" · "}{route.access === "proxy"
                ? (fa ? "از طریق پروکسی؛ دسترسی تابع تنظیمات Caddy است" : "Proxied; Caddy access policy applies")
                : route.service === "immich"
                  ? (fa ? "مستقیم؛ قانون فایروال NAS آن را به شبکه‌های مورد اعتماد محدود می‌کند" : "Direct; the NAS firewall rule limits it to trusted networks")
                  : (fa ? "مستقیم؛ دسترسی تابع شبکه و فایروال میزبان است" : "Direct; host network and firewall policy apply")}
            </li>)}
          </ul>
        </>}
        </details>
      </>}
    </section>
  );
}
