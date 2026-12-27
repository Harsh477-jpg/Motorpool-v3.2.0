import { Pencil, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Circle, useMap, useMapEvents } from "react-leaflet";
import { api, useApi, type Zone } from "../api";
import { BaseMap, FitOnce, ZoneCircles } from "../Map";
import { Field, Form, Load, Modal, Page, text, useCanEdit } from "../ui";

type Draft = { id?: number; name: string; lat: number | null; lng: number | null; radius_m: number; alert_on: string };
const WHEN: Record<string, string> = { both: "Alerts on entry and exit", enter: "Alerts on entry", exit: "Alerts on exit", none: "No alerts" };

export default function Zones() {
  const { data: zones, error, reload } = useApi<Zone[]>("/geofences", 10000);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [removing, setRemoving] = useState<Zone | null>(null);
  const [failed, setFailed] = useState("");
  const canEdit = useCanEdit();
  const save = async (f: FormData) => {
    if (!draft || draft.lat === null) throw new Error("Click the map to place the zone first");
    const body = { name: text(f, "name"), lat: draft.lat, lng: draft.lng, radius_m: draft.radius_m, alert_on: f.get("alert_on") };
    await api(draft.id ? `/geofences/${draft.id}` : "/geofences", draft.id ? "PUT" : "POST", body);
    setDraft(null);
    await reload();
  };
  const remove = async (z: Zone) => {
    setRemoving(null);
    setFailed("");
    try { await api(`/geofences/${z.id}`, "DELETE"); } catch (e) { setFailed((e as Error).message); }
    await reload();
  };
  return (
    <Page title="Zones" actions={canEdit && !draft && <button className="primary" onClick={() => setDraft({ name: "", lat: null, lng: null, radius_m: 500, alert_on: "both" })}><Plus size={16} aria-hidden />Add zone</button>}>
      {failed && <p className="notice bad" role="alert">{failed}</p>}
      <div className="split narrow">
        <div>
          {draft ? (
            <section className="card">
              <h2>{draft.id ? "Edit zone" : "New zone"}</h2>
              <p className="muted">{draft.lat === null ? "Click the map to place the centre." : "Click the map again to move it."}</p>
              <Form key={draft.id ?? "new"} submit="Save zone" onSubmit={save}>
                <Field label="Name" wide><input name="name" required maxLength={80} defaultValue={draft.name} /></Field>
                <Field label={`Radius: ${draft.radius_m} m`} wide><input type="range" min={100} max={5000} step={50} value={draft.radius_m} onChange={(e) => setDraft({ ...draft, radius_m: Number(e.target.value) })} /></Field>
                <Field label="Alerts" wide><select name="alert_on" defaultValue={draft.alert_on}>{Object.entries(WHEN).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
              </Form>
              <button className="link" onClick={() => setDraft(null)}>Cancel</button>
            </section>
          ) : (
            <Load error={error} ready={!!zones}>
              {zones?.length ? <ul className="alerts">{zones.map((z) => (
                <li key={z.id}><div className="grow"><b>{z.name}</b><small>{WHEN[z.alert_on]} · {z.vehicles_inside} inside now</small></div>
                  {canEdit && <><button className="icon" aria-label={`Edit ${z.name}`} onClick={() => setDraft(z)}><Pencil size={16} /></button><button className="icon" aria-label={`Delete ${z.name}`} onClick={() => setRemoving(z)}><Trash2 size={16} /></button></>}
                </li>
              ))}</ul> : <p className="card empty">No zones yet. Add one around a depot or a customer site to know when vehicles come and go.</p>}
            </Load>
          )}
        </div>
        <section className="card flush">
          <BaseMap className={`map tall ${draft ? "placing" : ""}`}>
            <FitOnce points={(zones ?? []).map((z) => [z.lat, z.lng])} />
            <ZoneCircles zones={(zones ?? []).filter((z) => z.id !== draft?.id)} />
            {draft && <Placer onPlace={(lat, lng) => setDraft({ ...draft, lat, lng: ((lng + 540) % 360) - 180 })} />}
            {draft?.id && <GoTo lat={draft.lat!} lng={draft.lng!} id={draft.id} />}
            {draft && draft.lat !== null && <Circle center={[draft.lat, draft.lng!]} radius={draft.radius_m} pathOptions={{ color: "#6a4ce2", weight: 3, fillOpacity: 0.2 }} />}
          </BaseMap>
        </section>
      </div>
      {removing && <Modal title={`Delete ${removing.name}?`} onClose={() => setRemoving(null)}><p>Vehicles entering or leaving it will no longer raise alerts. Past alerts stay.</p><div className="form-end"><button onClick={() => setRemoving(null)}>Cancel</button><button className="primary" onClick={() => remove(removing)}>Delete zone</button></div></Modal>}
    </Page>
  );
}

function Placer({ onPlace }: { onPlace: (lat: number, lng: number) => void }) {
  useMapEvents({ click: (e) => onPlace(e.latlng.lat, e.latlng.lng) });
  return null;
}
function GoTo({ lat, lng, id }: { lat: number; lng: number; id: number }) {
  const map = useMap();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { map.panTo([lat, lng]); }, [map, id]);
  return null;
}
