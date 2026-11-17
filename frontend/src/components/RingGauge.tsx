export function RingGauge({
  pct,
  color = "var(--accent)",
  size = 50,
  label,
}: {
  pct: number;
  color?: string;
  size?: number;
  label?: string;
}) {
  const clamped = Math.max(0, Math.min(100, pct));
  const stroke = 4.5;
  const r = (size - stroke) / 2;
  const circ = 2 * Math.PI * r;
  const offset = circ - (clamped / 100) * circ;

  return (
    <div
      style={{ position: "relative", inlineSize: size, blockSize: size, flexShrink: 0, display: "grid", placeItems: "center" }}
      aria-hidden="true"
    >
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} style={{ transform: "rotate(-90deg)" }}>
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke="var(--bg-subtle)"
          strokeWidth={stroke}
        />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={color}
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={circ}
          strokeDashoffset={offset}
          style={{ transition: "stroke-dashoffset 450ms var(--ease-apple)" }}
        />
      </svg>
      {label && (
        <span className="mono" style={{ position: "absolute", fontSize: "0.7rem", fontWeight: 700, color: "var(--text-primary)" }}>
          {label}
        </span>
      )}
    </div>
  );
}
