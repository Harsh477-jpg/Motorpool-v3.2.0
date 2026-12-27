import { useState } from "react";
import { api, type ImportResult } from "./api";
import { Modal } from "./ui";

const WORDS = { vehicles: "vehicles", drivers: "drivers", fuel: "fuel bills", users: "people" };

/** Checks the file as soon as it is chosen, and only offers to save once every row is good. */
export default function ImportFile({ kind, onClose, onDone }: { kind: keyof typeof WORDS; onClose: () => void; onDone: () => unknown }) {
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const send = async (f: File, save: boolean) => {
    setBusy(true);
    setError("");
    try {
      // The contents are read first, so editing the file in Excel meanwhile cannot break the upload.
      const r = await api<ImportResult>(`/import/${kind}?save=${save}`, "POST", new Blob([await f.arrayBuffer()]));
      setResult(r);
      if (r.saved) await onDone();
    } catch (e) {
      setResult(null);
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title={`Import ${WORDS[kind]}`} onClose={onClose}>
      {result?.saved ? <>
        <p className="notice ok" role="status">Added {result.saved} {WORDS[kind]}.</p>
        <div className="form-end"><button className="primary" onClick={onClose}>Done</button></div>
      </> : <>
        <p>Fill in the <a href={`/api/import/${kind}/template.csv`} download>template</a> in Excel, replacing its example row. Then choose the file here, as .xlsx or .csv.</p>
        <input className="file" type="file" accept=".csv,.xlsx" aria-label="File to import" disabled={busy}
          onClick={(e) => { e.currentTarget.value = ""; setFile(null); setResult(null); setError(""); }} // so the same file, once corrected, can be chosen again
          onChange={(e) => { const f = e.target.files?.[0] ?? null; setFile(f); if (f) send(f, false); }} />
        {busy && <p className="muted" role="status">Checking…</p>}
        {error && <p className="notice bad" role="alert">{error}</p>}
        {result && !!result.problems.length && <div role="alert">
          <p className="notice bad">{result.problems.length === 100 ? "100 or more" : result.problems.length} of {result.rows} rows need fixing. Nothing has been saved.</p>
          <ul className="list problems">{result.problems.map((p) => <li key={p.row}><b>Row {p.row}</b><span className="grow">{p.problem}</span></li>)}</ul>
        </div>}
        <div className="form-end">
          {result && !result.problems.length && <span className="muted">All {result.rows} rows look good.</span>}
          <button onClick={onClose}>Cancel</button>
          <button className="primary" disabled={busy || !result || !!result.problems.length} onClick={() => file && send(file, true)}>Import</button>
        </div>
      </>}
    </Modal>
  );
}
