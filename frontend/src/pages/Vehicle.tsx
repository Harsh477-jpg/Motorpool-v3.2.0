import { Fan, Lock, LockOpen, Megaphone, Pencil, Power, PowerOff, Router, Snowflake } from "lucide-react";
import { QRCodeSVG } from "qrcode.react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, useApi, type Alert, type Command, type Document, type Proof, type Trip, type Vehicle } from "../api";
import { ago, between, dateTime, day, duration, km, title, today } from "../format";
import { BaseMap, FitOnce, Follow, VehicleMarker } from "../Map";
import Proofs from "../Proofs";
import { ActivityChip, Expiry, Field, Form, Load, Modal, number, Page, Score, SeverityIcon, useCanEdit, useEverything, useUser } from "../ui";
import { DOCUMENTS } from "./Documents";
import VehicleForm from "./VehicleForm";

const NAMES: Record<string, string> = {
  lock: "Lock doors", unlock: "Unlock doors", engine_start: "Start engine", engine_stop: "Stop engine", climate_on: "Climate on", climate_off: "Climate off", horn_lights: "Horn and lights",
};
const TRACKER_NAMES: Record<string, string> = { engine_stop: "Block engine", engine_start: "Allow engine" };
const RESULT: Record<string, string> = { queued: "Sending", sent: "Waiting for the vehicle", succeeded: "Done", failed: "Failed", expired: "No answer" };

