import { FileUp, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi, type FuelBill, type Vehicle } from "../api";
import { day, km, num, today } from "../format";
import ImportFile from "../ImportFile";
import { ProofField, sendChosen, WaitingTag } from "../Proofs";
import { Field, Form, Load, Modal, number, OdometerField, Page, text, useCanEdit } from "../ui";

export default function Fuel() {
  const [vehicle, setVehicle] = useState("");
  const { data, stale, error, reload } = useApi<FuelBill[]>(`/fuel${vehicle ? `?vehicle_id=${vehicle}` : ""}`);
  const vehicles = useApi<Vehicle[]>("/vehicles");
  const [adding, setAdding] = useState<number | null>(null);
  const [editing, setEditing] = useState<FuelBill | null>(null);
  const [importing, setImporting] = useState(false);
  const [removing, setRemoving] = useState<FuelBill | null>(null);
  const [note, setNote] = useState("");
  const canEdit = useCanEdit();
  const ready = vehicles.data?.filter((v) => v.approved);
  const list = data ?? stale;
  const target = vehicles.data?.find((v) => v.id === adding);
  const unit = !target && editing ? editing.unit : target?.fuel_type === "electric" ? "kWh" : target?.fuel_type === "cng" ? "kg" : "litres";
  const close = () => { setAdding(null); setEditing(null); };
  const save = async (f: FormData) => {
    const saved = await api<FuelBill>(editing ? `/fuel/${editing.id}` : "/fuel", editing ? "PUT" : "POST", {
      vehicle_id: adding, filled_on: text(f, "filled_on"), quantity: number(f, "quantity"), amount: number(f, "amount"), odometer_km: number(f, "odometer_km"),
      full_tank: f.get("full_tank") === "on", station: text(f, "station"), bill_no: text(f, "bill_no"),
    });
    setNote(await sendChosen("fuel", saved.id, f));
    close();
    await reload();
  };
  return (
    <Page title="Fuel" actions={canEdit && !!ready?.length && <><button onClick={() => setImporting(true)}><FileUp size={16} aria-hidden />Import</button><button className="primary" onClick={() => setAdding((ready.some((v) => String(v.id) === vehicle) && Number(vehicle)) || ready[0].id)}><Plus size={16} aria-hidden />Add bill</button></>}>
      <div className="filter-row">
        <select aria-label="Vehicle" value={vehicle} onChange={(e) => setVehicle(e.target.value)}><option value="">All vehicles</option>{vehicles.data?.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select>
        <span className="muted">Economy is the distance between two full tanks, divided by the fuel used. Only approved bills count.</span>
      </div>
      {note && <p className="notice bad" role="alert">{note}</p>}
      {vehicles.data && !ready!.length && canEdit && <p className="muted">Bills can be added once a vehicle has been approved.</p>}
      <Load error={error ?? vehicles.error} ready={!!list}>
        <div className={`table ${data ? "" : "fade"}`}><table>
          <thead><tr><th>Date</th><th>Vehicle</th><th>Station</th><th className="n">Odometer</th><th className="n">Quantity</th><th className="n">Amount (₹)</th><th className="n">Economy</th>{canEdit && <th><span className="sr">Change</span></th>}</tr></thead>
          <tbody>{list?.map((b) => (
            <tr key={b.id}><td>{day(b.filled_on)}{!b.approved && <small><WaitingTag /></small>}</td><td><Link to={`/vehicles/${b.vehicle_id}`}><b>{b.vehicle_name}</b></Link><small>{b.plate}</small></td><td>{b.station ?? "–"}{b.bill_no && <small>Bill {b.bill_no}</small>}</td>
              <td className="n">{km(b.odometer_km)}</td><td className="n">{num(b.quantity, 1)} {b.unit}{!b.full_tank && <small>Part fill</small>}</td><td className="n">{num(b.amount)}</td><td className="n">{b.km_per_unit === null ? "–" : `${num(b.km_per_unit, 1)} km/${b.unit}`}</td>
              {canEdit && <td className="n"><button className="icon" aria-label={`Edit bill of ${b.vehicle_name}, ${day(b.filled_on)}`} onClick={() => { setEditing(b); setAdding(b.vehicle_id); }}><Pencil size={16} /></button> <button className="icon" aria-label={`Delete bill of ${b.vehicle_name}, ${day(b.filled_on)}`} onClick={() => setRemoving(b)}><Trash2 size={16} /></button></td>}</tr>
          ))}</tbody>
        </table></div>
        {!list?.length && <p className="muted pad">No fuel bills yet.</p>}
        {list?.length === 300 && <p className="muted pad">Showing the latest 300. Choose a vehicle to see more of its bills.</p>}
      </Load>
      {importing && <ImportFile kind="fuel" onClose={() => setImporting(false)} onDone={reload} />}
      {adding !== null && vehicles.data && <Modal title={editing ? "Edit fuel bill" : "Add fuel bill"} onClose={close}>
        <Form submit={editing ? "Save changes" : "Save bill"} onSubmit={save}>
          <Field label="Vehicle"><select value={adding!} onChange={(e) => setAdding(Number(e.target.value))}>{editing && !ready!.some((v) => v.id === editing.vehicle_id) && <option value={editing.vehicle_id}>{editing.vehicle_name}, {editing.plate}</option>}{ready!.map((v) => <option key={v.id} value={v.id}>{v.name}, {v.plate}</option>)}</select></Field>
          <Field label="Date"><input name="filled_on" type="date" required max={today()} defaultValue={editing?.filled_on ?? today()} /></Field>
          <Field label={`Quantity, ${unit}`}><input name="quantity" type="number" required min={0.01} max={2000} step="any" defaultValue={editing?.quantity} /></Field>
          <Field label="Amount, ₹"><input name="amount" type="number" required min={1} step="any" defaultValue={editing?.amount} /></Field>
          <OdometerField key={editing ? "edit" : adding} now={target?.state.odometer_km} value={editing?.odometer_km} />
          <Field label="Station"><input name="station" required maxLength={100} defaultValue={editing?.station ?? ""} /></Field>
          <Field label="Bill number"><input name="bill_no" required maxLength={60} defaultValue={editing?.bill_no ?? ""} /></Field>
          <label className="check wide"><input type="checkbox" name="full_tank" defaultChecked={editing?.full_tank ?? true} /> Filled up completely. Economy is worked out from full tanks.</label>
          {!editing?.approved && <ProofField label="Photo of the bill" />}
        </Form>
      </Modal>}
      {removing && <Modal title="Delete this bill?" onClose={() => setRemoving(null)}>
        <Form submit="Delete" onSubmit={async () => { await api(`/fuel/${removing.id}`, "DELETE"); setRemoving(null); await reload(); }}><p className="wide">₹{num(removing.amount)} for {removing.vehicle_name} on {day(removing.filled_on)}.</p></Form>
      </Modal>}
    </Page>
  );
}
