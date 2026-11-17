import type { ReactNode } from "react";

export function StatCard({
  title,
  value,
  meta,
  badge,
}: {
  title: string;
  value: string;
  meta: string;
  badge?: ReactNode;
}) {
  return (
    <article className="card">
      <div className="card-header">
        <span className="stat-meta">{title}</span>
        {badge}
      </div>
      <div className="stat-val num"><span className="ltr">{value}</span></div>
      <div className="stat-meta num"><span className="ltr">{meta}</span></div>
    </article>
  );
}
