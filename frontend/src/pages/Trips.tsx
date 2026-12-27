import { Download, Pause, Play } from "lucide-react";
import { useEffect, useState } from "react";
import { CircleMarker, Polyline, Tooltip } from "react-leaflet";
import { useSearchParams } from "react-router-dom";
import { api, useApi, type DriverStats, type Trip, type TripDetail, type Vehicle } from "../api";
import { between, clock, dateTime, duration, km, today } from "../format";
import { BaseMap, FitOnce } from "../Map";
import { Load, Page, Score, useEverything } from "../ui";

const PAGE = 100;

export default function Trips() {
  const [params, setParams] = useSearchParams();
  const [range, setRange] = useState({ start: today(-6), end: today() });
  const [vehicle, setVehicle] = useState("");
  const [driver, setDriver] = useState("");
  const { data: vehicles } = useApi<Vehicle[]>("/vehicles?include_retired=true");
  const { data: drivers } = useApi<DriverStats[]>("/drivers");
  const query = `start=${range.start}&end=${range.end}${vehicle && `&vehicle_id=${vehicle}`}${driver && `&driver_id=${driver}`}`;
  const { data, stale, error } = useApi<Trip[]>(`/trips?${query}&limit=${PAGE}`);
  const [more, setMore] = useState<{ query: string; trips: Trip[]; done: boolean; error?: string }>({ query, trips: [], done: false });
  const extra = more.query === query ? more : { query, trips: [], done: false, error: undefined };
  const trips = [...(data ?? stale ?? []), ...extra.trips];
  const chosen = Number(params.get("trip")) || null;
  const loadMore = () => api<Trip[]>(`/trips?${query}&limit=${PAGE}&offset=${trips.length}`).then(
    (t) => setMore({ query, trips: [...extra.trips, ...t], done: t.length < PAGE }),
    (e) => setMore({ ...extra, error: e.message }),
  );
  const setDate = (k: "start" | "end") => (e: React.ChangeEvent<HTMLInputElement>) => e.target.value && setRange({ ...range, [k]: e.target.value });

  return (
    <Page title="Trips" actions={<a className="button" href={`/api/trips.csv?${query}`} download><Download size={16} aria-hidden />Export CSV</a>}>
      <div className="filter-row">
        <label>From <input type="date" value={range.start} max={range.end} onChange={setDate("start")} /></label>
        <label>To <input type="date" value={range.end} min={range.start} onChange={setDate("end")} /></label>
        <select aria-label="Vehicle" value={vehicle} onChange={(e) => setVehicle(e.target.value)}><option value="">All vehicles</option>{vehicles?.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select>
        <select aria-label="Driver" value={driver} onChange={(e) => setDriver(e.target.value)}><option value="">All drivers</option>{drivers?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
      </div>
      <div className="split">
        <Load error={error} ready={!!(data ?? stale)}>
          <div className={`table scroll ${data ? "" : "fade"}`}>
            <table>
              <thead><tr><th>Started</th><th>Vehicle</th><th className="n">Distance</th><th className="n">Time</th><th>Score</th></tr></thead>
              <tbody>{trips.map((t) => (
                <tr key={t.id} className={t.id === chosen ? "on" : ""}>
                  <td><button className="link" aria-pressed={t.id === chosen} onClick={() => setParams({ trip: String(t.id) }, { replace: true })}>{dateTime(t.started_at)}</button></td>
                  <td>{t.vehicle_name}<small>{t.driver_name ?? "No driver"}</small></td><td className="n">{km(t.distance_km, 1)}</td><td className="n">{duration(between(t.started_at, t.ended_at))}</td>
                  <td>{t.ended_at ? <Score value={t.score} /> : <span className="tag">On the road</span>}</td>
                </tr>
              ))}</tbody>
            </table>
            {!trips.length && <p className="muted pad">No trips in this period.</p>}
            {extra.error && <p className="notice bad" role="alert">{extra.error}</p>}
            {data?.length === PAGE && !extra.done && <button className="more" onClick={loadMore}>Show more</button>}
          </div>
        </Load>
        {chosen ? <Replay key={chosen} id={chosen} /> : <div className="card empty">Choose a trip to see its route and replay it.</div>}
      </div>
    </Page>
  );
}

function Replay({ id }: { id: number }) {
  const everything = useEverything();
  const { data: trip, error } = useApi<TripDetail>(`/trips/${id}`);
  const [at, setAt] = useState(0);
  const [playing, setPlaying] = useState(false);
  const points = trip?.points ?? [];
  const last = Math.max(points.length - 1, 0);
  useEffect(() => {
    if (!playing) return;
    const timer = setInterval(() => setAt((i) => Math.min(i + 1, last)), 150);
    return () => clearInterval(timer);
  }, [playing, last]);
  useEffect(() => { if (at >= last) setPlaying(false); }, [at, last]);
  const line = points.map((p): [number, number] => [p.lat, p.lng]);
  const now = points[at];
  return (
    <section className="card flush replay" aria-label="Trip replay">
      <Load error={error} ready={!!trip}>{trip && <>
        {now ? <>
          <BaseMap className="map medium">
            <FitOnce points={line} id={id} />
            <Polyline positions={line} pathOptions={{ color: "#257de0", weight: 5, opacity: 0.45 }} />
            <Polyline positions={line.slice(0, at + 1)} pathOptions={{ color: "#1757ac", weight: 5 }} />
            <CircleMarker center={line[0]} radius={7} pathOptions={{ color: "#fff", weight: 2, fillColor: "#0aac23", fillOpacity: 1 }}><Tooltip>Start</Tooltip></CircleMarker>
            <CircleMarker center={line[last]} radius={7} pathOptions={{ color: "#fff", weight: 2, fillColor: "#191919", fillOpacity: 1 }}><Tooltip>{trip.ended_at ? "End" : "Latest position"}</Tooltip></CircleMarker>
            <CircleMarker center={line[at]} radius={9} pathOptions={{ color: "#fff", weight: 3, fillColor: "#1757ac", fillOpacity: 1 }} />
          </BaseMap>
          <div className="player">
            <button className="icon primary" aria-label={playing ? "Pause" : "Play"} onClick={() => { if (at >= last) setAt(0); setPlaying(!playing); }}>{playing ? <Pause size={18} /> : <Play size={18} />}</button>
            <input type="range" aria-label="Position in trip" min={0} max={last} value={at} onChange={(e) => { setPlaying(false); setAt(Number(e.target.value)); }} />
            <span>{clock(now.ts)}, {Math.round(now.speed_kmh)} km/h</span>
          </div>
        </> : <p className="muted pad">The route of this trip is no longer stored.</p>}
        <dl className="facts pad">
          <div><dt>Vehicle</dt><dd>{trip.vehicle_name}</dd></div><div><dt>Driver</dt><dd>{trip.driver_name ?? "None"}</dd></div>
          <div><dt>Top speed</dt><dd>{Math.round(trip.max_speed_kmh)} km/h</dd></div><div><dt>Idling</dt><dd>{duration(trip.idle_seconds)}</dd></div>
          <div><dt>Harsh braking</dt><dd>{trip.harsh_brakes}</dd></div><div><dt>Harsh acceleration</dt><dd>{trip.harsh_accels}</dd></div>
          <div><dt>Speeding</dt><dd>{trip.speeding_events}</dd></div>{everything && <div><dt>Fuel or charge used</dt><dd>{trip.energy_used_pct.toFixed(1)}%</dd></div>}
        </dl>
      </>}</Load>
    </section>
  );
}
