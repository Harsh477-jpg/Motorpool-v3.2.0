/** Turns a phone into a tracker. Readings wait on the phone until the server has them, so a dead spot loses nothing. */

export type Reading = { ts: string; lat: number; lng: number; speed_kmh: number; heading?: number; ignition: boolean };
export type Device = { id: string; key: string };
export type Fix = { latitude: number; longitude: number; accuracy: number; speed: number | null; heading: number | null };

const DEVICE = "track-device", QUEUE = "track-queue", ACTIVE = "track-active", LAST = "track-last";
const MAX_WAITING = 5000; // about 7 hours without signal
const MAX_ERROR_M = 100; // a fix less certain than this would draw a zigzag

export const loadDevice = (): Device | null => JSON.parse(localStorage.getItem(DEVICE) ?? "null");
export const waiting = (): Reading[] => JSON.parse(localStorage.getItem(QUEUE) ?? "[]");
export const isActive = () => localStorage.getItem(ACTIVE) === "1";
export const setActive = (on: boolean) => (on ? localStorage.setItem(ACTIVE, "1") : localStorage.removeItem(ACTIVE));

export function saveDevice(hash: string): Device | null {
  const m = /^#([\w-]{1,40})\.([0-9a-f]{64})$/.exec(hash);
  if (!m) return null;
  const device = { id: m[1], key: m[2] };
  if (loadDevice()?.id !== device.id) { // readings for another vehicle must not go to this one
    localStorage.removeItem(QUEUE);
    localStorage.removeItem(LAST);
    setActive(false);
  }
  localStorage.setItem(DEVICE, JSON.stringify(device));
  return device;
}

export function keep(r: Reading) {
  localStorage.setItem(QUEUE, JSON.stringify([...waiting(), r].slice(-MAX_WAITING)));
  localStorage.setItem(LAST, JSON.stringify(r));
}
export const lastKept = (): Reading | null => JSON.parse(localStorage.getItem(LAST) ?? "null");

function metres(a: { lat: number; lng: number }, b: { lat: number; lng: number }) {
  const rad = Math.PI / 180, x = (b.lng - a.lng) * rad * Math.cos(((a.lat + b.lat) / 2) * rad), y = (b.lat - a.lat) * rad;
  return Math.hypot(x, y) * 6371000;
}

/** Null when the fix is too uncertain. Phones that do not report a speed get one worked out from the last fix. */
export function toReading(fix: Fix, at: number, last: Reading | null): Reading | null {
  if (fix.accuracy > MAX_ERROR_M) return null;
  const here = { lat: fix.latitude, lng: fix.longitude };
  let speed = fix.speed === null || Number.isNaN(fix.speed) ? null : fix.speed;
  if (speed === null) {
    const seconds = last ? (at - Date.parse(last.ts)) / 1000 : 0;
    const moved = last ? metres(last, here) : 0;
    speed = last && seconds > 0 && moved > fix.accuracy ? moved / seconds : 0; // less than the error is not movement
  }
  const heading = fix.heading === null || Number.isNaN(fix.heading) ? {} : { heading: fix.heading };
  return { ts: new Date(at).toISOString(), ...here, speed_kmh: Math.min(400, Math.round(speed * 36) / 10), ...heading, ignition: true };
}

export const headers = (d: Device) => ({ "Content-Type": "application/json", "X-Device-Id": d.id, "X-Device-Key": d.key, "X-Tracker": "phone" });

export type Notice = { version: string; text: string; accepted: boolean };
export type Shared = { name: string; plate: string; driver: string | null; notice: Notice };

/** Remembered, so that a driver without signal can still start a trip after accepting once. */
const AGREED = "track-agreed";
export const agreed = (d: Device) => localStorage.getItem(AGREED) === d.id;
export const setAgreed = (d: Device, on: boolean) => (on ? localStorage.setItem(AGREED, d.id) : localStorage.removeItem(AGREED));

let sending = false;

/** Sends what is waiting, oldest first. Returns a message only when someone has to act. */
export async function flush(device: Device): Promise<string | null> {
  if (sending) return null;
  sending = true;
  try {
    for (let next = waiting()[0]; next; next = waiting()[0]) {
      const res = await fetch("/api/device/telemetry", { method: "POST", headers: headers(device), body: JSON.stringify(next) });
      if (res.status === 401) return "This link no longer works. Ask your fleet manager for a new one.";
      if (res.status === 403) return ((await res.json().catch(() => null))?.detail as string | undefined) ?? "This vehicle cannot be tracked. Ask your fleet manager.";
      if (!res.ok && res.status !== 422) return null; // the server is busy or restarting, so try again later
      localStorage.setItem(QUEUE, JSON.stringify(waiting().filter((r) => r.ts !== next.ts)));
    }
  } catch {
    // No signal. The next attempt picks up from here.
  } finally {
    sending = false;
  }
  return null;
}
