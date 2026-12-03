import { AlertCircle, ChevronDown, type LucideIcon } from "lucide-react";
import { lazy, Suspense, type ReactNode } from "react";
import { useI18n } from "../i18n";

const Glass = lazy(() => import("glisse").then(module => ({ default: module.Glass })));

export function ManagementHeader({ title, description, icon: Icon, actions }: {
  title: string;
  description?: ReactNode;
  icon: LucideIcon;
  actions?: ReactNode;
}) {
  const content = <>
    <div className="management-heading">
      <span className="hero-symbol" aria-hidden="true"><Icon size={22} /></span>
      <div>
        <h1 className="page-title">{title}</h1>
        {description && <p className="page-sub">{description}</p>}
      </div>
    </div>
    {actions && <div className="management-actions">{actions}</div>}
  </>;

  return (
    <header className="hero-atmosphere management-header">
      <Suspense fallback={<div className="hero-banner management-header-inner">{content}</div>}>
        <Glass className="hero-banner management-header-inner" variant="regular">{content}</Glass>
      </Suspense>
    </header>
  );
}

export function ManagementSection({ title, icon: Icon, children }: {
  title: string;
  icon: LucideIcon;
  children: ReactNode;
}) {
  return (
    <details className="card management-disclosure">
      <summary>
        <Icon size={18} aria-hidden="true" />
        <span>{title}</span>
        <ChevronDown size={17} aria-hidden="true" className="management-chevron" />
      </summary>
      <div className="management-section-body">{children}</div>
    </details>
  );
}

export function ManagementNotice({ title, message, detail, action, tone = "warn" }: {
  title: string;
  message?: string;
  detail?: string;
  action?: ReactNode;
  tone?: "warn" | "error" | "info";
}) {
  const { lang } = useI18n();
  return (
    <div className={`alert-item alert-${tone} management-notice`}>
      <div role={tone === "info" ? "status" : "alert"}>
        <strong><AlertCircle size={16} aria-hidden="true" />{title}</strong>
        {message && <p>{message}</p>}
      </div>
      {detail && <details className="technical-detail">
        <summary>{lang === "fa" ? "جزئیات فنی" : "Technical details"}</summary>
        <p dir="auto">{detail}</p>
      </details>}
      {action && <div className="management-actions">{action}</div>}
    </div>
  );
}
