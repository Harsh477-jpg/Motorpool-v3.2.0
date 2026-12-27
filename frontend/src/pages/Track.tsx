import { Navigation, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { appLink, onAndroid } from "../android";
import { clock } from "../format";
import { agreed, flush, headers, isActive, keep, lastKept, loadDevice, saveDevice, setActive, setAgreed, toReading, waiting, type Reading, type Shared } from "../tracking";

const EVERY = 5000; // between readings while moving
const QUIET = 30000; // ask the phone again if it has not said anything

/** Opened on a driver's phone from the link on a vehicle. It needs no account: the link holds the vehicle's own key. */
export default function Track() {
  const [device] = useState(() => saveDevice(location.hash) ?? loadDevice());
  const [vehicle, setVehicle] = useState<Shared | null>(null);
  const [on, setOn] = useState(() => isActive());
  const [last, setLast] = useState<Reading | null>(null);
  const [left, setLeft] = useState(() => waiting().length);
  const [error, setError] = useState("");
  const previous = useRef<Reading | null>(null);

  const known = !!device && (vehicle ? vehicle.notice.accepted : agreed(device));

  const send = async () => {
    if (!device) return;
    const problem = await flush(device);
    if (problem) { setError(problem); load(); } // the vehicle may have another driver now, who has not accepted yet
    setLeft(waiting().length);
  };

  const load = () => {
    if (!device) return;
    fetch("/api/device", { headers: headers(device) }).then(async (r) => {
      if (r.ok) { const v: Shared = await r.json(); setAgreed(device, v.notice.accepted); setVehicle(v); }
      else if (r.status === 401) setError("This link no longer works. Ask your fleet manager for a new one.");
      else if (r.status === 403) setError((await r.json()).detail);
    }, () => { if (!agreed(device)) setError("No signal. Connect once, so that you can read the notice before your first trip."); });
  };
  const accept = async () => {
    setError("");
    try {
      const r = await fetch("/api/device/notice", { method: "POST", headers: headers(device!), body: JSON.stringify({ version: vehicle!.notice.version }) });
      if (!r.ok && r.status !== 409) throw new Error();
      if (r.status === 409) setError("The notice has just changed. Please read it again.");
    } catch { setError("That could not be saved. Check your connection and try again."); return; }
    load();
    send();
  };
  useEffect(() => {
    document.title = "Share your trip · Motorpool";
    history.replaceState(null, "", "/track"); // keeps the key out of the address bar and history
    load();
    const back = () => { if (device && !agreed(device)) load(); };
    window.addEventListener("online", back);
    return () => window.removeEventListener("online", back);
  }, [device]);

  // Whatever is still on the phone goes out as soon as there is signal, also after the trip has ended.
  useEffect(() => {
    send();
    const timer = window.setInterval(send, 10000);
    window.addEventListener("online", send);
    return () => { clearInterval(timer); window.removeEventListener("online", send); };
  }, [device]);

  useEffect(() => {
    if (!on) return;
    let heard = Date.now(), stopped = false;
    const got = (p: GeolocationPosition) => {
      if (stopped) return;
      heard = Date.now();
      setError("");
      const before = previous.current;
      if (before && heard - Date.parse(before.ts) < EVERY - 500) return;
      const r = toReading(p.coords, heard, before);
      if (!r) return;
      previous.current = r;
      keep(r);
      setLast(r);
      send();
    };
    const failed = (e: GeolocationPositionError) => {
      if (stopped) return;
      if (e.code === 1) { setActive(false); setOn(false); setError("Location is blocked for this site. Allow it in the browser's site settings, then start again."); }
      else setError("Looking for a GPS signal. It helps to be outdoors or near a window.");
    };
    const options = { enableHighAccuracy: true, maximumAge: 0, timeout: 25000 };
    const watch = navigator.geolocation.watchPosition(got, failed, options);
    // A phone standing still may report nothing for minutes, which would look like a lost signal.
    const timer = window.setInterval(() => { if (Date.now() - heard > QUIET - 1000) navigator.geolocation.getCurrentPosition(got, () => {}, options); }, QUIET);

    let lock: WakeLockSentinel | undefined;
    const stayAwake = () => { if (!document.hidden) navigator.wakeLock?.request("screen").then((l) => { if (stopped) l.release(); else lock = l; }, () => {}); };
    stayAwake();
    document.addEventListener("visibilitychange", stayAwake);
    return () => {
      stopped = true;
      navigator.geolocation.clearWatch(watch);
      clearInterval(timer);
      document.removeEventListener("visibilitychange", stayAwake);
      lock?.release();
    };
  }, [on]);

  const start = () => { setError(""); previous.current = null; setLast(null); setActive(true); setOn(true); };
  const stop = () => {
    setActive(false);
    setOn(false);
    const end = lastKept(); // from the phone's memory, so it works right after a reload too
    if (end) keep({ ...end, ts: new Date().toISOString(), speed_kmh: 0, ignition: false });
    send();
  };

  return (
    <main className="login"><section className="login-box track">
      <img src="/icon.svg" alt="" width={44} height={44} />
      {!device ? <><h1>Share your trip</h1><p>Open this page with the link or QR code from your fleet manager.</p></>
        : !window.isSecureContext || !navigator.geolocation ? <><h1>Share your trip</h1><p className="notice bad" role="alert">{onAndroid() ? "This browser shares its location only with addresses that start with https://. Use the app instead." : "Phones share their location only with addresses that start with https://. Ask your fleet manager for such a link."}</p></>
        : <>
          <div><h1>{vehicle?.name ?? "Share your trip"}</h1>{vehicle && <p className="muted">{vehicle.plate}</p>}</div>
          {on ? <>
            <p className="notice ok" role="status">Sharing your location{last ? `. Last reading at ${clock(last.ts)}` : ". Waiting for the first GPS reading"}</p>
            {last && <p className="track-speed"><b>{Math.round(last.speed_kmh)}</b> km/h</p>}
            {vehicle && !vehicle.notice.accepted && <Notice shared={vehicle} onAccept={accept} />}
            <button className="track-button" onClick={stop}><Square size={20} aria-hidden />End trip</button>
            <p className="muted small">Keep this page open with the screen on, and the phone in a holder. Sharing pauses if you switch to another app.</p>
          </> : !known ? vehicle && <Notice shared={vehicle} onAccept={accept} /> : <>
            <button className="primary track-button" onClick={start}><Navigation size={20} aria-hidden />Start trip</button>
            <p className="muted small">While a trip is on, your fleet manager sees your location, route and speed. Nothing is shared after you end it.</p>
          </>}
          {left > 0 && <p className="muted small" role="status">{left} {left === 1 ? "reading is" : "readings are"} waiting for a signal.</p>}
          {error && <p className="notice bad" role="alert">{error}</p>}
        </>}
      {device && !on && onAndroid() && <div className="track-app">
        <p className="muted small">The Android app keeps recording with the screen off. Install it once, then come back here.</p>
        <p><a className="button" href={appLink(device.id, device.key)}>Open in the Motorpool app</a> <a className="button" href="/motorpool.apk" download>Get the app</a></p>
      </div>}
    </section></main>
  );
}

function Notice({ shared, onAccept }: { shared: Shared; onAccept: () => void }) {
  return <div className="track-notice">
    <h2>Before your first trip</h2>
    <p className="words" tabIndex={0}>{shared.notice.text}</p>
    <button className="primary track-button" onClick={onAccept}>I have read this and accept</button>
    <p className="muted small">{shared.driver ? `This is saved for ${shared.driver}, with today's date.` : "This is saved with today's date."}</p>
  </div>;
}
