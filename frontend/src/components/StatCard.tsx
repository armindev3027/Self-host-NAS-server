import type { ReactNode } from "react";

export function StatCard({
  title,
  value,
  meta,
  badge,
  visual,
}: {
  title: string;
  value: string;
  meta: string;
  badge?: ReactNode;
  visual?: ReactNode;
}) {
  return (
    <article className="card" style={{ justifyContent: "space-between" }}>
      <div className="card-header">
        <span className="stat-meta" style={{ fontWeight: 600 }}>{title}</span>
        {badge}
      </div>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.75rem" }}>
        <div>
          <div className="stat-val num"><span className="ltr">{value}</span></div>
          <div className="stat-meta num" style={{ marginBlockStart: "0.25rem" }}><span className="ltr">{meta}</span></div>
        </div>
        {visual}
      </div>
    </article>
  );
}
