export function ProgressBar({ pct }: { pct: number }) {
  const clamped = Math.max(0, Math.min(100, pct));
  const tone = clamped >= 90 ? "danger" : clamped >= 75 ? "warn" : "";
  return (
    <div className="meter-track" role="progressbar" aria-valuenow={Math.round(clamped)} aria-valuemin={0} aria-valuemax={100}>
      <div className={`meter-fill ${tone}`} style={{ inlineSize: `${Math.max(2, clamped)}%` }} />
    </div>
  );
}
