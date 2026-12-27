import { useState } from "react";
import { km, num, shortDay } from "./format";

/** Rounds up to a tidy axis maximum. */
function niceMax(v: number) {
  const p = 10 ** Math.floor(Math.log10(Math.max(v, 1)));
  return [1, 2, 3, 4, 5, 6, 8, 10].map((m) => m * p).find((m) => m >= v)!;
}

export function DayBars({ days }: { days: { date: string; distance_km: number; trips: number }[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 760, H = 220, left = 44, bottom = 24, top = 10;
  const max = niceMax(Math.max(...days.map((d) => d.distance_km)));
  const plot = H - bottom - top;
  const step = (W - left) / days.length;
  const width = Math.min(24, Math.max(2, step - 2));
  const every = Math.ceil(days.length / 8);
  const shown = hover === null ? null : days[hover];
  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="group" aria-label="Distance driven per day, in kilometres" onMouseLeave={() => setHover(null)}>
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={left} x2={W} y1={top + plot * (1 - f)} y2={top + plot * (1 - f)} className={f ? "grid" : "axis"} />
            <text x={left - 8} y={top + plot * (1 - f) + 4} textAnchor="end">{num(max * f)}</text>
          </g>
        ))}
        {days.map((d, i) => {
          const h = (d.distance_km / max) * plot, x = left + step * i + (step - width) / 2, y = top + plot - h, r = Math.min(4, width / 2, h);
          return (
            <g key={d.date}>
              {h > 0 && <path className={hover === i ? "bar on" : "bar"} d={`M${x},${top + plot}V${y + r}q0,${-r} ${r},${-r}H${x + width - r}q${r},0 ${r},${r}V${top + plot}z`} />}
              {i % every === 0 && <text x={left + step * (i + 0.5)} y={H - 6} textAnchor="middle">{shortDay(d.date)}</text>}
              <rect x={left + step * i} y={top} width={step} height={plot} fill="transparent" tabIndex={0} role="img" aria-label={`${shortDay(d.date)}: ${km(d.distance_km)}, ${d.trips} trips`}
                onMouseEnter={() => setHover(i)} onFocus={() => setHover(i)} onBlur={() => setHover(null)} />
            </g>
          );
        })}
      </svg>
      {shown && hover !== null && (
        <div className="tip" style={{ left: `${((left + step * (hover + 0.5)) / W) * 100}%`, transform: `translateX(${hover > days.length / 2 ? "-100%" : "0"})` }}>
          <b>{km(shown.distance_km)}</b><span>{shown.trips} trips, {shortDay(shown.date)}</span>
        </div>
      )}
    </div>
  );
}
