import type { ReactNode } from "react";

export function StatCard({
  title,
  value,
  meta,
  badge,
  visual,
  progressPct,
  onClick,
}: {
  title: string;
  value: string;
  meta: ReactNode;
  badge?: ReactNode;
  visual?: ReactNode;
  progressPct?: number;
  onClick?: () => void;
}) {
  const body = (
    <>
      <div className="card-header" style={{ inlineSize: "100%" }}>
        <span className="stat-meta" style={{ fontWeight: 600 }}>{title}</span>
        {badge}
      </div>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.75rem", inlineSize: "100%" }}>
        <div style={{ minWidth: 0 }}>
          <div className="stat-val num"><span className="ltr">{value}</span></div>
          <div className="stat-meta num" style={{ marginBlockStart: "0.25rem" }}>{typeof meta === "string" ? <span className="ltr">{meta}</span> : meta}</div>
        </div>
        {visual}
      </div>
      {progressPct != null && (
        <div className="bento-kpi-bar" aria-hidden="true">
          <div className="bento-kpi-fill" style={{ inlineSize: `${Math.max(4, Math.min(100, progressPct))}%` }} />
        </div>
      )}
    </>
  );

  if (onClick) {
    return (
      <button
        type="button"
        className="card bento-card bento-card-btn"
        style={{ justifyContent: "space-between" }}
        onClick={onClick}
      >
        {body}
      </button>
    );
  }

  return (
    <article className="card bento-card" style={{ justifyContent: "space-between" }}>
      {body}
    </article>
  );
}