export default function VehiclePage() {
  const { id } = useParams();
  const { data: v, error, reload } = useApi<Vehicle>(`/vehicles/${id}`, 3000);
  const { data: trips } = useApi<Trip[]>(`/trips?vehicle_id=${id}&start=${today(-30)}&end=${today()}&limit=6`, 30000);
  const { data: alerts } = useApi<Alert[]>(`/alerts?vehicle_id=${id}&open_only=false&limit=6`, 10000);
  const { data: papers } = useApi<Document[]>(`/documents?vehicle_id=${id}`, 60000);
  const [editing, setEditing] = useState(false);
  const [device, setDevice] = useState(false);
  const [odometer, setOdometer] = useState(false);
  const canEdit = useCanEdit(), everything = useEverything();
  const isAdmin = useUser().role === "admin";
  const s = v?.state;
  const electric = v?.fuel_type === "electric";

  return (
    <Page title={v?.name ?? "Vehicle"} actions={v && <>
      {isAdmin && <button onClick={() => setDevice(true)}><Router size={16} aria-hidden />Tracker</button>}
      {canEdit && <button onClick={() => setEditing(true)}><Pencil size={16} aria-hidden />Edit</button>}
    </>}>
      <Load error={error} ready={!!v}>{v && s && <>
        <p className="lead"><ActivityChip value={v.activity} /> {v.make} {v.model}, {v.year} · {v.plate} · {v.driver?.name ?? "No driver"} · Updated {ago(s.last_seen)}</p>
        {!v.approved && v.status !== "retired" && <Waiting v={v} canEdit={canEdit} />}
        <div className="vehicle-grid">
          <section className="card flush">
            {s.lat !== null && s.lng !== null ? (
              <BaseMap className="map small"><FitOnce points={[[s.lat, s.lng]]} id={v.id} /><Follow lat={s.lat} lng={s.lng} /><VehicleMarker v={v} selected label /></BaseMap>
            ) : <p className="muted pad">No position yet. {isAdmin ? "Open Tracker to connect a device." : "The tracker has not reported."}</p>}
          </section>
          {everything && <Controls vehicle={v} onChange={reload} />}
          <section className="card">
            <h2>{everything ? "Condition" : "Details"}</h2>
            <dl className="facts">
              {everything && <div><dt>{electric ? "Battery charge" : "Fuel"}</dt><dd>{s.energy_pct === null ? "–" : <><Meter value={s.energy_pct} low={v.energy_min_pct} />{Math.round(s.energy_pct)}%</>}</dd></div>}
              <div><dt>Odometer</dt><dd>{km(s.odometer_km)}{canEdit && <button className="icon" aria-label="Correct the odometer" title="Correct the odometer" onClick={() => setOdometer(true)}><Pencil size={14} /></button>}</dd></div>
              <div><dt>Engine</dt><dd>{s.ignition ? "On" : "Off"}</dd></div>
              {!everything && <div><dt>Speed limit</dt><dd>{v.speed_limit_kmh} km/h</dd></div>}
              {everything && <><div><dt>{electric ? "Coolant" : "Engine coolant"}</dt><dd>{s.coolant_c === null ? "–" : `${Math.round(s.coolant_c)} °C`}</dd></div>
              <div><dt>{electric ? "12 V battery" : "Starter battery"}</dt><dd>{s.battery_v === null ? "–" : `${s.battery_v.toFixed(1)} V`}</dd></div>
              <div><dt>Fault code</dt><dd>{s.fault_code ? <b className="bad-text">{s.fault_code}</b> : "None"}</dd></div>
              <div><dt>Next service</dt><dd>{v.service_due_in_km > 0 ? `in ${km(v.service_due_in_km)}` : <b className="bad-text">{km(-v.service_due_in_km)} overdue</b>}</dd></div></>}
              <div><dt>Insurance until</dt><dd>{v.insurance_expiry ? day(v.insurance_expiry) : "–"}</dd></div>
            </dl>
          </section>
          {everything && <section className="card">
            <h2>Tyre pressure</h2>
            <div className="tyres">
              <Tyre label="Front left" psi={s.tyre_fl_psi} min={v.tyre_min_psi} /><Tyre label="Front right" psi={s.tyre_fr_psi} min={v.tyre_min_psi} />
              <svg viewBox="0 0 60 120" aria-hidden="true"><rect x="8" y="4" width="44" height="112" rx="16" /><path d="M15 38q15-10 30 0l-3 12H18zM18 88h24l3 10q-15 6-30 0z" /></svg>
              <Tyre label="Rear left" psi={s.tyre_rl_psi} min={v.tyre_min_psi} /><Tyre label="Rear right" psi={s.tyre_rr_psi} min={v.tyre_min_psi} />
            </div>
          </section>}
          <section className="card">
            <h2>Documents</h2>
            {papers?.length ? <ul className="list">{papers.map((d) => <li key={d.id}><b className="grow">{DOCUMENTS[d.type]}</b><span><Expiry on={d.expires_on} warn={30} /></span></li>)}</ul>
              : <p className="muted">{papers ? <>None recorded. <Link to="/documents">Add them under Documents</Link>.</> : "Loading…"}</p>}
          </section>
          <section className="card">
            <h2>Recent trips</h2>
            {trips?.length ? <ul className="list">{trips.map((t) => (
              <li key={t.id}><Link to={`/trips?trip=${t.id}`}><b>{dateTime(t.started_at)}</b></Link><span>{km(t.distance_km, 1)}, {duration(between(t.started_at, t.ended_at))}</span>{t.ended_at ? <Score value={t.score} /> : <span className="tag">On the road</span>}</li>
            ))}</ul> : <p className="muted">{trips ? "No trips in the last 30 days." : "Loading…"}</p>}
          </section>
          <section className="card">
            <h2>Latest alerts</h2>
            {alerts?.length ? <ul className="list">{alerts.map((a) => <li key={a.id}><SeverityIcon value={a.severity} /><span className="grow">{a.message}</span><small>{ago(a.created_at)}</small></li>)}</ul> : <p className="muted">{alerts ? "No alerts." : "Loading…"}</p>}
          </section>
        </div>
        {editing && <VehicleForm vehicle={v} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); reload(); }} />}
        {odometer && <Modal title="Correct the odometer" onClose={() => setOdometer(false)}>
          <Form submit="Save" onSubmit={async (f) => { await api(`/vehicles/${v.id}/odometer`, "PUT", { odometer_km: number(f, "odometer_km"), last_service_km: everything ? number(f, "last_service_km") : null }); setOdometer(false); await reload(); }}>
            <p className="wide">Enter what the dashboard shows. Counting continues from there.</p>
            <Field label="Odometer, km"><input name="odometer_km" type="number" required min={0} max={3000000} step="any" defaultValue={Math.round(s.odometer_km)} /></Field>
            {everything && v.last_service_date === null && <Field label="Last serviced at, km" hint="No service is recorded yet, so the next one is counted from here"><input name="last_service_km" type="number" required min={0} max={3000000} step="any" defaultValue={Math.round(v.last_service_km)} /></Field>}
          </Form>
        </Modal>}
        {device && <Device vehicle={v} onClose={() => setDevice(false)} />}
      </>}</Load>
    </Page>
  );
}

