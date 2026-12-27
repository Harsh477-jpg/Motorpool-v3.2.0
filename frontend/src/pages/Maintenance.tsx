import { Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi, type Maintenance as Item, type Vehicle } from "../api";
import { day, km, num, title, today } from "../format";
import { Field, Form, Load, Modal, number, OdometerField, Page, text, useCanEdit } from "../ui";

export default function Maintenance() {
  const vehicles = useApi<Vehicle[]>("/vehicles");
  const { data, error, reload } = useApi<Item[]>("/maintenance");
  const [adding, setAdding] = useState<number | null>(null); // the vehicle chosen in the form
  const [editing, setEditing] = useState<Item | null>(null);
  const [removing, setRemoving] = useState<Item | null>(null);
  const canEdit = useCanEdit();
  const due = vehicles.data?.filter((v) => v.service_due_in_km <= 1500).sort((a, b) => a.service_due_in_km - b.service_due_in_km);
  const target = vehicles.data?.find((v) => v.id === adding);
  const close = () => { setAdding(null); setEditing(null); };
  const refresh = () => Promise.all([reload(), vehicles.reload()]);
  const save = async (f: FormData) => {
    await api(editing ? `/maintenance/${editing.id}` : "/maintenance", editing ? "PUT" : "POST", {
      vehicle_id: adding, type: f.get("type"), description: text(f, "description"), service_date: text(f, "service_date"), odometer_km: number(f, "odometer_km"), cost: number(f, "cost"), vendor: text(f, "vendor"),
    });
    close();
    await refresh();
  };
  return (
    <Page title="Maintenance" actions={canEdit && !!vehicles.data?.length && <button className="primary" onClick={() => setAdding(vehicles.data![0].id)}><Plus size={16} aria-hidden />Add record</button>}>
      <section className="card">
        <h2>Service coming up</h2>
        <Load error={vehicles.error} ready={!!due}>
          {due?.length ? <ul className="list">{due.map((v) => (
            <li key={v.id}><Link className="grow" to={`/vehicles/${v.id}`}><b>{v.name}</b></Link><span>{v.service_due_in_km > 0 ? `Due in ${km(v.service_due_in_km)}` : <b className="bad-text">Overdue by {km(-v.service_due_in_km)}</b>}</span>{canEdit && <button onClick={() => setAdding(v.id)}>Record service</button>}</li>
          ))}</ul> : <p className="muted">No vehicle is within 1,500 km of its next service.</p>}
        </Load>
      </section>
      <h2>History</h2>
      <Load error={error} ready={!!data}>
        <div className="table"><table>
          <thead><tr><th>Date</th><th>Vehicle</th><th>Work</th><th>Workshop</th><th className="n">Odometer</th><th className="n">Cost (₹)</th>{canEdit && <th><span className="sr">Change</span></th>}</tr></thead>
          <tbody>{data?.map((m) => <tr key={m.id}><td>{day(m.service_date)}</td><td>{m.vehicle_name}</td><td>{title(m.type)}<small>{m.description}</small></td><td>{m.vendor ?? "–"}</td><td className="n">{km(m.odometer_km)}</td><td className="n">{m.cost === null ? "–" : num(m.cost)}</td>
            {canEdit && <td className="n"><button className="icon" aria-label={`Edit ${title(m.type).toLowerCase()} of ${m.vehicle_name}, ${day(m.service_date)}`} onClick={() => { setEditing(m); setAdding(m.vehicle_id); }}><Pencil size={16} /></button> <button className="icon" aria-label={`Delete ${title(m.type).toLowerCase()} of ${m.vehicle_name}, ${day(m.service_date)}`} onClick={() => setRemoving(m)}><Trash2 size={16} /></button></td>}</tr>)}</tbody>
        </table></div>
        {!data?.length && <p className="muted pad">No records yet.</p>}
      </Load>
      {adding !== null && vehicles.data && <Modal title={editing ? "Edit maintenance record" : "Add maintenance record"} onClose={close}>
        <Form submit={editing ? "Save changes" : "Save record"} onSubmit={save}>
          <Field label="Vehicle"><select value={adding!} onChange={(e) => setAdding(Number(e.target.value))}>{editing && !vehicles.data.some((v) => v.id === editing.vehicle_id) && <option value={editing.vehicle_id}>{editing.vehicle_name} (retired)</option>}{vehicles.data.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select></Field>
          <Field label="Type" hint="A periodic service restarts the service counter"><select name="type" defaultValue={editing?.type}><option value="service">Periodic service</option><option value="repair">Repair</option><option value="tyres">Tyres</option><option value="inspection">Inspection</option><option value="other">Other</option></select></Field>
          <Field label="What was done" wide><input name="description" required maxLength={255} defaultValue={editing?.description} /></Field>
          <Field label="Date"><input name="service_date" type="date" required max={today()} defaultValue={editing?.service_date ?? today()} /></Field>
          <OdometerField key={editing ? "edit" : adding} now={target?.state.odometer_km} value={editing?.odometer_km} />
          <Field label="Cost, ₹ (optional)"><input name="cost" type="number" min={0} step="any" defaultValue={editing?.cost ?? ""} /></Field>
          <Field label="Workshop (optional)"><input name="vendor" maxLength={100} defaultValue={editing?.vendor ?? ""} /></Field>
        </Form>
      </Modal>}
      {removing && <Modal title="Delete this record?" onClose={() => setRemoving(null)}>
        <Form submit="Delete" onSubmit={async () => { await api(`/maintenance/${removing.id}`, "DELETE"); setRemoving(null); await refresh(); }}>
          <p className="wide">{removing.description}, for {removing.vehicle_name} on {day(removing.service_date)}.{removing.type === "service" && " Its next service will be counted from the service before it."}</p>
        </Form>
      </Modal>}
    </Page>
  );
}
