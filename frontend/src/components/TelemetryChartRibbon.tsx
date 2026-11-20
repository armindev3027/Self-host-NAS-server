import { Activity, ArrowDownUp, Cpu, Thermometer } from "lucide-react";
import { useId, useMemo, useState, type PointerEvent as ReactPointerEvent } from "react";
import type { TelemetrySample } from "../api/types";
import { useI18n } from "../i18n";

type ChartTab = "cpu" | "net" | "temp";
type WindowMins = 15 | 30 | 60;

interface Coord {
  x: number;
  y: number;
}

function toCoords(values: number[], maxVal: number, w: number, h: number, padX: number, padY: number): Coord[] {
  const usableW = w - padX * 2;
  const usableH = h - padY * 2;
  return values.map((v, idx) => {
    const x = values.length <= 1 ? padX + usableW : padX + (idx / (values.length - 1)) * usableW;
    const clamped = Math.max(0, Math.min(maxVal, v));
    const y = padY + usableH - (clamped / (maxVal || 1)) * usableH;
    return { x, y };
  });
}

/** Smooth Catmull-Rom to cubic Bezier SVG path with overshoot clamped cleanly inside plot bounds. */
function buildSmoothPath(pts: Coord[], h: number, padY: number): { line: string; area: string } {
  if (pts.length === 0) return { line: "", area: "" };
  const minY = padY;
  const maxY = h - padY;
  const clampY = (y: number) => Math.max(minY, Math.min(maxY, y));

  let d = `M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[i - 1] ?? pts[i];
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const p3 = pts[i + 2] ?? p2;

    const cp1x = p1.x + (p2.x - p0.x) / 6;
    const cp1y = clampY(p1.y + (p2.y - p0.y) / 6);
    const cp2x = p2.x - (p3.x - p1.x) / 6;
    const cp2y = clampY(p2.y - (p3.y - p1.y) / 6);

    d += ` C ${cp1x.toFixed(1)} ${cp1y.toFixed(1)}, ${cp2x.toFixed(1)} ${cp2y.toFixed(1)}, ${p2.x.toFixed(1)} ${p2.y.toFixed(1)}`;
  }

  const baseY = maxY.toFixed(1);
  const area = `${d} L ${pts[pts.length - 1].x.toFixed(1)} ${baseY} L ${pts[0].x.toFixed(1)} ${baseY} Z`;
  return { line: d, area };
}

export function TelemetryChartRibbon({
  history,
  fallbackSample,
}: {
  history?: TelemetrySample[];
  fallbackSample: TelemetrySample;
}) {
  const { lang } = useI18n();
  const [tab, setTab] = useState<ChartTab>("cpu");
  const [windowMins, setWindowMins] = useState<WindowMins>(60);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const gradPrimary = useId();
  const gradSecondary = useId();

  const rawFiltered = useMemo(() => {
    const base = history && history.length > 0 ? history : [fallbackSample];
    if (base.length <= 1) return base;
    const latestTs = base[base.length - 1].ts;
    const cutoff = latestTs - windowMins * 60;
    const slice = base.filter((p) => p.ts >= cutoff);
    return slice.length > 0 ? slice : base.slice(-2);
  }, [history, fallbackSample, windowMins]);

  const series = rawFiltered.length === 1 ? [rawFiltered[0], rawFiltered[0]] : rawFiltered;

  const w = 760;
  const h = 176;
  const padX = 12;
  const padY = 14;

  const cpuVals = series.map((p) => p.cpu_pct);
  const memVals = series.map((p) => p.mem_pct);
  const rxVals = series.map((p) => p.net_rx_kbps);
  const txVals = series.map((p) => p.net_tx_kbps);
  const tempVals = series.map((p) => p.temp_c ?? 0);

  const maxNet = Math.max(100, ...rxVals, ...txVals) * 1.15;
  const maxTemp = 85;

  const cur = series[series.length - 1];
  const avg = (arr: number[]) => (arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : 0);

  const cfg =
    tab === "cpu"
      ? {
          vals1: cpuVals,
          vals2: memVals,
          max: 100,
          unit: "%",
          color1: "var(--accent)",
          color2: "var(--ok)",
          name1: lang === "fa" ? "پردازنده (CPU)" : "CPU",
          name2: lang === "fa" ? "رم (RAM)" : "RAM",
          ticks: ["100%", "50%", "0%"],
          curText: `${cur.cpu_pct.toFixed(1)}% · RAM ${cur.mem_pct.toFixed(1)}%`,
          avgText: `${avg(cpuVals).toFixed(1)}% · RAM ${avg(memVals).toFixed(1)}%`,
          minText: `${Math.min(...cpuVals).toFixed(1)}%`,
          maxText: `${Math.max(...cpuVals).toFixed(1)}% · RAM ${Math.max(...memVals).toFixed(0)}%`,
        }
      : tab === "net"
        ? {
            vals1: rxVals,
            vals2: txVals,
            max: maxNet,
            unit: " KB/s",
            color1: "var(--accent)",
            color2: "#8b5cf6",
            name1: lang === "fa" ? "دریافت (RX)" : "Download",
            name2: lang === "fa" ? "ارسال (TX)" : "Upload",
            ticks: [`${Math.round(maxNet)} KB/s`, `${Math.round(maxNet / 2)} KB/s`, "0"],
            curText: `↓ ${cur.net_rx_kbps.toFixed(1)} · ↑ ${cur.net_tx_kbps.toFixed(1)} KB/s`,
            avgText: `↓ ${avg(rxVals).toFixed(1)} KB/s`,
            minText: `${Math.min(...rxVals).toFixed(1)} KB/s`,
            maxText: `${Math.max(...rxVals, ...txVals).toFixed(1)} KB/s`,
          }
        : {
            vals1: tempVals,
            vals2: null,
            max: maxTemp,
            unit: "°C",
            color1: "var(--warn)",
            color2: "var(--warn)",
            name1: lang === "fa" ? "دمای سیستم" : "Thermal",
            name2: "",
            ticks: ["85°C", "45°C", "0°C"],
            curText: cur.temp_c != null ? `${cur.temp_c}°C` : "—",
            avgText: tempVals.some((x) => x > 0) ? `${avg(tempVals).toFixed(1)}°C` : "—",
            minText: tempVals.some((x) => x > 0) ? `${Math.min(...tempVals)}°C` : "—",
            maxText: tempVals.some((x) => x > 0) ? `${Math.max(...tempVals)}°C` : "—",
          };

  const pts1 = useMemo(() => toCoords(cfg.vals1, cfg.max, w, h, padX, padY), [cfg.vals1, cfg.max]);
  const pts2 = useMemo(
    () => (cfg.vals2 ? toCoords(cfg.vals2, cfg.max, w, h, padX, padY) : null),
    [cfg.vals2, cfg.max],
  );
  const path1 = useMemo(() => buildSmoothPath(pts1, h, padY), [pts1]);
  const path2 = useMemo(() => (pts2 ? buildSmoothPath(pts2, h, padY) : null), [pts2]);

  const handlePointerMove = (e: ReactPointerEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    if (rect.width <= 0 || series.length < 2) return;
    const relX = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const idx = Math.round(relX * (series.length - 1));
    setHoverIdx(idx);
  };

  const activeIdx = hoverIdx !== null && series[hoverIdx] ? hoverIdx : null;
  const activePt = activeIdx !== null ? series[activeIdx] : null;
  const activeC1 = activeIdx !== null ? pts1[activeIdx] : pts1[pts1.length - 1];
  const activeC2 = activeIdx !== null && pts2 ? pts2[activeIdx] : pts2?.[pts2.length - 1];

  const firstTime = series[0]?.time ?? "";
  const midTime = series[Math.floor(series.length / 2)]?.time ?? "";
  const lastTime = cur?.time ?? "";

  return (
    <section className="card bento-card telemetry-ribbon" aria-label={lang === "fa" ? "پایش زنده عملکرد سرور" : "Live System Telemetry"}>
      <div className="card-header" style={{ flexWrap: "wrap", gap: "0.75rem" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}>
          <span className="squircle" style={{ background: "var(--accent)", inlineSize: 40, blockSize: 40 }} aria-hidden="true">
            <Activity size={18} />
          </span>
          <div>
            <h2 className="card-title">{lang === "fa" ? "پایش زنده عملکرد سرور" : "Live Performance Telemetry"}</h2>
            <div className="stat-meta">
              {lang === "fa" ? (
                <>
                  <span>ثبت خودکار هر ۳۰ ثانیه · </span>
                  <span className="num">{rawFiltered.length}</span>
                  <span> نمونه</span>
                </>
              ) : (
                `Continuous 30s sampling · ${rawFiltered.length} points`
              )}
            </div>
          </div>
        </div>

        <div className="topbar-group">
          <div className="segmented" role="group" aria-label={lang === "fa" ? "بازه زمانی" : "Time window"}>
            {([15, 30, 60] as WindowMins[]).map((m) => (
              <button key={m} type="button" aria-pressed={windowMins === m} onClick={() => setWindowMins(m)}>
                {lang === "fa" ? (m === 60 ? "۱ ساعت" : `${m} دقیقه`) : m === 60 ? "1h" : `${m}m`}
              </button>
            ))}
          </div>

          <div className="segmented" role="tablist" aria-label={lang === "fa" ? "معیار نمودار" : "Telemetry Metric"}>
            <button type="button" role="tab" aria-pressed={tab === "cpu"} aria-selected={tab === "cpu"} onClick={() => setTab("cpu")}>
              <Cpu size={13} aria-hidden="true" />
              <span>{lang === "fa" ? "پردازنده و رم" : "CPU & RAM"}</span>
            </button>
            <button type="button" role="tab" aria-pressed={tab === "net"} aria-selected={tab === "net"} onClick={() => setTab("net")}>
              <ArrowDownUp size={13} aria-hidden="true" />
              <span>{lang === "fa" ? "شبکه" : "Network"}</span>
            </button>
            <button type="button" role="tab" aria-pressed={tab === "temp"} aria-selected={tab === "temp"} onClick={() => setTab("temp")}>
              <Thermometer size={13} aria-hidden="true" />
              <span>{lang === "fa" ? "دما" : "Thermal"}</span>
            </button>
          </div>
        </div>
      </div>

      {/* Integrated Bento Summary Strip */}
      <div className="telemetry-kpi-row">
        <div className="drive-box" style={{ gap: "0.2rem", padding: "0.65rem 0.8rem" }}>
          <span className="stat-meta" style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem" }}>
            <span className="pulse-dot" style={{ background: cfg.color1 }} aria-hidden="true" />
            <span>{lang === "fa" ? "مقدار فعلی" : "Current"}</span>
          </span>
          <strong className="mono ltr" style={{ fontSize: "0.9rem" }}>{cfg.curText}</strong>
        </div>
        <div className="drive-box" style={{ gap: "0.2rem", padding: "0.65rem 0.8rem" }}>
          <span className="stat-meta">{lang === "fa" ? "میانگین بازه" : "Average"}</span>
          <strong className="mono ltr" style={{ fontSize: "0.9rem" }}>{cfg.avgText}</strong>
        </div>
        <div className="drive-box" style={{ gap: "0.2rem", padding: "0.65rem 0.8rem" }}>
          <span className="stat-meta">{lang === "fa" ? "کمینه" : "Min"}</span>
          <strong className="mono ltr" style={{ fontSize: "0.9rem" }}>{cfg.minText}</strong>
        </div>
        <div className="drive-box" style={{ gap: "0.2rem", padding: "0.65rem 0.8rem" }}>
          <span className="stat-meta">{lang === "fa" ? "اوج (بیشترین)" : "Peak"}</span>
          <strong className="mono ltr" style={{ fontSize: "0.9rem" }}>{cfg.maxText}</strong>
        </div>
      </div>

      {/* Legend & Hovered Inspector Strip (proper RTL/LTR separation) */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
        <div className="topbar-group">
          <span className="badge badge-info">
            <span style={{ inlineSize: 8, blockSize: 8, borderRadius: "50%", background: cfg.color1 }} aria-hidden="true" />
            <span>{cfg.name1}</span>
          </span>
          {cfg.name2 && (
            <span className="badge badge-ok">
              <span style={{ inlineSize: 8, blockSize: 8, borderRadius: "50%", background: cfg.color2 }} aria-hidden="true" />
              <span>{cfg.name2}</span>
            </span>
          )}
        </div>

        <span className="badge badge-neutral mono ltr">
          {activePt
            ? tab === "cpu"
              ? `${activePt.time} · CPU ${activePt.cpu_pct}% · RAM ${activePt.mem_pct}%`
              : tab === "net"
                ? `${activePt.time} · RX ${activePt.net_rx_kbps} KB/s · TX ${activePt.net_tx_kbps} KB/s`
                : `${activePt.time} · ${activePt.temp_c ?? "—"}°C`
            : lang === "fa"
              ? "موس را روی نمودار بکشید"
              : "Hover plot for details"}
        </span>
      </div>

      <div className="telemetry-chart-wrap" dir="ltr">
        <div style={{ display: "grid", gridTemplateColumns: "auto minmax(0, 1fr)", gap: "0.6rem", alignItems: "stretch" }}>
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              justifyContent: "space-between",
              paddingBlock: "0.4rem",
              fontSize: "0.68rem",
              color: "var(--text-muted)",
              textAlign: "right",
            }}
            className="mono num"
          >
            {cfg.ticks.map((tk, i) => (
              <span key={i}>{tk}</span>
            ))}
          </div>
          <svg
            viewBox={`0 0 ${w} ${h}`}
            preserveAspectRatio="none"
            className="telemetry-chart-svg"
            role="img"
            aria-label={lang === "fa" ? "نمودار خطی عملکرد سرور" : "Live server performance chart"}
            onPointerMove={handlePointerMove}
            onPointerLeave={() => setHoverIdx(null)}
          >
            <defs>
              <linearGradient id={gradPrimary} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={cfg.color1} stopOpacity="0.30" />
                <stop offset="100%" stopColor={cfg.color1} stopOpacity="0.01" />
              </linearGradient>
              <linearGradient id={gradSecondary} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={cfg.color2} stopOpacity="0.22" />
                <stop offset="100%" stopColor={cfg.color2} stopOpacity="0.01" />
              </linearGradient>
            </defs>

            {[padY, h / 2, h - padY].map((yPos, idx) => (
              <line
                key={idx}
                x1={padX}
                x2={w - padX}
                y1={yPos}
                y2={yPos}
                stroke="currentColor"
                strokeOpacity="0.11"
                strokeDasharray="4 4"
                strokeWidth="1"
              />
            ))}

            {path2 && (
              <>
                <path d={path2.area} fill={`url(#${gradSecondary})`} />
                <path d={path2.line} fill="none" stroke={cfg.color2} strokeWidth="2.4" strokeLinecap="round" />
              </>
            )}

            <path d={path1.area} fill={`url(#${gradPrimary})`} />
            <path d={path1.line} fill="none" stroke={cfg.color1} strokeWidth="2.8" strokeLinecap="round" />

            {activeIdx !== null && activeC1 && (
              <line
                x1={activeC1.x}
                x2={activeC1.x}
                y1={padY}
                y2={h - padY}
                stroke="currentColor"
                strokeOpacity="0.35"
                strokeDasharray="3 3"
                strokeWidth="1.2"
              />
            )}

            {activeC2 && <circle cx={activeC2.x} cy={activeC2.y} r="4.5" fill={cfg.color2} stroke="var(--bg-surface)" strokeWidth="2" />}
            {activeC1 && <circle cx={activeC1.x} cy={activeC1.y} r="5" fill={cfg.color1} stroke="var(--bg-surface)" strokeWidth="2" />}
          </svg>
        </div>

        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            paddingInlineStart: "2.6rem",
            paddingBlockStart: "0.3rem",
            fontSize: "0.7rem",
            color: "var(--text-muted)",
          }}
          className="mono num"
        >
          <span>{firstTime}</span>
          <span>{midTime !== firstTime ? midTime : ""}</span>
          <span>{lastTime}</span>
        </div>
      </div>
    </section>
  );
}
