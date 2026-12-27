import { ClipboardCheck, History, Pencil, Plus, Trash2, Upload } from "lucide-react";
import { QRCodeSVG } from "qrcode.react";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, useApi, type Branch, type Channel, type Fleet, type Notifications, type User, type WorkingHours } from "../api";
import { inApp } from "../android";
import { ago } from "../format";
import ImportFile from "../ImportFile";
import { needsHomeScreen, pushState, pushSupported, switchOff, switchOn } from "../push";
import { Field, Form, Load, Modal, number, Page, PasswordField, text, useCanEdit, useEverything, useUser } from "../ui";
import VehicleForm from "./VehicleForm";

const ROLES = { admin: "Administrator", manager: "Manager", viewer: "Viewer" };
const CHANNELS: Record<Channel, string> = { push: "Notification", email: "Email", sms: "SMS", whatsapp: "WhatsApp" };
const STATUS: Record<string, string> = { queued: "Waiting to be sent", sent: "Sent", failed: "Could not be sent" };

export default function Settings({ onUser }: { onUser: (u: User) => void }) {
  const me = useUser(), everything = useEverything();
  const [saved, setSaved] = useState(0);
  return (
    <Page title="Settings" actions={me.role === "admin" && <><Link className="button" to="/setup"><ClipboardCheck size={16} aria-hidden />Ready for real use</Link><Link className="button" to="/activity"><History size={16} aria-hidden />Activity</Link></>}>
      <Messages />
      {everything && <Hours />}
      <Sessions />
      <TwoStep me={me} onUser={onUser} />
      <section className="card slim">
        <h2>Change your password</h2>
        {saved > 0 && <p className="notice ok" role="status">Password changed. Anything that was signed in with the old one has been signed out.</p>}
        <Form key={saved} submit="Change password" onSubmit={async (f) => { await api("/me/password", "POST", { current: f.get("current"), new: f.get("new") }); setSaved(saved + 1); }}>
          <Field label="Current password"><input name="current" type="password" autoComplete="current-password" required /></Field>
          <PasswordField label="New password" name="new" about={[me.name, me.email.split("@")[0]]} />
        </Form>
      </section>
      {me.role === "admin" && <><FleetChoices /><People me={me} /><Trackers /></>}
    </Page>
  );
}

