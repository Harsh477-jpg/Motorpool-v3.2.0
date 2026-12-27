import { FileUp, Pencil, Plus } from "lucide-react";
import { useState } from "react";
import { api, useApi, type DriverStats } from "../api";
import { ago, km } from "../format";
import ImportFile from "../ImportFile";
import { ProofField, sendChosen, WaitingTag } from "../Proofs";
import { BranchField, Expiry, Field, Form, Load, Modal, number, Page, Score, text, useCanEdit } from "../ui";

export default function Drivers() {
  const [days, setDays] = useState(30);
  const { data, stale, error, reload } = useApi<DriverStats[]>(`/drivers?days=${days}`);
  const [editing, setEditing] = useState<Partial<DriverStats> | null>(null);
  const [importing, setImporting] = useState(false);
  const [note, setNote] = useState("");
  const canEdit = useCanEdit();
  const list = data ?? stale;
  const save = async (f: FormData) => {
    const body = { name: text(f, "name"), phone: text(f, "phone"), license_no: text(f, "license_no"), license_expiry: text(f, "license_expiry"), branch_id: number(f, "branch_id"), active: editing?.id ? f.get("active") === "on" : true };
    const saved = await api<{ id: number }>(editing?.id ? `/drivers/${editing.id}` : "/drivers", editing?.id ? "PUT" : "POST", body);
    setNote(await sendChosen("driver", saved.id, f));
    setEditing(null);
    await reload();
  };
  const licence = (d: DriverStats) => {
    if (!d.license_expiry) return <span className="muted">Not set</span>;
    return <Expiry on={d.license_expiry} warn={30} />;
  };
  return (
    <Page title="Drivers" actions={canEdit && <><button onClick={() => setImporting(true)}><FileUp size={16} aria-hidden />Import</button><button className="primary" onClick={() => setEditing({})}><Plus size={16} aria-hidden />Add driver</button></>}>
      <div className="filter-row"><select aria-label="Period" value={days} onChange={(e) => setDays(Number(e.target.value))}><option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option></select>
        <span className="muted">Scores start at 100 and drop for speeding, harsh braking and harsh acceleration per 10 km.</span></div>
      {note && <p className="notice bad" role="alert">{note}</p>}
      <Load error={error} ready={!!list}>
        <div className={`table ${data ? "" : "fade"}`}><table>
          <thead><tr><th>Driver</th><th>Vehicle</th><th>Score</th><th className="n">Trips</th><th className="n">Distance</th><th className="n">Speeding</th><th className="n">Harsh events</th><th>Licence valid until</th>{canEdit && <th><span className="sr">Edit</span></th>}</tr></thead>
          <tbody>{list?.map((d) => (
            <tr key={d.id}>
              <td><b>{d.name}</b> {d.active && !d.approved && <WaitingTag />}<small>{d.active ? d.phone ?? "No phone" : "Inactive"}{d.active && (d.notice_accepted_at ? `. Accepted the notice ${ago(d.notice_accepted_at)}` : ". Notice not accepted yet")}</small></td><td>{d.vehicle ?? <span className="muted">None</span>}</td><td><Score value={d.score} /></td>
              <td className="n">{d.trips}</td><td className="n">{km(d.distance_km)}</td><td className="n">{d.speeding_events}</td><td className="n">{d.harsh_events}</td><td>{licence(d)}</td>
              {canEdit && <td className="n"><button className="icon" aria-label={`Edit ${d.name}`} onClick={() => setEditing(d)}><Pencil size={16} /></button></td>}
            </tr>
          ))}</tbody>
        </table></div>
        {!list?.length && <p className="muted pad">No drivers yet.</p>}
      </Load>
      {importing && <ImportFile kind="drivers" onClose={() => setImporting(false)} onDone={reload} />}
      {editing && <Modal title={editing.id ? `Edit ${editing.name}` : "Add driver"} onClose={() => setEditing(null)}>
        <Form submit={editing.id ? "Save changes" : "Add driver"} onSubmit={save}>
          <Field label="Name"><input name="name" required maxLength={100} defaultValue={editing.name} /></Field>
          <Field label="Phone" hint="Such as +91 98765 43210"><input name="phone" type="tel" maxLength={30} defaultValue={editing.phone ?? ""} /></Field>
          <Field label="Licence number" hint="15 characters, such as KA01 2020 0001234"><input name="license_no" maxLength={40} defaultValue={editing.license_no ?? ""} /></Field>
          <Field label="Licence valid until"><input name="license_expiry" type="date" defaultValue={editing.license_expiry ?? ""} /></Field>
          <BranchField value={editing.branch_id} />
          {!editing.approved && <ProofField label="Photo of the driving licence" />}
          {editing.id && <label className="check wide"><input type="checkbox" name="active" defaultChecked={editing.active} /> Active. Switching this off also takes them off their vehicle.</label>}
        </Form>
      </Modal>}
    </Page>
  );
}
