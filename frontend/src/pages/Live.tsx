import { Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useApi, type Activity, type Summary, type Vehicle, type Zone } from "../api";
import { ago, km } from "../format";
import { BaseMap, FitOnce, Follow, VehicleMarker, ZoneCircles } from "../Map";
import { ActivityChip, Load, useEverything } from "../ui";

const STATES: Activity[] = ["moving", "idling", "parked", "offline"];

export default function Live() {
  const everything = useEverything();
  const { data: vehicles, error } = useApi<Vehicle[]>("/vehicles", 3000);
  const { data: summary } = useApi<Summary>("/summary", 10000);
  const { data: zones } = useApi<Zone[]>(everything ? "/geofences" : null);
  const [filter, setFilter] = useState<Activity | null>(null);
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<number | null>(null);
  useEffect(() => { document.title = "Live map · Motorpool"; }, []);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (vehicles ?? []).filter((v) => (!filter || v.activity === filter) && `${v.name} ${v.plate} ${v.make} ${v.model} ${v.driver?.name ?? ""}`.toLowerCase().includes(q));
  }, [vehicles, filter, query]);
  const selected = shown.find((v) => v.id === picked);
  const located = (vehicles ?? []).filter((v) => v.state.lat !== null).map((v): [number, number] => [v.state.lat!, v.state.lng!]);

  return (
    <main className="live">
      <h1 className="sr">Live map</h1>
      <section className="side" aria-label="Vehicles">
        <div className="side-top">
          <label className="search"><Search size={16} aria-hidden /><input type="search" placeholder="Search vehicle, plate or driver" aria-label="Search vehicles" value={query} onChange={(e) => setQuery(e.target.value)} /></label>
          <div className="filters" role="group" aria-label="Filter by status">
            {STATES.map((s) => (
              <button key={s} aria-pressed={filter === s} onClick={() => setFilter(filter === s ? null : s)}>
                <b>{vehicles?.filter((v) => v.activity === s).length ?? "–"}</b>{s}
              </button>
            ))}
          </div>
        </div>
        <div className="side-list">
          <Load error={error} ready={!!vehicles}>
            {shown.map((v) => (
              <button key={v.id} className={`row ${v.id === picked ? "on" : ""}`} aria-pressed={v.id === picked} onClick={() => setPicked(v.id === picked ? null : v.id)}>
                <span className="row-main"><b>{v.name}</b><small>{v.plate} · {v.driver?.name ?? "No driver"}</small></span>
                <span className="row-end"><ActivityChip value={v.activity} /><small>{v.activity === "moving" ? `${Math.round(v.state.speed_kmh)} km/h` : v.activity === "offline" ? ago(v.state.last_seen) : " "}</small></span>
              </button>
            ))}
            {!shown.length && <p className="muted pad">{vehicles?.length ? "No vehicles match." : <>No vehicles yet. <Link to="/vehicles">Add your first one</Link>.</>}</p>}
          </Load>
        </div>
      </section>
      <div className="map-wrap">
        <BaseMap>
          <FitOnce points={located} />
          <ZoneCircles zones={zones ?? []} />
          {shown.map((v) => <VehicleMarker key={v.id} v={v} selected={v.id === picked} label={v.id === picked} onClick={() => setPicked(v.id)} />)}
          {selected && selected.state.lat !== null && <Follow lat={selected.state.lat} lng={selected.state.lng!} />}
        </BaseMap>
        {summary && (
          <dl className="map-stats">
            <div><dt>Driven today</dt><dd>{km(summary.distance_today_km)}</dd></div>
            <div><dt>Trips today</dt><dd>{summary.trips_today}</dd></div>
            <div><dt>Open alerts</dt><dd><Link to="/alerts">{summary.open_alerts}</Link></dd></div>
          </dl>
        )}
        {selected && (
          <aside className="peek" aria-label={selected.name}>
            <div className="peek-head"><div><h2>{selected.name}</h2><small>{selected.make} {selected.model} · {selected.plate}</small></div><ActivityChip value={selected.activity} /></div>
            <dl>
              <div><dt>Speed</dt><dd>{Math.round(selected.state.speed_kmh)} km/h</dd></div>
              {everything && <div><dt>{selected.fuel_type === "electric" ? "Charge" : "Fuel"}</dt><dd>{selected.state.energy_pct === null ? "–" : `${Math.round(selected.state.energy_pct)}%`}</dd></div>}
              <div><dt>Odometer</dt><dd>{km(selected.state.odometer_km)}</dd></div>
            </dl>
            <Link className="button primary" to={`/vehicles/${selected.id}`}>Open vehicle</Link>
          </aside>
        )}
      </div>
    </main>
  );
}