function Messages() {
  const { data: n, error, reload } = useApi<Notifications>("/me/notifications");
  const [note, setNote] = useState("");
  const everything = useEverything();
  const ways = (["email", "sms", "whatsapp"] as const).filter((c) => n?.available[c]);
  const byPhone = !!n && (n.available.sms || n.available.whatsapp);
  const save = async (f: FormData) => {
    setNote("");
    const on = (c: "email" | "sms" | "whatsapp") => (n!.available[c] ? f.get(c) === "on" : n![c]);
    await api("/me/notifications", "PUT", { phone: byPhone ? text(f, "phone") : n!.phone, level: f.get("level"), email: on("email"), sms: on("sms"), whatsapp: on("whatsapp") });
    await reload();
    setNote("Saved.");
  };
  const test = async () => {
    try { await api("/me/notifications/test", "POST"); setNote("A test message is on its way."); window.setTimeout(reload, 8000); } catch (e) { setNote((e as Error).message); }
  };
  return (
    <section className="card slim">
      <h2>Alerts sent to you</h2>
      <Load error={error} ready={!!n}>{n && <>
        <ThisDevice />
        <Form submit="Save" onSubmit={save}>
          <Field label="Send me"><select name="level" defaultValue={!everything && n.level === "info" ? "warning" : n.level}><option value="critical">Critical alerts only</option><option value="warning">Critical alerts and warnings</option>{everything && <option value="info">Everything, including zones</option>}</select></Field>
          {byPhone && <Field label="Phone, with country code" hint="Needed for SMS and WhatsApp"><input name="phone" type="tel" maxLength={30} placeholder="+91 98765 43210" defaultValue={n.phone ?? ""} /></Field>}
          {!!ways.length && <div className="wide checks">{ways.map((c) => <label key={c} className="check"><input type="checkbox" name={c} defaultChecked={n[c]} /> {CHANNELS[c]}</label>)}</div>}
        </Form>
        <div className="form-end">{note && <span className="muted" role="status">{note}</span>}<button onClick={test}>Send a test message</button></div>
        {!!n.recent.length && <><h3>Latest messages to you</h3><ul className="list">{n.recent.map((m) => <li key={m.id}><span className="grow">{m.subject}<small className="block">{CHANNELS[m.channel]}, {ago(m.created_at)}{m.error && `. ${m.error}`}</small></span><span className={m.status === "failed" ? "bad-text" : "muted"}>{STATUS[m.status]}</span></li>)}</ul></>}
      </>}</Load>
    </section>
  );
}

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function Hours() {
  const me = useUser(), editor = useCanEdit();
  const canEdit = editor && me.branch_id === null; // every branch shares them
  const { data: h, error, reload } = useApi<WorkingHours>(canEdit ? "/working-hours" : null);
  const [note, setNote] = useState("");
  if (!canEdit) return null;
  const save = async (f: FormData) => {
    setNote("");
    await api("/working-hours", "PUT", { enabled: f.get("enabled") === "on", days: f.getAll("days").map(Number), start: f.get("start"), end: f.get("end") });
    await reload();
    setNote("Saved.");
  };
  return (
    <section className="card slim">
      <h2>Working hours</h2>
      <Load error={error} ready={!!h}>{h && <Form submit="Save" onSubmit={save}>
        <label className="check wide"><input type="checkbox" name="enabled" defaultChecked={h.enabled} /> Alert when a vehicle is driven outside these hours</label>
        <Field label="From"><input name="start" type="time" required defaultValue={h.start.slice(0, 5)} /></Field>
        <Field label="Until" hint="An earlier time than the start means the next day"><input name="end" type="time" required defaultValue={h.end.slice(0, 5)} /></Field>
        <div className="wide checks" role="group" aria-label="Working days">{DAYS.map((d, i) => <label key={d} className="check"><input type="checkbox" name="days" value={i} defaultChecked={h.days.includes(i)} /> {d}</label>)}</div>
        <p className="wide muted small">For the whole fleet. A vehicle with other hours can be left out on its own edit form. {note && <b role="status">{note}</b>}</p>
      </Form>}</Load>
    </section>
  );
}

