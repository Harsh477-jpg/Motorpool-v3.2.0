import { CircleCheck, CircleDashed } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi } from "../api";
import { Load, Modal, Page } from "../ui";

type Item = { key: string; title: string; done: boolean; detail: string; path: string | null };

/** What is ready for real use, worked out from the data itself. */
export default function Setup() {
  const { data, error, reload } = useApi<{ items: Item[]; sample_vehicles: number }>("/setup", 15000);
  const [asking, setAsking] = useState(false);
  const [failed, setFailed] = useState("");
  const remove = async () => {
    setAsking(false);
    setFailed("");
    try { await api("/setup/sample", "DELETE"); } catch (e) { setFailed((e as Error).message); }
    await reload();
  };
  const done = data?.items.filter((i) => i.done).length;
  return (
    <Page title="Ready for real use">
      <Load error={error ?? (failed || undefined)} ready={!!data}>{data && <>
        <p className="muted">{done} of {data.items.length} are ready. This list updates by itself.</p>
        <section className="card slim"><ul className="list setup">{data.items.map((i) => (
          <li key={i.key}>
            {i.done ? <CircleCheck className="good-text" size={20} role="img" aria-label="Ready" /> : <CircleDashed className="muted" size={20} role="img" aria-label="Not ready" />}
            <span className="grow"><b>{i.title}</b><small className="block">{i.detail}</small></span>
            {i.path && !i.done && <Link className="button" to={i.path} aria-label={`Open ${i.title}`}>Open</Link>}
          </li>
        ))}</ul></section>
        {data.sample_vehicles > 0 && <section className="card slim">
          <h2>Sample fleet</h2>
          <div className="row-between"><p className="muted">Remove the {data.sample_vehicles} made-up vehicles when you are ready to add your own. Your own records stay.</p><button onClick={() => setAsking(true)}>Remove…</button></div>
        </section>}
        {asking && <Modal title="Remove the sample fleet?" onClose={() => setAsking(false)}>
          <p>This deletes all {data.sample_vehicles} made-up vehicles with their trips, alerts, documents and bills, and the sample drivers and zones. It cannot be undone.</p>
          <div className="form-end"><button onClick={() => setAsking(false)}>Cancel</button><button className="primary" onClick={remove}>Remove sample fleet</button></div>
        </Modal>}
      </>}</Load>
    </Page>
  );
}
