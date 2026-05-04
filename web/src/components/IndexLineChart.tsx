type Bar = { date: string; close: number; volume?: number };

type Props = {
  bars: Bar[];
  height?: number;
  showVolume?: boolean;
  positive?: boolean;
};

const LINE_COLOR_UP = "#CC2222";
const LINE_COLOR_DOWN = "#1A55C8";
const GRID = "#F0F1F3";
const AXIS = "#9CA3AF";

function fmtTick(v: number): string {
  if (Math.abs(v) >= 10000) return `${(v / 1000).toFixed(0)}K`;
  if (Math.abs(v) >= 1000) return v.toFixed(0);
  return v.toFixed(2);
}

function yearMonthLabel(date: string): string {
  // "2026-04-17" → "26/4"
  const [y, m] = date.split("-");
  return `${y.slice(2)}/${parseInt(m, 10)}`;
}

export default function IndexLineChart({ bars, height = 320, showVolume = true, positive = true }: Props) {
  if (!bars || bars.length < 2) {
    return <div className="text-[11px] text-text-muted text-center py-12">データなし</div>;
  }

  // Compute dimensions
  const W = 800;
  const H = height;
  const volH = showVolume ? 60 : 0;
  const chartH = H - volH - 30;  // reserve 30 for bottom axis labels
  const pad = { top: 10, right: 60, bottom: 30 + volH, left: 10 };
  const cw = W - pad.left - pad.right;
  const ch = chartH - pad.top;

  const closes = bars.map(b => b.close);
  const min = Math.min(...closes);
  const max = Math.max(...closes);
  const range = max - min || 1;
  const yPad = range * 0.08;
  const yMin = min - yPad;
  const yMax = max + yPad;
  const yRange = yMax - yMin;

  const n = bars.length;
  const x = (i: number) => pad.left + (i / (n - 1)) * cw;
  const y = (v: number) => pad.top + (1 - (v - yMin) / yRange) * ch;

  const linePts = bars.map((b, i) => `${x(i).toFixed(1)},${y(b.close).toFixed(1)}`).join(" ");
  const fillPath = `M${x(0).toFixed(1)},${(pad.top + ch).toFixed(1)} L${linePts.replace(/ /g, " L")} L${x(n - 1).toFixed(1)},${(pad.top + ch).toFixed(1)} Z`;

  // Y-axis gridlines at 5 levels
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map(f => yMin + yRange * f);

  // X-axis date labels — pick ~6 evenly spaced dates
  const labelCount = 6;
  const labelIndices = Array.from({ length: labelCount }, (_, i) =>
    Math.round((i / (labelCount - 1)) * (n - 1))
  );

  // Volume bars
  const volMax = showVolume ? Math.max(...bars.map(b => b.volume || 0)) || 1 : 0;
  const volY = (v: number) => (H - 30) - (v / volMax) * (volH - 5);

  const color = positive ? LINE_COLOR_UP : LINE_COLOR_DOWN;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" style={{ maxHeight: H + 10 }}>
      {/* Y grid */}
      {yTicks.map((v, i) => (
        <g key={i}>
          <line
            x1={pad.left}
            y1={y(v)}
            x2={W - pad.right}
            y2={y(v)}
            stroke={GRID}
            strokeWidth={0.5}
            strokeDasharray={i === 0 || i === yTicks.length - 1 ? "" : "2 2"}
          />
          <text
            x={W - pad.right + 4}
            y={y(v) + 3}
            fontSize={9}
            fill={AXIS}
            fontFamily="JetBrains Mono, monospace"
          >
            {fmtTick(v)}
          </text>
        </g>
      ))}

      {/* Area fill under line */}
      <path d={fillPath} fill={color} opacity={0.08} />

      {/* Main line */}
      <polyline points={linePts} fill="none" stroke={color} strokeWidth={1.5} />

      {/* Latest-point dot */}
      <circle cx={x(n - 1)} cy={y(bars[n - 1].close)} r={3} fill={color} />

      {/* Volume bars */}
      {showVolume && bars.map((b, i) => {
        const v = b.volume || 0;
        if (v <= 0) return null;
        const h = (H - 30) - volY(v);
        const barW = Math.max(0.5, cw / n * 0.8);
        return (
          <rect
            key={i}
            x={x(i) - barW / 2}
            y={volY(v)}
            width={barW}
            height={Math.max(0.5, h)}
            fill={AXIS}
            opacity={0.35}
          />
        );
      })}

      {/* Volume axis line */}
      {showVolume && (
        <line
          x1={pad.left}
          y1={H - 30}
          x2={W - pad.right}
          y2={H - 30}
          stroke={AXIS}
          strokeWidth={0.5}
          opacity={0.3}
        />
      )}

      {/* X-axis labels */}
      {labelIndices.map(i => (
        <text
          key={i}
          x={x(i)}
          y={H - 8}
          textAnchor="middle"
          fontSize={9}
          fill={AXIS}
          fontFamily="JetBrains Mono, monospace"
        >
          {yearMonthLabel(bars[i].date)}
        </text>
      ))}
    </svg>
  );
}
