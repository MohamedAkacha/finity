import { useState } from "react";
import { arcPath, barLayout, donutArcs, percent } from "../charts";
import { t } from "../i18n";

export function BarChart({ data, height = 180 }: { data: { label: string; value: number; title: string }[]; height?: number }) {
  const width = 640;
  const pad = { top: 10, bottom: 24, left: 28 };
  const plotH = height - pad.top - pad.bottom;
  const plotW = width - pad.left;
  const { bars, max } = barLayout(data.map((d) => d.value), plotW, plotH, 8);
  const [hover, setHover] = useState<number | null>(null);
  const ticks = [0, max / 2, max];
  return (
    <div className="chart">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={t("Documents importés par jour")}>
        {ticks.map((tick) => {
          const y = pad.top + plotH - (tick / max) * plotH;
          return (
            <g key={tick}>
              <line x1={pad.left} x2={width} y1={y} y2={y} className="grid-line" />
              <text x={pad.left - 6} y={y + 4} className="axis-label" textAnchor="end">
                {Number.isInteger(tick) ? tick : tick.toFixed(1)}
              </text>
            </g>
          );
        })}
        {bars.map((b, i) => (
          <g key={i} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <rect x={pad.left + b.x} y={pad.top} width={b.width} height={plotH} fill="transparent" />
            <rect
              x={pad.left + b.x}
              y={pad.top + b.y}
              width={b.width}
              height={Math.max(b.height, data[i].value > 0 ? 2 : 0)}
              rx={4}
              className={`bar ${hover === i ? "hover" : ""}`}
            />
            {(i % 2 === 0 || data.length <= 8) && (
              <text x={pad.left + b.x + b.width / 2} y={height - 6} className="axis-label" textAnchor="middle">
                {data[i].label}
              </text>
            )}
          </g>
        ))}
      </svg>
      {hover !== null && (
        <div className="chart-tip">
          <strong>{data[hover].value}</strong> {t("document(s)")} · {data[hover].title}
        </div>
      )}
    </div>
  );
}

export function Donut({
  items,
  size = 150,
  centerLabel,
}: {
  items: { label: string; value: number; color: string }[];
  size?: number;
  centerLabel?: string;
}) {
  const total = items.reduce((s, i) => s + i.value, 0);
  const arcs = donutArcs(items.map((i) => i.value));
  const r = size / 2;
  return (
    <div className="donut">
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={t("Répartition")}>
        {total === 0 && <circle cx={r} cy={r} r={r - 10} fill="none" stroke="var(--line)" strokeWidth={18} />}
        {arcs.map((a, i) => (
          <path key={i} d={arcPath(r, r, r - 2, r - 22, a)} fill={items[i].color} />
        ))}
        <text x={r} y={r - 2} textAnchor="middle" className="donut-total">
          {total}
        </text>
        <text x={r} y={r + 16} textAnchor="middle" className="donut-caption">
          {centerLabel}
        </text>
      </svg>
      <ul className="legend">
        {items.map((i) => (
          <li key={i.label}>
            <span className="swatch" style={{ background: i.color }} />
            <span className="legend-label">{i.label}</span>
            <span className="legend-value">
              {i.value} <span className="muted">({percent(i.value, total)}%)</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
