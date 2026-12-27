import { useState } from "react";
import { Link } from "react-router-dom";
import { useApi, type Report } from "../api";
import { DayBars } from "../charts";
import { duration, km, num, today } from "../format";
import { Load, Page } from "../ui";

export default function Reports() {
  const [days, setDays] = useState(14);
  const { data, stale, error } = useApi<Report>(`/reports?start=${today(1 - days)}&end=${today()}`);
  const r = data ?? stale;
  const sum = (k: "distance_km" | "trips" | "idle_seconds" | "driving_seconds") => r?.vehicles.reduce((a, v) => a + v[k], 0) ?? 0;
  const engine = sum("idle_seconds") + sum("driving_seconds");
  return (
    <Page title="Reports">
      <div className="filter-row"><select aria-label="Period" value={days} onChange={(e) => setDays(Number(e.target.value))}><option value={7}>Last 7 days</option><option value={14}>Last 14 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option></select></div>
      <Load error={error} ready={!!r}>{r && <div className={data ? "" : "fade"}>
        <dl className="tiles">
          <div><dt>Distance</dt><dd>{km(sum("distance_km"))}</dd></div><div><dt>Trips</dt><dd>{num(sum("trips"))}</dd></div>
          <div><dt>Time spent idling</dt><dd>{engine ? `${Math.round((sum("idle_seconds") / engine) * 100)}%` : "–"}</dd></div><div><dt>Maintenance cost</dt><dd>₹{num(r.maintenance_cost)}</dd></div><div><dt>Fuel cost</dt><dd>₹{num(r.fuel_cost)}</dd></div>
        </dl>
        <section className="card"><h2>Distance per day, km</h2><DayBars days={r.days} /></section>
        <h2>By vehicle</h2>
        <div className="table"><table>
          <thead><tr><th>Vehicle</th><th className="n">Distance</th><th className="n">Trips</th><th className="n">Driving</th><th className="n">Idling</th><th className="n">Speeding</th><th className="n">Harsh events</th><th className="n">Fuel (₹)</th></tr></thead>
          <tbody>{r.vehicles.map((v) => (
            <tr key={v.vehicle_id}><td><Link to={`/vehicles/${v.vehicle_id}`}><b>{v.name}</b></Link><small>{v.plate}</small></td><td className="n">{km(v.distance_km)}</td><td className="n">{v.trips}</td><td className="n">{duration(v.driving_seconds)}</td><td className="n">{duration(v.idle_seconds)}</td><td className="n">{v.speeding_events}</td><td className="n">{v.harsh_events}</td><td className="n">{v.fuel_cost ? num(v.fuel_cost) : "–"}</td></tr>
          ))}</tbody>
        </table></div>
        {!r.vehicles.length && <p className="muted pad">No trips in this period.</p>}
      </div>}</Load>
    </Page>
  );
}
