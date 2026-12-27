import { FileText, Trash2, Upload } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, type Proof, type RecordKind } from "./api";
import { Field } from "./ui";

const LONGEST = 2200; // pixels, enough to read the small print

/** Phone photos are often larger than the server takes, so they are made smaller here first. */
export async function smaller(file: File): Promise<Blob> {
  if (!file.type.startsWith("image/") || file.size < 1_500_000 || !window.createImageBitmap) return file;
  try {
    const picture = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, LONGEST / Math.max(picture.width, picture.height));
    const canvas = Object.assign(document.createElement("canvas"), { width: Math.round(picture.width * scale), height: Math.round(picture.height * scale) });
    canvas.getContext("2d")!.drawImage(picture, 0, 0, canvas.width, canvas.height);
    return (await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.85))) ?? file;
  } catch {
    return file; // the server says what is wrong with it
  }
}

export const sendProof = async (kind: RecordKind, id: number, file: File) => api<Proof>(`/${kind}/${id}/proofs`, "POST", new Blob([await (await smaller(file)).arrayBuffer()]));

/** Sends the photo chosen in a form, if any, once the record itself is saved. Returns what to tell the person if that failed. */
export async function sendChosen(kind: RecordKind, id: number, f: FormData): Promise<string> {
  const file = f.get("proof");
  if (!(file instanceof File) || !file.size) return "";
  try { await sendProof(kind, id, file); return ""; } catch (e) { return `Saved, but without the photo: ${(e as Error).message.replace(/\.$/, "")}. Add it under Approvals.`; }
}

export const ProofField = ({ label }: { label: string }) => <Field label={label} hint="JPEG, PNG, WebP or PDF. Needed for approval" wide><input name="proof" type="file" accept="image/jpeg,image/png,image/webp,application/pdf" /></Field>;

export const WaitingTag = () => <Link className="tag waiting" to="/approvals">Waiting for approval</Link>;

export default function Proofs({ kind, id, name, paper, list, onChange }: { kind: RecordKind; id: number; name: string; paper: string; list: Proof[]; onChange: () => unknown }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = async (work: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try { await work(); } catch (e) { setError((e as Error).message); }
    await onChange();
    setBusy(false);
  };
  return (
    <div className="proofs">
      {list.map((p) => <figure key={p.id}>
        <a href={`/api/proofs/${p.id}`} target="_blank" rel="noreferrer">{p.mime === "application/pdf" ? <span className="pdf"><FileText size={28} aria-hidden />Open PDF</span> : <img src={`/api/proofs/${p.id}`} alt={`${paper} of ${name}`} />}</a>
        <button className="icon" disabled={busy} aria-label={`Delete this file of ${name}`} onClick={() => run(() => api(`/proofs/${p.id}`, "DELETE"))}><Trash2 size={16} /></button>
      </figure>)}
      <label className="button upload"><Upload size={16} aria-hidden />{busy ? "One moment…" : list.length ? "Add another" : `Add a photo of the ${paper}`}
        <input className="sr" type="file" disabled={busy} accept="image/jpeg,image/png,image/webp,application/pdf" aria-label={`Photo or PDF of the ${paper} of ${name}`} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) run(() => sendProof(kind, id, f)); }} />
      </label>
      {error && <p className="notice bad" role="alert">{error}</p>}
    </div>
  );
}