function Waiting({ v, canEdit }: { v: Vehicle; canEdit: boolean }) {
  const { data, error, reload } = useApi<Proof[]>(canEdit ? `/vehicle/${v.id}/proofs` : null);
  return (
    <section className="card waiting-card">
      <h2>Waiting for approval</h2>
      <p>{v.name} is not tracked until someone has compared it with its registration certificate.{canEdit && <> <Link to="/approvals">Open approvals</Link></>}</p>
      {canEdit && <Load error={error} ready={!!data}><Proofs kind="vehicle" id={v.id} name={v.name} paper="registration certificate" list={data ?? []} onChange={reload} /></Load>}
    </section>
  );
}

function Meter({ value, low }: { value: number; low: number }) {
  return <span className="meter" aria-hidden="true"><i className={value < low ? "low" : ""} style={{ width: `${value}%` }} /></span>;
}

function Tyre({ label, psi, min }: { label: string; psi: number | null; min: number }) {
  const low = psi !== null && psi < min;
  return <div className="tyre"><small>{label}</small><b className={low ? "bad-text" : ""}>{psi === null ? "–" : `${Math.round(psi)} psi`}</b>{low && <small className="bad-text">Low</small>}</div>;
}

function Controls({ vehicle: v, onChange }: { vehicle: Vehicle; onChange: () => void }) {
  const { data: commands, reload } = useApi<Command[]>(`/vehicles/${v.id}/commands`, 2000);
  const [temp, setTemp] = useState(22);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState<string | null>(null);
  const canEdit = useCanEdit();
  const pending = commands?.find((c) => c.status === "queued" || c.status === "sent");
  const s = v.state;
  const moving = v.activity === "moving";
  const off = !canEdit || busy || !!pending || v.activity === "offline" || v.status === "retired" || !v.approved;

  const send = async (type: string) => {
    setConfirm(null);
    setBusy(true);
    setError("");
    try {
      await api(`/vehicles/${v.id}/commands`, "POST", { type, ...(type === "climate_on" ? { temp_c: temp } : {}) });
    } catch (e) {
      setError((e as Error).message);
    }
    await reload();
    onChange();
    setBusy(false);
  };
  const why = !canEdit ? "Your account can view but not control vehicles." : !v.approved ? "The vehicle must be approved first." : v.activity === "offline" ? "The vehicle is offline, so it cannot be controlled." : moving ? "Unlocking and the engine are blocked while it is moving." : "";
  const latest = commands?.[0];
  const name = (type: string) => (v.tracker_uid && TRACKER_NAMES[type]) || NAMES[type] || title(type);

  return (
    <section className="card controls">
      <h2>Remote control</h2>
      {v.phone ? <p className="muted">{v.name} is tracked by its driver's phone, which cannot control the vehicle. That needs a tracker with a relay.</p> : v.tracker_uid ? (v.commands.length ? <div className="control-grid">
        <button disabled={off || moving} onClick={() => setConfirm("engine_stop")}><PowerOff aria-hidden />Block engine</button>
        <button disabled={off || moving} onClick={() => setConfirm("engine_start")}><Power aria-hidden />Allow engine</button>
      </div> : <p className="muted">Remote control is not set up for real trackers yet.</p>) : <><div className="control-grid">
        {s.locked ? <button disabled={off || moving} onClick={() => setConfirm("unlock")}><LockOpen aria-hidden />Unlock doors</button> : <button disabled={off} onClick={() => send("lock")}><Lock aria-hidden />Lock doors</button>}
        {s.ignition ? <button disabled={off || moving} onClick={() => setConfirm("engine_stop")}><PowerOff aria-hidden />Stop engine</button> : <button disabled={off} onClick={() => setConfirm("engine_start")}><Power aria-hidden />Start engine</button>}
        {s.climate_on ? <button disabled={off} onClick={() => send("climate_off")}><Fan aria-hidden />Climate off</button> : <button disabled={off} onClick={() => send("climate_on")}><Snowflake aria-hidden />Climate on</button>}
        <button disabled={off} onClick={() => send("horn_lights")}><Megaphone aria-hidden />Horn and lights</button>
      </div>
      <label className="temp">Set climate to <input type="range" min={16} max={30} value={temp} disabled={off || !!s.climate_on} onChange={(e) => setTemp(Number(e.target.value))} /><b>{temp} °C</b></label>
      <p className="muted small">Doors {s.locked === null ? "unknown" : s.locked ? "locked" : "unlocked"}. Cabin {s.climate_temp_c === null ? "temperature unknown" : `${Math.round(s.climate_temp_c)} °C`}.</p></>}
      {!!v.commands.length && <p className="muted small">{v.tracker_uid ? "Blocking needs a relay fitted with the tracker. It stops the engine from being started. " : ""}{why}</p>}
      {error && <p className="notice bad" role="alert">{error}</p>}
      <div aria-live="polite">
        {latest && <p className={`last ${latest.status}`}><b>{name(latest.type)}</b> {RESULT[latest.status]}{latest.detail && latest.status !== "succeeded" ? `: ${latest.detail}` : ""}<small>{latest.user_name ?? "Removed user"}, {ago(latest.created_at)}</small></p>}
      </div>
      {confirm && (
        <Modal title={`${name(confirm)}?`} onClose={() => setConfirm(null)}>
          <p>{v.tracker_uid ? (confirm === "engine_stop" ? `${v.name} will not start again until you allow it. Check first that it is parked safely.` : `${v.name} can be started with its key again.`) : confirm === "engine_start" ? `Make sure ${v.name} is parked somewhere open, and that nobody is working on it.` : confirm === "unlock" ? `Anyone near ${v.name} will be able to open it.` : `The engine of ${v.name} will switch off now.`}</p>
          <div className="form-end"><button onClick={() => setConfirm(null)}>Cancel</button><button className="primary" onClick={() => send(confirm)}>{name(confirm)}</button></div>
        </Modal>
      )}
    </section>
  );
}

