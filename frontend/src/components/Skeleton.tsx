/** Accessible shimmer skeleton loaders (static fallback when reduced motion is preferred). */

export function PageSkeleton({ cards = 4, rows = 3 }: { cards?: number; rows?: number }) {
  return (
    <div className="skeleton-stage" aria-busy="true" aria-live="polite">
      <div className="hero-banner skeleton-hero">
        <div style={{ display: "flex", flexDirection: "column", gap: "0.55rem", flex: 1, minWidth: 0 }}>
          <div className="skeleton skeleton-title" style={{ inlineSize: "42%" }} />
          <div className="skeleton skeleton-text" style={{ inlineSize: "68%" }} />
        </div>
        <div className="skeleton" style={{ inlineSize: "120px", blockSize: "34px", borderRadius: "var(--radius-sm)" }} />
      </div>

      {cards > 0 && (
        <div className="card-grid">
          {Array.from({ length: cards }).map((_, i) => (
            <div key={i} className="card">
              <div className="card-header">
                <div className="skeleton skeleton-text" style={{ inlineSize: "48%" }} />
                <div className="skeleton skeleton-circle" />
              </div>
              <div className="skeleton skeleton-val" />
              <div className="skeleton skeleton-text" style={{ inlineSize: "75%" }} />
            </div>
          ))}
        </div>
      )}

      {rows > 0 && (
        <div className="card">
          <div className="skeleton skeleton-title" style={{ inlineSize: "32%" }} />
          <div style={{ display: "flex", flexDirection: "column", gap: "0.65rem" }}>
            {Array.from({ length: rows }).map((_, i) => (
              <div key={i} className="skeleton skeleton-row" />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
