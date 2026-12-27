import { useCallback, useEffect, useRef, useState } from "react";

export type Role = "admin" | "manager" | "viewer";
export type User = { id: number; name: string; email: string; role: Role; active: boolean; branch_id: number | null; two_step: boolean; invited: boolean; approved: boolean; email_verified_at: string | null };
export type RecordKind = "vehicle" | "driver" | "fuel";
export type Proof = { id: number; mime: string; size: number; uploaded_at: string };
export type PendingRecord = { kind: RecordKind; id: number; name: string; facts: [string, string][]; proofs: Proof[]; missing: string[]; entered_by: string | null; own: boolean; seen: string; paper: string };
export type Branch = { id: number; name: string };
export type Activity = "moving" | "idling" | "parked" | "offline";
export type Driver = { id: number; name: string; phone: string | null; license_no: string | null; license_expiry: string | null; active: boolean; branch_id: number | null; approved: boolean };
export type DriverStats = Driver & { vehicle: string | null; notice_accepted_at: string | null; trips: number; distance_km: number; score: number | null; speeding_events: number; harsh_events: number };
export type VehicleState = {
  last_seen: string | null; lat: number | null; lng: number | null; speed_kmh: number; heading: number; ignition: boolean;
  locked: boolean | null; climate_on: boolean | null; climate_temp_c: number | null; odometer_km: number; energy_pct: number | null;
  battery_v: number | null; coolant_c: number | null; tyre_fl_psi: number | null; tyre_fr_psi: number | null; tyre_rl_psi: number | null; tyre_rr_psi: number | null;
  fault_code: string | null;
};
export type Vehicle = {
  id: number; name: string; plate: string; vin: string | null; make: string; model: string; year: number; fuel_type: string; status: string;
  driver_id: number | null; driver: Driver | null; speed_limit_kmh: number; service_interval_km: number; last_service_km: number;
  last_service_date: string | null; insurance_expiry: string | null; tyre_min_psi: number; energy_min_pct: number; battery_min_v: number; coolant_max_c: number; any_hours: boolean; tank_capacity: number | null; approved: boolean; simulated: boolean; branch_id: number | null; tracker_uid: string | null; phone: boolean; commands: string[]; state: VehicleState; activity: Activity; service_due_in_km: number;
};
export type WorkingHours = { enabled: boolean; days: number[]; start: string; end: string };
export type Trip = {
  id: number; vehicle_id: number; vehicle_name: string; plate: string; driver_name: string | null; started_at: string; ended_at: string | null;
  start_lat: number; start_lng: number; end_lat: number; end_lng: number; distance_km: number; max_speed_kmh: number; idle_seconds: number;
  harsh_brakes: number; harsh_accels: number; speeding_events: number; energy_used_pct: number; score: number | null;
};
export type Point = { ts: string; lat: number; lng: number; speed_kmh: number };
export type TripDetail = Trip & { points: Point[] };
export type Alert = {
  id: number; vehicle_id: number | null; vehicle_name: string | null; plate: string | null; driver_name: string | null; type: string; severity: "info" | "warning" | "critical"; message: string;
  lat: number | null; lng: number | null; created_at: string; resolved_at: string | null; acknowledged_at: string | null;
};
export type Zone = { id: number; name: string; lat: number; lng: number; radius_m: number; alert_on: string; vehicles_inside: number };
export type Command = { id: number; type: string; params: { temp_c?: number }; status: string; detail: string | null; user_name: string | null; created_at: string; completed_at: string | null };
export type Maintenance = { id: number; vehicle_id: number; vehicle_name: string; plate: string; type: string; description: string; service_date: string; odometer_km: number; cost: number | null; vendor: string | null };
export type Summary = { distance_today_km: number; trips_today: number; waiting: number; open_alerts: number; critical_alerts: number };
export type Report = {
  days: { date: string; distance_km: number; trips: number }[];
  vehicles: { vehicle_id: number; name: string; plate: string; distance_km: number; trips: number; driving_seconds: number; idle_seconds: number; speeding_events: number; harsh_events: number; fuel_cost: number }[];
  maintenance_cost: number; fuel_cost: number;
};
export type Config = { demo_login: { email: string; password: string } | null; timezone: string; password_reset: boolean; demo: boolean; signup: boolean; needs_first_admin: boolean; admin_two_step: boolean; all_features: boolean };
export type Fleet = { all_features: boolean; notice: string; own_notice: boolean };
export type Document = { id: number; vehicle_id: number; vehicle_name: string; plate: string; type: string; number: string | null; expires_on: string; notes: string | null };
export type FuelBill = {
  id: number; vehicle_id: number; vehicle_name: string; plate: string; unit: string; filled_on: string; quantity: number; amount: number; odometer_km: number;
  full_tank: boolean; station: string | null; bill_no: string | null; approved: boolean; km_per_unit: number | null;
};
export type Channel = "push" | "email" | "sms" | "whatsapp";
export type Notifications = Record<Exclude<Channel, "push">, boolean> & {
  available: Record<Exclude<Channel, "push">, boolean>; phone: string | null; level: "critical" | "warning" | "info";
  recent: { id: number; channel: Channel; subject: string; status: string; error: string | null; created_at: string }[];
};
export type ImportResult = { rows: number; saved: number; problems: { row: number; problem: string }[] };

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

/** Our own checks write whole sentences. The rest only make sense with the field's name in front. */
const explain = (field: string, message: string) => (message.startsWith("Value error, ") ? message.slice(13).replace(/^./, (c) => c.toUpperCase()) : `${field}: ${message}`);

/** Here a 401 is about what was typed, not about the session. */
const SIGNING_IN = ["/login", "/signup/confirm", "/signup/resend", "/first-admin"];

function describe(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => explain(String(d.loc?.at(-1) ?? "").replaceAll("_", " "), String(d.msg))).join(". ");
  }
  return "Something went wrong";
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method,
      headers: body === undefined || body instanceof Blob ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : body instanceof Blob ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server");
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    if (res.status === 401 && !SIGNING_IN.includes(path)) window.dispatchEvent(new CustomEvent("signed-out", { detail: data?.detail === "Please sign in" ? "" : data?.detail }));
    throw new ApiError(res.status, data ? describe(data.detail) : "Cannot reach the server");
  }
  return data as T;
}

/** Loads a path, then refreshes it every `every` ms while the tab is visible. Keeps the last data if a refresh fails. */
export function useApi<T>(path: string | null, every = 0) {
  const [state, setState] = useState<{ path: string | null; data?: T; error?: string }>({ path });
  const latest = useRef(0);

  const reload = useCallback(async () => {
    if (path === null) return;
    const turn = ++latest.current;
    try {
      const data = await api<T>(path);
      if (turn === latest.current) setState({ path, data });
    } catch (e) {
      if (turn === latest.current) setState((s) => ({ path, data: s.path === path ? s.data : undefined, error: (e as Error).message }));
    }
  }, [path]);

  useEffect(() => {
    let timer: number | undefined;
    let stopped = false;
    const tick = async () => {
      if (!document.hidden) await reload();
      if (every && !stopped) timer = window.setTimeout(tick, every);
    };
    tick();
    const onShow = () => !document.hidden && every && reload();
    document.addEventListener("visibilitychange", onShow);
    return () => {
      stopped = true;
      latest.current++;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onShow);
    };
  }, [reload, every]);

  const current = state.path === path;
  // `stale` is the previous answer, for pages that prefer to keep showing it while a filter reloads.
  return { data: current ? state.data : undefined, stale: state.data, error: current ? state.error : undefined, reload };
}
