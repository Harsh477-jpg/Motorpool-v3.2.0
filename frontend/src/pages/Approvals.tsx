import { Check } from "lucide-react";
import { useState } from "react";
import { api, useApi, type Branch, type PendingRecord, type Role } from "../api";
import { ago } from "../format";
import Proofs from "../Proofs";
import { Field, Form, Load, Modal, number, Page, useEverything, useUser } from "../ui";

type Person = { id: number; name: string; email: string; created_at: string };
const KINDS = { vehicle: "Vehicle", driver: "Driver", fuel: "Fuel bill" };
const CHECK = {
  vehicle: <>Compare with the certificate, and look the plate up under vehicle details at <a href="https://parivahan.gov.in" target="_blank" rel="noreferrer">parivahan.gov.in</a>.</>,
  driver: <>Compare with the licence and the person, and look it up under licence details at <a href="https://parivahan.gov.in" target="_blank" rel="noreferrer">parivahan.gov.in</a>.</>,
  fuel: <>Compare every figure with the bill.</>,
};

/** Nothing counts until a second person has compared it with the paper. */
export default function Approvals() {
  const me = useUser(), everything = useEverything();
  const { data, error, reload } = useApi<{ people: Person[]; records: PendingRecord[] }>("/approvals", 20000);
  const { data: branches } = useApi<Branch[]>("/branches");
  const [letting, setLetting] = useState<Person | null>(null);
  const [failed, setFailed] = useState("");
  const run = async (work: () => Promise<unknown>) => {
    setFailed("");
    try { await work(); } catch (e) { setFailed((e as Error).message); }
    await reload();
  };
  const nothing = data && !data.people.length && !data.records.length;
  return (
    <Page title="Approvals">
      <p className="muted">{everything ? "Vehicles are not tracked, drivers cannot be given a vehicle and fuel bills are left out of reports" : "Vehicles are not tracked and drivers cannot be given a vehicle"} until someone has compared them with the paper.</p>
      {failed && <p className="notice bad spaced" role="alert">{failed}</p>}
      <Load error={error} ready={!!data}>
        {nothing && <p className="card empty">Nothing is waiting.</p>}
        {!!data?.people.length && <section className="card slim approvals-people"><h2>People who signed up</h2><ul className="list">{data.people.map((p) => (
          <li key={p.id}><span className="grow"><b>{p.name}</b><small className="block">{p.email}, confirmed. Signed up {ago(p.created_at)}</small></span><button onClick={() => run(() => api(`/users/${p.id}`, "DELETE"))} aria-label={`Refuse ${p.name}`}>Refuse</button><button className="primary" onClick={() => setLetting(p)} aria-label={`Give ${p.name} access`}>Give access…</button></li>
        ))}</ul></section>}
        <div className="approvals">{data?.records.map((r) => <Card key={`${r.kind}${r.id}`} r={r} admin={me.role === "admin"} onChange={reload} onApprove={() => run(() => api(`/approvals/${r.kind}/${r.id}`, "POST", { seen: r.seen }))} />)}</div>
      </Load>
      {letting && <Modal title={`Give ${letting.name} access`} onClose={() => setLetting(null)}>
        <Form submit="Give access" onSubmit={async (f) => { await api(`/users/${letting.id}/approve`, "POST", { role: f.get("role") as Role, branch_id: number(f, "branch_id") }); setLetting(null); await reload(); }}>
          <p className="wide">Only do this if you know the person behind <b>{letting.email}</b>.</p>
          <Field label="Role"><select name="role" defaultValue="viewer"><option value="viewer">Viewer, can only look</option><option value="manager">Manager, can edit and control</option><option value="admin">Administrator</option></select></Field>
          {!!branches?.length && <Field label="Sees"><select name="branch_id"><option value="">Whole fleet</option>{branches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>}
        </Form>
      </Modal>}
    </Page>
  );
}

function Card({ r, admin, onChange, onApprove }: { r: PendingRecord; admin: boolean; onChange: () => unknown; onApprove: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const blocked = r.own && !admin;
  return (
    <section className="card" aria-label={`${KINDS[r.kind]} ${r.name}`}>
      <div className="row-between"><h2>{r.name}</h2><span className="tag">{KINDS[r.kind]}</span></div>
      <dl className="facts">{r.facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      <Proofs kind={r.kind} id={r.id} name={r.name} paper={r.paper} list={r.proofs} onChange={onChange} />
      {r.missing.length ? <p className="notice warn">Still needed: {r.missing.join(", ")}.</p> : <p className="muted small">{CHECK[r.kind]}</p>}
      <div className="form-end"><span className="muted small grow">{r.entered_by ? `Entered by ${r.entered_by}` : "Entered before approvals existed"}{blocked && ". Someone else must approve it"}</span>
        <button className="primary" disabled={busy || blocked || !!r.missing.length} aria-label={`Approve ${r.name}`} onClick={async () => { setBusy(true); await onApprove(); setBusy(false); }}><Check size={16} aria-hidden />It matches, approve</button></div>
    </section>
  );
}
