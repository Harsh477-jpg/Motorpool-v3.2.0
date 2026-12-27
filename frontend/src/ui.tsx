import { AlertTriangle, CircleParking, CircleX, Info, Navigation, OctagonAlert, PauseCircle, X } from "lucide-react";
import { createContext, useContext, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useApi, type Activity, type Alert, type Branch, type Config, type User } from "./api";
import { day, km, today } from "./format";

export const UserContext = createContext<User>(null!);
export const ConfigContext = createContext<Config | null>(null);
export const useDemo = () => !!useContext(ConfigContext)?.demo;
/** False in the launch version, which leaves out what a fleet does not need from its first day. */
export const useEverything = () => useContext(ConfigContext)?.all_features ?? true;
export const useUser = () => useContext(UserContext);
export const useCanEdit = () => useUser().role !== "viewer";

const ACTIVITY = { moving: Navigation, idling: PauseCircle, parked: CircleParking, offline: CircleX };
export function ActivityChip({ value }: { value: Activity }) {
  const Icon = ACTIVITY[value];
  return <span className={`chip ${value}`}><Icon size={14} aria-hidden />{value[0].toUpperCase() + value.slice(1)}</span>;
}

const SEVERITY = { info: Info, warning: AlertTriangle, critical: OctagonAlert };
export function SeverityIcon({ value }: { value: Alert["severity"] }) {
  const Icon = SEVERITY[value];
  return <Icon size={18} className={`sev ${value}`} role="img" aria-label={value} />;
}

export function Score({ value }: { value: number | null }) {
  if (value === null) return <span className="muted">–</span>;
  const [cls, word] = value >= 90 ? ["good", "good"] : value >= 75 ? ["fair", "fair"] : ["poor", "poor"];
  return <span className="score"><b>{value}</b> <span className={`score-word ${cls}`}>{word}</span></span>;
}

export function Page({ title, actions, children }: { title: string; actions?: ReactNode; children: ReactNode }) {
  useEffect(() => { document.title = `${title} · Motorpool`; }, [title]);
  return (
    <main className="page">
      <header className="page-head"><h1>{title}</h1><div className="actions">{actions}</div></header>
      {children}
    </main>
  );
}

export function Load({ error, ready, children }: { error?: string; ready: boolean; children: ReactNode }) {
  if (ready) return <>{error && <p className="notice bad" role="alert">{error}. Showing the last known data.</p>}{children}</>;
  return error ? <p className="notice bad" role="alert">{error}</p> : <p className="muted pad" role="status">Loading…</p>;
}

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return (
    <dialog ref={ref} onClose={onClose} aria-label={title}>
      <header><h2>{title}</h2><button type="button" className="icon" aria-label="Close" onClick={() => ref.current?.close()}><X size={18} /></button></header>
      {children}
    </dialog>
  );
}

/** A form that disables itself while saving and shows the server's message if it is refused. */
export function Form({ onSubmit, submit, children }: { onSubmit: (f: FormData) => Promise<unknown>; submit: string; children: ReactNode }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const send = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await onSubmit(new FormData(e.currentTarget));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={send}>
      <div className="fields">{children}</div>
      {error && <p className="notice bad" role="alert">{error}</p>}
      <div className="form-end"><button className="primary" disabled={busy}>{busy ? "Saving…" : submit}</button></div>
    </form>
  );
}

/** Shows a date that matters: red once it has passed or is close. */
export function Expiry({ on, warn }: { on: string; warn: number }) {
  if (on < today()) return <b className="bad-text">Expired {day(on)}</b>;
  return on <= today(warn) ? <b className="bad-text">Expires {day(on)}</b> : <>{day(on)}</>;
}

/** Only appears once there are branches to choose from. A branch manager has just their own, so there is nothing to choose. */
export function BranchField({ value, hint }: { value?: number | null; hint?: string }) {
  const user = useUser();
  const { data, error } = useApi<Branch[]>("/branches");
  // Until the list has loaded, keep sending the current value so that saving cannot clear it.
  if (!data?.length || user.branch_id !== null) return <>{error && <p className="notice bad wide" role="alert">{error}</p>}<input type="hidden" name="branch_id" value={value ?? ""} /></>;
  return <Field label="Branch" hint={hint}><select name="branch_id" defaultValue={value ?? ""}><option value="">No branch</option>{data.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></Field>;
}

export function Field({ label, hint, wide, children }: { label: string; hint?: string; wide?: boolean; children: ReactNode }) {
  return <label className={wide ? "field wide" : "field"}><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}

const RULES: [string, (p: string) => boolean][] = [
  ["12 characters or more", (p) => p.length >= 12], ["a small and a capital letter", (p) => /[a-z]/.test(p) && /[A-Z]/.test(p)], ["a number", (p) => /\d/.test(p)], ["a symbol, such as ! or #", (p) => /[^A-Za-z0-9\s]/.test(p)],
];

/** A new password, with what it still needs. The server checks it again, and refuses ones that are easy to guess. */
export function PasswordField({ label, value, onChange, about = [], name }: { label: string; value?: string; onChange?: (v: string) => void; about?: string[]; name?: string }) {
  const [own, setOwn] = useState("");
  const typed = value ?? own;
  const words = about.flatMap((a) => a.toLowerCase().split(/[^a-z0-9]+/)).filter((w) => w.length >= 4);
  const rules = [...RULES, ["not your name or email", (p: string) => p !== "" && !words.some((w) => p.toLowerCase().includes(w))] as (typeof RULES)[number]];
  return (
    <div className="field wide">
      <Field label={label}><input name={name} type="password" autoComplete="new-password" required maxLength={200} value={typed} onChange={(e) => { setOwn(e.target.value); onChange?.(e.target.value); }} /></Field>
      <ul className="rules" aria-label="The password needs">{rules.map(([text, ok]) => <li key={text} className={ok(typed) ? "ok" : ""}>{ok(typed) ? "✓" : "○"} {text}<span className="sr">{ok(typed) ? ", done" : ", missing"}</span></li>)}</ul>
    </div>
  );
}

/** Points out a reading far from the vehicle's own, because one digit too many moves the next service by years. */
export function OdometerField({ now, value }: { now?: number; value?: number }) {
  const [typed, setTyped] = useState(String(Math.round(value ?? now ?? 0)));
  const far = now !== undefined && typed !== "" && Math.abs(Number(typed) - now) > 2000 && Number(typed) > now;
  return <Field label="Odometer, km" hint={far ? `Please check: the vehicle is at ${km(now)} now` : undefined}><input name="odometer_km" type="number" required min={0} max={3000000} step="any" value={typed} onChange={(e) => setTyped(e.target.value)} /></Field>;
}

/** Reads a form value: blank becomes null, so optional fields clear properly. */
export const text = (f: FormData, k: string) => (String(f.get(k) ?? "").trim() || null);
export const number = (f: FormData, k: string) => { const v = text(f, k); return v === null ? null : Number(v); };