function Device({ vehicle: v, onClose }: { vehicle: Vehicle; onClose: () => void }) {
  const { data, error, reload } = useApi<{ device_id: string; device_key: string }>(`/vehicles/${v.id}/device`);
  const [sure, setSure] = useState(false);
  const [copied, setCopied] = useState("");
  const copy = () => navigator.clipboard.writeText(`${location.origin}/track#${data!.device_id}.${data!.device_key}`).then(() => setCopied("Copied."), () => setCopied("Could not copy. Scan the code instead."));
  const [failed, setFailed] = useState("");
  const rotate = () => api(`/vehicles/${v.id}/device/rotate`, "POST").then(() => { setSure(false); return reload(); }, (e) => setFailed(e.message));
  return (
    <Modal title="Tracker connection" onClose={onClose}>
      <Load error={error ?? (failed || undefined)} ready={!!data}>
        {v.tracker_uid && <p className="notice ok">Linked to the tracker with IMEI <b>{v.tracker_uid}</b> through Traccar. The details below are not needed for it.</p>}
        {!v.simulated && !v.tracker_uid && data && <>
          <h3>Use a phone as the tracker</h3>
          <p>The driver scans this with their phone and taps Start trip. No account is needed. On Android, the page also offers an app that keeps recording with the screen off.</p>
          <div className="qr"><QRCodeSVG value={`${location.origin}/track#${data.device_id}.${data.device_key}`} size={184} marginSize={3} title="QR code for the driver's phone" /></div>
          <div className="form-end">{copied && <span className="muted" role="status">{copied}</span>}<button onClick={copy}>Copy link</button></div>
          {location.protocol !== "https:" && <p className="notice bad spaced">Phone browsers need an address that starts with https://. The README shows how to get a free one for testing. The Android app also works on your own Wi-Fi without it.</p>}
          <p className="muted small spaced">Anyone with this link can report positions for {v.name}. Replace the key below to end it.</p>
          <h3>Or a tracker of your own</h3>
        </>}
        <p>{v.simulated ? "This vehicle is simulated. A real tracker would use these details, and so could a phone. Add one of your own vehicles to try it." : "Enter these in the tracker, or in the service that forwards its data."}</p>
        <dl className="keys">
          <dt>Send readings to</dt><dd><code>POST {location.origin}/api/device/telemetry</code></dd>
          <dt>X-Device-Id</dt><dd><code>{data?.device_id}</code></dd>
          <dt>X-Device-Key</dt><dd><code>{data?.device_key}</code></dd>
        </dl>
        <div className="form-end">{sure ? <><span className="muted">The current key stops working at once.</span><button onClick={() => setSure(false)}>Cancel</button><button className="primary" onClick={rotate}>Replace key</button></> : <button onClick={() => setSure(true)}>Replace key…</button>}</div>
      </Load>
    </Modal>
  );
}
