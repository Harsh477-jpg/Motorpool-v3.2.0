import { Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi, type Document, type Vehicle } from "../api";
import { today } from "../format";
import { Expiry, Field, Form, Load, Modal, number, Page, text, useCanEdit } from "../ui";

export const DOCUMENTS: Record<string, string> = {
  permit: "Permit", puc: "Pollution certificate", fitness: "Fitness certificate", registration: "Registration", road_tax: "Road tax", other: "Other",
};

export default function Documents() {
  const { data, error, reload } = useApi<Document[]>("/documents");
  const vehicles = useApi<Vehicle[]>("/vehicles");
  const [editing, setEditing] = useState<Partial<Document> | null>(null);
  const [removing, setRemoving] = useState<Document | null>(null);
  const [soon, setSoon] = useState(false);
  const canEdit = useCanEdit();
  const list = data?.filter((d) => !soon || d.expires_on <= today(30));
  const save = async (f: FormData) => {
    const body = { vehicle_id: number(f, "vehicle_id"), type: f.get("type"), number: text(f, "number"), expires_on: text(f, "expires_on"), notes: text(f, "notes") };
    await api(editing?.id ? `/documents/${editing.id}` : "/documents", editing?.id ? "PUT" : "POST", body);
    setEditing(null);
    await reload();
  };
  return (
    <Page title="Documents" actions={<>
      <label className="check"><input type="checkbox" checked={soon} onChange={(e) => setSoon(e.target.checked)} /> Only expired or due in 30 days</label>
      {canEdit && !!vehicles.data?.length && <button className="primary" onClick={() => setEditing({})}><Plus size={16} aria-hidden />Add document</button>}
    </>}>
      <p className="muted">An alert is raised 30 days before a document expires, and again once it has. Insurance dates are kept on each vehicle, and licences on each driver.</p>
      <Load error={error ?? vehicles.error} ready={!!list}>
        <div className="table"><table>
          <thead><tr><th>Vehicle</th><th>Document</th><th>Number</th><th>Valid until</th>{canEdit && <th><span className="sr">Change</span></th>}</tr></thead>
          <tbody>{list?.map((d) => (
            <tr key={d.id}><td><Link to={`/vehicles/${d.vehicle_id}`}><b>{d.vehicle_name}</b></Link><small>{d.plate}</small></td><td>{DOCUMENTS[d.type]}{d.notes && <small>{d.notes}</small>}</td><td>{d.number ?? "–"}</td><td><Expiry on={d.expires_on} warn={30} /></td>
              {canEdit && <td className="n"><button className="icon" aria-label={`Edit ${DOCUMENTS[d.type]} of ${d.vehicle_name}`} onClick={() => setEditing(d)}><Pencil size={16} /></button> <button className="icon" aria-label={`Delete ${DOCUMENTS[d.type]} of ${d.vehicle_name}`} onClick={() => setRemoving(d)}><Trash2 size={16} /></button></td>}</tr>
          ))}</tbody>
        </table></div>
        {!list?.length && <p className="muted pad">{data?.length ? "Nothing is due in the next 30 days." : "No documents yet."}</p>}
      </Load>
      {editing && vehicles.data && <Modal title={editing.id ? "Edit document" : "Add document"} onClose={() => setEditing(null)}>
        <Form submit={editing.id ? "Save changes" : "Add document"} onSubmit={save}>
          <Field label="Vehicle"><select name="vehicle_id" defaultValue={editing.vehicle_id}>{vehicles.data.map((v) => <option key={v.id} value={v.id}>{v.name}, {v.plate}</option>)}</select></Field>
          <Field label="Document"><select name="type" defaultValue={editing.type}>{Object.entries(DOCUMENTS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
          <Field label="Number (optional)"><input name="number" maxLength={60} defaultValue={editing.number ?? ""} /></Field>
          <Field label="Valid until"><input name="expires_on" type="date" required defaultValue={editing.expires_on} /></Field>
          <Field label="Notes (optional)" wide><input name="notes" maxLength={255} defaultValue={editing.notes ?? ""} /></Field>
        </Form>
      </Modal>}
      {removing && <Modal title="Delete this document?" onClose={() => setRemoving(null)}>
        <Form submit="Delete" onSubmit={async () => { await api(`/documents/${removing.id}`, "DELETE"); setRemoving(null); await reload(); }}><p className="wide">{DOCUMENTS[removing.type]} of {removing.vehicle_name}. If it was renewed, edit its date instead.</p></Form>
      </Modal>}
    </Page>
  );
}