function ThisDevice() {
  const [state, setState] = useState<{ on: boolean; key: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = () => pushState().then(setState, (e) => setError(e.message));
  useEffect(() => { if (pushSupported()) load(); }, []);
  const flip = async () => {
    setBusy(true);
    setError("");
    try { await (state!.on ? switchOff() : switchOn(state!.key)); } catch (e) { setError((e as Error).message); }
    await load();
    setBusy(false);
  };
  if (inApp()) return <div className="row-between this-device"><p>The app does not show alerts as notifications. For those, open this address in Chrome and switch them on here, or choose email below.</p><a className="button" href="motorpool://address">Change address</a></div>;
  if (!pushSupported()) return <p className="muted">{needsHomeScreen() ? "To get notifications on this iPhone or iPad, choose Share, then Add to Home Screen, and open Motorpool from there." : "This browser cannot show notifications here. They need an https:// address."}</p>;
  return <>
    <div className="row-between this-device"><p>{state?.on ? "Notifications are on for this device." : "Get alerts as notifications on this device, even when Motorpool is closed. Free."}</p>
      <button className={state?.on ? "" : "primary"} disabled={busy || !state} onClick={flip}>{busy ? "One moment…" : state?.on ? "Switch off" : "Switch on"}</button></div>
    {error && <p className="notice bad" role="alert">{error}</p>}
  </>;
}

function Sessions() {
  const { data, reload } = useApi<{ here: "computer" | "phone"; other: "computer" | "phone" | null }>("/me/sessions");
  const [failed, setFailed] = useState("");
  const end = async () => {
    try { await api("/me/sessions/other", "DELETE"); await reload(); } catch (e) { setFailed((e as Error).message); }
  };
  return (
    <section className="card slim">
      <h2>Where you are signed in</h2>
      <div className="row-between">
        <p className="muted">{!data ? "One computer and one phone at a time." : data.other ? `On this ${data.here}, and on a ${data.other}.` : `Only on this ${data.here}.`} Signing in on another computer ends the session on the first, and the same goes for phones.</p>
        {data?.other && <button onClick={end}>Sign out the {data.other}</button>}
      </div>
      {failed && <p className="notice bad" role="alert">{failed}</p>}
    </section>
  );
}

function FleetChoices() {
  const { data, error, reload } = useApi<Fleet>("/fleet");
  const [failed, setFailed] = useState("");
  const [saved, setSaved] = useState(0);
  const flip = async () => {
    try { await api("/fleet", "PUT", { all_features: !data!.all_features }); location.reload(); } catch (e) { setFailed((e as Error).message); }
  };
  const save = async (notice: string) => { await api("/fleet", "PUT", { notice }); await reload(); setSaved(saved + 1); };
  return <>
    <section className="card slim">
      <h2>Features</h2>
      <Load error={error} ready={!!data}>{data && <div className="row-between">
        <p className="muted">{data.all_features ? "Everything is shown." : "The launch version is on: map, trips, vehicles, drivers, documents and alerts."} {data.all_features ? "The launch version leaves out" : "Switch the rest on to add"} remote control, vehicle condition, zones, fuel, maintenance, reports, working hours, branches, sign-up, SMS and WhatsApp. {data.all_features ? "Their records are kept." : "Their records are still there."}</p>
        <button onClick={flip}>{data.all_features ? "Show the launch version" : "Show everything"}</button>
      </div>}</Load>
      {failed && <p className="notice bad" role="alert">{failed}</p>}
    </section>
    <section className="card slim">
      <h2>Notice for drivers</h2>
      <Load error={error} ready={!!data}>{data && <Form key={`${saved}${data.notice}`} submit="Save the notice" onSubmit={async (f) => save(text(f, "notice") ?? "")}>
        <p className="wide muted">Drivers read and accept this on their phone before the first trip. The Drivers page shows who has. If you change it, everyone accepts it again.</p>
        {!data.own_notice && <p className="wide notice warn">These are standard words, not legal advice. Add your company's name and whom drivers can contact, and have a lawyer read it. You can write it in your drivers' language.</p>}
        <Field label="Text" wide><textarea name="notice" rows={14} maxLength={4000} defaultValue={data.notice} /></Field>
        {data.own_notice && <p className="wide"><button type="button" className="link" onClick={() => save("").catch((e) => setFailed(e.message))}>Go back to the standard words</button></p>}
        {saved > 0 && <p className="wide muted" role="status">Saved.</p>}
      </Form>}</Load>
    </section>
  </>;
}

function TwoStep({ me, onUser }: { me: User; onUser: (u: User) => void }) {
  const [open, setOpen] = useState(false);
  const [setup, setSetup] = useState<{ secret: string; uri: string } | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const close = async () => {
    setOpen(false);
    setSetup(null);
    setCodes(null);
    onUser(await api<User>("/me"));
  };
  return (
    <section className="card slim">
      <h2>Two-step sign-in</h2>
      <div className="row-between">
        <p className="muted">{me.two_step ? "On. Signing in needs your password and a code from your phone." : "Off. Switch it on to need a code from your phone as well as your password."}</p>
        <button className={me.two_step ? "" : "primary"} onClick={() => setOpen(true)}>{me.two_step ? "Switch off" : "Switch on"}</button>
      </div>
      {open && <Modal title={codes ? "Keep these recovery codes" : `Switch ${me.two_step ? "off" : "on"} two-step sign-in`} onClose={close}>
        {codes ? <>
          <p>Two-step sign-in is on. If you lose your phone, each of these codes signs you in once. Save them somewhere safe now, because they are not shown again.</p>
          <ul className="codes">{codes.map((c) => <li key={c}><code>{c}</code></li>)}</ul>
          <div className="form-end"><button onClick={() => navigator.clipboard?.writeText(codes.join("\n"))}>Copy</button><button className="primary" onClick={close}>I have saved them</button></div>
        </> : me.two_step ? (
          <Form submit="Switch off" onSubmit={async (f) => { await api("/me/two-step/disable", "POST", { password: f.get("password"), code: f.get("code") }); await close(); }}>
            <Field label="Your password"><input name="password" type="password" autoComplete="current-password" required /></Field>
            <Field label="Code from your app"><input name="code" autoComplete="one-time-code" required maxLength={20} /></Field>
          </Form>
        ) : setup ? <>
          <p>Scan this with an authenticator app, such as Google Authenticator or Microsoft Authenticator. Then enter the 6 digits it shows.</p>
          <div className="qr"><QRCodeSVG value={setup.uri} size={184} marginSize={3} title="QR code for your authenticator app" /></div>
          <p className="muted small">Cannot scan it? Type this key into the app instead: <code>{setup.secret}</code></p>
          <Form key="code" submit="Switch on" onSubmit={async (f) => setCodes((await api<{ recovery_codes: string[] }>("/me/two-step/enable", "POST", { code: f.get("code") })).recovery_codes)}>
            <Field label="Code from your app"><input name="code" autoComplete="one-time-code" inputMode="numeric" required maxLength={7} /></Field>
          </Form>
        </> : (
          <Form key="password" submit="Continue" onSubmit={async (f) => setSetup(await api("/me/two-step/start", "POST", { password: f.get("password") }))}>
            <Field label="Your password"><input name="password" type="password" autoComplete="current-password" required /></Field>
          </Form>
        )}
      </Modal>}
    </section>
  );
}

function People({ me }: { me: User }) {
  const everything = useEverything();
  const { data, error, reload } = useApi<User[]>("/users");
  const branches = useApi<Branch[]>("/branches");
  const [adding, setAdding] = useState(false);
  const [helping, setHelping] = useState<User | null>(null);
  const [importing, setImporting] = useState(false);
  const [failed, setFailed] = useState("");
  const [note, setNote] = useState("");
  const patch = async (u: User, change: object) => {
    setFailed("");
    setNote("");
    try { await api(`/users/${u.id}`, "PATCH", change); } catch (e) { setFailed((e as Error).message); }
    await reload();
  };
  // The launch version offers two roles. Someone who already is a manager stays one.
  const roles = (now?: string) => Object.entries(ROLES).filter(([k]) => everything || k !== "manager" || now === "manager").map(([k, l]) => <option key={k} value={k}>{l}</option>);
  const options = <><option value="">Whole fleet</option>{branches.data?.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</>;
  return (
    <>
      <div className="page-head"><h2>People with access</h2><div className="actions"><button onClick={() => setImporting(true)}><Upload size={16} aria-hidden />Import</button><button className="primary" onClick={() => setAdding(true)}><Plus size={16} aria-hidden />Add person</button></div></div>
      <p className="muted">{everything ? "Managers can edit records and control vehicles. Viewers can only look." : "Administrators can change everything. Viewers can only look."} Someone with a branch sees only that branch's vehicles and drivers.</p>
      {failed && <p className="notice bad" role="alert">{failed}</p>}
      {note && <p className="notice ok" role="status">{note}</p>}
      <Load error={error} ready={!!data && !!branches.data}>
        <div className="table"><table>
          <thead><tr><th>Name</th><th>Role</th>{!!branches.data?.length && <th>Sees</th>}<th>Two-step</th><th>Access</th></tr></thead>
          <tbody>{data?.map((u) => (
            <tr key={u.id}><td><b>{u.name}</b><small>{u.email}{!u.approved ? ", signed up" : u.invited ? ", no password yet" : !u.email_verified_at && ", address not confirmed"}</small></td>
              <td><select aria-label={`Role of ${u.name}`} value={u.role} disabled={u.id === me.id} onChange={(e) => patch(u, { role: e.target.value, ...(e.target.value === "admin" ? { branch_id: null } : {}) })}>{roles(u.role)}</select></td>
              {!!branches.data?.length && <td><select aria-label={`Branch of ${u.name}`} value={u.branch_id ?? ""} disabled={u.role === "admin"} onChange={(e) => patch(u, { branch_id: Number(e.target.value) || null })}>{options}</select></td>}
              <td>{u.two_step ? "On" : <span className="muted">Off</span>}</td>
              <td>{u.id === me.id ? "You" : !u.approved ? <Link className="button" to="/approvals">Decide</Link> : <span className="actions"><button onClick={() => patch(u, { active: !u.active })}>{u.active ? "Block access" : "Restore access"}</button><button onClick={() => { setNote(""); setHelping(u); }}>Help sign in</button></span>}</td></tr>
          ))}</tbody>
        </table></div>
      </Load>
      {(everything || !!branches.data?.length) && <Branches list={branches.data} error={branches.error} onChange={() => { branches.reload(); reload(); }} />}
      {adding && <Modal title="Add person" onClose={() => setAdding(false)}>
        <Form submit="Add person" onSubmit={async (f) => { const made = await api<User>("/users", "POST", { name: text(f, "name"), email: text(f, "email"), role: f.get("role"), password: f.get("password") || null, branch_id: number(f, "branch_id") }); setAdding(false); await reload(); if (made.invited) setHelping(made); }}>
          <Field label="Name"><input name="name" required maxLength={100} /></Field>
          <Field label="Email"><input name="email" type="email" required maxLength={190} /></Field>
          <Field label="Role"><select name="role" defaultValue="viewer">{roles()}</select></Field>
          {!!branches.data?.length && <Field label="Sees" hint="Administrators always see the whole fleet"><select name="branch_id">{options}</select></Field>}
          <Field label="First password" hint="Leave empty to get a link with which they choose their own"><input name="password" type="password" autoComplete="new-password" minLength={12} maxLength={200} /></Field>
        </Form>
      </Modal>}
      {helping && <Modal title={`Help ${helping.name} sign in`} onClose={() => setHelping(null)}>
        <PasswordLink person={helping} />
        <h3>Or set a password for them</h3>
        <Form submit="Set new password" onSubmit={async (f) => {
          await api(`/users/${helping.id}`, "PATCH", { password: f.get("password"), reset_two_step: f.get("reset") === "on" });
          setHelping(null);
          setNote(`${helping.name} can now sign in with the new password.`);
          await reload();
        }}>
          <PasswordField label="New password" name="password" about={[helping.name, helping.email.split("@")[0]]} /><p className="wide muted small">Ask them to change it.</p>
          {helping.two_step && <label className="check wide"><input type="checkbox" name="reset" /> They lost their phone, so switch two-step sign-in off too</label>}
        </Form>
      </Modal>}
      {importing && <ImportFile kind="users" onClose={() => setImporting(false)} onDone={reload} />}
    </>
  );
}

function PasswordLink({ person }: { person: User }) {
  const [link, setLink] = useState("");
  const [note, setNote] = useState("");
  const make = async () => {
    setNote("");
    try {
      const { path, days } = await api<{ path: string; days: number }>(`/users/${person.id}/link`, "POST");
      setLink(location.origin + path);
      setNote(`Works once, for ${days} days. Send it to ${person.name} only.`);
    } catch (e) { setNote((e as Error).message); }
  };
  const copy = () => navigator.clipboard.writeText(link).then(() => setNote("Copied."), () => setNote("Select the link and copy it."));
  return <div className="password-link">
    <p>Send {person.name} a link to choose their own password.</p>
    {link ? <div className="row-between"><input readOnly aria-label="Password link" value={link} onFocus={(e) => e.target.select()} /><button className="primary" onClick={copy}>Copy</button></div> : <div><button className="primary" onClick={make}>Make a link</button></div>}
    {note && <p className="muted small" role="status">{note}</p>}
  </div>;
}

function Branches({ list, error, onChange }: { list?: Branch[]; error?: string; onChange: () => void }) {
  const [editing, setEditing] = useState<Partial<Branch> | null>(null);
  const [failed, setFailed] = useState("");
  const remove = async (b: Branch) => {
    setFailed("");
    try { await api(`/branches/${b.id}`, "DELETE"); onChange(); } catch (e) { setFailed((e as { status?: number }).status === 409 ? `${b.name} still has vehicles, drivers or people. Move them first.` : (e as Error).message); }
  };
  return (
    <section className="card slim">
      <div className="row-between"><h2>Branches</h2><button onClick={() => setEditing({})}><Plus size={16} aria-hidden />Add branch</button></div>
      {(failed || error) && <p className="notice bad" role="alert">{failed || error}</p>}
      {list?.length ? <ul className="list">{list.map((b) => <li key={b.id}><span className="grow">{b.name}</span><button className="icon" aria-label={`Rename ${b.name}`} onClick={() => setEditing(b)}><Pencil size={16} /></button><button className="icon" aria-label={`Delete ${b.name}`} onClick={() => remove(b)}><Trash2 size={16} /></button></li>)}</ul>
        : <p className="muted">Add branches if some managers should see only part of the fleet.</p>}
      {editing && <Modal title={editing.id ? "Rename branch" : "Add branch"} onClose={() => setEditing(null)}>
        <Form submit="Save" onSubmit={async (f) => { await api(editing.id ? `/branches/${editing.id}` : "/branches", editing.id ? "PUT" : "POST", { name: text(f, "name") }); setEditing(null); onChange(); }}>
          <Field label="Name" wide><input name="name" required maxLength={80} defaultValue={editing.name} /></Field>
        </Form>
      </Modal>}
    </section>
  );
}

function Trackers() {
  const { data, error, reload } = useApi<{ enabled: boolean; trackers: { uid: string; protocol: string | null; last_seen: string; lat: number; lng: number }[] }>("/trackers/unlinked", 10000);
  const [adding, setAdding] = useState<string | null>(null);
  const navigate = useNavigate();
  return (
    <section className="card slim">
      <h2>Trackers waiting to be linked</h2>
      <Load error={error} ready={!!data}>
        {!data?.enabled ? <p className="muted">Real trackers are not connected on this server yet. The README explains how to switch on Traccar.</p>
          : !data.trackers.length ? <p className="muted">None. A new tracker appears here after its first report. You can also enter its IMEI on a vehicle beforehand.</p>
          : <><p className="muted">Add a vehicle for each, or enter the IMEI on a vehicle you already have.</p><ul className="list">{data.trackers.map((t) => (
            <li key={t.uid}><span className="grow"><b>{t.uid}</b><small className="block">{t.protocol ?? "Unknown type"}, {ago(t.last_seen)}, near {t.lat.toFixed(3)}, {t.lng.toFixed(3)}</small></span><button onClick={() => setAdding(t.uid)}>Add vehicle</button><button className="icon" aria-label={`Forget ${t.uid}`} onClick={() => api(`/trackers/unlinked/${encodeURIComponent(t.uid)}`, "DELETE").then(reload, reload)}><Trash2 size={16} /></button></li>
          ))}</ul></>}
      </Load>
      {adding && <VehicleForm tracker={adding} onClose={() => setAdding(null)} onSaved={(v) => navigate(`/vehicles/${v.id}`)} />}
    </section>
  );
}
