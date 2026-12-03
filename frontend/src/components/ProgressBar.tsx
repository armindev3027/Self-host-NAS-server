export function ProgressBar({ pct, label }: { pct: number; label: string }) {
  const clamped = Math.max(0, Math.min(100, pct));
  const tone = clamped >= 90 ? "danger" : clamped >= 75 ? "warn" : "";
  return (
    <div className="meter-track" role="meter" aria-label={label} aria-valuenow={clamped} aria-valuemin={0} aria-valuemax={100}>
      <div className={`meter-fill ${tone}`} style={{ inlineSize: `${clamped}%` }} />
    </div>
  );
}
